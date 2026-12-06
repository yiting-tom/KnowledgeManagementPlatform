"""Extract OCR：每張圖片與每頁影像各一筆，先於視覺 model [D117]。

OCR 的結果自成一筆 record，與圖片描述並存，互不取代。原生文字（文字方塊、表格）不經過這裡。
"""
from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult

IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp", "image/tiff"}


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out, dropped, checks = [], [], []
    for n in inputs:
        p = n["payload"]
        if not p.get("asset") or p.get("media_type") not in IMAGE_TYPES:
            dropped.append(Dropped(n["id"], f"沒有可辨識的影像（{p.get('media_type')}）"))
            continue
        lines = ctx.ocr.read(cfg["engine"], ctx.blob.read(p["asset"]), p["media_type"])
        vis = {k: p[k] for k in ("visibility", "retained_as") if k in p}  # 沿用被辨識影像的可見性
        out.append(Draft("core/node.ocr@0", {"origin": "ocr", **vis, "target": n["id"], "target_type": n["type"].split(".")[1].split("@")[0],
                                             "lines": lines, "text": "\n".join(l["text"] for l in lines)},
                         [{"id": n["id"], "rev": n["version"]["rev"]}]))
        if any(l["confidence"] < cfg["min_confidence"] for l in lines):
            checks.append(Check("warning", "ocr_low_confidence", n["id"]))
    return StageResult(outputs=out, dropped=dropped, checks=checks)
