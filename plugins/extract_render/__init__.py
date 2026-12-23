"""Extract 頁面轉圖：LibreOffice 把簡報轉成 PDF，再逐頁轉成影像，供 OCR 與整頁解讀使用 [D119]。

LibreOffice 由 kmp.office 在加固設定下呼叫（design 10.3）：新的 profile、headless、關閉 macro、不載入外部連結、逾時時終止整個程序群組。
ppt 先轉成 pptx（design 4.8），頁碼和 core.extract.pptx 一致。檔頭是 zip 的 ppt 直接當成 pptx。
LibreOffice 的版面與 PowerPoint 會有差異，缺字型時更明顯；影像只用來判斷關係，不用來取文字。
"""
import io

import pypdfium2 as pdfium
from pptx import Presentation

from kmp import office, safety
from kmp.contract import Record
from kmp.plugin import Check, Draft, StageContext, StageResult

# 隱藏的投影片也要輸出，頁碼才會和解析的結果一致
PDF = 'pdf:impress_pdf_Export:{"ExportHiddenSlides":{"type":"boolean","value":"true"}}'


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out, checks = [], []
    for src in inputs:
        note = lambda level, code, detail, sid=src["id"]: checks.append(Check(level, code, sid, detail))
        original = ctx.blob.read(src["id"])
        data = office.legacy(original, "ppt", "pptx", timeout=cfg["timeout"], note=note)
        safety.check_office(data)
        try:
            hidden = [s._element.get("show") in ("0", "false") for s in Presentation(io.BytesIO(data)).slides]
        except Exception:  # 函式庫的例外文字不進 check
            safety.reject("corrupt_file", "簡報打不開。請確認檔案完整，或以 PowerPoint 重新存檔後上傳。")
        pdf = pdfium.PdfDocument(office.convert(data, "pptx", PDF, timeout=cfg["timeout"], note=note if data is original else None))
        for page in range(len(pdf)):
            image, buf = pdf[page].render(scale=cfg["scale"]).to_pil(), io.BytesIO()
            image.save(buf, "PNG")
            vis = ({"visibility": "retained", "retained_as": "hidden_container"} if page < len(hidden) and hidden[page]
                   else {"visibility": "visible"})
            out.append(Draft("core/node.page_image@0", {"origin": "native", **vis, "asset": ctx.blob.put(buf.getvalue(), "image/png"),
                                                        "media_type": "image/png", "width": image.width, "height": image.height},
                             [{"id": src["id"], "rev": src["version"]["rev"], "locator": {"page": page + 1, "kind": "slide"}}]))
        pdf.close()
    return StageResult(outputs=out, checks=checks)
