"""替換用的 Extract plugin（測試 9）：只讀 pptx 的原生文字與表格，每段、每列一個文字節點，locator 到頁。

屬於測試框架，只依賴 kmp-sdk 與 python-pptx。圖片內的資訊讀不到，品質不是它的目的。
"""
import io

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from kmp.contract import Record
from kmp.plugin import Draft, StageContext, StageResult


def _shapes(shapes):
    for s in shapes:
        if s.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _shapes(s.shapes)
        else:
            yield s


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out = []
    for src in inputs:
        support = lambda page: [{"id": src["id"], "rev": src["version"]["rev"], "locator": {"page": page}}]
        prs = Presentation(io.BytesIO(ctx.blob.read(src["id"])))
        for page, slide in enumerate(prs.slides, 1):
            for shape in _shapes(slide.shapes):
                if shape.has_text_frame:
                    for para in shape.text_frame.paragraphs:
                        if text := "".join(r.text for r in para.runs).strip():
                            out.append(Draft("core/node.text@0", {"origin": "native", "role": "body", "text": text}, support(page)))
                if getattr(shape, "has_table", False):
                    header, *rows = [[c.text.strip() for c in r.cells] for r in shape.table.rows]
                    for row in rows:  # 每列一個文字節點並帶表頭，使節點可單獨閱讀（不產出共用的 table：它要求完整的儲存格結構）
                        text = " | ".join(f"{h}: {c}" if h else c for h, c in zip(header, row))
                        out.append(Draft("core/node.text@0", {"origin": "native", "role": "body", "text": text}, support(page)))
    return StageResult(outputs=out)
