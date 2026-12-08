"""共用 type 的 payload JSON Schema：Extract 的 `core/node.*` 與 Densify 的原子事實（A1 第 2 節、5.5）。

框架在提交前以這些 schema 驗證 payload；plugin 開發者也可以直接拿來驗證自己的輸出。
這裡只有資料（dict），不依賴任何套件。欄位為 `@0`（alpha）：同一個 major 內只會加欄位。
"""
ORIGINS = ("native", "ocr", "model", "program")  # 內容的來源：直接取自來源檔案、OCR、model、由程式從其他 node 推導
RETAINED_AS = ("hidden_container", "notes", "comment", "revision", "hidden_range")  # 不在畫面上、但作者刻意保留
TEMPLATES = ("master", "layout", "placeholder")  # 每頁重複的範本內容的定義處；這種 node 一份文件只有一筆，support 列出每一頁 [D154]
ROLES = ("title", "heading", "body", "list_item", "caption", "footnote", "header", "footer", "note", "comment")
MARKS = ("sup", "sub", "strike", "bold", "italic", "underline", "color", "highlight", "link")
STRUCTURE_KINDS = ("flow", "group", "contain", "cell", "caption_of", "emphasis", "order", "section", "mark")
MARK_KINDS = ("check", "cross", "circle", "frame", "underline", "arrow", "highlight", "other")  # 疊在其他元素上的標記 [D140]
BASES = ("legend", "context")  # 標示的意義的依據 [D145]
CONTAINER_KINDS = ("page", "slide", "sheet", "document")
POSITION_KEYS = ("page", "bbox", "region", "shape_id", "locator")  # 位置只記在 locator，不得出現在 payload（A1 1.2）

_COLOR = {"type": "object", "required": ["name", "hex"], "properties": {"name": {"type": "string"}, "hex": {"type": "string"}}}
_SPANS = {"type": "array", "items": {"type": "object", "required": ["start", "end", "marks"], "properties": {
    "start": {"type": "integer", "minimum": 0}, "end": {"type": "integer", "minimum": 1},
    "marks": {"type": "array", "minItems": 1, "items": {"enum": list(MARKS)}},
    "color": _COLOR, "highlight": _COLOR, "link": {"type": "string"}}}}
_COMMON = {"origin": {"enum": list(ORIGINS)}, "visibility": {"enum": ["visible", "retained"]}, "retained_as": {"enum": list(RETAINED_AS)},
           "template": {"enum": list(TEMPLATES)}}
_STR, _INT = {"type": "string"}, {"type": "integer", "minimum": 0}


def _node(required: list[str], **properties) -> dict:
    return {"type": "object", "required": ["origin", *required], "properties": _COMMON | properties,
            "not": {"anyOf": [{"required": [k]} for k in POSITION_KEYS]},
            "if": {"required": ["visibility"], "properties": {"visibility": {"const": "retained"}}}, "then": {"required": ["retained_as"]}}


SCHEMAS: dict[str, dict] = {
    # ---- 共用內容 ----
    "core/node.text@0": _node(["text", "role"], text={"type": "string", "minLength": 1}, role={"enum": list(ROLES)},
                              level={"type": "integer", "minimum": 1}, spans=_SPANS),
    "core/node.table@0": _node(["rows", "cols", "header_rows", "cells", "text"], rows=_INT, cols=_INT, header_rows=_INT, text=_STR,
                               cells={"type": "array", "items": {"type": "object", "required": ["row", "col", "text"], "properties": {
                                   "row": _INT, "col": _INT, "rowspan": {"type": "integer", "minimum": 1}, "colspan": {"type": "integer", "minimum": 1},
                                   "text": _STR, "header": {"type": "boolean"}, "fill": _COLOR, "spans": _SPANS,
                                   "formula": _STR}}}),  # formula：試算表的公式；text 是它顯示的值
    "core/node.picture@0": _node([], asset=_STR, media_type=_STR, alt=_STR, name=_STR,  # asset：讀者看到的樣子（已套用裁切、旋轉、翻轉、遮蓋）
                                 cell={"type": "object", "required": ["row", "col"], "properties": {
                                     "row": _INT, "col": _INT, "row_header": _STR, "col_header": _STR, "source": _STR}}),
    "core/node.chart@0": _node(["text"], text=_STR, kind=_STR, title=_STR, axes={"type": "object"},
                               series={"type": "array", "items": {"type": "object", "required": ["points"], "properties": {
                                   "name": _STR, "points": {"type": "array", "items": {"type": "object"}}}}}),
    "core/node.container@0": _node(["kind"], kind={"enum": list(CONTAINER_KINDS)}, title=_STR, name=_STR,
                                   width={"type": "number"}, height={"type": "number"}),
    # ---- 共用解讀 ----
    "core/node.page_image@0": _node(["asset", "media_type", "width", "height"], asset=_STR, media_type=_STR, width=_INT, height=_INT),
    "core/node.ocr@0": _node(["target", "lines", "text"], target=_STR, target_type=_STR, text=_STR,
                             lines={"type": "array", "items": {"type": "object", "required": ["text", "bbox", "confidence"]}}),
    "core/node.figure_type@0": _node(["target", "figure_type"], target=_STR, figure_type=_STR),
    "core/node.figure@0": _node(["target", "text"], target=_STR, text={"type": "string", "minLength": 1}, figure_type=_STR,
                                unsupported={"type": "array", "items": _STR}),  # 描述裡在圖上找不到依據的數值與代碼 [D150]
    "core/node.structure@0": _node(["kind", "members"], kind={"enum": list(STRUCTURE_KINDS)}, note=_STR, container=_STR,
                                   members={"type": "array", "minItems": 1, "items": _STR},
                                   edges={"type": "array", "items": {"type": "object", "required": ["from", "to"]}},
                                   cells={"type": "array", "items": {"type": "object", "required": ["row", "col"]}},
                                   # kind 為 mark 時 [D140]：members 是 [標記…, 被標記的元素…]；target_text 是被標記的原文片段；
                                   # cell 是被標記的儲存格；對象是方格選項時另列 checked 與 unchecked
                                   mark={"enum": list(MARK_KINDS)}, target_text=_STR,
                                   cell={"type": "object", "required": ["row", "col"], "properties": {
                                       "row": _INT, "col": _INT, "row_header": _STR, "col_header": _STR}},
                                   checked={"type": "array", "items": _STR}, unchecked={"type": "array", "items": _STR},
                                   # kind 為 emphasis 時可以帶意義 [D145]：signal 是標示的方式（程式產生），basis 是依據
                                   # （legend：頁面上的說明文字，evidence 為它的原文；context：由上下文推得）
                                   meaning=_STR, signal=_STR, basis={"enum": list(BASES)}, evidence=_STR) | {"allOf": [
        {"if": {"required": ["meaning"]}, "then": {"required": ["basis"]}},
        {"if": {"required": ["basis"], "properties": {"basis": {"const": "legend"}}}, "then": {"required": ["evidence"]}}]},
    # ---- Densify ----
    # 原子事實 [D139]：一句可以單獨閱讀的陳述。topic 是它所屬的主題（通常是頁標題）；origin 為 model 或 program（表格逐列）
    "core/unit.fact@0": _node(["text"], text={"type": "string", "minLength": 1}, topic=_STR),
}
