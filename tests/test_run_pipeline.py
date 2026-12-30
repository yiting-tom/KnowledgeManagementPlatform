"""samples/pipeline/run.py 的 build：上傳前擋下不支援的副檔名與內容重複的檔，結束時有處理報告（design 4.1、9.2）。
OCR 服務不在線時停下並提醒（design 9.3）。knowledge 帶處理報告的部件（design 9.4）。

只裝不呼叫 model 的 plugin，不發佈成品。檔案是暫存目錄裡的副本與合成檔。測試結束時刪掉自己建的 project。
"""
import asyncio
import shutil

import pytest

from kmp_platform import control, gateway, pipeline, report, storage
from samples.pipeline import run as runner

from .acceptance.helpers import SAMPLES, uniq
from .test_platform import stores  # noqa: F401（stores 是 fixture）


def test_build_filters_uploads_and_reports(stores, tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "PLUGINS", ["extract_pptx", "densify_basic", "compose_chunks"])
    monkeypatch.setattr(runner, "artifacts", lambda project: {})
    (tmp_path / "old").mkdir()
    a = shutil.copy(SAMPLES / "sample-04.pptx", tmp_path / "a.pptx")
    same = shutil.copy(SAMPLES / "sample-04.pptx", tmp_path / "copy.PPTX")      # 內容相同、檔名不同
    other = shutil.copy(SAMPLES / "sample-01.pptx", tmp_path / "old" / "a.pptx")  # 檔名相同、內容不同
    (tmp_path / "memo.docx").write_bytes(b"PK\x03\x04 synthetic")
    project = uniq("run")
    try:
        res = runner.build([a, same, other, tmp_path / "memo.docx"], project=project, profile={}, keep_both=True)
        rows = {(r["filename"], r["status"]) for r in res["report"]}
        assert rows == {("a.pptx", "complete"), ("copy.PPTX", "skipped_duplicate"), ("memo.docx", "rejected_format")}
        assert sum(r["filename"] == "a.pptx" for r in res["report"]) == 2  # 同名不同內容，選了兩份都有效
        first = next(r for r in res["report"] if r["filename"] == "a.pptx")["source"]
        dup = next(r for r in res["report"] if r["status"] == "skipped_duplicate")
        assert dup["notes"][0]["code"] == "duplicate_of" and first in dup["notes"][0]["detail"]
        reject = next(r for r in res["report"] if r["status"] == "rejected_format")["notes"][0]
        assert reject["code"] == "unsupported_format" and "docx" in reject["detail"] and "pptx" in reject["detail"]

        res = runner.build([same], project=project, profile={})  # 再跑一次：和 project 內已有的來源相同
        assert [(r["filename"], r["status"]) for r in res["report"] if "source" not in r] == [("copy.PPTX", "skipped_duplicate")]
        assert "skipped_duplicate" in report.text(res["report"])
    finally:
        runner.clean(project)


def test_build_stops_when_ocr_is_down(stores, tmp_path, monkeypatch, capsys):
    """OCR 服務連不上：印出提醒，結束碼不是 0。已完成的單位已提交，PDF 的單位保留待處理（design 9.3）。"""
    monkeypatch.setattr(runner, "PLUGINS", ["extract_pptx", "extract_pdf"])
    monkeypatch.setattr(runner, "artifacts", lambda project: {})
    monkeypatch.setattr(gateway, "RETRY_WAITS", (0, 0))
    monkeypatch.setattr(gateway, "OUTAGE_WAITS", ())
    monkeypatch.setenv("KMP_OCR_URL", "http://127.0.0.1:9")
    a = shutil.copy(SAMPLES / "sample-04.pptx", tmp_path / "a.pptx")
    b = shutil.copy(SAMPLES / "sample-pdf-01.pdf", tmp_path / "b.pdf")
    project = uniq("run")
    try:
        assert runner.cli_build([a, b], project=project, profile={}) == 1
        said = capsys.readouterr().out
        assert "服務 ocr 引擎 斷線：1 個單位沒有完成" in said and "檔案：b.pdf" in said and "補跑：" in said
        runs = {r["plugin"]: r["status"] for r in storage.runs(control.data_project(project)["key"], "extract")}
        assert (runs["core.extract.pptx"], runs["core.extract.pdf"]) == ("ok", "unavailable")
    finally:
        runner.clean(project)


def test_one_knowledge_artifact():
    """預設只做一份 <project>/knowledge。平台部件不列在第一階段的部件，也不用轉換的 Compose [D237]。"""
    (name, parts), = runner.artifacts("p").items()
    assert name == "p/knowledge"
    assert [(p["name"], p["type"]) for p in parts] == [("topics", "graph"), ("insights", "retrieval"), ("evidence", "retrieval"), ("sheets", "rdb"),
                                                       ("sheet_cards", "files"), ("report", "files")]
    assert parts[-1]["composer"] == "core.platform.report" and parts[3]["composer"] == "core.compose.sheets"
    assert not {"compose_okf_any", "compose_rag_any", "compose_chunks"} & set(runner.PLUGINS)
    assert {"extract_sheet", "compose_sheets"} <= set(runner.PLUGINS)


def test_page_images_of_a_pdf_are_not_sent_to_ocr(stores, tmp_path, monkeypatch):
    """預設的 pipeline 不送 pdf 的整頁 OCR [D267]：沒有 plugin 讀它。掃描頁的文字由 /document 讀出，頁單元的文字和送出時逐字相同。"""
    import shutil
    page = {"width": 595.3, "height": 841.9, "ocr": True, "items": [{"ref": "#/texts/0", "label": "text", "bbox": [0.1, 0.1, 0.9, 0.2], "text": "掃描頁的內容 82 °C"},
                                                                    {"ref": "#/pictures/0", "label": "picture", "bbox": [0.3, 0.3, 0.7, 0.6]}]}
    sent = []
    monkeypatch.setattr(gateway, "document", lambda *a, **k: page)
    monkeypatch.setattr(gateway, "ocr", lambda *a, **k: sent.append(1) or [{"text": "圖中的字", "bbox": [0, 0, 1, 1], "confidence": 0.99}])
    monkeypatch.setattr(runner, "PLUGINS", ["extract_pdf", "extract_ocr", "densify_basic"])
    monkeypatch.setattr(runner, "artifacts", lambda project: {})
    pdf, calls, texts = shutil.copy(SAMPLES / "sample-pdf-01.pdf", tmp_path / "doc.pdf"), {}, {}
    for name, profile in (("default", runner.PROFILE), ("all", {})):
        monkeypatch.setattr(pipeline, "_plugins", {})
        project = uniq("run")
        try:
            assert not runner.build([pdf], project=project, profile=profile)["failed"]
            texts[name] = [r["payload"]["text"] for r in storage.records(control.data_project(project)["key"], "densify")]
        finally:
            runner.clean(project)
        calls[name] = len(sent)
        sent.clear()
    assert calls == {"default": 5, "all": 10}  # 5 頁，每頁一張圖
    assert texts["default"] == texts["all"] and "掃描頁的內容 82 °C" in texts["all"][0] and "圖中的字" in texts["all"][0]


def test_clean_drops_the_three_old_artifacts(stores):
    """clean 也清掉 2026-12-25 之前發佈的三份成品。"""
    from kmp_platform import artifact
    project = uniq("run")
    storage.create_project(control.create_data_project(project, catalog_listed=False))
    names = [f"{project}/{n}" for n in ("okf-knowledge", "rag-knowledge", "naive-rag", "knowledge")]
    for n in names:
        artifact.publish_parts(project, n, [runner.REPORT])
    runner.clean(project)
    assert not control.data_project(project) and not [n for n in names if artifact.resolve(n, published=True)]


def test_review_policy_shows_and_sets(stores):
    project = uniq("run")
    storage.create_project(control.create_data_project(project, catalog_listed=False))
    assert "none（預設）" in runner.review_policy(project=project)
    assert "審核政策：all（" in runner.review_policy("all", project) and "還有 0 筆" in runner.review_policy(project=project)
    runner.clean(project)


def test_build_does_not_release(stores, monkeypatch, capsys):
    """build 發佈並做加工版本，但不 release，印出 release 的命令。還沒有 release 時 query 印出命令、回傳 1。release 不給版本時用最新發佈的。"""
    from kmp_platform import artifact
    report = [{"name": "report", "type": "files", "composer": "core.platform.report"}]  # 由平台產生的部件，不用文件
    monkeypatch.setattr(runner, "PLUGINS", ["extract_pptx"])
    monkeypatch.setattr(runner, "missing_services", lambda paths: [])
    monkeypatch.setattr(runner, "artifacts", lambda project: {f"{project}/{n}": report for n in ("first", "second")})
    project = uniq("run")
    one, two = f"{project}/first", f"{project}/second"
    try:
        assert runner.cli_build([], project=project, profile={}) == 0
        first = artifact.parts(one, published=True)["version"]
        assert f"run.py release {one} {first}" in capsys.readouterr().out and artifact.parts(one) is None
        assert runner.release(one) == first
        assert runner.cli_query(project) == 1
        out = capsys.readouterr().out
        assert f"run.py release {two}" in out and one not in out  # 只列還沒有 release 的
        with monkeypatch.context() as m:  # 做加工版本時失敗：內容版本已發佈，rebuild 只重做這一步
            m.setattr(artifact.formats, "write", lambda *a, **k: 1 / 0)
            m.setattr(artifact, "BUILD_CODE", "test")
            assert runner.cli_build([], project=project, profile={}) == runner.cli_rebuild(project) == 1
        assert "run.py rebuild" in capsys.readouterr().out and artifact.parts(one)["version"] == first
        assert runner.cli_rebuild(project) == 0
        second = artifact.parts(one, published=True)["version"]
        assert second.split("-b")[0] != first.split("-b")[0] and f"run.py release {one} {second}" in capsys.readouterr().out
        assert (runner.release(one), runner.release(one, first)) == (second, first) and artifact.parts(one)["version"] == first  # 退回舊版
        for bad in ((f"{project}/missing",), (one, "2000-01-01.1")):
            with pytest.raises(ValueError, match="沒有"):
                runner.release(*bad)
    finally:
        for name in (one, two):
            artifact.drop(name)
        runner.clean(project)


def test_build_takes_markdown_into_the_knowledge_artifact(stores, tmp_path, monkeypatch):
    """run.py 裝了 core.extract.text：上傳合成的 md，<project>/knowledge 的主題頁有它的內容（model 是假的）。"""
    import json
    import re
    from kmp_platform import mcp_server
    from .test_extract_text import facts_answer

    def fake(project, model, messages, *, allowed, cache=True, **options):
        p = messages[0]["content"][0]["text"]
        if '"assign"' in p:
            answer = {"assign": [{"unit": u, "topic": "t1"} for u in re.findall(r"^(u\d+) ", p, re.M)]}
        elif '"topics"' in p:
            answer = {"topics": [{"label": "冷卻水保養", "note": "流量與濾網"}]}
        elif '"insights"' in p:
            answer = {"insights": [{"kind": "point", "statement": t, "refs": [c]} for c, t in re.findall(r"^(f\d+) 〔[^〕]*〕 (.*)$", p, re.M)],
                      "dropped": []}
        elif '"summary"' in p:
            answer = {"summary": "冷卻水的保養。"}
        else:
            return facts_answer(p), model
        return json.dumps(answer, ensure_ascii=False), model
    monkeypatch.setattr(gateway, "call", fake)
    monkeypatch.setattr(pipeline, "_plugins", {})  # 不要 stores 裝的測試用 Extract
    assert "extract_text" in runner.PLUGINS
    md = tmp_path / "保養.md"
    md.write_text("# 冷卻水\n\n## 流量\n\n流量低於每分鐘 12 公升時關閉電源。\n\n## 濾網\n\n濾網每 3 個月更換一次。\n", encoding="utf-8")
    project = uniq("run")
    try:
        res = runner.build([md], project=project)
        assert not res["failed"] and [r["status"] for r in res["report"]] == ["complete"]
        runner.release(f"{project}/knowledge")
        (item,) = mcp_server.read(f"{project}/knowledge", "topics/topic/冷卻水保養.md", part="okf_bundle")["items"]
        page = item["content"]["text"]
        assert "濾網每 3 個月更換一次。" in page and "第 1 行起" in page
        print("MCP locators", item["locators"])
        assert item["locators"] and all(l.get("label", "").endswith("行起") for l in item["locators"])  # MCP 原樣帶出 label
        steps = asyncio.run(runner.tour(project, show=lambda _: None))  # query：每一步都有結果
        assert [t for t, _, _ in steps] == ["list", "read", "list", "read", "traverse", "search", "follow"]
        assert all(out.get("items") for t, _, out in steps if t != "search") and all("error" not in out for *_, out in steps)
    finally:
        runner.clean(project)


def test_build_takes_an_image(stores, tmp_path, monkeypatch):
    """run.py 裝了 core.extract.image：上傳合成的 png，每頁有 container、page_image、picture。OCR 是替身，讀到的文字進入這一頁。"""
    import io
    from PIL import Image
    assert "extract_image" in runner.PLUGINS
    monkeypatch.setattr(runner, "PLUGINS", ["extract_image", "extract_ocr"])
    monkeypatch.setattr(pipeline, "_plugins", {})  # 不要 stores 裝的測試用 Extract
    monkeypatch.setattr(runner, "artifacts", lambda project: {})
    sent = []
    monkeypatch.setattr(gateway, "ocr", lambda project, engine, image, media_type, **kw: sent.append(image) or
                        [{"text": "良率 92.5%", "bbox": [0.1, 0.1, 0.9, 0.3], "confidence": 0.99}])
    buf = io.BytesIO()
    Image.new("RGB", (300, 200), "white").save(buf, "PNG")
    (tmp_path / "擷圖.png").write_bytes(buf.getvalue())
    project = uniq("run")
    try:
        res = runner.build([tmp_path / "擷圖.png"], project=project, profile={})
        assert not res["failed"] and [r["status"] for r in res["report"]] == ["complete"]
        recs = storage.records(control.data_project(project)["key"], "extract")
        kinds = sorted(r["type"] for r in recs)
        assert kinds == ["core/node.container@0", "core/node.ocr@0", "core/node.page_image@0", "core/node.picture@0"]
        assert len(sent) == 1  # 整張的 page_image 不送 OCR，內容由 picture 涵蓋
        assert {l["label"] for r in recs for l in r["lineage"]["locators"]} == {"影像"}
    finally:
        runner.clean(project)


def test_build_says_which_service_is_missing(tmp_path, monkeypatch, capsys):
    """沒有設定 OCR 或模型閘道時，build 先停下，說明哪個服務沒有設定、影響哪些檔。不上傳，不產生沒有知識的成品。"""
    import io
    from PIL import Image
    for name in ("KMP_OCR_URL", "KMP_GATEWAY_URL", "KMP_GATEWAY_KEY"):
        monkeypatch.delenv(name, raising=False)
    buf = io.BytesIO()
    Image.new("RGB", (40, 40)).save(buf, "PNG")
    files = {"a.png": buf.getvalue(), "plain.md": b"# t\n\ntext\n", "pic.md": b"![x](data:image/png;base64,AAAA)\n", "a.txt": b"text"}
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
    deck = shutil.copy(SAMPLES / "sample-04.pptx", tmp_path / "deck.pptx")
    paths = [tmp_path / n for n in files] + [deck]
    missing = runner.missing_services(paths)
    assert len(missing) == 2
    ocr = next(m for m in missing if "KMP_OCR_URL" in m)
    assert "a.png" in ocr and "pic.md" in ocr and "deck.pptx" in ocr and "plain.md" not in ocr and "a.txt" not in ocr
    assert any("KMP_GATEWAY_URL" in m for m in missing)
    monkeypatch.setattr(runner, "build", lambda *a, **k: pytest.fail("不該上傳"))
    assert runner.cli_build(paths) == 1
    out = capsys.readouterr().out
    assert "KMP_OCR_URL" in out and "KMP_GATEWAY_URL" in out
    monkeypatch.setenv("KMP_OCR_URL", "http://ocr.invalid")
    monkeypatch.setenv("KMP_GATEWAY_URL", "http://gateway.invalid")
    monkeypatch.setenv("KMP_GATEWAY_KEY", "k")
    assert runner.missing_services(paths) == []
    monkeypatch.delenv("KMP_OCR_URL")
    assert runner.missing_services([tmp_path / "plain.md", tmp_path / "a.txt"]) == []  # 用不到 OCR 的檔不需要它


def test_default_pipeline_turns_images_into_knowledge(stores, tmp_path, monkeypatch):
    """預設的 PLUGINS 讀影像：螢幕擷圖與圖表進入 knowledge，出處的 label 是「影像」。
    裝飾圖只分類、不描述。極小的圖不送 OCR 也不送 VLM。既有的 pptx 與 pdf 樣本照樣跑完。OCR、VLM、版面解析都是替身。"""
    import base64
    import io
    import json
    import re
    from PIL import Image, ImageDraw
    from kmp_platform import mcp_server
    from .test_extract_text import facts_answer

    colors = {"screen": (235, 235, 235), "chart": (255, 255, 250), "logo": (200, 0, 0), "tiny": (0, 0, 200)}
    ocr_text = {"screen": "良率 92.5%", "chart": "1月 45"}

    def which(data: bytes) -> str:
        px = Image.open(io.BytesIO(data)).convert("RGB").getpixel((2, 2))
        return next((k for k, c in colors.items() if c == px), "other")

    calls = []

    def call(project, model, messages, *, allowed, cache=True, **options):
        p = messages[0]["content"][0]["text"]
        url = next((c["image_url"]["url"] for c in messages[0]["content"] if c["type"] == "image_url"), None)
        seen = which(base64.b64decode(url.split(",", 1)[1])) if url else None
        calls.append((seen, p))
        if '{"type": "類型名稱"}' in p:
            answer = {"screen": "screen", "chart": "chart", "logo": "logo"}.get(seen, "photo")
            return json.dumps({"type": answer}), model
        if url:  # 圖片描述：照抄 OCR 讀到的字
            return {"screen": "畫面名稱：良率監控。良率 92.5%", "chart": "良率趨勢：1月 45"}.get(seen, "一張照片"), model
        if '"assign"' in p:
            answer = {"assign": [{"unit": u, "topic": "t1"} for u in re.findall(r"^(u\d+) ", p, re.M)]}
        elif '"topics"' in p:
            answer = {"topics": [{"label": "良率監控", "note": "擷圖與圖表"}]}
        elif '"insights"' in p:
            answer = {"insights": [{"kind": "point", "statement": t, "refs": [c]} for c, t in re.findall(r"^(f\d+) 〔[^〕]*〕 (.*)$", p, re.M)],
                      "dropped": []}
        elif '"summary"' in p:
            answer = {"summary": "良率監控。"}
        else:
            return facts_answer(p), model
        return json.dumps(answer, ensure_ascii=False), model

    ocr_sent = []

    def ocr(project, engine, image, media_type, **kw):
        ocr_sent.append(which(image))
        return [{"text": t, "bbox": [0.1, 0.1, 0.9, 0.3], "confidence": 0.99} for t in [ocr_text.get(which(image))] if t]
    page = {"width": 595.3, "height": 841.9, "ocr": False,
            "items": [{"ref": "#/texts/0", "label": "text", "bbox": [0.1, 0.1, 0.9, 0.2], "text": "量測摘要"},
                      {"ref": "#/pictures/0", "label": "picture", "bbox": [0.3, 0.3, 0.7, 0.6]}]}
    monkeypatch.setattr(gateway, "call", call)
    monkeypatch.setattr(gateway, "ocr", ocr)
    monkeypatch.setattr(gateway, "table", lambda *a, **k: [])
    monkeypatch.setattr(gateway, "document", lambda *a, **k: page)
    monkeypatch.setattr(pipeline, "_plugins", {})  # 不要 stores 裝的測試用 Extract
    for name in ("extract_ocr", "extract_figure_type", "extract_figure", "extract_table_image", "extract_image"):
        assert name in runner.PLUGINS

    def png(name, size, color, draw=None):
        im = Image.new("RGB", size, color)
        if draw:
            draw(ImageDraw.Draw(im))
        im.save(tmp_path / name, "PNG")
        return tmp_path / name
    files = [png("擷圖.png", (800, 500), colors["screen"], lambda d: d.rectangle((40, 40, 300, 80), fill="black")),
             png("圖表.png", (600, 400), colors["chart"], lambda d: d.rectangle((100, 100, 140, 380), fill="blue")),
             png("標誌.png", (64, 64), colors["logo"]), png("極小.png", (10, 10), colors["tiny"]),
             shutil.copy(SAMPLES / "sample-04.pptx", tmp_path / "deck.pptx"), shutil.copy(SAMPLES / "sample-pdf-01.pdf", tmp_path / "doc.pdf")]
    project = uniq("run")
    try:
        res = runner.build(files, project=project)
        status = {r["filename"]: r["status"] for r in res["report"]}
        assert not res["failed"], res["failed"]
        assert status == {"擷圖.png": "complete", "圖表.png": "complete", "標誌.png": "complete", "極小.png": "complete",
                          "deck.pptx": "complete", "doc.pdf": "complete"}, status
        assert [p for seen, p in calls if seen == "logo"] and all('{"type": "類型名稱"}' in p for seen, p in calls if seen == "logo")  # 只分類
        assert "tiny" not in ocr_sent and not [1 for seen, _ in calls if seen == "tiny"]  # 極小的圖不送出
        runner.release(f"{project}/knowledge")
        (item,) = mcp_server.read(f"{project}/knowledge", "topics/topic/良率監控.md", part="okf_bundle")["items"]
        text = item["content"]["text"]
        assert "良率 92.5%" in text and "1月 45" in text and "影像" in text
        assert {l.get("label") for l in item["locators"]} >= {"影像"}
    finally:
        runner.clean(project)


def test_image_plugins_can_be_turned_off_except_ocr():
    """README 寫的關法：圖片分類、圖片描述、貼圖表格可以在 profile 設 enabled: False。OCR 不是選用部件，profile 不能關，要從 PLUGINS 拿掉。"""
    from kmp_platform import profile
    from .test_plugins import plugin
    for name in ("extract_figure_type", "extract_figure", "extract_table_image"):
        manifest, _, defaults = plugin(name)
        profile.validate(manifest, defaults, {"enabled": False})
        assert profile.effective({manifest["name"]: {"enabled": False}}, manifest, defaults)[1] is False  # plan 略過關掉的 plugin
    manifest, _, defaults = plugin("extract_ocr")
    with pytest.raises(ValueError, match="不是選用部件"):
        profile.validate(manifest, defaults, {"enabled": False})


def test_default_plugins_accept_the_seventeen_formats(tmp_path):
    """spec pipeline-input-formats：build 接受 17 種副檔名（第 8 階段加 ppt、xls、svg，D289 加只限 AAS 的 json）。formats 由已裝的 Extract plugin 的 manifest 決定。
    svg 轉出的影像、ppt 內的圖片要經過 OCR：needs_ocr 回傳 True。"""
    manifests = [pipeline.load_package(runner.REPO / "plugins" / name)[0] for name in runner.PLUGINS]
    formats = {f for m in manifests if m["stage"] == "extract" for f in m.get("formats", [])}
    assert formats == {"ppt", "pptx", "pdf", "xls", "xlsx", "xlsm", "csv", "txt", "md", "json", "jpeg", "jpg", "png", "tif", "tiff", "svg", "webp"}
    for name, expected in (("a.svg", True), ("a.SVG", True), ("a.ppt", True), ("a.xls", False), ("a.csv", False), ("a.json", False)):
        (tmp_path / name).write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 64)
        assert runner.needs_ocr(tmp_path / name) is expected, name
