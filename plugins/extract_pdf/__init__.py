"""Extract PDF：讀來源 PDF，產出與 pptx 相同的共用層紀錄，不輸出格式專屬 type [D153]。

- 頁面影像與圖片：本機以 pypdfium2 轉圖；圖片（含圖表、公式）依位置從較高解析度的轉圖裁出，存讀者看到的樣子。
- 版面：每頁切成單頁 PDF，經 ctx.ocr.document（OCR 服務的 /document，docling）取得依閱讀順序的元素。
  沒有看得到的文字層的頁由服務以 OCR 讀出（origin: ocr）；文字層裡讀者看不到的字由服務標出，這裡不產出 [D128]。
- 位置只寫在 locator：頁碼、kind: page、範圍框、閱讀順序、anchor（docling 的 ref，例如 #/texts/12），有框線的表格另帶 grid。
- 表格與貼圖表格（extract_table_image）同一套處理：kmp.tables.keep_fills、finish。跨頁的表格每頁一筆。
- 超過 100 MB 的檔在開檔前拒收 too_large，和其他格式相同（kmp.safety.check_size）[D262]。頁數沒有上限。
- 開不了的檔以固定代碼拒收（design 4.9）：有開啟密碼是 encrypted（pdf_password），不支援的安全處理是 encrypted
  （pdf_security_unsupported），其他是 corrupt_file。只有權限密碼的檔照常處理，留 info pdf_permissions_only。
"""
import io
import re
import threading
from urllib.error import URLError

import pypdfium2 as pdfium
import pypdfium2.raw as raw

from kmp import safety, tables
from kmp.contract import Record
from kmp.plugin import Check, Draft, StageContext, StageResult

ROLES = {"title": "title", "section_header": "heading", "list_item": "list_item", "caption": "caption", "footnote": "footnote",
         "page_header": "header", "page_footer": "footer"}  # 其餘有文字的元素當作內文
PICTURES = {"picture", "chart", "formula"}  # 公式的文字層多半是零散的符號，裁成圖交給圖片描述
PLAIN_ANNOTS = {raw.FPDF_ANNOT_LINK, raw.FPDF_ANNOT_WIDGET, raw.FPDF_ANNOT_POPUP}  # 不算註解：連結、表單欄位、註解的彈出框
ID = re.compile(rb"/ID\s*\[\s*<[0-9A-Fa-f]*>\s*<[0-9A-Fa-f]*>\s*\]")
PDFIUM = threading.Lock()  # pdfium 不是 thread-safe：同一 project 的多份 PDF 會在平台的執行緒池裡同時處理，碰 pdfium 的地方都持這把鎖


def one_page(pdf, i: int) -> bytes:
    """第 i 頁存成單頁 PDF。pypdfium2 每次存檔都寫入隨機的 /ID：歸零（長度不變），同一頁的位元組才穩定、gateway 的快取才命中。"""
    one, buf = pdfium.PdfDocument.new(), io.BytesIO()
    one.import_pages(pdf, [i])
    one.save(buf)
    one.close()
    return ID.sub(lambda m: re.sub(rb"[0-9A-Fa-f]", b"0", m.group()), buf.getvalue())


def annotated(page) -> bool:
    """頁面上有連結與表單欄位以外的註解。"""
    for k in range(raw.FPDFPage_GetAnnotCount(page.raw)):
        annot = raw.FPDFPage_GetAnnot(page.raw, k)
        kind = raw.FPDFAnnot_GetSubtype(annot)
        raw.FPDFPage_CloseAnnot(annot)
        if kind not in PLAIN_ANNOTS:
            return True
    return False


def ordered(items: list[dict]) -> list[dict]:
    """docling 的閱讀順序，唯一的修正：連續的清單項目依上下位置重排（docling 把第二層項目排在整個清單的第一層之後）。"""
    out, run = [], []
    overlap = lambda a, b: a["bbox"][0] < b["bbox"][2] and b["bbox"][0] < a["bbox"][2]
    for e in items + [{"label": None}]:
        if e["label"] == "list_item":
            run.append(e)
            continue
        # ponytail: 只在整段清單都在同一欄（左右範圍重疊）時重排；跨欄的清單維持 docling 的順序
        out += sorted(run, key=lambda x: x["bbox"][1]) if all(overlap(run[0], x) for x in run) else run
        run = []
        out.append(e)
    return out[:-1]


def open_pdf(data: bytes):
    """先檢查大小再開檔。函式庫的例外改成只含代碼的 Rejected：訊息不帶函式庫的文字。"""
    safety.check_size(data)
    try:
        return pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        err = exc.err_code
    if err in (raw.FPDF_ERR_PASSWORD, raw.FPDF_ERR_SECURITY):
        safety.reject("encrypted", "檔案有密碼保護。請移除密碼後重新上傳。",
                      "pdf_password" if err == raw.FPDF_ERR_PASSWORD else "pdf_security_unsupported")
    safety.reject("corrupt_file", "PDF 打不開。請確認檔案完整，或重新匯出後上傳。")


def png(image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, "PNG")
    return buf.getvalue()


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out, checks = [], []
    for src in (n for n in inputs if n["type"].startswith("core/source")):  # 框架只交給這裡 PDF（manifest 的 formats）
        with PDFIUM:  # 開檔與切頁
            pdf = open_pdf(ctx.blob.read(src["id"]))
            if raw.FPDF_GetSecurityHandlerRevision(pdf.raw) != -1:  # 有 /Encrypt，不給密碼就能開：只有權限密碼
                checks.append(Check("info", "pdf_permissions_only", src["id"], "只有權限密碼，沒有開啟密碼：照常處理"))
            data = [one_page(pdf, i) for i in range(len(pdf))]
        note = lambda level, code, page, detail="": checks.append(Check(level, code, src["id"], f"第 {page} 頁" + (f"：{detail}" if detail else "")))

        def parse(data):  # 一頁失敗不影響其他頁；未宣告引擎等設定錯誤照常丟出
            try:
                return ctx.ocr.document(cfg["engine"], data, "application/pdf")
            except (URLError, TimeoutError, ConnectionError) as exc:
                return f"{type(exc).__name__}: {exc}"[:200]
        pages = ctx.map(parse, data)  # 送服務的部分不持鎖

        with PDFIUM:  # 轉圖、裁圖、讀註解
            for i, res in enumerate(pages):
                page, n = pdf[i], i + 1
                w, h = page.get_size()
                at = lambda **x: [{"id": src["id"], "rev": src["version"]["rev"], "locator": {"page": n, "kind": "page"} | x}]
                shot = page.render(scale=cfg["scale"]).to_pil().convert("RGB")
                out.append(Draft("core/node.container@0", {"origin": "native", "visibility": "visible", "kind": "page",
                                                           "width": round(w, 2), "height": round(h, 2)}, at(order=0)))
                out.append(Draft("core/node.page_image@0", {"origin": "native", "visibility": "visible", "asset": ctx.blob.put(png(shot), "image/png"),
                                                            "media_type": "image/png", "width": shot.width, "height": shot.height}, at()))
                if annotated(page):
                    note("warning", "unsupported_comment", n)
                if isinstance(res, str):  # 頁面影像仍在：OCR 與整頁解讀看得到這一頁
                    note("warning", "pdf_page_not_parsed", n, res)
                    continue
                origin, hidden, big = "ocr" if res["ocr"] else "native", 0, None
                items = ordered(res["items"])
                low = min((e["depth"] for e in items if e["label"] == "list_item" and "depth" in e), default=0)
                for order, e in enumerate(items, 1):
                    loc = {"region": e["bbox"], "order": order, "anchor": e["ref"]}
                    base = {"origin": origin, "visibility": "visible"}
                    if e["label"] == "table":
                        if not e.get("cells"):
                            continue
                        cells = [{"row": c["row"], "col": c["col"], "text": c["text"]} | {k: c[k] for k in ("rowspan", "colspan") if c.get(k, 1) > 1}
                                 for c in e["cells"]]
                        head = e["header_rows"] or tables.header_rows(e["rows"], cells)
                        tables.keep_fills({(c["row"], c["col"]): c["fill"] for c in e["cells"] if c.get("fill")}, cells, head)
                        out.append(Draft("core/node.table@0", base | tables.finish(e["rows"], e["cols"], cells, head),
                                         at(**loc, **({"grid": e["grid"]} if "grid" in e else {}))))
                    elif e["label"] in PICTURES:
                        big = big or page.render(scale=cfg["picture_scale"]).to_pil().convert("RGB")
                        box = [min(max(v, 0.0), 1.0) * s for v, s in zip(e["bbox"], [big.width, big.height] * 2)]
                        if box[2] - box[0] < 1 or box[3] - box[1] < 1:
                            continue
                        crop = big.crop(tuple(round(v) for v in box))
                        out.append(Draft("core/node.picture@0", {"origin": "native", "visibility": "visible", "asset": ctx.blob.put(png(crop), "image/png"),
                                                                 "media_type": "image/png", "name": e["label"]}, at(**loc)))
                    elif e.get("text", "").strip():
                        if e.get("visible") is False:
                            hidden += 1
                            continue
                        role = ROLES.get(e["label"], "body")
                        level = e.get("level") if role == "heading" else e["depth"] - low + 1 if role == "list_item" and "depth" in e else None
                        out.append(Draft("core/node.text@0", base | {"text": e["text"], "role": role} | ({"level": level} if level else {}), at(**loc)))
                if hidden:
                    note("info", "excluded_invisible", n, f"{hidden} 段")
            pdf.close()
    return StageResult(outputs=out, checks=checks)
