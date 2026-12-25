"""預設 pipeline：PPT／PPTX／PDF／XLS／XLSX／XLSM／CSV／TXT／MD／影像（PNG、JPEG、WebP、TIFF、SVG）→ Extract → Densify（頁單元、原子事實）→ 主題分群 → 主題綜合 → 知識 Compose → 通用 OKF Compose
與統一 Hybrid Search RAG Compose。
說明見 samples/pipeline/README.md 與 docs/interfaces/default-pipeline.md。

需要平台套件、deploy/compose.yaml 起的三個服務（PostgreSQL、MinIO、Milvus）與模型閘道（KMP_GATEWAY_URL、KMP_GATEWAY_KEY）。
pdf、影像檔（含 svg）、ppt、含圖片的 pptx 與 md 另需 OCR 服務（KMP_OCR_URL）。build 開始前檢查，沒有設定時說明缺哪一個、影響哪些檔，不上傳。
ppt、xls 與 Excel 內的 EMF、WMF 圖片要 LibreOffice（soffice）轉檔，svg 要 resvg_py 或 LibreOffice 轉圖。沒有時見 README 的「外部工具」。

    uv run python samples/pipeline/run.py build 檔案.pptx 檔案.pdf …   # 建 project（已存在就沿用）、上傳、跑 pipeline、發佈成品、做加工版本（還讀不到）
    uv run python samples/pipeline/run.py rebuild                     # 只重做加工版本：上一步在算向量時失敗，或換了 embedding model。不重新發佈
    uv run python samples/pipeline/run.py release 成品名 [版本]        # 選擇取用方讀哪個加工版本。不給版本時用最新發佈的。退回舊版也用它
    uv run python samples/pipeline/run.py profile                     # 把 PROFILE 套到已建好的 project（改了設定之後），再跑 build 不帶檔案
    uv run python samples/pipeline/run.py query                       # 經 MCP 讀 <project>/okf-knowledge 與 rag-knowledge，要先 release
    uv run python samples/pipeline/run.py clean                       # 刪掉這個 project 與它的成品

project 名稱預設 pipeline-demo，用環境變數 KMP_PROJECT 換。再跑一次 build 加入新的文件時，舊的群沿用、只問新的單元。
build 上傳前擋下兩種檔：沒有 Extract plugin 宣告的副檔名（rejected_format），內容和已上傳的檔相同（skipped_duplicate）。
結束時印出處理報告（kmp_platform.report）。OCR 服務不在線時印出提醒並以結束碼 1 結束，已完成的單位已提交，再跑 build 時接著做。
<project>/okf-knowledge 帶處理報告的部件 report（processing-report.md 與 processing-report.json）。
"""
import asyncio
import hashlib
import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
PROJECT = os.environ.get("KMP_PROJECT", "pipeline-demo")
# 裝哪些 plugin（plugins/ 下的目錄名稱）。執行順序由 manifest 的 input_types、output_types 決定，和這裡的順序無關。
# 圖片（影像檔、pptx 與 pdf 與 md 內的圖）：OCR → 圖片分類 → 圖片描述、貼圖表格。影像檔的知識只來自這四個 plugin。
# 成本與怎麼關掉見 samples/pipeline/README.md 的「圖片的成本」
PLUGINS = ["extract_pptx", "extract_pdf", "extract_text", "extract_image", "extract_sheet",
           "extract_ocr", "extract_figure_type", "extract_figure", "extract_table_image", "extract_blocks", "densify_basic", "densify_facts",
           "cluster_topics", "synthesize_topics", "compose_chunks", "compose_knowledge", "compose_sheets", "compose_okf_any", "compose_rag_any"]
# 知識 Compose 的三個部件 → 一份 OKF 成品。部件名與 label 是 core.compose.knowledge 的契約
KNOWLEDGE = [
    {"name": "topics", "type": "graph", "composer": "core.compose.knowledge"},
    {"name": "insights", "type": "retrieval", "composer": "core.compose.knowledge", "label": "insights"},
    {"name": "evidence", "type": "retrieval", "composer": "core.compose.knowledge", "label": "evidence"},
]
# 資料清單（design 5.3）：sheets 是每一列（rdb，以 MCP 的 select 查），sheet_cards 是每張清單一張表卡。
# 只進 okf-knowledge：表卡的 select 範例要有 sheets 部件才查得到。表說明已經是原子事實，經主題頁進入 rag-knowledge 與 naive-rag
SHEETS = [{"name": "sheets", "type": "rdb", "composer": "core.compose.sheets"},
          {"name": "sheet_cards", "type": "files", "composer": "core.compose.sheets"}]
# 同一份來源清單同時給通用 OKF Compose 與統一 Hybrid Search RAG Compose [D205]
PROFILE = {"core.compose.okf_any": {"conversions": [{"label": "knowledge", "sources": [*KNOWLEDGE, SHEETS[1]]}]},
           "core.compose.rag_any": {"conversions": [{"label": "knowledge", "sources": KNOWLEDGE}]}}  # 要調整的設定寫在這裡，見 README


def artifacts(project: str) -> dict[str, list[dict]]:
    """發佈的成品：{名稱: 部件清單}。rag-knowledge 是段落部件 chunks 加上原樣附上的知識部件，命中後用段落的 src 回到原紀錄。"""
    from samples.graphrag.e2e import NAIVE_PARTS, okf_any_parts
    rag = [{"name": "chunks", "type": "retrieval", "composer": "core.compose.rag_any", "label": "knowledge"}, *KNOWLEDGE]
    report = {"name": "report", "type": "files", "composer": "core.platform.report"}  # 處理報告，發佈時由平台產生（design 9.4）
    return {f"{project}/okf-knowledge": [*okf_any_parts("knowledge"), *SHEETS, report], f"{project}/rag-knowledge": rag,
            f"{project}/naive-rag": NAIVE_PARTS}


def build(paths: list[str], project: str = PROJECT, profile: dict = PROFILE) -> dict:
    """上傳、跑完 pipeline、發佈、做加工版本。回傳 {stage: 秒數}、失敗的單位、成品的加工版本與處理報告的列。"""
    from kmp_platform import artifact as registry, control, pipeline, report, storage
    control.init()
    for name in PLUGINS:
        pipeline.install_plugin(REPO / "plugins" / name)
    if not control.data_project(project):
        storage.create_project(control.create_data_project(project, catalog_listed=False))
        pipeline.set_profile(project, profile, by=project)
    skipped = upload(project, paths)
    seconds, failed, stage_of = {}, [], lambda name: pipeline._plugins[name][0]["stage"]
    while todo := [k for k, state in pipeline.plan(project).items() if state == "pending"]:
        first = min((pipeline.STAGES.index(stage_of(n)) for n, _ in todo))
        batch, t = [k for k in todo if pipeline.STAGES.index(stage_of(k[0])) == first], time.time()
        done = pipeline.run_units(project, batch)  # 同一個階段可以同時執行的單位一起跑
        seconds[pipeline.STAGES[first]] = seconds.get(pipeline.STAGES[first], 0) + time.time() - t
        failed += [f"{r['plugin']}:{r['unit']}" for r in done if r["status"] != "ok"]
    for name, parts in artifacts(project).items():
        registry.publish_parts(project, name, parts)
    return {"seconds": {k: round(v, 1) for k, v in seconds.items()}, "failed": failed, "versions": rebuild(project),
            "report": report.build(project) + skipped}


class ArtifactBuildError(RuntimeError):
    """做加工版本時失敗。內容版本已發佈，可以只重做這一步。"""


def rebuild(project: str = PROJECT) -> dict[str, str]:
    """每份成品從最新發佈的內容版本做加工版本。回傳 {名稱: 版本}。寫完的部件沿用，沒有改變時回傳原來的版本。"""
    from kmp_platform import artifact as registry, control
    control.init()
    try:
        return {name: registry.build(name) for name in artifacts(project)}
    except Exception as exc:
        raise ArtifactBuildError(f"{type(exc).__name__}：{exc}") from exc


IMAGES = {"png", "jpg", "jpeg", "webp", "tif", "tiff", "svg"}  # svg 轉出的影像也經過 OCR


def needs_ocr(path: Path) -> bool:
    """這個檔的內容要經過 OCR 服務：pdf、影像檔（含 svg）、ppt、含圖片的 pptx（ppt/media/）、含 data: 圖片的 md。"""
    import zipfile
    ext = path.suffix.lower().lstrip(".")
    if ext in IMAGES | {"pdf", "ppt"}:  # ponytail: ppt 要轉檔才知道有沒有圖片，一律當成需要。升級：讀 CFB 的 Pictures 串流
        return True
    try:
        if ext == "pptx":
            return any(n.startswith("ppt/media/") for n in zipfile.ZipFile(path).namelist())
    except (zipfile.BadZipFile, OSError):
        return False  # 打不開的檔由 Extract 拒收
    return ext == "md" and b"data:image/" in path.read_bytes()


def missing_services(paths: list[str]) -> list[str]:
    """沒有設定的服務，每個一句說明：缺哪一個環境變數、影響哪些檔。都設定了時回傳空的清單。"""
    from kmp_platform.pipeline import load_package
    out, llm = [], any(not load_package(REPO / "plugins" / name)[0]["deterministic"] for name in PLUGINS)  # 不確定性的 plugin 呼叫 model
    if llm and not (os.environ.get("KMP_GATEWAY_URL") and os.environ.get("KMP_GATEWAY_KEY")):
        out.append("模型閘道沒有設定（KMP_GATEWAY_URL、KMP_GATEWAY_KEY）：每一種格式的原子事實、分群、綜合，"
                   "以及圖片的分類與描述都需要它。")
    if "extract_ocr" in PLUGINS and not os.environ.get("KMP_OCR_URL") and (need := [Path(p).name for p in paths if needs_ocr(Path(p))]):
        out.append(f"OCR 服務沒有設定（KMP_OCR_URL）：{'、'.join(need)} 需要它（pdf、影像檔、ppt、含圖片的 pptx 與 md）。"
                   "沒有它時這些檔不會產生知識。")
    return out


def cli_build(paths: list[str], **kw) -> int:
    """命令列的 build：印出處理報告，回傳結束碼。服務不在線時印出提醒並回傳 1，已完成的單位已提交（design 9.3）。
    服務沒有設定時，開始前印出缺哪一個、影響哪些檔，回傳 1，不上傳。"""
    from kmp_platform import report, services
    if missing := missing_services(paths):
        print("\n".join(missing))
        return 1
    try:
        result = build(paths, **kw)
    except services.ServiceUnavailable as exc:
        print(f"{'OCR 服務' if exc.name == 'ocr 引擎' else f'服務 {exc.name} '}不在線，稍後再執行 build")
        return 1
    except ArtifactBuildError as exc:
        return _build_failed(exc)
    print(report.text(result.pop("report")))
    print(result)
    _show_release(result["versions"])
    return 0


def cli_rebuild(project: str = PROJECT) -> int:
    """命令列的 rebuild。"""
    try:
        _show_release(rebuild(project))
    except ArtifactBuildError as exc:
        return _build_failed(exc)
    return 0


RUN = "uv run python samples/pipeline/run.py"
RELEASE = f"{RUN} release"


def _build_failed(exc: Exception) -> int:
    print(f"做加工版本時失敗：{exc}\n發佈的內容版本還在。排除原因後執行：\n    {RUN} rebuild")
    return 1


def _show_release(versions: dict[str, str]) -> None:
    if versions:
        print("加工版本已完成，還沒有 release 的版本取用方讀不到。確認內容後逐份執行：")
        print("\n".join(f"    {RELEASE} {name} {version}" for name, version in versions.items()))


def release(name: str, version: str | None = None) -> str:
    """release 一份成品的一個加工版本，預設是最新發佈的內容版本最新完成的那一個。回傳完整的版本。沒有時丟出 ValueError。"""
    from kmp_platform import artifact as registry, control
    control.init()
    if not version and not (found := registry.resolve(name, published=True)):
        raise ValueError(f"沒有這份成品，或最新發佈的版本沒有完成的加工版本：{name}")
    return registry.release(name, version or found["version"], by=name.split("/")[0])


def cli_query(project: str = PROJECT) -> int:
    """命令列的 query：tour 讀的成品還沒有 release 時，印出要執行的命令，回傳 1。"""
    from kmp_platform import artifact as registry, control
    control.init()
    if missing := [n for n in (f"{project}/okf-knowledge", f"{project}/rag-knowledge") if not registry.parts(n)]:
        print("這些成品不存在，或還沒有 release。build 之後先執行：")
        print("\n".join(f"    {RELEASE} {n}" for n in missing))
        return 1
    asyncio.run(tour(project))
    return 0


def upload(project: str, paths: list[str]) -> list[dict]:
    """上傳 paths，回傳沒有上傳的檔在處理報告的列（design 4.1）。

    - 副檔名不在已裝的 Extract plugin 的 formats 之內：不上傳，rejected_format（unsupported_format）。
    - 內容（sha256）和 project 內的來源或這一批前面的檔相同：不上傳，skipped_duplicate（duplicate_of，帶已存在的來源）。
    - 檔名相同、內容不同：兩份都上傳，印出提醒。
    """
    from kmp_platform import control, pipeline, storage
    formats = sorted({f for m, *_ in pipeline._plugins.values() if m["stage"] == "extract" for f in m.get("formats", [])})
    have = [r for r in storage.records(control.data_project(project)["key"], "acquire") if r["state"] == "active"]
    by_sha, by_name = {r["payload"]["sha256"]: r["id"] for r in have}, {r["payload"]["filename"]: r["payload"]["sha256"] for r in have}
    skipped = []
    for p in map(Path, paths):
        ext = p.suffix.lower().lstrip(".")
        if ext not in formats:
            print(f"unsupported_format：{p.name} 沒有上傳")
            skipped.append({"filename": p.name, "status": "rejected_format", "notes": [{"level": "warning", "code": "unsupported_format",
                            "detail": f"副檔名 {ext or '（無）'} 不在支援的清單：{'、'.join(formats)}"}]})
            continue
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
        if digest in by_sha:
            skipped.append({"filename": p.name, "status": "skipped_duplicate",
                            "notes": [{"level": "info", "code": "duplicate_of", "detail": f"內容和來源 {by_sha[digest]} 相同，沒有上傳"}]})
            continue
        if by_name.get(p.name, digest) != digest:
            print(f"提醒：{p.name} 和已上傳的檔同名、內容不同。兩份都會處理。")
        by_sha[digest] = pipeline.upload(project, p, classification="C", owner=project)
        by_name[p.name] = digest
    return skipped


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
        sys.exit(cli_build(sys.argv[2:]))
    elif cmd == "profile":
        from kmp_platform import control, pipeline
        control.init()
        for name in PLUGINS:
            pipeline.install_plugin(REPO / "plugins" / name)
        print(f"{PROJECT} 的設定第 {pipeline.set_profile(PROJECT, PROFILE, by=PROJECT)} 版")
    elif cmd == "rebuild":
        sys.exit(cli_rebuild())
    elif cmd == "query":
        sys.exit(cli_query())
    elif cmd == "release" and len(sys.argv) in (3, 4):
        try:
            print(f"已 release {sys.argv[2]}@{release(*sys.argv[2:])}")
        except ValueError as exc:
            sys.exit(str(exc))
    elif cmd == "clean":
        clean()
        print(f"已刪除 {PROJECT} 與 {'、'.join(artifacts(PROJECT))}")
    else:
        print(__doc__)
