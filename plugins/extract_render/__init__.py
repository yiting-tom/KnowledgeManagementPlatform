"""Extract 頁面轉圖：LibreOffice 把簡報轉成 PDF，再逐頁轉成影像，供 OCR 與整頁解讀使用 [D119]。

用到隔離環境內的暫存空間與隨 plugin 交付的執行檔（LibreOffice），見 A1 5.2。
LibreOffice 的版面與 PowerPoint 會有差異，缺字型時更明顯；影像只用來判斷關係，不用來取文字。
"""
import io
import shutil
import subprocess
import tempfile
from pathlib import Path

import pypdfium2 as pdfium
from pptx import Presentation

from kmp.contract import Record
from kmp.plugin import Draft, StageContext, StageResult

# 隱藏的投影片也要輸出，頁碼才會和解析的結果一致
PDF = 'pdf:impress_pdf_Export:{"ExportHiddenSlides":{"type":"boolean","value":"true"}}'


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        raise RuntimeError("找不到 LibreOffice（soffice）；它屬於這個 plugin 的執行環境")
    out = []
    for src in inputs:
        with tempfile.TemporaryDirectory() as tmp:
            data = ctx.blob.read(src["id"])
            Path(tmp, "in.pptx").write_bytes(data)
            hidden = [s._element.get("show") in ("0", "false") for s in Presentation(io.BytesIO(data)).slides]
            subprocess.run([soffice, f"-env:UserInstallation=file://{tmp}/profile", "--headless", "--convert-to", PDF,
                            "--outdir", tmp, f"{tmp}/in.pptx"], check=True, capture_output=True, timeout=cfg["timeout"])
            pdf = pdfium.PdfDocument(f"{tmp}/in.pdf")
            for page in range(len(pdf)):
                image, buf = pdf[page].render(scale=cfg["scale"]).to_pil(), io.BytesIO()
                image.save(buf, "PNG")
                vis = ({"visibility": "retained", "retained_as": "hidden_container"} if page < len(hidden) and hidden[page]
                       else {"visibility": "visible"})
                out.append(Draft("core/node.page_image@0", {"origin": "native", **vis, "asset": ctx.blob.put(buf.getvalue(), "image/png"),
                                                            "media_type": "image/png", "width": image.width, "height": image.height},
                                 [{"id": src["id"], "rev": src["version"]["rev"], "locator": {"page": page + 1, "kind": "slide"}}]))
            pdf.close()
    return StageResult(outputs=out)
