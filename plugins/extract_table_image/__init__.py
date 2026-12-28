"""Extract 貼圖的表格：被分類為表格的圖片交給表格辨識引擎，一張表一筆 core/node.table（origin: ocr）[D143]。

結構由 TableFormer 判定、文字由 OCR 讀出、格線與底色由服務端從影像取得，不經生成式 model。底色經 kmp.tables.keep_fills，
與原生表格用同一條規則。核對：圖片的 OCR 文字行中落在表格範圍內的，都要出現在表格裡。
服務對單張圖回 4xx（429 除外）時只略過這張圖，留 warning table_failed，其他圖照常 [D262]。這張圖的 OCR 與描述由別的 plugin 產出，不受影響。
連不上、逾時、429、5xx 由 gateway 轉成 ServiceUnavailable 丟出：處理單位之後重試。
"""
import re
from urllib.error import HTTPError

from kmp import tables
from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult

IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp", "image/tiff"}
squash = lambda text: re.sub(r"\s+", "", text)


def _kind(node) -> str:
    return node["type"].split(".")[1].split("@")[0]


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out, checks, used = [], [], set()
    of = lambda kind: {n["payload"]["target"]: n for n in inputs if _kind(n) == kind}
    ocr_of, type_of = of("ocr"), of("figure_type")
    for pic in (n for n in inputs if _kind(n) == "picture"):
        p, typed = pic["payload"], type_of.get(pic["id"])
        if not typed or typed["payload"]["figure_type"] not in cfg["types"] or not p.get("asset") or p.get("media_type") not in IMAGE_TYPES:
            continue
        data = ctx.blob.read(p["asset"])
        try:
            found = ctx.ocr.table(cfg["engine"], data, p["media_type"])
        except HTTPError as exc:
            if not 400 <= exc.code < 500 or exc.code == 429:
                raise
            checks.append(Check("warning", "table_failed", pic["id"], f"OCR 服務拒絕辨識這張圖的表格（HTTP {exc.code}）"))
            continue
        if not found:  # 圖片的描述與 OCR 仍在；送審
            checks.append(Check("warning", "table_not_read", pic["id"]))
            continue
        ocr = ocr_of.get(pic["id"])
        used.update(n["id"] for n in (pic, ocr, typed) if n)
        region = pic["lineage"]["locators"][0].get("region")  # 圖片在頁面上的位置；表格的範圍換算到頁面座標
        vis = {k: p[k] for k in ("visibility", "retained_as") if k in p}
        for t in found:
            cells = [{"row": c["row"], "col": c["col"], "text": c["text"]} | {k: c[k] for k in ("rowspan", "colspan") if c.get(k, 1) > 1}
                     for c in t["cells"]]
            head = t["header_rows"] or tables.header_rows(t["rows"], cells)  # 引擎沒標出表頭時用原生表格的規則
            tables.keep_fills({(c["row"], c["col"]): c["fill"] for c in t["cells"] if c.get("fill")}, cells, head)
            table = tables.finish(t["rows"], t["cols"], cells, head)
            x0, y0, x1, y1 = t["bbox"]
            # ponytail: 只比對去掉空白後的子字串；OCR 兩次讀法不同（例如 ± 讀成 +）會誤報，只是 warning，送審時由人看
            inside = [l for l in (ocr["payload"]["lines"] if ocr else []) if l["confidence"] >= cfg["min_confidence"]
                      and x0 <= (l["bbox"][0] + l["bbox"][2]) / 2 <= x1 and y0 <= (l["bbox"][1] + l["bbox"][3]) / 2 <= y1]
            if any(squash(l["text"]) not in squash("".join(c["text"] for c in cells)) for l in inside):
                checks.append(Check("warning", "table_ocr_not_covered", pic["id"]))
            on_page = lambda x, y: [round(region[0] + (region[2] - region[0]) * x, 4), round(region[1] + (region[3] - region[1]) * y, 4)]
            within = {"within": {"region": on_page(x0, y0) + on_page(x1, y1)}} if region else {}
            out.append(Draft("core/node.table@0", {"origin": "ocr", **vis, **table},
                             [{"id": pic["id"], "rev": pic["version"]["rev"]} | within] + [{"id": n["id"], "rev": n["version"]["rev"]} for n in (ocr, typed) if n]))
    return StageResult(outputs=out, checks=checks, dropped=[Dropped(n["id"], "沒有辨識出表格的圖片，或它的 OCR 與類型") for n in inputs if n["id"] not in used])
