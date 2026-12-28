"""Extract 圖片分類：依設定的類型清單為每張圖片判定一個類型，供圖片描述挑選提示詞。移植自原型 KE 的 image_prompts.yaml。

單獨上傳的影像檔（picture 的 standalone: true）用 classifier.standalone 的提示詞，類型清單多了只有 standalone 說明的類型
（screen、code）。簡報與文件的圖片用 classifier.prompt，清單沒有這兩類。
提示詞不說圖片屬於哪個領域，只寫它的來源。0.5.0 以前寫「出自半導體製造相關的簡報」，所以簡報與文件的圖片升版後各重問一次 [D269]。
各張圖用 ctx.map 同時送出，上限是 KMP_WORKERS [D266]。
提示詞的變數 {origin} 依來源填入 ORIGINS 的文字（general-pipeline-formats design 4.4）。
"""
import base64
import io
import re

from PIL import Image

from kmp.contract import Record
from kmp.plugin import Draft, Dropped, StageContext, StageResult

IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
ORIGINS = {"slide": "簡報中的圖片", "page": "文件中的圖片", "standalone": "單獨上傳的影像檔，沒有周圍的文字"}


def origin(pic) -> str:
    """{origin} 的值的鍵：單獨上傳的影像檔、簡報（locator 的 kind 是 slide）、其他（文件）。"""
    return "standalone" if pic["payload"].get("standalone") else "slide" if pic["lineage"]["locators"][0].get("kind") == "slide" else "page"


def side(data: bytes) -> int:
    """影像的短邊（px），只讀檔頭。讀不出來時回傳很大的數，照常送出。"""
    try:
        return min(Image.open(io.BytesIO(data)).size)
    except Exception:
        return 1 << 30


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out, dropped = [], []
    for pic in inputs:
        p, box = pic["payload"], pic["lineage"]["locators"][0].get("region", [0, 0, 1, 1])  # 位置由框架算好，不在 payload [D135]
        if not p.get("asset") or p.get("media_type") not in IMAGE_TYPES:
            dropped.append(Dropped(pic["id"], f"沒有可讀的影像（{p.get('media_type')}）"))
            continue
        # 單獨上傳的影像：面積是相對於整張影像，長擷圖的片可能很小，只看 min_side
        if not p.get("standalone") and (box[2] - box[0]) * (box[3] - box[1]) < cfg["min_area"]:
            dropped.append(Dropped(pic["id"], "面積低於門檻"))
            continue
        data = ctx.blob.read(p["asset"])
        if side(data) < cfg["min_side"]:
            dropped.append(Dropped(pic["id"], f"短邊小於 {cfg['min_side']} px"))
            continue
        alone = p.get("standalone", False)
        # 簡報與文件只列有 description 的類型，用 classifier.prompt
        say = lambda v: (alone and v.get("standalone")) or v.get("description")
        offered = {k: say(v) for k, v in cfg["types"].items() if say(v)}
        template = cfg["classifier"]["standalone"]["prompt"] if alone else cfg["classifier"]["prompt"]
        prompt = template.format(types="\n".join(f"- {k}：{v}" for k, v in offered.items()), origin=ORIGINS[origin(pic)])
        url = f"data:{p['media_type']};base64,{base64.b64encode(data).decode()}"
        answer = ctx.model.call(cfg["model"], [{"role": "user", "content": [
            {"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": url}}]}], temperature=0, max_tokens=cfg["classifier"]["max_tokens"],
            # 不開啟時不送這個選項：與改動前的呼叫相同，快取仍然命中 [D145]
            **({"chat_template_kwargs": {"enable_thinking": True}} if cfg["classifier"]["reasoning"] else {}))
        # 名稱長的先比，免得 table 搶走 data_table 這類名稱；分類不出來時用 other
        kind = next((k for k in sorted(offered, key=len, reverse=True) if re.search(rf"(?<![A-Za-z0-9_]){re.escape(k)}(?![A-Za-z0-9_])", answer)), "other")
        vis = {k: p[k] for k in ("visibility", "retained_as") if k in p}
        out.append(Draft("core/node.figure_type@0", {"origin": "model", **vis, "target": pic["id"], "figure_type": kind},
                         [{"id": pic["id"], "rev": pic["version"]["rev"]}]))
    return StageResult(outputs=out, dropped=dropped)
