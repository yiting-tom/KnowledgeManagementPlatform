"""Extract 圖片描述：依圖片的類型挑提示詞，連同 OCR 文字與上下文交給視覺 model [D117, D119]。

OCR 先讀字，視覺 model 專注在版面與意義。描述與 OCR 是兩筆 record，互不取代；描述漏掉 OCR 讀到的數字或
英數詞時附上缺漏清單重問一次，留下漏掉的加沒有依據的比較少的那一次，仍缺就記 warning [D268]。提示詞與上下文的作法移植自原型 KE 的 vlm.py。
反方向也核對：描述裡的數值與代碼要在這張圖的 OCR 裡讀得到，或標成估計值（≈）；不符時重問（與上面合併成一次），
仍不符就保留描述、記 warning figure_number_unsupported，payload 的 unsupported 列出這些數值 [D150]。

貼圖的表格只在這裡描述；轉成 core/node.table 由 core.extract.table_image 以辨識引擎處理，不經 model [D143]。

單獨上傳的影像檔（picture 的 standalone: true）沒有周圍的文字：上下文的第一行寫出它的來源。簡報與文件的圖片照舊，
提示詞和加入影像檔之前逐字相同，既有 project 的 gateway 快取仍然命中。短邊小於 min_side 的圖不描述。
這張圖沒有 OCR 的紀錄（OCR 服務拒絕了它）時仍描述，留 warning figure_without_ocr（general-pipeline-formats design 4.4）。
"""
import base64
import io
import re
import unicodedata

from PIL import Image

from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult
from kmp.reading import meant

IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
ORIGINS = {"slide": "簡報中的圖片", "page": "文件中的圖片", "standalone": "單獨上傳的影像檔，沒有周圍的文字"}
LABELS = {"origin": "圖片來源", "slide_title": "投影片標題", "nearby_text": "附近文字", "row_header": "所在表格列", "col_header": "所在表格欄",
          "ocr_text": "OCR 讀到的圖中文字（供核對拼字與數字；與圖不符時以圖為準）", "highlights": "作者加在這張圖片上的標示（已裁決）"}
RECHECK = "\n\nOCR 在圖中讀到以下內容，但你的描述沒有提到。請再看一次圖：圖上確實有的就補進描述，圖上沒有的不要寫。\n{missing}"
# 核對的一部分，寫在程式不放設定：project 改提示詞時不會把它弄掉 [D122, D150]
NUMBERS_RULE = ("\n\n數值的寫法：圖上印著的數字與代碼照圖上的字寫；圖上沒有印出、由你從圖形估讀、換算或數出來的數值，"
                "前面一律加「≈」（例如 ≈45%、≈3 個）。圖上沒有的數值不要寫，上面提供的標題與附近文字裡的數值也不要當成圖上的內容。")
UNSUPPORTED = ("\n\n你的描述裡有以下數值或代碼，但 OCR 在圖上沒有讀到。請再看一次圖：圖上印著的照圖上的字寫；"
               "從圖形估讀或數出來的，前面加「≈」；圖上沒有的刪掉。\n{values}")
AGAIN = "\n\n請輸出完整的描述。"


def _kind(node) -> str:
    return node["type"].split(".")[1].split("@")[0]


def _at(node) -> dict:
    """這筆 node 在來源的位置：框架在提交時算好的 lineage.locators [D135]。"""
    return node["lineage"]["locators"][0]


def origin(pic) -> str:
    """{origin} 的值的鍵：單獨上傳的影像檔、簡報（locator 的 kind 是 slide）、其他（文件）。"""
    return "standalone" if pic["payload"].get("standalone") else "slide" if _at(pic).get("kind") == "slide" else "page"


def side(data: bytes) -> int:
    """影像的短邊（px），只讀檔頭。讀不出來時回傳很大的數，照常送出。"""
    try:
        return min(Image.open(io.BytesIO(data)).size)
    except Exception:
        return 1 << 30


def _center(box):
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def missing_from(ocr_text: str, description: str) -> list[str]:
    """OCR 讀到、描述裡沒有的數字與英數詞（不分大小寫；百分比只比數字）。

    英數詞不計空白、連字號、底線與 OCR 常混淆的字：chamberleak 對得上 chamber leak [D268]。數字照原樣比。"""
    # ponytail: 只比數字與英數詞；中文詞要斷詞才比得了，等有需要再加。
    have, forms = description.lower(), [(c, _norm(description, c)) for c in (True, False)]

    def said(word: str) -> bool:
        """字與字之間可以有空白、- 與 _，前面不能緊接字母，後面不能緊接英數字：PM 對不上 temp max。
        前面可以是數字：20.0kX5.0kVWD 的 kVWD 對得上 5.0kV WD。"""
        return word.lower() in have or any(
            re.search(r"(?<![a-z])" + r"[\s_-]*".join(map(re.escape, _squash(_norm(word, c)))) + r"(?![a-z0-9])", form) for c, form in forms)
    tokens = dict.fromkeys(re.findall(r"\d+(?:\.\d+)?%?|[A-Za-z][A-Za-z0-9_\-]+", ocr_text))
    return [t for t in tokens if (t.lower().rstrip("%") not in have if t[0].isdigit() else not said(t))]


_ONE = r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"  # 千分位整個算一個數
NUM = rf"{_ONE}(?:[/:]{_ONE})*"  # 日期、時間、a/b 整串比：2026/10/09 漏寫成 2026/09 時，逐個數字比對不出來
CODE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9]*(?:[-_][A-Za-z0-9]+)*")  # 以字母開頭、含數字的才算代碼：LT-24107、Q3
ESTIMATE = re.compile(rf"(?:≈|~|約|约|大約|估計)\s*(?:{NUM})(?:\s*(?:[-–—~、/]|至|到)\s*(?:{NUM}))*")  # ≈10–20 整段都是估計值
ORDINAL = re.compile(r"^[\s>#*-]*\d{1,2}[.)、](?!\d)|(?:第|區塊|子圖|步驟)\s*\d+", re.M)  # 條列編號（含 **1.）、提示詞要的區塊與子圖編號：不是圖上的數值


def numbers(text: str) -> list[tuple[str, bool]]:
    """描述裡的數值與代碼，以及它是否標成估計值（前面有 ≈、約）。單位不算：12.5 nm 只取 12.5。"""
    text = ORDINAL.sub(lambda m: " " * len(m[0]), unicodedata.normalize("NFKC", text))
    estimated = [m.span() for m in ESTIMATE.finditer(text)]
    codes = [m for m in CODE.finditer(text) if any(c.isdigit() for c in m[0])]
    found = codes + [m for m in re.finditer(NUM, text) if not any(c.start() <= m.start() < c.end() for c in codes)]
    return [(m[0], any(a <= m.start() < b for a, b in estimated)) for m in sorted(found, key=lambda m: m.start())]


def _norm(text: str, confusable: bool = True) -> str:
    """NFKC、小寫、去千分位；confusable 時含數字的英數串把 OCR 常混淆的 o→0、i/l→1。"""
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", unicodedata.normalize("NFKC", text).lower())
    text = re.sub(r"(?<=\d)\s*([/:])\s*(?=\d)", r"\1", text)  # OCR 的 2 / 5 與描述的 2/5 相同
    return re.sub(r"[a-z0-9]*\d[a-z0-9]*", lambda m: m[0].translate(OCR_LIKE), text) if confusable else text


OCR_LIKE = str.maketrans("oil", "011")


def _squash(text: str) -> str:
    return re.sub(r"[\s_-]", "", text)


def unsupported_numbers(description: str, ocr_text: str) -> list[str]:
    """描述裡沒有標成估計值、又不在 OCR 文字裡的數值與代碼。數值要整個對上（12.5 不算 112.5 或 12.56 的一部分）；代碼不計空白與 - _。"""
    # ponytail: 5 與 05 視為不同；誤擋多了再比數值
    # 轉換前後各比一次：轉換只放寬（LOT-A1O3 對 LOT-A103），但會把黏著的字母弄壞（LGL45 變 1G145），所以原樣也比
    sources = [_norm(ocr_text), _norm(ocr_text, False)]

    def found(v: str) -> bool:
        v = _norm(v)
        zeros = "0*" if "." in v else r"(?:\.0+)?"  # 5 與 5.0、12.5 與 12.50 是同一個值
        return any(bool(re.search(rf"(?<!\d)(?<!\d\.){re.escape(v)}{zeros}(?!\.?\d)", src)) if v[0].isdigit() else _squash(v) in _squash(src)
                   for src in sources)
    return list(dict.fromkeys(v for v, estimate in numbers(description) if not estimate and not found(v)))


def better(again: tuple[list, list], first: tuple[list, list]) -> bool:
    """重問的描述比第一次好：漏掉的加沒有依據的比較少。一樣多時留第一次，它的提示沒有附清單，多寫圖外內容的機會較小 [D268]。"""
    return sum(map(len, again)) < sum(map(len, first))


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
        elif not p.get("standalone") and (box[2] - box[0]) * (box[3] - box[1]) < cfg["min_area"]:  # 影像檔的片可能很小，只看 min_side
            reasons[pic["id"]] = "面積低於門檻"
        elif spec.get("skip"):
            reasons[pic["id"]] = f"類型 {kind} 設定為不描述"
        elif side(data := ctx.blob.read(p["asset"])) < cfg["min_side"]:
            reasons[pic["id"]] = f"短邊小於 {cfg['min_side']} px"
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
        judged = [s for s in by_kind.get("structure", []) if s["payload"]["kind"] == "emphasis" and "meaning" in s["payload"]
                  and pic["id"] in s["payload"]["members"]]  # 已裁決的標示 [D145]
        confident = "\n".join(l["text"] for l in ocr["payload"]["lines"] if l["confidence"] >= cfg["min_confidence"]) if ocr else ""
        values = {"origin": ORIGINS[origin(pic)], "slide_title": title["payload"]["text"] if title else "", "nearby_text": "；".join(t["payload"]["text"] for t in near),
                  "row_header": p.get("cell", {}).get("row_header", ""), "col_header": p.get("cell", {}).get("col_header", ""),
                  "ocr_text": ocr["payload"]["text"] if ocr else "",
                  "highlights": "；".join(f"{s['payload']['signal']}：{meant(s['payload'])}" for s in judged)}
        # 來源只在單獨上傳的影像檔寫進上下文：簡報與文件的上下文和改動前相同
        context = "\n".join(f"{LABELS[k]}：{v}" for k, v in values.items() if v and (k != "origin" or p.get("standalone")))
        prompt = spec["prompt"].format(context=context, **values) + NUMBERS_RULE
        url = f"data:{p['media_type']};base64,{base64.b64encode(data).decode()}"
        if not ocr:
            checks.append(Check("warning", "figure_without_ocr", pic["id"], "這張圖沒有 OCR 的結果，描述沒有 OCR 文字可以核對"))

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

        # 兩個方向的核對，不符時合併成一次重問 [D150]：OCR 讀到的要寫進描述（補強不取代）；描述裡的數值要在 OCR 裡
        seen = ocr["payload"]["text"] if ocr else ""  # 依據只有這張圖的 OCR，周圍文字不算；低信心值的行也算讀到
        faults = lambda text: (missing_from(confident, text), unsupported_numbers(text, seen))
        missing, bad = faults(text)
        if missing or bad:
            again = ask(prompt + (RECHECK.format(missing="、".join(missing[:40])) if missing else "")
                        + (UNSUPPORTED.format(values="、".join(bad[:40])) if bad else "") + AGAIN)
            if not unseen(again) and better(faults(again), (missing, bad)):
                text, (missing, bad) = again, faults(again)
            if missing:
                checks.append(Check("warning", "ocr_not_covered", pic["id"]))
            if bad:  # 不刪字：保留描述，標出沒有依據的數值
                checks.append(Check("warning", "figure_number_unsupported", pic["id"], "、".join(bad)))

        support = [pic] + [n for n in (ocr, typed) if n] + judged
        used.update(n["id"] for n in support)
        vis = {k: p[k] for k in ("visibility", "retained_as") if k in p}
        out.append(Draft("core/node.figure@0", {"origin": "model", **vis, "text": text, "target": pic["id"], "figure_type": kind}
                         | ({"unsupported": bad} if bad else {}),
                         [{"id": n["id"], "rev": n["version"]["rev"]} for n in support]))
    return StageResult(outputs=out, checks=checks,
                       dropped=[Dropped(n["id"], reasons.get(n["id"], "僅作為上下文")) for n in inputs if n["id"] not in used])
