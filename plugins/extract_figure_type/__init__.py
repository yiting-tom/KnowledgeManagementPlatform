"""Extract 圖片分類：依設定的類型清單為每張圖片判定一個類型，供圖片描述挑選提示詞。移植自原型 KE 的 image_prompts.yaml。"""
import base64
import re

from kmp.contract import Record
from kmp.plugin import Draft, Dropped, StageContext, StageResult

IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out, dropped = [], []
    prompt = cfg["classifier"]["prompt"].format(types="\n".join(f"- {k}：{v['description']}" for k, v in cfg["types"].items()))
    for pic in inputs:
        p, box = pic["payload"], pic["lineage"]["locators"][0].get("region", [0, 0, 1, 1])  # 位置由框架算好，不在 payload [D135]
        if not p.get("asset") or p.get("media_type") not in IMAGE_TYPES:
            dropped.append(Dropped(pic["id"], f"沒有可讀的影像（{p.get('media_type')}）"))
            continue
        if (box[2] - box[0]) * (box[3] - box[1]) < cfg["min_area"]:
            dropped.append(Dropped(pic["id"], "面積低於門檻"))
            continue
        url = f"data:{p['media_type']};base64,{base64.b64encode(ctx.blob.read(p['asset'])).decode()}"
        answer = ctx.model.call(cfg["model"], [{"role": "user", "content": [
            {"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": url}}]}], temperature=0, max_tokens=cfg["classifier"]["max_tokens"],
            # 不開啟時不送這個選項：與改動前的呼叫相同，快取仍然命中 [D145]
            **({"chat_template_kwargs": {"enable_thinking": True}} if cfg["classifier"]["reasoning"] else {}))
        # 名稱長的先比，免得 table 搶走 data_table 這類名稱；分類不出來時用 other
        kind = next((k for k in sorted(cfg["types"], key=len, reverse=True) if re.search(rf"(?<![A-Za-z0-9_]){re.escape(k)}(?![A-Za-z0-9_])", answer)), "other")
        vis = {k: p[k] for k in ("visibility", "retained_as") if k in p}
        out.append(Draft("core/node.figure_type@0", {"origin": "model", **vis, "target": pic["id"], "figure_type": kind},
                         [{"id": pic["id"], "rev": pic["version"]["rev"]}]))
    return StageResult(outputs=out, dropped=dropped)
