"""預設 pipeline：PPT／PPTX／PDF／XLS／XLSX／XLSM／CSV／TXT／MD／JSON（只限 AAS）／影像（PNG、JPEG、WebP、TIFF、SVG）→ Extract → Densify（頁單元、原子事實）→ 主題分群 → 主題綜合 → 知識 Compose。
發佈成一份 <project>/knowledge。平台加工時把它轉成 OKF 頁（okf_bundle、okf_links、okf_catalog）與檢索段落（rag_chunks）[D237]。
說明見 samples/pipeline/README.md 與 docs/engineering/02-general-pipeline.md。

需要平台套件、deploy/compose.yaml 起的三個服務（PostgreSQL、MinIO、Milvus）與模型閘道（KMP_GATEWAY_URL、KMP_GATEWAY_KEY）。
pdf、影像檔（含 svg）、ppt、含圖片的 pptx 與 md 另需 OCR 服務（KMP_OCR_URL）。build 開始前檢查，沒有設定時說明缺哪一個、影響哪些檔，不上傳。
ppt、xls 與 Excel 內的 EMF、WMF 圖片要 LibreOffice（soffice）轉檔，pptx 用它轉圖來讀標記，svg 要 resvg_py 或 LibreOffice 轉圖。沒有時見 README 的「外部工具」。

    uv run python samples/pipeline/run.py build 檔案.pptx 檔案.pdf …   # 建 project（已存在就沿用）、上傳、跑 pipeline、發佈成品、做加工版本（還讀不到）
    uv run python samples/pipeline/run.py build --replace 檔案 …       # 和已上傳的檔同名：取代它。新版處理成功後舊版才停用
    uv run python samples/pipeline/run.py build --replace=來源id 檔案  # 新版改了檔名或格式：指定要取代哪一份
    uv run python samples/pipeline/run.py build --keep-both 檔案 …     # 和已上傳的檔同名：兩份都有效
    uv run python samples/pipeline/run.py sources                     # 列出每個來源的 id、狀態、檔名與它取代哪一份
    uv run python samples/pipeline/run.py accept 來源id                # 新版有 error 而沒有切換時：看過處理報告後接受它，立刻切換。再跑 build 發佈
    uv run python samples/pipeline/run.py restore 來源id               # 還原被取代或移除的來源。再跑 build 不帶檔案，成功後才換回來
    uv run python samples/pipeline/run.py remove 來源id                # 移除一份來源：停用，不刪除，可以用 restore 還原。再跑 build，內容才會從新的版本消失
    uv run python samples/pipeline/run.py rebuild                     # 只重做加工版本：上一步在算向量時失敗，或換了 embedding model。不重新發佈
    uv run python samples/pipeline/run.py release 成品名 [版本]        # 選擇取用方讀哪個加工版本。不給版本時用最新發佈的。退回舊版也用它
    uv run python samples/pipeline/run.py profile                     # 把 PROFILE 套到已建好的 project（改了設定之後），再跑 build 不帶檔案
    uv run python samples/pipeline/run.py review-policy [all|none]    # 審核政策：all 時每一筆內容都要有人看過才能發佈，none（預設）不要求。不帶值時顯示現在的政策與還沒看的內容
    uv run python samples/pipeline/run.py review [--host 位址] [--port 埠] [--name 主機名稱]   # 開校驗網頁：逐頁對照原檔，改正、套用、發佈、比較
    uv run python samples/pipeline/run.py query                       # 經 MCP 讀 <project>/knowledge，要先 release
    uv run python samples/pipeline/run.py clean                       # 刪掉這個 project 與它的成品（含之前的 okf-knowledge、rag-knowledge、naive-rag）

project 名稱預設 pipeline-demo，用環境變數 KMP_PROJECT 換。再跑一次 build 加入新的文件時，舊的群沿用、只問新的單元。
build 上傳前擋下兩種檔：沒有 Extract plugin 宣告的副檔名（rejected_format），內容和已上傳的檔相同（skipped_duplicate）。
結束時印出處理報告（kmp_platform.report）。OCR、LLM、embedding 服務中斷時，平台等它恢復，最多約 5 分鐘（D247）。
仍不在線時不發佈，印出哪個服務、幾個單位、哪些檔，以結束碼 1 結束 [D253]。已完成的單位已提交。服務恢復後再跑 build（不必帶檔案）就會補跑。
同名、內容不同，而且沒有給 --replace 或 --keep-both 時，build 說明兩個選項後停下，一份都不上傳 [D250]。
<project>/knowledge 帶處理報告的部件 report（processing-report.md 與 processing-report.json）。
"""
import asyncio
import hashlib
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
PROJECT = os.environ.get("KMP_PROJECT", "pipeline-demo")
# 裝哪些 plugin（plugins/ 下的目錄名稱）。執行順序由 manifest 的 input_types、output_types 決定，和這裡的順序無關。
# 圖片（影像檔、pptx 與 pdf 與 md 內的圖）：OCR → 圖片分類 → 圖片描述、貼圖表格。影像檔的知識只來自這四個 plugin。
# 成本與怎麼關掉見 samples/pipeline/README.md 的「圖片的成本」
# extract_render、extract_marks 讀 pptx 與 ppt 上的圈、框、箭頭、勾選與顏色 [D290]。要 LibreOffice，沒有時跳過轉圖。成本與怎麼關掉見 README 的「簡報上的標記與顏色」
PLUGINS = ["extract_pptx", "extract_pdf", "extract_text", "extract_image", "extract_sheet", "extract_aas",
           "extract_ocr", "extract_figure_type", "extract_figure", "extract_table_image", "extract_blocks", "extract_render", "extract_marks", "densify_basic", "densify_facts",
           "cluster_topics", "synthesize_topics", "compose_knowledge", "compose_sheets"]
# 知識 Compose 的三個部件。部件名與 label 是 core.compose.knowledge 的契約
KNOWLEDGE = [
    {"name": "topics", "type": "graph", "composer": "core.compose.knowledge"},
    {"name": "insights", "type": "retrieval", "composer": "core.compose.knowledge", "label": "insights"},
    {"name": "evidence", "type": "retrieval", "composer": "core.compose.knowledge", "label": "evidence"},
]
# 資料清單（design 5.3）：sheets 是每一列（rdb，以 MCP 的 select 查），sheet_cards 是每張清單一張表卡。
# 表卡的 select 範例要有 sheets 部件才查得到，所以放在同一份成品
SHEETS = [{"name": "sheets", "type": "rdb", "composer": "core.compose.sheets"},
          {"name": "sheet_cards", "type": "files", "composer": "core.compose.sheets"}]
REPORT = {"name": "report", "type": "files", "composer": "core.platform.report"}  # 處理報告，發佈時由平台產生（design 9.4）。不轉成 OKF 與檢索段落
# 要調整的 plugin 設定寫在這裡，見 README。這裡的 plugin 都要在 PLUGINS 裡。
# 沒有裝 core.extract.page，所以沒有 plugin 讀整頁影像的 OCR。加裝它時，把 page_images 改回 True [D267]
PROFILE = {"core.extract.ocr": {"page_images": False}}
OLD = ("okf-knowledge", "rag-knowledge", "naive-rag")  # 2026-12-25 之前發佈的三份成品，不再更新。只有 clean 用到


def artifacts(project: str) -> dict[str, list[dict]]:
    """發佈的成品：{名稱: 第一階段的部件清單}。OKF 頁與檢索段落由平台加工時產生，不列在這裡 [D237]。"""
    return {f"{project}/knowledge": [*KNOWLEDGE, *SHEETS, REPORT]}


def build(paths: list[str], project: str = PROJECT, profile: dict = PROFILE, **choice) -> dict:
    """choice：replace、keep_both，見 upload。上傳、跑完 pipeline、發佈、做加工版本。回傳 {stage: 秒數}、失敗的單位、成品的加工版本與處理報告的列。"""
    from kmp_platform import artifact as registry, control, pipeline, report, storage
    control.init()
    for name in PLUGINS:
        pipeline.install_plugin(REPO / "plugins" / name)
    if not control.data_project(project):
        storage.create_project(control.create_data_project(project, catalog_listed=False))
        pipeline.set_profile(project, profile, by=project)
    skipped = upload(project, paths, **choice)
    seconds, failed = {}, []
    for stage, done, secs in pipeline.run_rounds(project):  # 有服務斷線沒補完的單位時丟出 OutagePending，不發佈
        seconds[stage] = seconds.get(stage, 0) + secs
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
    """命令列的 build：印出處理報告，回傳結束碼。服務斷線時不發佈，印出沒有完成的單位並回傳 1，已完成的單位已提交（D253）。
    服務沒有設定時，開始前印出缺哪一個、影響哪些檔，回傳 1，不上傳。"""
    from kmp_platform import pipeline, report, services
    if missing := missing_services(paths):
        print("\n".join(missing))
        return 1
    try:
        result = build(paths, **kw)
    except services.ServiceUnavailable as exc:
        print(exc)
        return 1
    except ArtifactBuildError as exc:
        return _build_failed(exc)
    except (pipeline.VersionConflict, pipeline.ReviewPending) as exc:
        print(exc)
        return 1
    print(report.text(rows := result.pop("report")))
    print(result)
    _show_release(result["versions"])
    if waiting := [f"    {r['filename']}  {r['source']}：{n['detail']}" for r in rows for n in r["notes"] if n["code"] == "supersede_waiting"]:
        print("注意：這些新版還沒有生效，發佈的內容仍是舊版：\n" + "\n".join(waiting))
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
    from kmp_platform import artifact as registry
    for name, version in versions.items():
        if notes := registry.notes(f"{name}@{version}"):
            print(f"{name}@{version} 的加工說明：\n" + "\n".join(f"    {n}" for n in notes))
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
    if missing := [n for n in artifacts(project) if not registry.parts(n)]:
        print("這些成品不存在，或還沒有 release。build 之後先執行：")
        print("\n".join(f"    {RELEASE} {n}" for n in missing))
        return 1
    asyncio.run(tour(project))
    return 0


def upload(project: str, paths: list[str], replace: bool | str = False, keep_both: bool = False) -> list[dict]:
    """上傳 paths，回傳沒有上傳的檔在處理報告的列（design 4.1）。

    - 副檔名不在已裝的 Extract plugin 的 formats 之內：不上傳，rejected_format（unsupported_format）。
    - 內容（sha256）和 project 內的來源或這一批前面的檔相同：不上傳，skipped_duplicate（duplicate_of，帶已存在的來源）。
    - 檔名相同、內容不同：replace=True 時取代舊的那一份，keep_both=True 時兩份都有效。都沒有給時丟出 VersionConflict，整批都不上傳。
    - replace 是來源 id 時：paths 只能有一個檔，它取代那個來源，不看檔名。
    """
    from kmp_platform import control, pipeline, storage
    formats = sorted({f for m, *_ in pipeline._plugins.values() if m["stage"] == "extract" for f in m.get("formats", [])})
    have = [r for r in storage.records(control.data_project(project)["key"], "acquire") if r["state"] == "active"]
    by_sha = {r["payload"]["sha256"]: r["id"] for r in have}
    skipped, same_content, todo = [], [], []
    for p in map(Path, paths):
        ext = p.suffix.lower().lstrip(".")
        if ext not in formats:
            print(f"unsupported_format：{p.name} 沒有上傳")
            skipped.append({"filename": p.name, "status": "rejected_format", "notes": [{"level": "warning", "code": "unsupported_format",
                            "detail": f"副檔名 {ext or '（無）'} 不在支援的清單：{'、'.join(formats)}"}]})
            continue
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
        if digest in by_sha or digest in {d for _, d in todo}:
            same_content.append((p, digest))
        else:
            todo.append((p, digest))
    if isinstance(replace, str) and len(paths) != 1:
        raise pipeline.VersionConflict("--replace=來源id 一次只能給一個檔")
    names = [p.name for p, _ in todo]
    for p, _ in todo if not isinstance(replace, str) and not keep_both else []:  # 先檢查整批再上傳，免得只傳了一半
        same = [r["id"] for r in pipeline.same_name(project, p.name)]
        if not replace and (same or names.count(p.name) > 1):
            raise pipeline.VersionConflict(f"{p.name} 和{'已上傳的 ' + '、'.join(same) if same else '這一批的另一個檔'} 同名、內容不同。沒有上傳任何檔。請選一個再執行：\n"
                                           "    build --replace    取代舊的那一份。新版處理成功後，舊版才停用\n    build --keep-both  兩份都有效")
        if len(same) > 1:
            raise pipeline.VersionConflict(f"{p.name} 和 {len(same)} 份檔同名：{'、'.join(same)}。沒有上傳任何檔。請用 --replace=來源id 指定取代哪一份")
    for p, digest in todo:
        old = replace if isinstance(replace, str) else next((r["id"] for r in pipeline.same_name(project, p.name)), None) if replace else None
        by_sha[digest] = pipeline.upload(project, p, classification="C", owner=project, supersedes=old, keep_both=keep_both)
        if replace:
            print(f"{p.name} 取代 {old}：處理成功後才切換" if old else f"{p.name} 沒有同名的檔，當成新文件上傳")
    return skipped + [{"filename": p.name, "status": "skipped_duplicate", "notes": [
        {"level": "info", "code": "duplicate_of", "detail": f"內容和來源 {by_sha[digest]} 相同，沒有上傳"}]} for p, digest in same_content]


def sources(project: str = PROJECT) -> list[tuple[str, str, str, str]]:
    """每個來源的（id、狀態、檔名、它取代的來源）。"""
    from kmp_platform import control, pipeline, storage
    key = control.data_project(project)["key"]
    out, gone = pipeline.inactive(key), pipeline.removed(key)
    return [(r["id"], "已移除" if r["id"] in gone else "已被取代" if r["state"] != "active" else "等待取代舊版" if r["id"] in out else "有效", r["payload"]["filename"],
             r["payload"].get("supersedes") or "") for r in storage.records(key, "acquire")]


def review_policy(value: str = "", project: str = PROJECT) -> str:
    """設定（有給 value 時）審核政策，回傳現在的政策、誰改的，與每個檔還沒有人看過的筆數 [D291]。"""
    import getpass
    from collections import Counter
    from kmp_platform import review
    if value:
        review.set_policy(project, value, by=getpass.getuser())
    last = (review.policy_history(project) or [None])[-1]
    todo = Counter((r["filename"], r["source"]) for r in review.unreviewed(project, artifacts(project)[f"{project}/knowledge"]))
    return "\n".join([f"審核政策：{review.policy(project)}" + (f"（{last['by']} 在 {last['at']:%Y-%m-%d %H:%M} 設定）" if last else "（預設）"),
                      f"成品用到的內容中，還有 {sum(todo.values())} 筆沒有人看過", *(f"  {name}  {source}：{n} 筆" for (name, source), n in todo.items())])


def cli_review(argv: list[str], project: str = PROJECT) -> int:
    """命令列的 review：開校驗網頁，直到 Ctrl-C [D292]。預設只有這台電腦連得到。其他位址要用 --host 指定，會產生權杖。"""
    import argparse
    from kmp_platform import control, pipeline, review_web
    ap = argparse.ArgumentParser(prog=f"{RUN} review")
    ap.add_argument("--host", default="127.0.0.1", help="聽哪個位址。給其他電腦用時寫 0.0.0.0 或這台電腦的位址")
    ap.add_argument("--port", type=int, default=8788)
    ap.add_argument("--name", action="append", default=[], help="其他電腦用主機名稱連線時，寫出那個名稱。可以給很多次")
    a = ap.parse_args(argv)
    control.init()
    if not control.data_project(project):
        print(f"沒有這個 project：{project}。先執行 {RUN} build 檔案 …")
        return 1
    for name in PLUGINS:
        pipeline.install_plugin(REPO / "plugins" / name)
    review_web.serve(project, artifacts(project), REPO / "out" / "review", host=a.host, port=a.port, names=tuple(a.name))
    return 0


def clean(project: str = PROJECT) -> None:
    from kmp_platform import artifact as registry, control, storage
    from kmp_platform.config import pg
    control.init()
    for name in [*artifacts(project), *(f"{project}/{n}" for n in OLD)]:
        registry.drop(name)
    if dp := control.data_project(project):
        storage.drop_project(dp["key"])
        pg().execute("delete from control.data_projects where name = %s", (project,))


async def tour(project: str = PROJECT, show=print) -> list[tuple[str, dict, dict]]:
    """取用方的讀法：list／read 逐層讀 OKF 頁 → traverse 頁之間的連結 → search 檢索段落 → follow 回到第一階段的項目。回傳 [(工具, 參數, 結果)]。"""
    from samples.graphrag.e2e import _mcp
    steps = []
    async with _mcp(steps, show) as call:
        a = {"artifact": f"{project}/knowledge"}
        await call("list", **a, part="okf_bundle", prefix="topics")
        await call("read", **a, part="okf_bundle", path="index.md")
        pages = await call("list", **a, part="okf_bundle", prefix="topics/topic")
        first = next((i["content"]["path"] for i in pages.get("items", []) if not i["content"]["path"].endswith("index.md")), None)
        if first:
            await call("read", **a, part="okf_bundle", path=first)
            await call("traverse", **a, part="okf_links", start=first[:-3], direction="both")
        hits = await call("search", **a, text=Path(first).stem if first else "摘要", top_k=3)  # 不給 part：查 rag_chunks。不給 mode：有向量時用向量 [D264]
        if ref := next((r for i in hits.get("items", []) for r in i["content"].get("refs", [])), None):
            await call("follow", **a, part=ref["part"], key=ref["key"])
    return steps


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "build":
        flags, files = [a for a in sys.argv[2:] if a.startswith("--")], [a for a in sys.argv[2:] if not a.startswith("--")]
        if len(flags) > 1 or any(f not in ("--replace", "--keep-both") and not f.startswith("--replace=v_") for f in flags):
            sys.exit("build 的選項只能給一個：--replace、--replace=來源id 或 --keep-both")
        flag = "".join(flags)
        sys.exit(cli_build(files, replace=flag.partition("=")[2] or flag == "--replace", keep_both=flag == "--keep-both"))
    elif cmd in ("sources", "restore", "accept", "remove"):
        from kmp_platform import control, pipeline
        control.init()
        if not control.data_project(PROJECT):
            sys.exit(f"沒有這個 project：{PROJECT}")
        if cmd == "sources":
            for row in sources():
                print("  ".join(row[:3]) + (f"  取代 {row[3]}" if row[3] else ""))
            sys.exit()
        if len(sys.argv) != 3:
            sys.exit(f"用法：{RUN} {cmd} 來源id。來源id 用 {RUN} sources 查")
        try:
            if cmd == "accept":
                for name in PLUGINS:
                    pipeline.install_plugin(REPO / "plugins" / name)
                print(f"已接受 {sys.argv[2]}，舊版停用。放行的原因：{'；'.join(pipeline.accept(PROJECT, sys.argv[2])) or '無'}。執行 {RUN} build 發佈新的內容")
                sys.exit()
            if cmd == "remove":
                kept = pipeline.remove(PROJECT, sys.argv[2])
                print(f"已移除 {sys.argv[2]}：只停用，不刪除。檔案的副本、已發佈與 release 的版本都還在。\n"
                      + (f"舊版 {kept} 維持有效。" if kept else f"執行 {RUN} build，新的版本才沒有它的內容。取用方讀的內容要到 release 新的版本才改變。")
                      + f"\n還原：{RUN} restore {sys.argv[2]}")
                sys.exit()
            print(f"已建立還原用的新版 {pipeline.restore(PROJECT, sys.argv[2])}。執行 {RUN} build，處理成功後才生效")
        except pipeline.VersionConflict as exc:
            sys.exit(str(exc))
    elif cmd == "profile":
        from kmp_platform import control, pipeline
        control.init()
        for name in PLUGINS:
            pipeline.install_plugin(REPO / "plugins" / name)
        print(f"{PROJECT} 的設定第 {pipeline.set_profile(PROJECT, PROFILE, by=PROJECT)} 版")
    elif cmd == "review-policy" and len(sys.argv) in (2, 3):
        from kmp_platform import control
        control.init()
        if not control.data_project(PROJECT):
            sys.exit(f"沒有這個 project：{PROJECT}")
        try:
            print(review_policy(*sys.argv[2:]))
        except ValueError as exc:
            sys.exit(str(exc))
    elif cmd == "review":
        sys.exit(cli_review(sys.argv[2:]))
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
        print(f"已刪除 {PROJECT} 與它的成品")
    else:
        print(__doc__)
