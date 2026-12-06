"""Extract 圖片描述：依圖片的類型挑提示詞，連同 OCR 文字與上下文交給視覺 model [D117, D119]。

OCR 先讀字，視覺 model 專注在版面與意義。描述與 OCR 是兩筆 record，互不取代；描述漏掉 OCR 讀到的數字或
英數詞時附上缺漏清單重問一次，仍缺就記 warning，不自動擇一。提示詞與上下文的作法移植自原型 KE 的 vlm.py。

貼圖的表格（類型列在設定的 table_types）除了描述，另外轉成一筆 core/node.table（origin: model）[D140]，
下游可以和原生表格用同一種方式處理。內容由 model 讀出，所以以 OCR 核對數字；底色不問 model，從圖片取樣。
轉出的格式寫在程式裡，不能由設定改變 [D122]。
"""
import base64
import io
import json
import re

from PIL import Image, ImageChops

from kmp import tables

from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult

IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
LABELS = {"slide_title": "投影片標題", "nearby_text": "附近文字", "row_header": "所在表格列", "col_header": "所在表格欄",
          "ocr_text": "OCR 讀到的圖中文字（供核對拼字與數字；與圖不符時以圖為準）"}
TABLE = {"type": "object", "required": ["header_rows", "rows"], "properties": {
    "header_rows": {"type": "integer", "minimum": 0},
    "rows": {"type": "array", "minItems": 1, "items": {"type": "array", "minItems": 1, "items": {"type": "string"}}}}}
TABLE_FORMAT = """
請把圖片中的表格轉成 JSON：{"header_rows": 表頭佔幾列, "rows": [["第 1 列第 1 欄", "第 1 列第 2 欄"], …]}
由上到下逐列、由左到右逐欄，照圖上的文字填寫，不要補寫或更正。每一列的欄數要相同；空白的格子填空字串；
合併的儲存格在它涵蓋的每一格重複填入相同的內容。只輸出 JSON。"""
EDGE = 8  # 圖片上相鄰像素的明暗差超過這個值算是邊界
RECHECK = "\n\nOCR 在圖中讀到以下內容，但你的描述沒有提到。請再看一次圖：圖上確實有的就補進描述，圖上沒有的不要寫。請輸出完整的描述。\n{missing}"


def _kind(node) -> str:
    return node["type"].split(".")[1].split("@")[0]


def _at(node) -> dict:
    """這筆 node 在來源的位置：框架在提交時算好的 lineage.locators [D135]。"""
    return node["lineage"]["locators"][0]


def _center(box):
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def missing_from(ocr_text: str, description: str) -> list[str]:
    """OCR 讀到、描述裡沒有的數字與英數詞（不分大小寫；百分比只比數字）。"""
    # ponytail: 只比數字與英數詞；中文詞要斷詞才比得了，等有需要再加。
    have = description.lower()
    tokens = dict.fromkeys(re.findall(r"\d+(?:\.\d+)?%?|[A-Za-z][A-Za-z0-9_\-]+", ocr_text))
    return [t for t in tokens if t.lower().rstrip("%") not in have]


def table_of(answer: str) -> tuple[list[list[str]], int] | None:
    """model 的回覆 ->（各列的文字, 表頭列數）。不是每列欄數相同的表格時回傳 None。"""
    try:
        data = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", answer.strip()))
        rows, head = [[str(v).strip() for v in row] for row in data["rows"]], int(data.get("header_rows", 1))
    except (ValueError, KeyError, TypeError):
        return None
    return (rows, min(max(head, 0), len(rows) - 1)) if rows and rows[0] and len({len(r) for r in rows}) == 1 else None


def _fills(blob: bytes, cells: list[dict], rows: int, cols: int, head: int) -> None:
    """從圖片取每一格的底色。圖上的格線數目和表格的列欄數對不上時不取：寧可沒有，不要對錯格。"""
    im = Image.open(io.BytesIO(blob)).convert("RGB")
    gray = im.convert("L")

    def lines(vertical):
        step = ImageChops.difference(gray, ImageChops.offset(gray, *((1, 0) if vertical else (0, 1)))).point(lambda v: 255 if v > EDGE else 0)
        return tables.lines(step.resize((im.width, 1) if vertical else (1, im.height), Image.BOX).tobytes())
    xs, ys = lines(True), lines(False)
    if (len(ys), len(xs)) != (rows + 1, cols + 1):
        return
    seen = {}
    for d in cells:
        x0, y0, x1, y1 = xs[d["col"]], ys[d["row"]], xs[d["col"] + 1], ys[d["row"] + 1]
        crop = im.crop((round(x0 + (x1 - x0) * 0.2), round(y0 + (y1 - y0) * 0.2), round(x1 - (x1 - x0) * 0.2), round(y1 - (y1 - y0) * 0.2)))
        if crop.width and crop.height:  # 取眾數：文字的筆畫不會把底色拉偏
            seen[d["row"], d["col"]] = "%02X%02X%02X" % max(crop.getcolors(crop.width * crop.height))[1]
    tables.keep_fills(seen, cells, head)


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out, checks, reasons, used = [], [], {}, set()
    by_kind = {}
    for n in inputs:
        by_kind.setdefault(_kind(n), []).append(n)
    ocr_of = {o["payload"]["target"]: o for o in by_kind.get("ocr", [])}
    type_of = {t["payload"]["target"]: t for t in by_kind.get("figure_type", [])}

    for pic in by_kind.get("picture", []):
        p, box = pic["payload"], _at(pic).get("region", [0, 0, 1, 1])
        typed = type_of.get(pic["id"])
        kind = typed["payload"]["figure_type"] if typed else "other"
        spec = cfg["types"].get(kind) or cfg["types"]["other"]
        if not p.get("asset") or p.get("media_type") not in IMAGE_TYPES:
            reasons[pic["id"]] = f"沒有可讀的影像（{p.get('media_type')}）"
        elif (box[2] - box[0]) * (box[3] - box[1]) < cfg["min_area"]:
            reasons[pic["id"]] = "面積低於門檻"
        elif spec.get("skip"):
            reasons[pic["id"]] = f"類型 {kind} 設定為不描述"
        if pic["id"] in reasons:
            continue

        # 上下文只取同一頁、畫面上有位置的文字；範本上重複出現的頁首頁尾不算
        texts = [t for t in by_kind.get("text", []) if _at(t)["page"] == _at(pic)["page"] and "region" in _at(t)
                 and t["payload"]["role"] not in ("header", "footer")]
        title = next((t for t in texts if t["payload"]["role"] == "title"), min(texts, key=lambda t: _at(t)["region"][1], default=None))
        cx, cy = _center(box)
        near = sorted((t for t in texts if t is not title),
                      key=lambda t: (_center(_at(t)["region"])[0] - cx) ** 2 + (_center(_at(t)["region"])[1] - cy) ** 2)[:cfg["nearby"]]
        ocr = ocr_of.get(pic["id"])
        confident = "\n".join(l["text"] for l in ocr["payload"]["lines"] if l["confidence"] >= cfg["min_confidence"]) if ocr else ""
        values = {"slide_title": title["payload"]["text"] if title else "", "nearby_text": "；".join(t["payload"]["text"] for t in near),
                  "row_header": p.get("cell", {}).get("row_header", ""), "col_header": p.get("cell", {}).get("col_header", ""),
                  "ocr_text": ocr["payload"]["text"] if ocr else ""}
        context = "\n".join(f"{LABELS[k]}：{v}" for k, v in values.items() if v)
        prompt = spec["prompt"].format(context=context, **values)
        url = f"data:{p['media_type']};base64,{base64.b64encode(ctx.blob.read(p['asset'])).decode()}"

        def ask(text, cache=True, **options):
            return ctx.model.call(cfg["model"], [{"role": "user", "content": [
                {"type": "text", "text": text}, {"type": "image_url", "image_url": {"url": url}}]}],
                cache=cache, temperature=0, **({"max_tokens": spec.get("max_tokens", cfg["max_tokens"])} | options),
                # ponytail: enable_thinking 是 vLLM 上 Qwen 系列的開關；接第二種 model 時把對應搬到 gateway。
                chat_template_kwargs={"enable_thinking": spec.get("reasoning", cfg["reasoning"])}).strip()
        unseen = lambda text: not text or any(k in text for k in cfg["retry_if_contains"])

        # 視覺 model 偶爾回答「看不到圖片」：不讀快取重問，否則只會拿到同一個答案
        # ponytail: 用關鍵字判斷，換 model 時要更新 retry_if_contains。
        text = ask(prompt)
        for _ in range(cfg["retries"]):
            if not unseen(text):
                break
            text = ask(prompt, cache=False)
        if unseen(text):
            checks.append(Check("error", "figure_not_seen", pic["id"]))
            reasons[pic["id"]] = "視覺 model 沒有讀到圖片"
            continue

        if missing := missing_from(confident, text):  # 涵蓋率檢查：補強不取代
            again = ask(prompt + RECHECK.format(missing="、".join(missing[:40])))
            text = text if unseen(again) else again
            if missing_from(confident, text):
                checks.append(Check("warning", "ocr_not_covered", pic["id"]))

        support = [pic] + [n for n in (ocr, typed) if n]
        used.update(n["id"] for n in support)
        vis = {k: p[k] for k in ("visibility", "retained_as") if k in p}
        out.append(Draft("core/node.figure@0", {"origin": "model", **vis, "text": text, "target": pic["id"], "figure_type": kind},
                         [{"id": n["id"], "rev": n["version"]["rev"]} for n in support]))

        if kind in cfg["table_types"]:  # 貼圖的表格另外轉成一張表
            convert = lambda cache=True: table_of(ask((context + "\n" if context else "") + TABLE_FORMAT.strip(), cache, max_tokens=cfg["table_max_tokens"],
                                                      response_format={"type": "json_schema", "json_schema": {"name": "table", "schema": TABLE}}))
            if (found := convert() or convert(False)) is None:  # 不合格式時不讀快取重問一次
                checks.append(Check("warning", "table_not_read", pic["id"]))
                continue
            rows, head = found
            cells = [{"row": r, "col": c, "text": v} for r, row in enumerate(rows) for c, v in enumerate(row)]
            _fills(ctx.blob.read(p["asset"]), cells, len(rows), len(rows[0]), head)
            table = tables.finish(len(rows), len(rows[0]), cells, head)
            if missing_from(confident, json.dumps(rows, ensure_ascii=False)):
                checks.append(Check("warning", "table_ocr_not_covered", pic["id"]))
            out.append(Draft("core/node.table@0", {"origin": "model", **vis, **table}, [{"id": n["id"], "rev": n["version"]["rev"]} for n in support]))
    return StageResult(outputs=out, checks=checks,
                       dropped=[Dropped(n["id"], reasons.get(n["id"], "僅作為上下文")) for n in inputs if n["id"] not in used])
