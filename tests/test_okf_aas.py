"""core.compose.okf 與 core.compose.aas 的單元測試：合成的頁單元，不需服務、不呼叫 model。"""
import json

import yaml

from kmp import okf
from kmp_platform import pipeline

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
