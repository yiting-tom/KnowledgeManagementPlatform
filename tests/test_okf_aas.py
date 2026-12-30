"""core.compose.okf 與 core.compose.aas 的單元測試：合成的頁單元，不需服務、不呼叫 model。"""
import json

import pytest
import yaml

from kmp import okf
from kmp.compose import mentions
from kmp_platform import artifact, formats, pipeline

from .acceptance.helpers import REPO
from .test_graphrag import page


def plugin(name):
    _, module = pipeline.load_package(REPO / "plugins" / name)
    return module, yaml.safe_load((REPO / "plugins" / name / "defaults.yaml").read_text(encoding="utf-8"))


LEAK = (["Tool", "Leak rate (mTorr/10 min) / W41", "Owner"], [["EX-05", "1.3", "EQ"], ["EX-06 / B", "2.6", ""], ["LT-24107", "9.9", "YE"]])
PAGES = [page("v_a", 1, "蝕刻機台 EX-05 報告\n2026-11-20"),
         page("v_a", 2, "漏率\nTool: EX-05 | Leak rate (mTorr/10 min) / W41: 1.3 | Owner: EQ\n"
                        "Tool: EX-06 / B | Leak rate (mTorr/10 min) / W41: 2.6 | Owner: \nTool: LT-24107 | Leak rate (mTorr/10 min) / W41: 9.9 | Owner: YE\n"
                        "Yield (W41): EX-05=96.1, EX-06=95.8\nEX-06 lid O-ring 更換", LEAK),
         page("v_b", 1, "沒有任何代號的一頁")]


def _keys(out):
    """部件 → 這次輸出的鍵（檔案是路徑）。"""
    keys = {}
    for d in out:
        p = d.payload
        part = {"core/file@0": "files", "core/graph.node@0": "graph", "core/row@0": "rdb", "core/chunk@0": p.get("part")}.get(d.type)
        if part:
            keys.setdefault(part, set()).add(p["path"] if d.type == "core/file@0" else p["key"])
    return keys


def test_okf_concepts_by_rule():
    module, cfg = plugin("compose_okf")
    out = module.compose(PAGES, cfg)
    files = {d.payload["path"]: d.payload["text"] for d in out if d.type == "core/file@0"}
    assert set(files) == {"index.md", "documents/index.md", "documents/v_a.md", "documents/v_b.md", "tool/index.md", "tool/EX-05.md",
                          "tool/EX-06.md", "lot/index.md", "lot/LT-24107.md", "part/index.md", "part/O-ring.md"}  # 每份文件、每個實體一個概念
    ex06 = files["tool/EX-06.md"]
    assert ex06.startswith('---\ntype: "tool"\ntitle: "EX-06"\nsources: [{"id": "v_a-p2", "resource": "/documents/v_a.md", ')  # 每頁一筆，resource 必填 [D186]
    assert f'generated: {{"by": "core.compose.okf/{module.VERSION}"}}' in ex06  # actor 帶版本
    assert '"x-kmp-id"' not in ex06 and 'x-kmp-id: "tool:EX-06"' in ex06
    assert "- 「EX-06 lid O-ring 更換」[^v_a-p2]" in ex06 and "[^v_a-p2]: 〈蝕刻機台 EX-05 報告〉第 2 頁（v_a）" in ex06  # 每個主張的出處
    assert "| EX-06 / B | 2.6 |   |" in ex06 and "Tool: EX-06 / B |" not in ex06  # 表格以 Markdown 表格列出，原文不重複
    assert "[O-ring](../part/O-ring.md)" in ex06 and "[蝕刻機台 EX-05 報告](../documents/v_a.md)" in ex06
    assert files["index.md"].startswith('---\nokf_version: "0.3"') and "* [tool/](tool/index.md) - 2 個概念" in files["index.md"]
    assert "* [EX-06](EX-06.md) - tool" in files["tool/index.md"] and not files["tool/index.md"].startswith("---")  # 子目錄沒有 frontmatter
    assert okf.check(files) == []  # 符合 OKF v0.3：resource、註腳標籤等於 sources[].id、連結、generated.by
    manifest = yaml.safe_load((REPO / "plugins" / "compose_okf" / "manifest.yaml").read_text(encoding="utf-8"))
    assert module.VERSION == manifest["version"]
    for text in files.values():  # frontmatter 以真的 YAML 解析器讀得到 mapping
        if text.startswith("---\n"):
            assert isinstance(yaml.safe_load(text.split("\n---\n")[0][4:]), dict)

    edges = {(d.payload["from"], d.payload["to"]) for d in out if d.type == "core/graph.edge@0"}
    assert ("tool:EX-06", "part:O-ring") in edges and ("doc:v_a", "tool:EX-05") in edges and ("tool:EX-05", "doc:v_a") in edges
    rows = {d.payload["key"]: d.payload["values"] for d in out if d.type == "core/row@0"}
    assert rows["tool:EX-06"] == {"id": "tool:EX-06", "type": "tool", "title": "EX-06", "path": "tool/EX-06.md", "sources": 1, "pages": 1,
                                  "links": 3}  # EX-05、O-ring、文件
    assert {d.payload["part"] for d in out if d.type == "core/chunk@0"} == {"search"}
    keys = _keys(out)
    names = {"bundle": "files", "links": "graph", "catalog": "rdb", "search": "search"}
    assert all(r["key"] in keys[names[r["part"]]] for d in out for r in d.payload.get("refs", []))  # refs 只指到這次有的鍵
    assert all(d.support for d in out) and {s["id"] for d in out for s in d.support} == {p["id"] for p in PAGES}
    assert module.compose(PAGES, cfg) == out  # 決定性


def test_aas_assets_by_rule():
    module, cfg = plugin("compose_aas")
    out = module.compose(PAGES, cfg)
    by = lambda t: [d.payload for d in out if d.type == t]
    shells = {n["key"]: n for n in by("core/graph.node@0") if n["kind"] == "shell"}
    assert set(shells) == {"aas:EX-05", "aas:EX-06", "aas:O-ring"}  # 機台與零件是資產，批號不是
    assert shells["aas:O-ring"]["props"]["asset_kind"] == "Type" and shells["aas:EX-05"]["props"]["asset_kind"] == "Instance"
    rows = {r["key"]: r["values"] for r in by("core/row@0")}
    assert set(rows) == {"EX-05/ReportData/leak_rate_mtorr_10_min_w41", "EX-05/ReportData/owner", "EX-05/ReportData/yield_w41",
                         "EX-06/ReportData/leak_rate_mtorr_10_min_w41", "EX-06/ReportData/yield_w41"}  # 空白的值、不是資產的列不成屬性
    leak = rows["EX-06/ReportData/leak_rate_mtorr_10_min_w41"]
    assert (leak["value"], leak["value_type"], leak["unit"], leak["semantic_id"], leak["name"]) == (
        "2.6", "xs:double", "mTorr/10 min", "", "Leak rate (mTorr/10 min) / W41")  # semanticId 留空，不捏造
    assert rows["EX-05/ReportData/owner"]["value_type"] == "xs:string" and rows["EX-05/ReportData/yield_w41"]["value"] == "96.1"
    edges = {(e["from"], e["to"], e["kind"]) for e in by("core/graph.edge@0")}
    assert ("aas:EX-06", "sm:EX-06/ReportData", "has_submodel") in edges and ("aas:EX-06", "aas:O-ring", "related_to") in edges
    assert ("aas:EX-05", "aas:EX-06", "related_to") in edges  # 同一行出現（文中的「Yield (W41): …」）
    assert ("el:EX-06/Relations/O_ring", "aas:O-ring", "references") in edges
    assert "sm:O-ring/ReportData" not in {n["key"] for n in by("core/graph.node@0")}  # 沒有屬性就沒有這個子模型

    env = json.loads(next(f["text"] for f in by("core/file@0") if f["path"] == "aas.json"))
    assert set(env) == {"assetAdministrationShells", "submodels"}
    sm_ids = {sm["id"] for sm in env["submodels"]}
    assert all(r["keys"][0]["value"] in sm_ids for s in env["assetAdministrationShells"] for r in s["submodels"])
    leak_el = next(e for sm in env["submodels"] if sm["id"] == "urn:kmp:sm:EX-06:ReportData" for e in sm["submodelElements"]
                   if e["idShort"] == "leak_rate_mtorr_10_min_w41")
    assert leak_el == {"modelType": "Property", "idShort": "leak_rate_mtorr_10_min_w41", "valueType": "xs:double", "value": "2.6",
                       "qualifiers": [{"type": "Unit", "valueType": "xs:string", "value": "mTorr/10 min"}]}

    keys = _keys(out)
    names = {"structure": "graph", "properties": "rdb", "documents": "files"}
    assert all(r["key"] in keys[names[r["part"]]] for d in out for r in d.payload.get("refs", []))  # refs 只指到這次有的鍵
    assert {c["key"] for c in by("core/chunk@0")} <= keys["graph"]  # 每段說明指到 structure 的點
    assert all(d.support for d in out)
    result = module.run(None, PAGES, [], cfg)
    assert [(x.input_id, x.reason) for x in result.dropped] == [("v_b/u-00000001", "這一頁沒有提到資產")]


def _by(out, type_):
    return [d.payload for d in out if d.type == type_]


def _edges(out):
    edges = [(e["from"], e["to"], e["kind"]) for e in _by(out, "core/graph.edge@0")]
    assert len(set(edges)) == len(edges)  # 沒有重複的邊
    return set(edges)


def _publishable(out, names):
    """發佈時的檢查：引用、懸空的邊、重複的路徑、檢索索引一筆的大小。names：部件 → (型別, label)。"""
    picked = {n: [(f"x-{i}", d) for i, d in enumerate(out) if d.type in formats.TYPES[t] and d.payload.get("part") == label]
              for n, (t, label) in names.items()}
    assert artifact._bad_refs({n: t for n, (t, _) in names.items()}, {n: [(i, d.payload) for i, d in ds] for n, ds in picked.items()}) == []
    for n, (t, _) in names.items():
        formats._check(t, [{"rid": i, "type": d.type, "payload": d.payload, "classification": "C", "review": "auto-passed", "state": "active",
                            "locators": [{"source": "v_a", "page": 1, "kind": "sheet"}], "lineage": {}, "lineage_ids": [i]} for i, d in picked[n]])


OKF = {"bundle": ("files", None), "links": ("graph", None), "search": ("retrieval", "search"), "catalog": ("rdb", None)}
AAS = {"structure": ("graph", None), "properties": ("rdb", None), "documents": ("files", None), "descriptions": ("retrieval", "descriptions")}
# 頁文字只留清單的前段，後面的列只在 tables。最後一列的儲存格有換行與直線符號
HEADS = ["機台", "備註 | 說明", "值 (nm)"]
ROWS = [["EX-01", "正常", "1"], ["EX-02", None, "2"], ["EX-03 / B", "換 O-ring\n看 a|b 與 EX-04", ""], ["", "", ""]]
TAIL = [page("v_a", 1, "封面"), page("v_a", 2, "清單\n機台: EX-01 | 備註 | 說明: 正常 | 值 (nm): 1\n〔資料清單共 4 列，這裡只列前段〕", (HEADS, ROWS))]


def test_okf_finds_codes_only_in_table_rows():
    """代號只在 tables 的後段列，也有概念檔、索引、關係與出處 [D286]。"""
    module, cfg = plugin("compose_okf")
    checks = []
    out = module.compose(TAIL, cfg, checks)
    _publishable(out, OKF)
    files = {f["path"]: f["text"] for f in _by(out, "core/file@0")}
    assert {"tool/EX-01.md", "tool/EX-02.md", "tool/EX-03.md", "tool/EX-04.md", "part/O-ring.md"} <= set(files) and okf.check(files) == [] == checks
    assert all(f"* [EX-0{n}](EX-0{n}.md) - tool" in files["tool/index.md"] for n in (1, 2, 3, 4))
    ex3 = files["tool/EX-03.md"]
    assert "| EX-03 / B | 換 O-ring 看 a\\|b 與 EX-04 |   |" in ex3 and "| 機台 | 備註 \\| 說明 | 值 (nm) |" in ex3  # 換行與 | 不切開表格
    assert ex3.count("EX-03 / B") == 1 and "[^v_a-p2]: 〈封面〉第 2 頁（v_a）" in ex3 and "v_a-p1" not in ex3  # 列只寫一次，出處是第 2 頁
    assert "| EX-02 |   | 2 |" in files["tool/EX-02.md"]
    edges = _edges(out)
    assert {("tool:EX-03", "tool:EX-04", "links_to"), ("tool:EX-04", "part:O-ring", "links_to"), ("doc:v_a", "tool:EX-02", "links_to"),
            ("tool:EX-02", "doc:v_a", "links_to")} <= edges and ("tool:EX-01", "tool:EX-02", "links_to") not in edges
    assert all([s["id"] for s in d.support] == ["v_a/u-00000002"] for d in out if d.payload.get("key") == "tool:EX-02")
    assert "EX-02" in next(c["text"].split("\n", 1)[1] for c in _by(out, "core/chunk@0") if c["key"] == "tool:EX-02")


def test_aas_finds_codes_only_in_table_rows():
    """代號只在 tables 的後段列，也有外殼、屬性與說明檔 [D286]。"""
    module, cfg = plugin("compose_aas")
    checks = []
    out = module.compose(TAIL, cfg, checks)
    _publishable(out, AAS)
    assert {n["key"] for n in _by(out, "core/graph.node@0") if n["kind"] == "shell"} == {f"aas:EX-0{n}" for n in (1, 2, 3, 4)} | {"aas:O-ring"}
    rows = [r["values"] for r in _by(out, "core/row@0")]
    assert [(r["asset"], r["name"], r["value"], r["unit"], r["page"]) for r in rows] == [
        ("EX-01", HEADS[1], "正常", "", 2), ("EX-01", HEADS[2], "1", "nm", 2), ("EX-02", HEADS[2], "2", "nm", 2), ("EX-03", HEADS[1], ROWS[2][1], "", 2)]
    assert {("aas:EX-03", "aas:EX-04", "related_to"), ("aas:EX-03", "aas:O-ring", "related_to")} <= _edges(out) and not checks
    files = {f["path"]: f["text"] for f in _by(out, "core/file@0")}
    ex3 = files["assets/EX-03.md"]
    assert "| 備註 \\| 說明 | 換 O-ring 看 a\\|b 與 EX-04 |  | 〈封面〉第 2 頁（表格，清單） |" in ex3
    assert "- 「機台: EX-03 / B | 備註 | 說明: 換 O-ring 看 a|b 與 EX-04 | 值 (nm):」" in ex3
    assert "assets/EX-02.md" in files and "urn:kmp:aas:EX-02" in files["aas.json"]
    assert [x.input_id for x in module.run(None, TAIL, [], cfg).dropped] == ["v_a/u-00000001"]


@pytest.mark.parametrize("name", ["compose_okf", "compose_aas"])
def test_rows_already_in_text_change_nothing(name):
    """同一列在頁文字與 tables 都有時不重複算：頁文字有底色的註記、儲存格的空白不同也一樣 [D286]。"""
    module, cfg = plugin(name)
    heads, rows = ["機台", "EX-09 腔體", "備註"], [["EX-01", "PLY-1", "紅"], ["EX-02", "", "a  b"]]
    text = "週報\n機台: EX-01 | EX-09 腔體: PLY-1 | 備註: 紅（紅底）\n機台: EX-02 | EX-09 腔體:  | 備註: a b"
    found = mentions([page("v_a", 1, text, (heads, rows))], cfg["kinds"], cfg["terms"], rows=True)
    assert {k: len(e["lines"]) for k, e in found.items()} == {"tool:EX-01": 1, "tool:EX-02": 1, "tool:EX-09": 2, "recipe:PLY-1": 1}
    assert not any(e["rows"] for e in found.values())
    relations = lambda *t: {e for e in _edges(module.compose([page("v_a", 1, text, *t)], cfg)) if "ReportData" not in e[0] + e[1]}  # 屬性只來自 tables
    assert relations() == relations((heads, rows))



def test_large_tables_stay_under_the_limits_and_say_so():
    """3,000 列、每列一個不同代號，加上一個每列都有的代號與一列很多代號：檔案與檢索段落有上限，並寫明 [D286]。"""
    rows = [[f"EX-{n:06d}", "O-ring", "說" * 20] for n in range(3000)] + [[" ".join(f"EX-9{n:05d}" for n in range(60)), "", ""]]
    for name, names, part, big in (("compose_okf", OKF, "part/O-ring.md", "part:O-ring"), ("compose_aas", AAS, "assets/O-ring.md", "aas:O-ring")):
        module, cfg = plugin(name)
        checks, pages = [], [page("v_a", 1, "清單", (["機台", "零件", "備註"], rows))]
        out = module.compose(pages, cfg, checks)
        _publishable(out, names)
        files = {f["path"]: f["text"] for f in _by(out, "core/file@0")}
        assert sum(n["kind"] in ("shell", "tool", "part") for n in _by(out, "core/graph.node@0")) == 3061  # 每個代號都有，不截斷
        assert max(len(t.encode()) for p, t in files.items() if p not in ("aas.json", "tool/index.md")) < 100_000
        assert "這裡只列前面的" in files[part] and "這裡只列前面的" in next(c["text"] for c in _by(out, "core/chunk@0") if c["key"] == big)
        assert {c.level for c in checks} == {"warning"} and [c.code.split("_", 1)[1] for c in checks] == ["pairs_truncated", "text_truncated"]
        first = "tool:EX-900000" if name == "compose_okf" else "aas:EX-900000"
        kinds = ("links_to",) if name == "compose_okf" else ("related_to",)
        assert sum(first in e[:2] and e[2] in kinds and "doc:v_a" not in e for e in _edges(out)) == (98 if name == "compose_okf" else 49)
        assert out == module.compose(pages, cfg)  # 決定性
        if name == "compose_okf":
            assert okf.check(files) == []
