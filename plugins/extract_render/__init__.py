"""Extract 頁面轉圖：LibreOffice 把簡報轉成 PDF，再逐頁轉成影像，供 OCR 與整頁解讀使用 [D119]。

LibreOffice 由 kmp.office 在加固設定下呼叫（design 10.3）：新的 profile、headless、關閉 macro、不載入外部連結、逾時時終止整個程序群組。
ppt 先轉成 pptx（design 4.8），頁碼和 core.extract.pptx 一致。檔頭是 zip 的 ppt 直接當成 pptx。
LibreOffice 的版面與 PowerPoint 會有差異，缺字型時更明顯；影像只用來判斷關係，不用來取文字。
when_needed：先看檔案，只輸出需要影像的頁，一頁都沒有時不啟動 LibreOffice [D290]。
text_boxes：每個字在頁面上的位置，存成 asset。pptx 不記錄字的位置，轉出的 PDF 才有。標記解讀用它算出圈到哪幾個字，不必問 model。
沒有 LibreOffice 或轉檔失敗時，pptx 不轉圖，留 warning render_unavailable，其他 plugin 照常讀這個檔。ppt 沒有 LibreOffice 就讀不到內容，照舊拒收。
"""
import io
import json

import pypdfium2 as pdfium
from pptx import Presentation
from pptx.oxml.ns import qn

from kmp import office, safety
from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult

SMALL = 0.01  # 圖片佔頁面的比例低於這個值時可能是標記，和 core.extract.marks 的 max_picture_area 相同
# 隱藏的投影片也要輸出，頁碼才會和解析的結果一致
PDF = 'pdf:impress_pdf_Export:{"ExportHiddenSlides":{"type":"boolean","value":"true"}}'


def wanted(slide, size: float) -> bool:
    """這一頁有沒有程式只看檔案讀不懂的東西：沒有文字的圖形、沒接上兩端的線、小圖片、SmartArt 這類物件、用主題色填的儲存格、只有一個符號的文字方塊。"""
    def one(el) -> bool:
        if el.tag == qn("p:cxnSp"):
            return el.find(f".//{qn('a:stCxn')}") is None or el.find(f".//{qn('a:endCxn')}") is None
        if el.tag == qn("p:graphicFrame"):
            if el.find(f".//{qn('a:tbl')}") is not None:
                return any(tc.find(f"{qn('a:solidFill')}/{qn('a:schemeClr')}") is not None for tc in el.iter(qn("a:tcPr")))
            return not (el.xpath("./a:graphic/a:graphicData/@uri") or [""])[0].endswith("/chart")
        if el.tag not in (qn("p:sp"), qn("p:pic")) or el.find(f".//{qn('p:nvPr')}/{qn('p:ph')}") is not None:
            return False
        ext = el.find(f"{qn('p:spPr')}/{qn('a:xfrm')}/{qn('a:ext')}")
        area = int(ext.get("cx")) * int(ext.get("cy")) / size if ext is not None else 0
        if el.tag == qn("p:pic"):
            return area < SMALL
        return len("".join(t.text or "" for t in el.iter(qn("a:t"))).strip()) < 2 and area < 0.9  # 0.9 以上是背景
    return any(one(el) for el in slide.shapes._spTree.iter(*map(qn, ("p:sp", "p:pic", "p:cxnSp", "p:graphicFrame"))))


def letters(page) -> bytes:
    """頁面上每個字與它的範圍，依 PDF 的順序：[[字, x0, y0, x1, y1], …]，座標是佔頁面的比例。"""
    (w, h), text = page.get_size(), page.get_textpage()
    out = []
    for i in range(text.count_chars()):
        ch = text.get_text_range(i, 1)
        if ch.strip():
            x0, y0, x1, y1 = text.get_charbox(i, loose=True)
            out.append([ch, *(round(v, 4) for v in (x0 / w, 1 - y1 / h, x1 / w, 1 - y0 / h))])
    return json.dumps(out, ensure_ascii=False).encode()


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out, checks, dropped = [], [], []
    for src in inputs:
        note = lambda level, code, detail, sid=src["id"]: checks.append(Check(level, code, sid, detail))
        original = ctx.blob.read(src["id"])
        data = office.legacy(original, "ppt", "pptx", timeout=cfg["timeout"], note=note)
        safety.check_office(data)
        try:
            prs = Presentation(io.BytesIO(data))
            hidden = [s._element.get("show") in ("0", "false") for s in prs.slides]
            need = [not cfg["when_needed"] or wanted(s, prs.slide_width * prs.slide_height) for s in prs.slides]
        except Exception:  # 函式庫的例外文字不進 check
            safety.reject("corrupt_file", "簡報打不開。請確認檔案完整，或以 PowerPoint 重新存檔後上傳。")
        if not any(need):
            checks.append(Check("info", "render_skipped", src["id"], "沒有需要看畫面的頁，沒有轉圖"))
            dropped.append(Dropped(src["id"], "沒有需要看畫面的頁"))
            continue
        try:
            pdf = pdfium.PdfDocument(office.convert(data, "pptx", PDF, timeout=cfg["timeout"], note=note if data is original else None))
        except safety.Rejected as exc:
            checks.append(Check("warning", "render_unavailable", src["id"], f"沒有轉圖（{exc.code}）。疊在文字上的圈、框、底線與勾選沒有讀到，其他內容不受影響。"))
            dropped.append(Dropped(src["id"], f"沒有轉圖：{exc.code}"))
            continue
        for page in range(len(pdf)):
            if page < len(need) and not need[page]:
                continue
            image, buf = pdf[page].render(scale=cfg["scale"]).to_pil(), io.BytesIO()
            image.save(buf, "PNG")
            vis = ({"visibility": "retained", "retained_as": "hidden_container"} if page < len(hidden) and hidden[page]
                   else {"visibility": "visible"})
            out.append(Draft("core/node.page_image@0", {"origin": "native", **vis, "asset": ctx.blob.put(buf.getvalue(), "image/png"),
                                                        "media_type": "image/png", "width": image.width, "height": image.height,
                                                        "text_boxes": ctx.blob.put(letters(pdf[page]), "application/json")},
                             [{"id": src["id"], "rev": src["version"]["rev"], "locator": {"page": page + 1, "kind": "slide"}}]))
        pdf.close()
    return StageResult(outputs=out, checks=checks, dropped=dropped)
