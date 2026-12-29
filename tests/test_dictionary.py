"""ontology 字典：core.compose.dictionary 的檢查與輸出、kmp.dictionary 的形狀檢查與 query 時展開。不需儲存服務。
經 MCP 與 PostgreSQL 的實跑見 samples/dictionary/demo.py。"""
import asyncio

import pytest
import yaml

from kmp import dictionary
from kmp_platform import formats, pipeline
from samples.dictionary import terms

from .acceptance.helpers import REPO
from .test_formats import item, loc  # noqa: F401（loc 是 fixture）

_, PLUGIN = pipeline.load_package(REPO / "plugins" / "compose_dictionary")


def page(rid, tables):
    """一個頁單元，帶 {標題: (表頭, 列)} 的表格。"""
    return {"id": rid, "type": "core/unit.page@0", "state": "active", "version": {"rev": 1},
            "payload": {"text": "", "tables": [{"node": f"{rid}/t{n}", "headers": h, "rows": rows} for n, (h, rows) in enumerate(tables.values())]}}


def run(tables=terms.DICTIONARY, extra=()):
    return PLUGIN.run(None, [page("u1", tables), page("u2", {"x": (["日期", "內容"], [["1", "無關"]])}), *extra], [], {})


def edited(kind, rows):
    head, old = terms.DICTIONARY[kind]
    return terms.DICTIONARY | {kind: (head, old + rows)}


def test_builds_the_dictionary():
    res = run()
    by = lambda t: [d.payload for d in res.outputs if d.type == t]
    rows = {(r["values"]["concept"], r["values"]["text"]): r["values"] for r in by("core/row@0")}
    assert len(by("core/graph.node@0")) == 45 and len(by("core/graph.edge@0")) == 38 and len(rows) == 135
    assert rows["c:pm", "PM"]["primary"] and not rows["c:pm-person", "PM"]["primary"]  # 多義：字典標明主要的意思
    assert rows["c:pm", "保養"]["primary"] and rows["c:pm", "預防保養"] == {  # 只有一個意思：primary 一律是 true
        "concept": "c:pm", "text": "預防保養", "lang": "zh", "kind": "label", "primary": True}
    assert [d.input_id for d in res.dropped] == ["u2"]  # 沒有詞條表的頁單元
    assert all(d.support == [{"id": "u1", "rev": 1}] for d in res.outputs)


@pytest.mark.parametrize("kind, rows, message", [
    ("concept", [["c:pm", "重複", "dup", "x"]], "concept 代號重複：c:pm"),
    ("alias", [["c:none", "無", "zh", "synonym", ""]], "指到不存在的 concept：c:none"),
    ("alias", [["c:pm-person", "PM", "en", "abbr", "Y"]], "alias「PM」有多個主要的意思"),
    ("alias", [["c:pm", "pm", "en", "nickname", ""]], "alias 的 kind"),
    ("relation", [["c:pm", "broader", "c:none"]], "c:none 不存在"),
    ("relation", [["c:maintenance", "broader", "c:pm"]], "broader 有循環"),
])
def test_rejects_bad_tables(kind, rows, message):
    with pytest.raises(ValueError, match=message):
        run(edited(kind, rows))


def test_no_term_tables_no_output():
    res = PLUGIN.run(None, [page("u2", terms.NOTES)], [], {})
    assert not res.outputs and [d.input_id for d in res.dropped] == ["u2"]


def test_manifest():
    m = yaml.safe_load((REPO / "plugins" / "compose_dictionary" / "manifest.yaml").read_text(encoding="utf-8"))
    assert (PLUGIN.NAME, PLUGIN.VERSION) == (m["name"], m["version"]) and m["optional"]


SHAPE = [{"name": "concepts", "type": "graph", "node_kinds": [{"kind": "concept", "count": 45, "props": ["category", "label", "label_en"]}],
          "edge_kinds": [{"kind": "broader"}, {"kind": "part_of"}, {"kind": "related"}]},
         {"name": "aliases", "type": "rdb", "tables": [{"table": "aliases", "rows": 135, "columns": [
             {"name": c, "type": t} for c, t in dictionary.COLUMNS.items()]}]}]


def test_is_dictionary():
    assert dictionary.is_dictionary(SHAPE)
    assert not dictionary.is_dictionary(SHAPE[:1])
    assert not dictionary.is_dictionary([SHAPE[0] | {"edge_kinds": [{"kind": "co_occurs"}]}, SHAPE[1]])
    no_primary = [c for c in SHAPE[1]["tables"][0]["columns"] if c["name"] != "primary"]
    assert not dictionary.is_dictionary([SHAPE[0], SHAPE[1] | {"tables": [{"table": "aliases", "columns": no_primary}]}])


def fake_mcp(drafts):
    """只做 expand 用到的 select（= 與 in）與 traverse（in 方向）。真的 MCP 見 samples/dictionary/demo.py。"""
    rows = [d.payload["values"] for d in drafts if d.type == "core/row@0"]
    edges = [d.payload for d in drafts if d.type == "core/graph.edge@0"]

    async def call(tool, **a):
        if tool == "select":
            hit = [r for r in rows if all(r[c] == v if op == "=" else r[c] in v for c, op, v in a["where"])]
            end = a["offset"] + a["limit"]
            return {"items": [{"content": {"values": r}} for r in hit[a["offset"]:end]]} | ({"next_offset": end} if len(hit) > end else {})
        seen, todo = {a["start"]}, [a["start"]]
        while todo:
            c = todo.pop()
            new = {e["from"] for e in edges if e["to"] == c and e["kind"] in a["edge_kinds"]} - seen
            seen |= new
            todo += new
        return {"items": [{"content": {"key": k}} for k in seen]}
    return call


def test_expand():
    call = fake_mcp(run().outputs)
    ex = lambda text, narrower=True: asyncio.run(dictionary.expand(call, "d", text, narrower))
    assert ex("專案經理") == {"concepts": ["c:pm-person"], "aliases": ["專案經理", "Project Manager"]}  # 不加 PM
    assert ex("預防保養") == {"concepts": ["c:pm"], "aliases": ["預防保養", "PM", "Preventive Maintenance", "保養"]}
    assert ex("PM")["concepts"] == ["c:pm"]  # 多義的 alias 只展開到主要的意思
    assert ex("設備維護", narrower=False)["concepts"] == ["c:maintenance"]
    assert ex("設備維護")["concepts"] == ["c:maintenance", "c:pm", "c:seal-replace", "c:seasoning"]
    assert ex("問題處理")["concepts"] == ["c:8d", "c:ca", "c:ocap", "c:pa", "c:problem-solving", "c:rca"]
    assert ex("沒有這個詞") == {"concepts": [], "aliases": ["沒有這個詞"]}


def test_expand_on_real_formats(loc):  # noqa: F811
    """expand 依賴 traverse 找不到起點時回空的 items。多了 hint 之後結果不變 [D275]。"""
    drafts = run().outputs
    where, items = {k: loc(k) for k in ("graph", "rdb")}, [item(f"p/a-{n}", d.type, d.payload, "v_test0000000a") for n, d in enumerate(drafts)]
    for kind, part in where.items():
        formats.write(kind, part, [i for i in items if i["type"] in formats.TYPES[kind]])
    hidden, replies = [], []

    async def call(tool, artifact, part, **a):
        if tool == "select":
            return formats.select(where["rdb"], a, ())
        replies.append(formats.traverse(where["graph"], a.pop("start"), hidden, **a))
        return replies[-1]
    ex = lambda text: asyncio.run(dictionary.expand(call, "d", text))
    for text in ("預防保養", "設備維護", "問題處理", "沒有這個詞"):
        assert ex(text) == asyncio.run(dictionary.expand(fake_mcp(drafts), "d", text))
    assert not any("hint" in r for r in replies)
    hidden += [i["rid"] for i in items if i["type"] == "core/graph.node@0"]  # 節點都撤回：找不到起點，只剩直接對到的 concept
    assert ex("設備維護")["concepts"] == ["c:maintenance"] and replies[-1]["items"] == []
