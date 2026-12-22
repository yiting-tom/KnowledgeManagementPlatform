"""預設 pipeline：PPTX／PDF → Extract → Densify（頁單元、原子事實）→ 主題分群 → 主題綜合 → 知識 Compose → 通用 OKF Compose
與統一 Hybrid Search RAG Compose。
說明見 samples/pipeline/README.md 與 docs/interfaces/default-pipeline.md。

需要平台套件、deploy/compose.yaml 起的三個服務（PostgreSQL、MinIO、Milvus）與模型閘道（KMP_GATEWAY_URL、KMP_GATEWAY_KEY）。
PDF 另需 OCR 服務（KMP_OCR_URL）。

    uv run python samples/pipeline/run.py build 檔案.pptx 檔案.pdf …   # 建 project（已存在就沿用）、上傳、跑 pipeline、發佈成品
    uv run python samples/pipeline/run.py profile                     # 把 PROFILE 套到已建好的 project（改了設定之後），再跑 build 不帶檔案
    uv run python samples/pipeline/run.py query                       # 經 MCP 讀 <project>/okf-knowledge
    uv run python samples/pipeline/run.py clean                       # 刪掉這個 project 與它的成品

project 名稱預設 pipeline-demo，用環境變數 KMP_PROJECT 換。再跑一次 build 加入新的文件時，舊的群沿用、只問新的單元。
"""
import asyncio
import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
PROJECT = os.environ.get("KMP_PROJECT", "pipeline-demo")
# 裝哪些 plugin（plugins/ 下的目錄名稱）。要圖片的 OCR 與描述時加 extract_render、extract_ocr、extract_figure_type、extract_figure
PLUGINS = ["extract_pptx", "extract_pdf", "extract_blocks", "densify_basic", "densify_facts",
           "cluster_topics", "synthesize_topics", "compose_chunks", "compose_knowledge", "compose_okf_any", "compose_rag_any"]
# 知識 Compose 的三個部件 → 一份 OKF 成品。部件名與 label 是 core.compose.knowledge 的契約
KNOWLEDGE = [
    {"name": "topics", "type": "graph", "composer": "core.compose.knowledge"},
    {"name": "insights", "type": "retrieval", "composer": "core.compose.knowledge", "label": "insights"},
    {"name": "evidence", "type": "retrieval", "composer": "core.compose.knowledge", "label": "evidence"},
]
# 同一份來源清單同時給通用 OKF Compose 與統一 Hybrid Search RAG Compose [D205]
PROFILE = {"core.compose.okf_any": {"conversions": [{"label": "knowledge", "sources": KNOWLEDGE}]},
           "core.compose.rag_any": {"conversions": [{"label": "knowledge", "sources": KNOWLEDGE}]}}  # 要調整的設定寫在這裡，見 README


def artifacts(project: str) -> dict[str, list[dict]]:
    """發佈的成品：{名稱: 部件清單}。rag-knowledge 是段落部件 chunks 加上原樣附上的知識部件，命中後用段落的 src 回到原紀錄。"""
    from samples.graphrag.e2e import NAIVE_PARTS, okf_any_parts
    rag = [{"name": "chunks", "type": "retrieval", "composer": "core.compose.rag_any", "label": "knowledge"}, *KNOWLEDGE]
    return {f"{project}/okf-knowledge": okf_any_parts("knowledge"), f"{project}/rag-knowledge": rag, f"{project}/naive-rag": NAIVE_PARTS}


def build(paths: list[str], project: str = PROJECT, profile: dict = PROFILE) -> dict:
    """上傳、跑完 pipeline、發佈。回傳 {stage: 秒數}、失敗的單位與成品版本。"""
    from kmp_platform import artifact as registry, control, pipeline, storage
    control.init()
    for name in PLUGINS:
        pipeline.install_plugin(REPO / "plugins" / name)
    if not control.data_project(project):
        storage.create_project(control.create_data_project(project, catalog_listed=False))
        pipeline.set_profile(project, profile, by=project)
    for p in paths:
        pipeline.upload(project, Path(p), classification="C", owner=project)
    seconds, failed, stage_of = {}, [], lambda name: pipeline._plugins[name][0]["stage"]
    while todo := [k for k, state in pipeline.plan(project).items() if state == "pending"]:
        first = min((pipeline.STAGES.index(stage_of(n)) for n, _ in todo))
        batch, t = [k for k in todo if pipeline.STAGES.index(stage_of(k[0])) == first], time.time()
        done = pipeline.run_units(project, batch)  # 同一個階段可以同時執行的單位一起跑
        seconds[pipeline.STAGES[first]] = seconds.get(pipeline.STAGES[first], 0) + time.time() - t
        failed += [f"{r['plugin']}:{r['unit']}" for r in done if r["status"] != "ok"]
    versions = {name: registry.publish_parts(project, name, parts) for name, parts in artifacts(project).items()}
    return {"seconds": {k: round(v, 1) for k, v in seconds.items()}, "failed": failed, "versions": versions}


def clean(project: str = PROJECT) -> None:
    from kmp_platform import artifact as registry, control, storage
    from kmp_platform.config import pg
    control.init()
    for name in artifacts(project):
        registry.drop(name)
    if dp := control.data_project(project):
        storage.drop_project(dp["key"])
        pg().execute("delete from control.data_projects where name = %s", (project,))


async def tour(project: str = PROJECT, show=print) -> list[tuple[str, dict, dict]]:
    """取用方的讀法：list／read 逐層讀 → read 一張主題頁 → search → traverse → search rag-knowledge。回傳 [(工具, 參數, 結果)]。"""
    from samples.graphrag.e2e import _mcp
    steps = []
    async with _mcp(steps, show) as call:
        a = {"artifact": f"{project}/okf-knowledge"}
        await call("list", **a, part="bundle", prefix="topics")
        await call("read", **a, part="bundle", path="index.md")
        pages = await call("list", **a, part="bundle", prefix="topics/topic")
        first = next((i["content"]["path"] for i in pages.get("items", []) if not i["content"]["path"].endswith("index.md")), None)
        if first:
            await call("read", **a, part="bundle", path=first)
            await call("traverse", **a, part="links", start=first[:-3], direction="both")
        await call("search", **a, part="search", text="摘要", top_k=3)
        await call("search", artifact=f"{project}/rag-knowledge", part="chunks", text="摘要", top_k=3)  # 段落的 src 指回知識部件的紀錄
    return steps


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "build":
        print(build(sys.argv[2:]))
    elif cmd == "profile":
        from kmp_platform import control, pipeline
        control.init()
        for name in PLUGINS:
            pipeline.install_plugin(REPO / "plugins" / name)
        print(f"{PROJECT} 的設定第 {pipeline.set_profile(PROJECT, PROFILE, by=PROJECT)} 版")
    elif cmd == "query":
        asyncio.run(tour())
    elif cmd == "clean":
        clean()
        print(f"已刪除 {PROJECT} 與 {'、'.join(artifacts(PROJECT))}")
    else:
        print(__doc__)
