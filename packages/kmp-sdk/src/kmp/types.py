"""共用 type 的 payload JSON Schema：Extract 的 `core/node.*`、Densify 的原子事實、Cluster 的群組、Synthesize 的知識（A1 第 2 節、5.5）。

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
RELATION_KINDS = ("same", "related", "conflict", "supersede")  # D34
INSIGHT_KINDS = ("summary", "point", "conflict")  # 知識的種類 [D203]；趨勢不做
POSITION_KEYS = ("page", "bbox", "region", "shape_id", "locator")  # 位置只記在 locator，不得出現在 payload（A1 1.2）

_COLOR = {"type": "object", "required": ["name", "hex"], "properties": {"name": {"type": "string"}, "hex": {"type": "string"}}}
_SPANS = {"type": "array", "items": {"type": "object", "required": ["start", "end", "marks"], "properties": {
    "start": {"type": "integer", "minimum": 0}, "end": {"type": "integer", "minimum": 1},
    "marks": {"type": "array", "minItems": 1, "items": {"enum": list(MARKS)}},
    "color": _COLOR, "highlight": _COLOR, "link": {"type": "string"}}}}
_COMMON = {"origin": {"enum": list(ORIGINS)}, "visibility": {"enum": ["visible", "retained"]}, "retained_as": {"enum": list(RETAINED_AS)},
           "template": {"enum": list(TEMPLATES)}}
_STR, _INT = {"type": "string"}, {"type": "integer", "minimum": 0}
DERIVED = ("ocr", "figure", "chart_estimate")  # 事實與知識的取得方式（general-pipeline-formats design 7.4）
_DERIVED = {"type": "array", "minItems": 1, "uniqueItems": True, "items": {"enum": list(DERIVED)}}


def _node(required: list[str], **properties) -> dict:
    return {"type": "object", "required": ["origin", *required], "properties": _COMMON | properties,
            "not": {"anyOf": [{"required": [k]} for k in POSITION_KEYS]},
            "if": {"required": ["visibility"], "properties": {"visibility": {"const": "retained"}}}, "then": {"required": ["retained_as"]}}


SCHEMAS: dict[str, dict] = {
    # ---- 共用內容 ----
    "core/node.text@0": _node(["text", "role"], text={"type": "string", "minLength": 1}, role={"enum": list(ROLES)},
                              level={"type": "integer", "minimum": 1}, spans=_SPANS, fill=_COLOR),  # fill：這個方塊的底色和同組的其他方塊不同 [D290]
    "core/node.table@0": _node(["rows", "cols", "header_rows", "cells", "text"], rows=_INT, cols=_INT, header_rows=_INT, text=_STR,
                               cells={"type": "array", "items": {"type": "object", "required": ["row", "col", "text"], "properties": {
                                   "row": _INT, "col": _INT, "rowspan": {"type": "integer", "minimum": 1}, "colspan": {"type": "integer", "minimum": 1},
                                   "text": _STR, "header": {"type": "boolean"}, "fill": _COLOR, "spans": _SPANS,
                                   "formula": _STR,  # formula：試算表的公式；text 是它顯示的值
                                   # 試算表（xlsx）的 cell：value 是原始的值（數字、布林、文字），text 是顯示的寫法。
                                   # date 為 true 時 value 是 ISO 8601 的日期或時間。錯誤值與沒有快取值的 formula 的 value 是 null。
                                   # hidden：隱藏的列或欄（設定 hidden: include 時才輸出）
                                   "value": {"type": ["number", "boolean", "string", "null"]}, "date": {"type": "boolean"},
                                   "hidden": {"type": "boolean"}}}},
                               # 試算表的表（general-pipeline-formats design 5.4）：layout 是資料清單（list）或報表（report）。
                               # list 的資料列寫進 rdb，不逐列變成事實。total_rows：截斷時原檔的資料列數。
                               # hidden_rows：隱藏的列（表內的列號，從 0 起算），只在設定 hidden: include 時出現
                               layout={"enum": ["list", "report"]}, total_rows=_INT, hidden_rows={"type": "array", "items": _INT}),
    # asset：讀者看到的樣子（已套用裁切、旋轉、翻轉、遮蓋）。standalone：單獨上傳的影像檔，沒有周圍的文字（core.extract.image）
    "core/node.picture@0": _node([], asset=_STR, media_type=_STR, alt=_STR, name=_STR, standalone={"type": "boolean"},
                                 cell={"type": "object", "required": ["row", "col"], "properties": {
                                     "row": _INT, "col": _INT, "row_header": _STR, "col_header": _STR, "source": _STR}}),
    "core/node.chart@0": _node(["text"], text=_STR, kind=_STR, title=_STR, axes={"type": "object"},
                               series={"type": "array", "items": {"type": "object", "required": ["points"], "properties": {
                                   "name": _STR, "points": {"type": "array", "items": {"type": "object"}}}}}),
    "core/node.container@0": _node(["kind"], kind={"enum": list(CONTAINER_KINDS)}, title=_STR, name=_STR,
                                   width={"type": "number"}, height={"type": "number"}),
    # ---- 共用解讀 ----
    # standalone：整頁就是單獨上傳的影像檔，內容已由同一頁的 picture 涵蓋（core.extract.image）。OCR 與整頁解讀略過它
    "core/node.page_image@0": _node(["asset", "media_type", "width", "height"], asset=_STR, media_type=_STR, width=_INT, height=_INT,
                                    standalone={"type": "boolean"}, text_boxes=_STR),  # text_boxes：每個字的位置，asset 的名稱 [D290]
    "core/node.ocr@0": _node(["target", "lines", "text"], target=_STR, target_type=_STR, text=_STR,
                             lines={"type": "array", "items": {"type": "object", "required": ["text", "bbox", "confidence"]}}),
    "core/node.figure_type@0": _node(["target", "figure_type"], target=_STR, figure_type=_STR),
    "core/node.figure@0": _node(["target", "text"], target=_STR, text={"type": "string", "minLength": 1}, figure_type=_STR,
                                unsupported={"type": "array", "items": _STR}),  # 描述裡在圖上找不到依據的數值與代碼 [D150]
    "core/node.structure@0": _node(["kind", "members"], kind={"enum": list(STRUCTURE_KINDS)}, note=_STR, container=_STR, via=_STR,  # via：把兩者連起來的箭頭 [D290]
                                   members={"type": "array", "minItems": 1, "items": _STR},
                                   edges={"type": "array", "items": {"type": "object", "required": ["from", "to"]}},
                                   cells={"type": "array", "items": {"type": "object", "required": ["row", "col"]}},
                                   # kind 為 mark 時 [D140]：members 是 [標記…, 被標記的元素…]；target_text 是被標記的原文片段；
                                   # cell 是被標記的儲存格；對象是方格選項時另列 checked 與 unchecked
                                   mark={"enum": list(MARK_KINDS)}, target_text=_STR, color=_STR, shape=_STR, like=_STR,
                                   # color、shape：看得到的顏色與它在哪裡，例如「紅」與「圓點」「底色」。like：旁邊有同色圖形的另一段文字，像圖例 [D290]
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
    # derived：取得方式，選填（general-pipeline-formats design 7.4）。ocr（OCR 讀出的文字）、figure（圖片描述）、chart_estimate（描述中帶 ≈ 的數值）
    "core/unit.fact@0": _node(["text"], text={"type": "string", "minLength": 1}, topic=_STR, derived=_DERIVED),
    # ---- Cluster ----
    # 群組 [D144, D199, D200]：一筆多成員的 related 關係。members 是單元的 id（support 即成員），label 是主題名稱，project 內唯一。
    # related 可以只有一個成員：core.cluster.topics 的「其他內容」可能只剩一筆，不產出就不會發佈 [D258]。
    # same、conflict、supersede 之後用同一個形狀（至少兩個成員、不需要 label）。origin：model（這次執行問過 model）或 program（沿用上一次的群）
    "core/relation@1": _node(["kind", "members"], kind={"enum": list(RELATION_KINDS)}, members={"type": "array", "minItems": 1, "items": _STR},
                             label={"type": "string", "minLength": 1}, note=_STR) | {"allOf": [
        {"if": {"properties": {"kind": {"not": {"const": "related"}}}}, "then": {"properties": {"members": {"minItems": 2}}}}]},
    # ---- Synthesize ----
    # 一句知識 [D203]：summary（一群最多一筆）、point、conflict（只標出衝突，不判斷誰對）。topic 是所屬群的 label
    "core/knowledge.insight@0": _node(["kind", "statement", "topic"], kind={"enum": list(INSIGHT_KINDS)},
                                      statement={"type": "string", "minLength": 1}, topic={"type": "string", "minLength": 1}, note=_STR,
                                      derived=_DERIVED),  # 引用事實的 derived 的聯集，選填
}

# ---- 成品部件的紀錄（openspec/changes/define-artifact-formats design 2）----
# 與 SCHEMAS 分開：pipeline 提交時目前只驗 SCHEMAS（它們都要求 origin）；這裡的 schema 由 kmp_platform.formats 在寫入位置時驗證。
# 平台保留鍵 part、refs、key 的寫法仍待需求方確認（Q6、Q8），全部集中在下面三個常數與 _container。
PART_NAME = r"^[a-z][a-z0-9_]{0,23}$"  # 部件名、label、refs[].part（提案，Q17）
IDENT = r"^[a-z][a-z0-9_]{0,47}$"      # 表格部件的表名、欄名
_SEG = r"(?!\.\.?(?:/|$))[^/\x00-\x1f]+"  # 一段路徑：非空、不是 . 或 ..、不含控制字元
PATH = rf"^(?!index\.json$){_SEG}(?:/{_SEG})*$"  # 檔案目錄的相對路徑；index.json 保留給平台
_KEY = {"type": "string", "minLength": 1}
_RESERVED = {"part": _STR, "refs": {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": ["part", "key"],
    "properties": {"part": {"type": "string", "pattern": PART_NAME}, "key": _KEY}}}}


def _container(required: list[str], forbid: tuple = (), **properties) -> dict:
    return {"type": "object", "required": required, "properties": _RESERVED | properties,
            "not": {"anyOf": [{"required": [k]} for k in (*POSITION_KEYS, *forbid)]}}


CONTAINER_SCHEMAS: dict[str, dict] = {
    "core/chunk@0": _container(["text"], text=_STR, key=_KEY),
    "core/row@0": _container(["table", "values"], key=_KEY, table={"type": "string", "pattern": IDENT, "not": {"const": "items"}},
                             values={"type": "object", "propertyNames": {"pattern": IDENT, "not": {"const": "rid"}}},
                             # 欄的顯示名稱（原表頭）：鍵是 values 的欄名，值是給人看的名稱，describe 回傳它
                             labels={"type": "object", "propertyNames": {"pattern": IDENT}, "additionalProperties": {"type": "string", "maxLength": 256}}),
    "core/file@0": _container(["path", "media_type"], path={"type": "string", "maxLength": 512, "pattern": PATH}, media_type=_KEY,
                              text=_STR, asset={"type": "string", "pattern": "^assets/[0-9a-f]{64}$"})
                   | {"oneOf": [{"required": ["text"]}, {"required": ["asset"]}]},
    "core/graph.node@0": _container(["key", "kind"], key=_KEY, kind=_KEY, props={"type": "object"}),
    "core/graph.edge@0": _container(["from", "to", "kind"], forbid=("refs",), kind=_KEY, props={"type": "object"},
                                    **{"from": _KEY, "to": _KEY}),  # 邊本身就是部件內的引用，不帶 refs
}
