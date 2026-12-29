"""GraphRAG 端到端：core.compose.graphrag 與表格欄名的轉換（不需服務）；樣本 → pipeline → GraphRAG、OKF、AAS 三個 Compose →
發佈三份成品 → 經 MCP 查（需要三個服務，未啟動時略過）。

服務上的資料用 graphrag-test-<隨機> 的 data project，測完連同部件位置一起刪掉。不呼叫 model。
"""
import asyncio
import json
import re

import pytest
import yaml

from kmp_platform import artifact, control, formats, gateway, pipeline, storage
from kmp_platform.config import milvus, pg, s3
from kmp import okf
from kmp.compose import column_names
from kmp.types import IDENT
from samples.graphrag import rag
from samples.graphrag.e2e import CONVERSIONS, PARTS, PROJECT, build, clean, okf_any, others, tour, tour_aas, tour_okf, tour_okf_any

from .acceptance.helpers import REPO, uniq

_, GRAPHRAG = pipeline.load_package(REPO / "plugins" / "compose_graphrag")
CFG = yaml.safe_load((REPO / "plugins" / "compose_graphrag" / "defaults.yaml").read_text(encoding="utf-8"))


def page(src, n, text, *tables):
    """合成的頁單元；tables 是 core.densify.basic 帶的結構化表格 (表頭, 資料列)。"""
    payload = {"text": text} | ({"tables": [{"node": f"{src}/n-t{i}", "headers": h, "rows": rows} for i, (h, rows) in enumerate(tables)]}
                                if tables else {})
    return {"id": f"{src}/u-{n:08d}", "type": "core/unit.page@0", "payload": payload, "version": {"rev": 1}, "state": "active",
            "lineage": {"locators": [{"source": src, "page": n, "kind": "slide"}]}}


def test_column_names_are_safe_deterministic_and_unique():
    heads = ["批號", "良率 (%)", "Leak rate (mTorr/10 min) / W41", "批號", "", "  ", "CD", "cd", "source",
             'x"; drop table t; --', "8D No.", "ＣＤ", "Owner'); comment on schema public is 'x"]
    names = column_names(heads, reserved=("source", "page"))
    assert names == column_names(list(heads), reserved=("source", "page"))  # 決定性
    assert len(set(names)) == len(names) and all(re.fullmatch(IDENT, n) for n in names) and "rid" not in names
    assert names[0].startswith("h_") and names[3] == names[0] + "_2"  # 中文表頭：雜湊；重複的表頭：加序號
    assert names[1].startswith("c_") is False and names[1].startswith("h_")  # 「良率 (%)」沒有英數字
    assert names[2] == "leak_rate_mtorr_10_min_w41" and names[4:6] == ["col_5", "col_6"]  # 空表頭：第幾欄
    assert names[6:9] == ["cd", "cd_2", "source_2"]  # 撞名：與前面的欄或保留的欄名
    assert names[9] == "x_drop_table_t" and names[10] == "c_8d_no" and names[11] == "cd_3"  # 注入字串只剩英數；全形先 NFKC
    assert column_names(["批號"]) != column_names(["日期"]) and column_names(["a" * 100])[0] == "a" * 32


def test_compose_derives_parts_by_rule():
    lots = (["批號", "良率", "機台"], [["LT-24107", "88.5%", "EX-07"], ["LT-24122", "95.8%", "EX-07"]])
    pages = [page("v_a", 1, "蝕刻機台 EX-07 報告\n2026-11-20"),
             page("v_a", 2, "受影響批號\n批號: LT-24107 | 良率: 88.5% | 機台: EX-07\n批號: LT-24122 | 良率: 95.8% | 機台: EX-07", lots),
             page("v_b", 1, "EX-07 lid O-ring 更換\nALM-2031 觸發"),
             page("v_b", 2, "另一張同表頭的表\n批號: LT-24150 | 良率: 96.9% | 機台: EX-08", (lots[0], [["LT-24150", "96.9%", "EX-08"]]))]
    out = GRAPHRAG.compose(pages, CFG)
    by = lambda t: [d.payload for d in out if d.type == t]
    nodes = {p["key"]: p for p in by("core/graph.node@0")}
    assert set(nodes) == {"doc:v_a", "doc:v_b", "tool:EX-07", "tool:EX-08", "lot:LT-24107", "lot:LT-24122", "lot:LT-24150",
                          "part:O-ring", "alarm:ALM-2031"}  # 日期不是代號
    edges = {(e["from"], e["to"], e["kind"]) for e in by("core/graph.edge@0")}
    assert ("lot:LT-24107", "tool:EX-07", "co_occurs") in edges and ("part:O-ring", "tool:EX-07", "co_occurs") in edges
    assert ("tool:EX-07", "doc:v_b", "mentioned_in") in edges and ("lot:LT-24107", "doc:v_b", "mentioned_in") not in edges
    rows = by("core/row@0")
    assert [r["key"] for r in rows] == ["v_a/p2/r1", "v_a/p2/r2", "v_b/p2/r1"]
    assert len({r["table"] for r in rows}) == 1  # 表頭相同的表併成一張表
    lot, rate, tool = column_names(lots[0], ("source", "page"))
    assert rows[0]["values"] == {"source": "v_a", "page": 2, lot: "LT-24107", rate: "88.5%", tool: "EX-07"}  # 各欄是真的欄
    assert rows[0]["labels"] == {lot: "批號", rate: "良率", tool: "機台"}  # 原表頭是顯示名稱
    assert {r["key"] for r in nodes["lot:LT-24107"]["refs"] if r["part"] == "attributes"} == {"v_a/p2/r1"}
    communities = by("core/chunk@0")
    assert {c["key"] for c in communities} == {"community:v_a/p2", "community:v_b/p1", "community:v_b/p2"}  # v_a 第 1 頁只有一個實體，不成群
    assert all(c["part"] == "communities" for c in communities)
    files = {f["path"]: f for f in by("core/file@0")}
    assert set(files) == {"v_a.md", "v_b.md"} and "## 第 2 頁" in files["v_a.md"]["text"]
    keys = {"entities": set(nodes), "attributes": {r["key"] for r in rows}, "sources": set(files), "communities": set()}
    assert all(ref["key"] in keys[ref["part"]] for d in out for ref in d.payload.get("refs", []))  # refs 只指到這次有的鍵
    assert all(d.support for d in out) and {s["id"] for d in out for s in d.support} == {p["id"] for p in pages}  # 每頁都用到


def _parts(out):
    """compose 的輸出 → （點 {鍵: payload}, 邊 [(from, to, kind)], 摘要 {鍵: payload}）。先查引用、邊的端點與檢索索引的大小，和發佈時相同。"""
    mine = [p for p in PARTS if p["composer"] == "core.compose.graphrag"]
    picked = {p["name"]: [(f"x-{n}", d) for n, d in enumerate(out) if d.type in formats.TYPES[p["type"]] and d.payload.get("part") == p.get("label")]
              for p in mine}
    assert artifact._bad_refs({p["name"]: p["type"] for p in mine}, {n: [(rid, d.payload) for rid, d in ds] for n, ds in picked.items()}) == []
    for p in mine:
        formats._check(p["type"], [{"rid": rid, "type": d.type, "payload": d.payload, "classification": "C", "review": "auto-passed", "state": "active",
                                    "locators": [{"source": "v_a", "page": 1, "kind": "sheet"}], "lineage": {}, "lineage_ids": [rid]}
                                   for rid, d in picked[p["name"]]])
    by = lambda t: [d.payload for d in out if d.type == t]
    edges = [(e["from"], e["to"], e["kind"]) for e in by("core/graph.edge@0")]
    assert len({frozenset(e) for e in edges}) == len(edges)  # 沒有重複的邊，也沒有方向相反的兩條
    return {p["key"]: p for p in by("core/graph.node@0")}, set(edges), {c["key"]: c for c in by("core/chunk@0")}


def test_entities_only_in_table_rows_get_nodes_and_edges():
    """頁文字只留清單的前段時，其餘的列也要找代號 [D276]。"""
    heads = ["批號", "機台", "備註"]
    rows = [["LT-1", "EX-07", ""], ["LT-2", "EX-08", None], ["LT-3", "", 12], ["LT-3", "EX-08", "換 O-ring\n看 ALM-9"]]
    text = "清單\n批號: LT-1 | 機台: EX-07 | 備註: \n〔資料清單共 4 列，這裡只列前段〕"
    checks, pages = [], [page("v_a", 1, text, (heads, rows)), page("v_b", 1, "EX-07")]
    out = GRAPHRAG.compose(pages, CFG, checks)
    nodes, edges, groups = _parts(out)
    assert set(nodes) == {"doc:v_a", "doc:v_b", "lot:LT-1", "lot:LT-2", "lot:LT-3", "tool:EX-07", "tool:EX-08", "part:O-ring", "alarm:ALM-9"}
    assert ("lot:LT-2", "doc:v_a", "mentioned_in") in edges and ("lot:LT-2", "tool:EX-08", "co_occurs") in edges
    assert ("lot:LT-1", "tool:EX-07", "co_occurs") in edges and ("lot:LT-1", "tool:EX-08", "co_occurs") not in edges
    assert ("alarm:ALM-9", "lot:LT-3", "co_occurs") in edges  # 儲存格裡有換行：整列算一行
    refs = lambda k: [r["key"] for r in nodes[k]["refs"]]
    assert refs("lot:LT-3") == ["v_a/p1/r3", "v_a/p1/r4", "v_a.md"] and refs("lot:LT-1") == ["v_a/p1/r1", "v_a.md"]
    support = {d.payload["key"]: [s["id"] for s in d.support] for d in out if d.type == "core/graph.node@0"}
    assert support["lot:LT-2"] == [pages[0]["id"]] and support["tool:EX-07"] == [p["id"] for p in pages]
    assert {r["key"] for r in groups["community:v_a/p1"]["refs"]} == set(nodes) - {"doc:v_b"} and not checks
    values = [list(d.payload["values"].values())[2:] for d in out if d.type == "core/row@0"]
    assert values[1] == ["LT-2", "EX-08", None] and values[2] == ["LT-3", "", "12"]  # 同一欄的型別一致，發佈才會過
    assert out == GRAPHRAG.compose(pages, CFG)  # 同樣的輸入得到同樣的輸出


def test_rows_in_text_and_tables_give_the_same_edges():
    """一列寫在頁文字或只在 tables，得到同樣的點與邊。用 Densify 真的產生的頁文字比 [D276]。"""
    from kmp import tables as sdk_tables
    grid = [["批號", "EX-07 腔體", "警報"], ["LT-1", "EX-08", "ALM-1"], ["LT-2", "", "ALM-2"]]
    cells = [{"row": r, "col": c, "text": t} for r, line in enumerate(grid) for c, t in enumerate(line)]
    cells[4]["rowspan"] = 2  # 合併儲存格：EX-08 也涵蓋下一列
    del cells[7]
    text = sdk_tables.finish(3, 3, cells, 1)["text"]
    table = (grid[0], [grid[1], ["LT-2", "EX-08", "ALM-2"]])
    full, cut = (_parts(GRAPHRAG.compose([page("v_a", 1, t, table)], CFG)) for t in (text, "清單"))
    assert (set(full[0]), full[1]) == (set(cut[0]), cut[1]) and ("lot:LT-2", "tool:EX-08", "co_occurs") in full[1]
    assert ("lot:LT-2", "tool:EX-07", "co_occurs") in full[1]  # 表頭裡的代號
    assert full[1] == _parts(GRAPHRAG.compose([page("v_a", 1, text)], CFG))[1]  # 只有頁文字時也相同


def test_large_tables_stay_under_the_limits_and_say_so():
    """幾千列、一列很多代號：截斷固定、寫明，檢索索引的一筆不超過上限 [D276]。"""
    rows = [[f"LT-{n:05d}", "EX-07"] for n in range(3000)] + [[" ".join(f"PLY-{n:03d}" for n in range(60)), ""]]
    checks, pages = [], [page("v_a", 1, "清單\n" + "長" * 90000 + " EX-07 LT-00000", (["批號", "機台"], rows))]
    out = GRAPHRAG.compose(pages, CFG, checks)
    nodes, edges, groups = _parts(out)
    assert len(nodes) == 3000 + 1 + 60 + 1
    refs = [r["key"] for r in nodes["tool:EX-07"]["refs"]]
    assert len(refs) == GRAPHRAG.ROW_REFS_MAX + 1 and set(refs) == {f"v_a/p1/r{n + 1}" for n in range(GRAPHRAG.ROW_REFS_MAX)} | {"v_a.md"}
    assert nodes["tool:EX-07"]["props"] == {"code": "EX-07", "rows_truncated": True} and nodes["lot:LT-00001"]["props"] == {"code": "LT-00001"}
    assert sum(a.startswith("recipe:") and k == "co_occurs" for a, _, k in edges) == 50 * 49 // 2
    (group,) = groups.values()
    listed = len(group["refs"]) - 1
    assert 100 < listed < 3061 and "實體太多，這裡只列前面的" in group["text"]
    assert [(c.level, c.code) for c in checks] == [("warning", f"graph_{w}_truncated") for w in ("pairs", "row_refs", "community")]
    assert checks[0].detail.startswith("1 行或列的實體超過 50 個") and out == GRAPHRAG.compose(pages, CFG)


@pytest.fixture
def stores(monkeypatch):
    try:
        control.init()
        s3().list_buckets()
        milvus().list_collections()
    except Exception as exc:
        pytest.skip(f"儲存未啟動（docker compose -f deploy/compose.yaml up -d）：{type(exc).__name__}")
    monkeypatch.setattr(pipeline, "_plugins", {})
    project = uniq("graphrag-test")
    yield project, f"{project}/graphrag"
    clean(project, f"{project}/graphrag")


def _locations(key):
    return (sorted(c for c in milvus().list_collections() if c.startswith(f"dp_{key}_")),
            sorted(r["nspname"] for r in pg().execute("select nspname from pg_namespace where nspname like %s", (f"dp\\_{key}\\_%",))),
            sorted(o.object_name for o in s3().list_objects(f"dp-{key}", "artifacts/")))


def test_samples_to_mcp(stores, monkeypatch):
    project, art = stores
    monkeypatch.setenv("KMP_EMBED_URL", rag.FAKE_URL)  # 假向量：retrieval 部件發佈時建向量，不連 embedding 服務
    monkeypatch.setenv("KMP_EMBED_MODEL", rag.FAKE_MODEL)
    monkeypatch.setattr(gateway, "_post", lambda url, data, headers: rag.fake_post(data))
    version = build(project, art)
    found = artifact.parts(art)
    assert found["version"] == version and {n: p["type"] for n, p in found["parts"].items()} == {p["name"]: p["type"] for p in PARTS} | artifact.DERIVED

    steps = asyncio.run(tour(art, show=lambda _: None))
    res = {}
    for tool, args, out in steps:
        res.setdefault((tool, args.get("part")), []).append(out)
    assert "bad_request" in res[("select", "attributes")][-1]["error"]  # tour 最後一個是故意不合規的請求
    for tool, part in [("search", "communities"), ("follow", "communities"), ("traverse", "entities"), ("match", "entities"),
                       ("select", "attributes"), ("search", "passages"), ("list", "sources"), ("read", "sources")]:
        assert res[(tool, part)][0]["items"], (tool, part)  # 每種型別都查得到東西
    entries = {e["artifact"]: e for e in res[("discover", None)][0]["entries"]}
    assert {p["name"] for p in entries[art]["parts"]} >= {"entities", "sources"} and set(others(project)) <= set(entries)

    # refs 走得通：摘要 → 點的鍵就是摘要的 refs；點 → 列的鍵就是點的 refs
    hit = res[("search", "communities")][0]["items"][0]
    followed = res[("follow", "communities")][0]["items"]
    assert {i["content"]["key"] for i in followed} == {r["key"] for r in hit["content"]["refs"]}
    lot = res[("follow", "entities")][0]["items"][0]
    rows = res[("follow", "entities")][1]["items"]
    assert lot["content"]["key"] == "lot:LT-24107" and rows and all(i["artifact"]["part"] == "attributes" for i in rows)
    assert "LT-24107" in rows[0]["content"]["values"].values()  # 表格列：各欄是真的欄
    table = next(t for p in res[("describe", None)][0]["items"][0]["content"]["parts"] if p["name"] == "attributes"
                 for t in p["tables"] if any(c.get("label") == "批號" for c in t["columns"]))
    assert res[("select", "attributes")][0]["items"][0]["content"]["table"] == table["table"]  # 以安全欄名篩選
    assert res[("read", "sources")][0]["items"][0]["content"]["text"].startswith("# ")
    assert res[("follow", "communities")][1]["items"] == []  # 不存在的鍵：沒有項目

    _okf_and_aas(project)
    _okf_any(project)
    _rag(project)

    # 弄壞一個 ref：整次發佈被拒，不留任何位置，current 不變
    key = control.data_project(project)["key"]
    before = _locations(key)
    pg().execute(f"""update dp_{key}.records set doc = jsonb_set(doc, '{{payload,refs,0,key}}', '"tool:NO-SUCH"')
                     where live and doc->'payload'->>'part' = 'communities'""")
    with pytest.raises(ValueError, match="tool:NO-SUCH"):
        artifact.publish_parts(project, art, PARTS)
    assert _locations(key) == before and artifact.parts(art)["version"] == version


def _rag(project):
    """Naive RAG 與 Hybrid Search RAG：三種 mode 經 MCP 都查得到；不給 mode 時與 vector 相同（D264）。"""
    naive, hybrid = rag.rag_artifacts(project)
    assert {n: (p["type"], p["embed_model"]) for n, p in artifact.parts(naive)["parts"].items()} == {"chunks": ("retrieval", None)} | {
        n: (t, rag.FAKE_MODEL if n == "rag_chunks" else None) for n, t in artifact.DERIVED.items()}  # 只有 rag_chunks 有向量
    assert {n: p["type"] for n, p in artifact.parts(hybrid)["parts"].items()} == {"chunks": "retrieval", "sources": "files"} | artifact.DERIVED
    res = {}
    for tool, args, out in asyncio.run(rag.tour_rag(project, show=lambda _: None, fake=True)):
        res.setdefault((tool, args["artifact"], args.get("mode")), []).append(out)
    for mode in rag.MODES:
        assert len(res[("search", hybrid, mode)][0]["items"]) == 3, mode
        assert all(i["artifact"]["part"] == "rag_chunks" for i in res[("search", hybrid, mode)][0]["items"]), mode
    assert res[("search", naive, "vector")][0]["items"] and res[("search", naive, None)] == res[("search", naive, "vector")]
    assert "passages 沒有建向量" in res[("search", f"{project}/graphrag", "vector")][0]["error"]
    assert res[("read", hybrid, None)][0]["items"][0]["content"]["text"].startswith("# ")  # 段落出處的來源檔


def test_okf_any_paths_stable_on_demo():
    """graphrag-demo 示範資料：第一階段（0.1.0）產生的檔案路徑，現在的通用 OKF Compose 一個都沒變 [D189]。只讀，不改示範資料。"""
    control.init()
    if not (dp := control.data_project(PROJECT)):
        pytest.skip(f"沒有 data project {PROJECT}：先跑 uv run python samples/graphrag/e2e.py build")
    _, plugin = pipeline.load_package(REPO / "plugins" / "compose_okf_any")
    records = storage.records(dp["key"], "compose")
    phase1 = json.loads((REPO / "tests" / "okf_any_phase1_paths.json").read_text(encoding="utf-8"))
    for conv in CONVERSIONS:
        res = plugin.convert(records, conv)
        assert set(phase1[conv["label"]]) <= {f["path"] for f in res["files"]}, conv["label"]
        assert okf.check(plugin.bundle(res)) == [] and res["skipped"] == {}


def _okf_any(project):
    """通用 OKF Compose：GraphRAG 與 AAS 各轉成一份 OKF 成品。bundle 過 OKF 檢查，經 MCP 的 list／read／traverse 讀得到。"""
    records = storage.records(control.data_project(project)["key"], "compose")
    starts = {f"{project}/okf-graphrag": ("entities/lot/lot_LT-24107.md", "lot"), f"{project}/okf-aas": ("structure/shell/aas_EX-06.md", "shell")}
    for name, parts in okf_any(project).items():
        assert {n: p["type"] for n, p in artifact.parts(name)["parts"].items()} == {p["name"]: p["type"] for p in parts} | artifact.DERIVED
        files = {r["payload"]["path"]: r["payload"].get("text") for r in artifact._select(records, parts[0])}
        assert okf.check(files) == [], name
        start, kind = starts[name]
        res = {}
        for tool, args, out in asyncio.run(tour_okf_any(name, start, show=lambda _: None)):
            res.setdefault(tool, []).append(out)
        assert {i["content"]["path"] for i in res["list"][0]["items"]} >= {"index.md"}
        assert res["read"][0]["items"][0]["content"]["text"].startswith('---\nokf_version: "0.3"')
        assert res["read"][1]["items"][0]["content"]["text"].startswith(f'---\ntype: "{kind}"\n')
        assert res["traverse"][0]["items"], name  # 頁之間的連結
        assert res["select"][0]["items"], name


def _okf_and_aas(project):
    """OKF 與 AAS 兩份成品：各型別查得到，refs 走得通。"""
    okf, aas = list(others(project))[:2]
    assert {n: p["type"] for n, p in artifact.parts(okf)["parts"].items()} == {"bundle": "files", "links": "graph", "search": "retrieval",
                                                                               "catalog": "rdb"} | artifact.DERIVED
    assert {n: p["type"] for n, p in artifact.parts(aas)["parts"].items()} == {"structure": "graph", "properties": "rdb",
                                                                               "documents": "files", "descriptions": "retrieval"} | artifact.DERIVED
    res = {}
    for tool, args, out in asyncio.run(tour_okf(okf, show=lambda _: None)):
        res.setdefault((tool, args.get("part")), []).append(out)
    root = res[("read", "bundle")][0]["items"][0]["content"]["text"]
    assert root.startswith("---\nokf_version:") and "(tool/index.md)" in root  # 逐層讀：根目錄的 index.md 連到各類型的目錄
    assert {i["content"]["path"] for i in res[("list", "bundle")][1]["items"]} >= {"tool/EX-06.md", "tool/index.md"}
    hit = next(h for h in res[("search", "search")][0]["items"] if h["content"]["key"] == "tool:EX-06")
    assert [i["content"]["path"] for i in res[("follow", "search")][0]["items"]] == [r["key"] for r in hit["content"]["refs"]] == ["tool/EX-06.md"]
    concept = res[("read", "bundle")][2]["items"][0]["content"]["text"]
    assert concept.startswith('---\ntype: "tool"\n') and "x-kmp-id" in concept and "(../documents/" in concept
    walked = res[("traverse", "links")][0]["items"]
    assert any(i["content"].get("to") == "tool:EX-07" for i in walked)  # 概念之間的連結
    assert all(i["refs"] == [{"part": "bundle", "key": i["content"]["props"]["path"]}] for i in walked if "key" in i["content"])
    tools = res[("select", "catalog")][0]["items"]
    assert {i["content"]["values"]["id"] for i in tools} == {"tool:EX-05", "tool:EX-06", "tool:EX-07", "tool:EX-08"}

    res = {}
    for tool, args, out in asyncio.run(tour_aas(aas, show=lambda _: None)):
        res.setdefault((tool, args.get("part")), []).append(out)
    shape = res[("describe", None)][0]["items"][0]["content"]["parts"]
    columns = next(p for p in shape if p["name"] == "properties")["tables"][0]["columns"]
    assert {c["name"]: c.get("label") for c in columns}["semantic_id"] == "semanticId"  # 欄的顯示名稱
    shell = res[("follow", "descriptions")][0]["items"]
    assert [i["content"]["key"] for i in shell] == ["aas:EX-06"] and shell[0]["content"]["kind"] == "shell"
    walked = res[("traverse", "structure")][0]["items"]
    kinds = {i["content"]["kind"] for i in walked}
    assert {"shell", "submodel", "property", "file", "has_submodel", "has_element"} <= kinds  # 外殼 → 子模型 → 元素
    rows = res[("select", "properties")][0]["items"]
    assert rows and all(r["content"]["values"]["asset"] == "EX-06" for r in rows)
    element_keys = {i["content"]["key"] for i in walked if "key" in i["content"]}
    assert {r["refs"][0]["key"] for r in rows} <= element_keys  # 屬性列 → 元素點
    doc = json.loads(res[("read", "documents")][0]["items"][0]["content"]["text"])
    assert {s["idShort"] for s in doc["assetAdministrationShells"]} >= {"EX_05", "EX_06", "EX_07", "EX_08", "O_ring"}
    refs = {s["keys"][0]["value"] for s in doc["assetAdministrationShells"][0]["submodels"]}
    assert refs <= {sm["id"] for sm in doc["submodels"]}  # 外殼指到的子模型都在
