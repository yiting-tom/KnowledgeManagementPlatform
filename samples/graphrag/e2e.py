"""端到端示範：樣本 → pipeline → GraphRAG、OKF、AAS 三個 Compose，加上通用 OKF Compose → 發佈七份成品 → 經 MCP 查詢。
說明見 docs/interfaces/graphrag-end-to-end.md、okf-and-aas-artifacts.md、naive-and-hybrid-rag-artifacts.md、generic-okf-compose.md。
Naive RAG 與 Hybrid Search RAG 兩份成品的三種查法比較在 rag.py。

與本目錄其他檔案不同，這支要平台套件與 deploy/compose.yaml 起的三個服務（PostgreSQL、MinIO、Milvus），不呼叫生成 model。
有設定 KMP_EMBED_URL 時，發佈會呼叫 embedding 服務，為檢索索引部件建向量：

    uv run python samples/graphrag/e2e.py build    # 建 data project graphrag-demo、上傳樣本、跑 pipeline，
                                                   # 發佈 graphrag-demo/graphrag、okf、aas、naive-rag、hybrid-rag、
                                                   # okf-graphrag、okf-aas
    uv run python samples/graphrag/e2e.py query    # 以 MCP 客戶端啟動 kmp_platform.mcp_server（stdio），三份成品各查一輪並印出
    uv run python samples/graphrag/e2e.py clean    # 刪掉上面建的全部資料

不帶參數時：還沒建就先 build，再 query。
"""
import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PROJECT, ARTIFACT = "graphrag-demo", "graphrag-demo/graphrag"
SAMPLES = ["sample-01.pptx", "sample-02.pptx"]  # sample-03、04 是陷阱樣本，裡面的代號（STYLE-46 等）是測試標記，不是實體
# Pipeline 只裝不呼叫 model 的 plugin：pptx 原生內容 → 頁單元 → 四個 Compose → 通用 OKF Compose 讀它們的紀錄
PLUGINS = ["extract_pptx", "extract_blocks", "densify_basic", "compose_chunks", "compose_graphrag", "compose_okf", "compose_aas",
           "compose_okf_any"]
PARTS = [  # 成品的部件清單（define-artifact-formats design 7 的宣告形狀；提案）
    {"name": "entities", "type": "graph", "composer": "core.compose.graphrag"},
    {"name": "attributes", "type": "rdb", "composer": "core.compose.graphrag"},
    {"name": "passages", "type": "retrieval", "composer": "core.compose.chunks"},
    {"name": "communities", "type": "retrieval", "composer": "core.compose.graphrag", "label": "communities"},
    {"name": "sources", "type": "files", "composer": "core.compose.graphrag"},
]
OKF_PARTS = [  # 見 plugins/compose_okf
    {"name": "bundle", "type": "files", "composer": "core.compose.okf"},
    {"name": "links", "type": "graph", "composer": "core.compose.okf"},
    {"name": "search", "type": "retrieval", "composer": "core.compose.okf", "label": "search"},
    {"name": "catalog", "type": "rdb", "composer": "core.compose.okf"},
]
AAS_PARTS = [  # 見 plugins/compose_aas
    {"name": "structure", "type": "graph", "composer": "core.compose.aas"},
    {"name": "properties", "type": "rdb", "composer": "core.compose.aas"},
    {"name": "documents", "type": "files", "composer": "core.compose.aas"},
    {"name": "descriptions", "type": "retrieval", "composer": "core.compose.aas", "label": "descriptions"},
]
# 通用 OKF Compose 的設定：一筆是「一份來源成品的部件 → 一份 OKF 成品」[D184]。見 docs/interfaces/generic-okf-compose.md
CONVERSIONS = [{"label": "graphrag", "sources": PARTS}, {"label": "aas", "sources": AAS_PARTS}]


# 統一 Hybrid Search RAG Compose 的設定：sources 與 CONVERSIONS 相同。graphrag 的 sources 檔與 passages 內容重複，示範用 skip [D210]。
# 見 docs/interfaces/generic-rag-compose.md 與 rag_any.py
RAG_CONVERSIONS = [{"label": "graphrag", "sources": PARTS, "skip": ["sources"]}, {"label": "aas", "sources": AAS_PARTS}]


def rag_any(project: str) -> dict[str, list[dict]]:
    """統一 Hybrid Search RAG Compose 轉出的成品：{<project>/rag-<label>: 部件清單}。段落部件 chunks，加上原樣附上的來源部件，
    命中後可以用段落的 src 在同一份成品回到原紀錄。由 rag_any.py 發佈，build 不發佈。"""
    return {f"{project}/rag-{c['label']}": [{"name": "chunks", "type": "retrieval", "composer": "core.compose.rag_any", "label": c["label"]},
                                            *c["sources"]] for c in RAG_CONVERSIONS}


def okf_any_parts(label: str) -> list[dict]:
    """通用 OKF Compose 一筆 conversions 的輸出：四個部件都以 label 選紀錄。"""
    return [{"name": n, "type": t, "composer": "core.compose.okf_any", "label": label}
            for n, t in (("bundle", "files"), ("links", "graph"), ("search", "retrieval"), ("catalog", "rdb"))]


# Naive RAG 與 Hybrid Search RAG：沿用既有 Compose 的輸出，不另寫 plugin。見 docs/interfaces/naive-and-hybrid-rag-artifacts.md
NAIVE_PARTS = [{"name": "chunks", "type": "retrieval", "composer": "core.compose.chunks"}]  # 每頁一段；只用向量查
HYBRID_PARTS = NAIVE_PARTS + [{"name": "sources", "type": "files", "composer": "core.compose.graphrag"}]  # 加上每份來源文件一個檔


def others(project: str) -> dict[str, list[dict]]:
    """GraphRAG 以外的成品：{成品名: 部件清單}。"""
    return {f"{project}/okf": OKF_PARTS, f"{project}/aas": AAS_PARTS, f"{project}/naive-rag": NAIVE_PARTS,
            f"{project}/hybrid-rag": HYBRID_PARTS}


def okf_any(project: str) -> dict[str, list[dict]]:
    """通用 OKF Compose 轉出的成品：{<project>/okf-<label>: 部件清單}。e2e_service 沒有這個 Compose，所以不放進 others。"""
    return {f"{project}/okf-{c['label']}": okf_any_parts(c["label"]) for c in CONVERSIONS}


def put(project: str, name: str, parts: list[dict]) -> str:
    """示範一次做完：發佈內容版本 → 做加工版本 → release。回傳完整的版本。"""
    from kmp_platform import artifact as registry
    return registry.release(name, registry.build(name, registry.publish_parts(project, name, parts)), by=project)


def build(project: str = PROJECT, artifact: str = ARTIFACT, samples=SAMPLES) -> str:
    """建 project、上傳、跑完 pipeline、發佈並 release 全部成品；回傳 GraphRAG 成品的版本。"""
    from kmp_platform import control, pipeline, storage
    control.init()
    for name in PLUGINS:
        pipeline.install_plugin(REPO / "plugins" / name)
    storage.create_project(control.create_data_project(project, catalog_listed=False))
    pipeline.set_profile(project, {"core.compose.okf_any": {"conversions": CONVERSIONS}}, by="graphrag-demo")
    for s in samples:
        pipeline.upload(project, REPO / "samples" / s, classification="C", owner="graphrag-demo")
    while todo := pipeline.pending(project):
        if (r := pipeline.run_unit(project, *todo[0]))["status"] != "ok":
            raise RuntimeError(r)
    for name, parts in (others(project) | okf_any(project) | {artifact: PARTS}).items():
        version = put(project, name, parts)
    return version


def clean(project: str = PROJECT, artifact: str = ARTIFACT) -> None:
    from kmp_platform import artifact as registry, control, storage
    from kmp_platform.config import pg
    control.init()
    for name in [artifact, *others(project), *okf_any(project), *rag_any(project)]:
        registry.drop(name)
    if dp := control.data_project(project):
        storage.drop_project(dp["key"])
        pg().execute("delete from control.data_projects where name = %s", (project,))


@asynccontextmanager
async def _mcp(steps: list, show, args=("-m", "kmp_platform.mcp_server")):
    """以 MCP 客戶端啟動 kmp_platform.mcp_server（stdio）；yield call(工具, **參數)，每次呼叫記進 steps 並印出。
    args 是給 python 的參數；rag.py 用它啟動接上假向量的同一個 server。"""
    from mcp import Client, StdioServerParameters
    from mcp.client.stdio import get_default_environment
    env = get_default_environment() | {k: v for k, v in os.environ.items() if k.startswith(("KMP_PG", "KMP_S3", "KMP_MILVUS", "KMP_EMBED"))}  # 儲存與 embedding 的連線設定
    params = StdioServerParameters(command=sys.executable, args=list(args), cwd=str(REPO), env=env)
    async with Client(params) as client:
        async def call(tool, **args):
            res = await client.call_tool(tool, args)
            out = res.structured_content if not res.is_error else {"error": res.content[0].text}
            steps.append((tool, args, out))
            show(f"\n>>> {tool} {json.dumps(args, ensure_ascii=False)}\n{_brief(out)}")
            return out
        yield call


def _column(shape: dict, part: str, label: str) -> tuple[str, str]:
    """describe 的結果中，顯示名稱為 label 的欄：（表, 安全欄名）。"""
    return next((t["table"], c["name"]) for p in shape["items"][0]["content"]["parts"] if p["name"] == part
                for t in p["tables"] for c in t["columns"] if c.get("label") == label)


async def tour(artifact: str = ARTIFACT, show=print) -> list[tuple[str, dict, dict]]:
    """經 MCP 跑一輪 GraphRAG 式的查詢；後面的請求用前面的結果。回傳 [(工具, 參數, 結果)]。"""
    steps = []
    async with _mcp(steps, show) as call:
        a = {"artifact": artifact}
        await call("discover")
        shape = await call("describe", **a)
        hits = await call("search", **a, part="communities", text="O-ring 更換週期", top_k=3)
        await call("follow", **a, part="communities", item_id=hits["items"][0]["item_id"], to="entities")
        await call("traverse", **a, part="entities", start="lot:LT-24107", direction="both")
        lot = await call("follow", **a, part="entities", key="lot:LT-24107")
        await call("follow", **a, part="entities", item_id=lot["items"][0]["item_id"], to="attributes")
        table, column = _column(shape, "attributes", "批號")  # 原表頭「批號」的欄：在 describe 裡以顯示名稱找安全欄名
        await call("select", **a, part="attributes", table=table, where=[[column, "contains", "LT-"]], limit=3)
        await call("select", **a, part="attributes", table=_column(shape, "attributes", "Wafer")[0], group_by=["source"],
                   aggregate=[{"fn": "count", "as": "rows"}])
        await call("match", **a, part="entities", kind="tool")
        await call("search", **a, part="passages", text="leak rate", top_k=2)
        files = await call("list", **a, part="sources")
        await call("read", **a, part="sources", path=files["items"][0]["content"]["path"])
        await call("follow", **a, part="communities", key="community:no-such-key")  # 沒有的鍵：ok、沒有項目
        await call("select", **a, part="attributes", table="no_such_table")  # 不合規的請求：isError
    return steps


async def tour_okf(artifact: str = f"{PROJECT}/okf", show=print) -> list[tuple[str, dict, dict]]:
    """OKF 的查法：list／read 逐層讀 → search → follow 到檔 → traverse 概念連結 → select catalog。"""
    steps = []
    async with _mcp(steps, show) as call:
        a = {"artifact": artifact}
        await call("describe", **a)
        await call("list", **a, part="bundle")
        await call("read", **a, part="bundle", path="index.md")
        await call("list", **a, part="bundle", prefix="tool")
        await call("read", **a, part="bundle", path="tool/index.md")
        hits = await call("search", **a, part="search", text="EX-06", top_k=3)
        hit = next((h for h in hits["items"] if h["content"]["key"] == "tool:EX-06"), hits["items"][0])  # BM25 把代號拆開，EX-05 可能排在前面
        files = await call("follow", **a, part="search", item_id=hit["item_id"], to="bundle")
        await call("read", **a, part="bundle", path=files["items"][0]["content"]["path"])
        await call("traverse", **a, part="links", start=hit["content"]["key"], direction="out", node_kinds=["tool", "part"])
        await call("select", **a, part="catalog", table="concepts", columns=["id", "title", "path", "sources", "pages"],
                   where=[["type", "=", "tool"]], order_by=[["pages", "desc"]])
        await call("select", **a, part="catalog", table="concepts", group_by=["type"], aggregate=[{"fn": "count", "as": "concepts"}],
                   order_by=[["concepts", "desc"]])
    return steps


async def tour_aas(artifact: str = f"{PROJECT}/aas", show=print) -> list[tuple[str, dict, dict]]:
    """AAS 的查法：search descriptions → follow 到資產 → traverse 到子模型與元素 → select properties → read JSON。"""
    steps = []
    async with _mcp(steps, show) as call:
        a = {"artifact": artifact}
        await call("describe", **a)
        hits = await call("search", **a, part="descriptions", text="資產 EX-06 tool", top_k=5)
        hit = next(h for h in hits["items"] if h["content"]["key"] == "aas:EX-06")  # 資產的那一段；BM25 把代號拆開，別的資產可能排在前面
        shell = await call("follow", **a, part="descriptions", item_id=hit["item_id"], to="structure")
        await call("traverse", **a, part="structure", start=shell["items"][0]["content"]["key"], direction="out", depth=2)
        await call("select", **a, part="properties", table="properties", columns=["asset", "submodel", "id_short", "name", "value", "unit"],
                   where=[["asset", "=", "EX-06"], ["value_type", "=", "xs:double"]])
        await call("select", **a, part="properties", table="properties", group_by=["asset"], aggregate=[{"fn": "count", "as": "properties"}])
        await call("follow", **a, part="structure", key="aas:EX-06")
        await call("read", **a, part="documents", path="aas.json")
    return steps


async def tour_okf_any(artifact: str, start: str, show=print) -> list[tuple[str, dict, dict]]:
    """通用 OKF Compose 的成品：list／read 逐層讀 → read 一張概念頁 → traverse 頁之間的連結 → select catalog。start 是一頁的路徑。"""
    steps = []
    async with _mcp(steps, show) as call:
        a = {"artifact": artifact}
        await call("list", **a, part="bundle")
        await call("read", **a, part="bundle", path="index.md")
        await call("read", **a, part="bundle", path=start)
        await call("traverse", **a, part="links", start=start[:-3], direction="out")
        await call("select", **a, part="catalog", table="concepts", group_by=["type"], aggregate=[{"fn": "count", "as": "pages"}],
                   order_by=[["pages", "desc"]])
    return steps


def _brief(out: dict, width: int = 160) -> str:
    """每筆只印 item_id、content（截斷）、locators；長文字截斷。"""
    if "items" not in out:
        return _cut(json.dumps(out, ensure_ascii=False), width * 6)
    lines = [_cut(json.dumps({k: v for k, v in out.items() if k != "items"}, ensure_ascii=False), width)]
    for i in out["items"][:6]:
        brief = {k: i[k] for k in ("item_id", "score", "depth") if k in i} | {"content": i["content"]} | (
            {"refs": i["refs"][:4]} if i.get("refs") else {}) | ({"locators": i["locators"][:2]} if i.get("locators") else {})
        lines.append("  " + _cut(json.dumps(brief, ensure_ascii=False), width * 2))
    if len(out["items"]) > 6:
        lines.append(f"  …共 {len(out['items'])} 筆")
    return "\n".join(lines)


def _cut(s: str, n: int) -> str:
    return s if len(s) <= n else s[:n] + "…"


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    if cmd in ("build", "all"):
        from kmp_platform import artifact as registry, control
        control.init()
        if found := registry.parts(ARTIFACT, published=True):
            print(f"{ARTIFACT} 已發佈（{found['version']}）；要重建先跑 clean")
        else:
            build()
            for art in [ARTIFACT, *others(PROJECT), *okf_any(PROJECT)]:
                found = registry.parts(art)
                print(f"已發佈並 release {art}@{found['version']}")
                for name, p in found["parts"].items():
                    print(f"  {name}（{p['type']}）：{p['location']}")
    if cmd in ("query", "all"):
        asyncio.run(tour())
        print("\n==== OKF ====")
        asyncio.run(tour_okf())
        print("\n==== AAS ====")
        asyncio.run(tour_aas())
    if cmd == "clean":
        clean()
        print(f"已刪除 {ARTIFACT}、{'、'.join([*others(PROJECT), *okf_any(PROJECT)])} 的全部位置與 data project {PROJECT}")
