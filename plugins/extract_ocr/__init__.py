"""Extract OCR：每張圖片與每頁影像各一筆，先於視覺 model [D117]。

OCR 的結果自成一筆 record，與圖片描述並存，互不取代。原生文字（文字方塊、表格）不經過這裡。
短邊小於 min_side 的圖不送出。單獨上傳的影像檔的 page_image（standalone: true）不送出：內容已由同一頁的 picture 涵蓋。服務對單張圖回 4xx（429 除外）時只略過這張圖，留 warning ocr_failed，其他圖照常。
連不上、逾時、429、5xx 由 gateway 轉成 ServiceUnavailable 丟出：處理單位之後重試（general-pipeline-formats design 4.4、9.3）。
"""
import io
from urllib.error import HTTPError

from PIL import Image

from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult

IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp", "image/tiff"}


def side(data: bytes) -> int:
    """影像的短邊（px），只讀檔頭。讀不出來時回傳很大的數，照常送出。"""
    try:
        return min(Image.open(io.BytesIO(data)).size)
    except Exception:
        return 1 << 30


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out, dropped, checks = [], [], []
    for n in inputs:
        p = n["payload"]
        if not p.get("asset") or p.get("media_type") not in IMAGE_TYPES:
            dropped.append(Dropped(n["id"], f"沒有可辨識的影像（{p.get('media_type')}）"))
            continue
        if p.get("standalone") and n["type"].startswith("core/node.page_image"):
            dropped.append(Dropped(n["id"], "單獨上傳的影像檔：內容由同一頁的圖片涵蓋"))
            continue
        data = ctx.blob.read(p["asset"])
        if side(data) < cfg["min_side"]:
            dropped.append(Dropped(n["id"], f"短邊小於 {cfg['min_side']} px"))
            continue
        try:
            lines = ctx.ocr.read(cfg["engine"], data, p["media_type"])
        except HTTPError as exc:
            if not 400 <= exc.code < 500 or exc.code == 429:
                raise
            checks.append(Check("warning", "ocr_failed", n["id"], f"OCR 服務拒絕這張圖（HTTP {exc.code}）"))
            continue
        vis = {k: p[k] for k in ("visibility", "retained_as") if k in p}  # 沿用被辨識影像的可見性
        out.append(Draft("core/node.ocr@0", {"origin": "ocr", **vis, "target": n["id"], "target_type": n["type"].split(".")[1].split("@")[0],
                                             "lines": lines, "text": "\n".join(l["text"] for l in lines)},
                         [{"id": n["id"], "rev": n["version"]["rev"]}]))
        if any(l["confidence"] < cfg["min_confidence"] for l in lines):
            checks.append(Check("warning", "ocr_low_confidence", n["id"]))
    return StageResult(outputs=out, dropped=dropped, checks=checks)
