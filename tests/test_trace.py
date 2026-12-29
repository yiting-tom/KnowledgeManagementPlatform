"""MCP 的 trace：一筆結果來自哪個檔案的哪個位置、依據哪些上游紀錄 [D278]。需要儲存，未啟動時略過；不呼叫 model。"""
import json

import pytest

from kmp_platform import artifact, formats, mcp_server, storage
from kmp_platform.config import pg

from .test_platform import stores  # noqa: F401（fixture）
from .test_release import REPORT, _error, _loc, art, made  # noqa: F401（art、made 是 fixture）

PARTS = [{"name": n, "type": t, "composer": "t.x"} for n, t in (("t_rows", "rdb"), ("t_text", "retrieval"), ("t_files", "files"), ("t_graph", "graph"))]


@pytest.fixture
def linked(made):  # noqa: F811
    """（project, 成品名, 代號 -> id）。兩份來源同名。單元 u1 依據 s1 第 1 頁的 n1，u2 是 s2 第 3 頁。段落依據兩個單元，其他只依據 u1。"""
    dp, name, key, _ = made
    ids = {n: f"p_{key}/{n}" for n in ("s1", "s2", "n1", "u1", "u2", "row", "text", "file", "a", "b", "edge")}
    at = lambda s, page: {"source": ids[s], "page": page, "kind": "page"}

    def commit(stage, plugin, recs):
        storage.commit(key, stage, plugin, "u", [
            {"id": ids[n], "type": t, "payload": p, "state": "active", "acl": {"classification": "C"},
             "lineage": {"support": [{"id": ids[s]} for s in support], "locators": locs},
             "version": {"rev": 1, "producer": {"plugin": plugin}}} for n, t, p, support, locs in recs], "fp", "ok", [])
    commit("acquire", "t.a", [(s, "core/source@1", {"filename": "手冊.pdf"}, (), []) for s in ("s1", "s2")])
    commit("extract", "t.n", [("n1", "core/node.text@0", {"text": "祕密原文"}, (), [at("s1", 1)])])
    commit("densify", "t.u", [("u1", "core/unit.page@0", {"text": "祕密原文"}, ("n1",), [at("s1", 1)]), ("u2", "core/unit.page@0", {"text": "x"}, (), [at("s2", 3)])])
    one = [at("s1", 1)]
    commit("compose", "t.x", [
        ("row", "core/row@0", {"table": "t", "key": "k1", "values": {"n": 1}}, ("u1",), one),
        ("text", "core/chunk@0", {"text": "段落", "key": "k1"}, ("u1", "u2"), [at("s1", 1), at("s2", 3)]),
        ("file", "core/file@0", {"path": "a.md", "media_type": "text/markdown", "text": "# 文"}, ("u1",), one),
        ("a", "core/graph.node@0", {"key": "pump:A", "kind": "pump", "props": {}}, ("u1",), one),
        ("b", "core/graph.node@0", {"key": "pump:B", "kind": "pump", "props": {}}, ("u2",), [at("s2", 3)]),
        ("edge", "core/graph.edge@0", {"from": "pump:A", "to": "pump:B", "kind": "near"}, ("u1",), one)])
    return dp, name, ids


def _release(dp, name, parts=(*PARTS, *REPORT)):
    artifact.publish_parts(dp, name, list(parts))
    return artifact.release(name, artifact.build(name), by=dp)


def _one(*args, **kwargs):
    res = mcp_server.trace(*args, **kwargs)
    (item,) = res["items"]
    return res, item["content"]


def test_four_types_trace_to_file_and_page(linked):
    dp, name, ids = linked
    version = _release(dp, name)
    for part, n, type_ in (("t_rows", "row", "core/row@0"), ("t_files", "file", "core/file@0"), ("t_graph", "a", "core/graph.node@0"),
                           ("t_graph", "edge", "core/graph.edge@0")):
        res, got = _one(name, ids[n])
        assert res["status"] == "ok" and "note" not in res and "next_offset" not in res
        assert res["items"][0]["item_id"] == ids[n] and res["items"][0]["artifact"] == {"name": name, "version": version, "part": part}
        assert got["type"] == type_ and got["parts"] == [part]
        assert got["sources"] == [{"source": ids["s1"], "filename": "手冊.pdf", "locators": [{"page": 1, "kind": "page"}], "locators_count": 1}]
        assert got["upstream"] == [{"id": ids["u1"], "type": "core/unit.page@0"}, {"id": ids["n1"], "type": "core/node.text@0"}]
        assert got["total"] == 2 and "祕密原文" not in json.dumps(res, ensure_ascii=False)
        assert mcp_server.trace(name, ids[n], part=part) == res
    # 同名的兩份來源分開列，以來源編號分辨
    _, got = _one(name, ids["text"])
    assert [(s["source"], s["filename"], s["locators"][0]["page"]) for s in got["sources"]] == [(ids["s1"], "手冊.pdf", 1), (ids["s2"], "手冊.pdf", 3)]
    assert {u["id"] for u in got["upstream"]} == {ids["u1"], ids["u2"], ids["n1"]}


def test_platform_parts_trace_to_the_first_stage_items(linked):
    dp, name, ids = linked
    _release(dp, name)
    hits = {"okf_bundle": mcp_server.follow(name, "okf_bundle", key="t_graph/pump/pump_A.md")["items"], "okf_links": mcp_server.match(name, "okf_links")["items"],
            "okf_catalog": mcp_server.select(name, "concepts", "okf_catalog")["items"], "rag_chunks": mcp_server.search(name, "段落", mode="keyword")["items"]}
    for part, items in hits.items():
        res, got = _one(name, items[0]["item_id"])
        assert res["items"][0]["artifact"]["part"] == part and "note" not in res and got["parts"] == [part]
        assert {s["filename"] for s in got["sources"]} == {"手冊.pdf"} and all(s["locators"] for s in got["sources"]), part
        first = [u for u in got["upstream"] if u["id"] in {ids[n] for n in ("row", "text", "file", "a", "b", "edge")}]
        assert first and items[0]["item_id"] not in {u["id"] for u in got["upstream"]}, part
        assert _one(name, first[0]["id"])[1]["upstream"], part  # 上游也在這份成品：再追一次


def test_only_released_versions_and_pinned_versions(linked):
    dp, name, ids = linked
    artifact.publish_parts(dp, name, [*PARTS, *REPORT])
    b1 = artifact.build(name)
    for ref in (name, f"{name}@{b1}"):  # 還沒有 release：與不存在的成品相同
        assert _error(mcp_server.trace, ref, ids["row"]).replace(ref, "X") == _error(mcp_server.trace, f"{dp}/missing", ids["row"]).replace(f"{dp}/missing", "X")
    artifact.release(name, b1, by=dp)
    b2 = _release(dp, name, [*PARTS[1:], *REPORT])  # 新版沒有表格
    assert "沒有這個 item_id" in _error(mcp_server.trace, name, ids["row"])
    res, got = _one(f"{name}@{b1}", ids["row"])
    assert res["items"][0]["artifact"]["version"] == b1 != b2 and got["sources"][0]["filename"] == "手冊.pdf"


def test_upstream_is_paged_and_locators_are_capped(linked, monkeypatch):
    dp, name, ids = linked
    _release(dp, name)
    seen, offset = [], 0
    while offset is not None:
        res, got = _one(name, ids["text"], limit=1, offset=offset)
        assert got["total"] == 3 and len(got["upstream"]) == 1 and len(got["sources"]) == 2
        seen.append(got["upstream"][0]["id"])
        offset = res.get("next_offset")
    assert sorted(seen) == sorted(ids[n] for n in ("u1", "u2", "n1"))
    assert _one(name, ids["text"], offset=3)[1]["upstream"] == []
    assert "limit" in _error(mcp_server.trace, name, ids["text"], limit=101)
    monkeypatch.setattr(artifact, "LOCATORS_MAX", 0)
    got = _one(name, ids["text"])[1]
    assert got["sources"][0]["locators"] == [] and got["sources"][0]["locators_count"] == 1
    monkeypatch.setattr(artifact, "SOURCES_MAX", 1)
    got = _one(name, ids["text"])[1]
    assert len(got["sources"]) == 1 and got["sources_count"] == 2


def test_hidden_and_missing_look_the_same(linked, monkeypatch):
    dp, name, ids = linked
    _release(dp, name)
    page = mcp_server.match(name, "okf_links")["items"][0]["item_id"]
    never = _error(mcp_server.trace, name, "no-such-item")
    assert "based_on" in never and "目錄" in never
    everything = [ids[n] for n in ("row", "text", "file", "a", "b", "edge")] + [page]
    for hidden in (ids["n1"], ids["s1"]):  # 上游的紀錄或來源撤回：整筆看不到
        monkeypatch.setattr(mcp_server, "HIDDEN", (hidden,))
        for item in (i for i in everything if i != ids["b"] and i != page):
            assert _error(mcp_server.trace, name, item) == never, (hidden, item)
        assert _one(name, ids["b"])[1]["upstream"][0]["id"] == ids["u2"]
    monkeypatch.setattr(mcp_server, "HIDDEN", (ids["b"],))  # 邊的一端看不到：traverse 不列這條邊，trace 也不列
    assert _error(mcp_server.trace, name, ids["edge"]) == never and _one(name, ids["a"])
    # 處理報告的 lineage_ids 只有自己，但是它的來源清單不能列出撤回的來源
    monkeypatch.setattr(mcp_server, "HIDDEN", ())
    got = _one(name, "processing-report.md")[1]
    assert got["type"] == "core/file@0" and {s["source"]: s["filename"] for s in got["sources"]} == {ids["s1"]: "手冊.pdf", ids["s2"]: "手冊.pdf"}
    assert got["upstream"] == [] and got["sources"][0]["locators"] == []  # 依據整份檔案，沒有位置
    monkeypatch.setattr(mcp_server, "HIDDEN", (ids["s1"],))
    got = _one(name, "processing-report.md")[1]
    assert [s["source"] for s in got["sources"]] == [ids["s2"]] and got["sources_count"] == 1


def test_versions_without_a_report_have_no_filenames(linked):
    dp, name, ids = linked
    _release(dp, name, PARTS)
    res, got = _one(name, ids["row"])
    assert "處理報告" in res["note"] and "重新發佈" in res["note"]
    assert got["sources"] == [{"source": ids["s1"], "locators": [{"page": 1, "kind": "page"}], "locators_count": 1}] and got["total"] == 2


def test_filenames_come_from_the_report_of_the_same_version(linked, monkeypatch):
    """報告部件改名、缺一個來源、超過 read_file 一次的上限，都讀得到檔名。提供者另有名為 report 的部件時不誤用。"""
    dp, name, ids = linked
    rows = [{"source": f"v_{n}", "filename": "長" * 100 + f"{n}.pdf"} for n in range(1200)] + [{"source": ids["s2"], "filename": "最後.pdf"}]
    items = artifact.report.items
    monkeypatch.setattr(artifact.report, "items", lambda *a: [
        i | {"payload": i["payload"] | {"text": json.dumps(rows, ensure_ascii=False)}} if i["rid"].endswith(".json") else i for i in items(*a)])
    _release(dp, name, [PARTS[1], {"name": "report", "type": "files", "composer": "t.x"}, {"name": "about", "type": "files", "composer": artifact.report.COMPOSER}])
    assert mcp_server.read(name, "processing-report.json", part="about")["items"][0]["content"]["total"] > formats.READ_MAX
    res, got = _one(name, ids["text"])
    assert "note" not in res and [(s["source"], s.get("filename")) for s in got["sources"]] == [(ids["s1"], None), (ids["s2"], "最後.pdf")]


def test_old_collections_keep_lineage_in_meta(linked, monkeypatch):
    """D194 之前的 collection 把 lineage 放在 meta，trace 也讀得到。"""
    dp, name, ids = linked
    monkeypatch.setattr(formats, "_meta", lambda i: {"envelope": formats._envelope(i, i["payload"]), "lineage": i["lineage"]})
    _release(dp, name)
    pg().execute(f'drop schema "{_loc(name)["t_text"]}" cascade')
    assert _one(name, ids["text"])[1]["total"] == 3
    monkeypatch.setattr(mcp_server, "HIDDEN", (ids["u2"],))
    assert "沒有這個 item_id" in _error(mcp_server.trace, name, ids["text"])
