"""Extract 整頁解讀：視覺 model 看整頁影像，只回答元素之間的關係 [D119, D121]。

提示詞列出該頁每個元素的代號（e1、e2…）、類型、位置與文字；輸出以 JSON Schema 限定為關係清單，成員只能是代號。
引用不存在的代號時重問一次，仍有就丟掉該筆關係並記 warning。每筆關係一筆 core/node.structure（origin: model）[D133]。
頁面上沒有元素對應的內容，產出為以頁面影像為對象的 core/node.figure（figure_type: page）：它是 model 對這張影像的描述。
輸出的格式與引用檢查寫在程式裡，不能由設定改變 [D122]。位置來自框架算好的 lineage.locators [D135]。
只在整頁解讀可能帶來新資訊的頁呼叫 model（reasons）；跳過的頁留一筆 info（page_not_read）。always: true 每頁都解讀 [D152]。
單獨上傳的影像檔（page_image 帶 standalone: true）一律跳過，always 也一樣：整張圖已由圖片描述處理（general-pipeline-formats design 4.4）。
"""
import base64
import io
import json
import re
from collections import Counter

from PIL import Image

from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult
from kmp.reading import meant

ELEMENTS = ("text", "table", "chart", "picture", "connector", "shape")
KINDS = ("caption_of", "group", "emphasis", "order")
SCHEMA = {"type": "object", "required": ["relations", "unmatched"], "properties": {
    "relations": {"type": "array", "items": {"type": "object", "required": ["kind", "members"], "properties": {
        "kind": {"type": "string", "enum": list(KINDS)},
        "members": {"type": "array", "items": {"type": "string"}, "minItems": 1},
        "note": {"type": "string"}}}},
    "unmatched": {"type": "array", "items": {"type": "string"}}}}
FORMAT = """

只輸出 JSON：{"relations": [{"kind": …, "members": ["e1", "e2"], "note": "…"}], "unmatched": ["…"]}
kind 只能是：
- caption_of：members 為 [圖說或標題, 它說明的元素]
- group：members 是視覺上屬於同一組的元素（已列在「已知的區塊」的不必重複）
- emphasis：members 是被框線、顏色、箭頭、放大等方式強調的元素，note 寫強調的方式（已列在「已知的區塊」的 mark 是已經解讀過的標記，不必重複）
- order：members 依閱讀順序排列（只有順序和由上到下、由左到右不同時才需要）
members 只能使用上面列出的代號。影像上看得到、但沒有任何元素對應的內容，用文字寫在 unmatched；picture、chart、table 元素內部的文字與內容屬於該元素，不要寫進 unmatched。"""


def _kind(node) -> str:
    return node["type"].split("@")[0].split("/")[-1].split(".")[-1]


def _at(node) -> dict:
    return node["lineage"]["locators"][0]


def _holders(elems) -> list:
    """擁有自己內容的元素範圍：OCR 文字行、非背景像素落在其中就屬於該元素。沒有文字的圖形與線只圍住別的東西，不算。"""
    return [_at(n)["region"] for n in elems if _kind(n) not in ("shape", "connector")]


def _within(b, holders) -> bool:
    return any(h[0] <= (b[0] + b[2]) / 2 <= h[2] and h[1] <= (b[1] + b[3]) / 2 <= h[3] for h in holders)


def reasons(nodes: list[Record], image: bytes, cfg: dict) -> list[str]:
    """一頁需要整頁解讀的理由；空的就跳過 [D152]。只看已擷取的元素、頁面 OCR 與頁面影像，不呼叫 model。

    純文字、原生表格、由上而下排成一欄、關係都已由原生結構決定的頁，整頁解讀只會說出「標題說明下面的表格」「這幾行是一組」
    這類讀者照順序讀就知道的事，跳過。其餘訊號任一成立就解讀。
    """
    t = cfg["skip"]
    box = lambda n: _at(n)["region"]
    area = lambda b: (b[2] - b[0]) * (b[3] - b[1])
    elems = [n for n in nodes if _kind(n) in ELEMENTS and "region" in _at(n) and area(box(n)) < t["background_area"]]  # 整頁大的圖形是背景
    # 範本內容（母片、頁尾）每頁都一樣，不構成這一頁需要看的理由；但它的範圍仍算元素，OCR 與像素落在其中就有歸屬 [D154]
    own, out = [n for n in elems if "template" not in n["payload"]], []
    if kinds := sorted({_kind(n) for n in own if _kind(n) in ("picture", "chart")}):
        out.append(f"有{'、'.join({'picture': '圖片', 'chart': '圖表'}[k] for k in kinds)}")
    if [n for n in own if _kind(n) == "shape"]:
        out.append("有沒有文字的圖形（框、圈、箭頭等）")
    if [n for n in own if _kind(n) == "connector" and n["payload"].get("directed") and not (n["payload"].get("from") and n["payload"].get("to"))]:
        out.append("有沒有接上兩個圖形的箭頭")
    # 並排：兩個有內容的元素高度範圍重疊、左右分開，閱讀關係（誰說明誰）不是由上而下就決定的
    side = [(a, b) for a in own for b in own if _kind(a) not in ("shape", "connector") and _kind(b) not in ("shape", "connector")
            and box(a)[2] <= box(b)[0] and min(box(a)[3], box(b)[3]) - max(box(a)[1], box(b)[1]) > t["side_overlap"] * min(box(a)[3] - box(a)[1], box(b)[3] - box(b)[1])]
    if side:
        out.append("有左右並排的元素")
    holders = _holders(elems)
    image_id = next((n["id"] for n in nodes if _kind(n) == "page_image"), None)
    ocr = next((n for n in nodes if _kind(n) == "ocr" and n["payload"]["target"] == image_id), None)
    if extra := [l["text"] for l in (ocr["payload"]["lines"] if ocr else []) if not _within(l["bbox"], holders)]:
        out.append(f"OCR 讀到元素以外的文字：{'／'.join(extra)[:60]}")
    if out:
        return out
    # 元素範圍以外、與背景色不同的像素：畫在頁面上卻沒有成為元素的內容（只在其他訊號都沒有時才算，省得解碼影像）
    im = Image.open(io.BytesIO(image)).convert("RGB")
    im.thumbnail((200, 200))
    w, h, m = im.width, im.height, t["margin"]
    raw = im.tobytes()
    pixels = [raw[i:i + 3] for i in range(0, len(raw), 3)]
    bg = Counter(pixels).most_common(1)[0][0]
    covered = [box(n) for n in elems]
    ink = sum(1 for i, c in enumerate(pixels) if max(abs(x - y) for x, y in zip(c, bg)) > 40
              and not any(b[0] - m <= (i % w + .5) / w <= b[2] + m and b[1] - m <= (i // w + .5) / h <= b[3] + m for b in covered))
    if ink / (w * h) > t["uncovered_area"]:
        out.append(f"元素範圍以外有 {ink / (w * h):.1%} 的非背景區域")
    return out


def _parse(answer: str, codes) -> tuple[list[dict], list[str], list[str]]:
    """回傳（合格的關係, unmatched, 問題）。"""
    try:
        data = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", answer.strip()))
        relations, unmatched = data["relations"], [u for u in data.get("unmatched", []) if isinstance(u, str) and u.strip()]
    except (ValueError, KeyError, TypeError):
        return [], [], ["輸出不是合格的 JSON"]
    good, problems = [], []
    for r in relations:
        members = r.get("members") if isinstance(r, dict) else None
        if not isinstance(members, list) or not members or r.get("kind") not in KINDS:
            problems.append(f"不合格式的關係：{json.dumps(r, ensure_ascii=False)[:80]}")
        elif bad := [m for m in members if m not in codes]:
            problems.append(f"不存在的代號：{'、'.join(map(str, bad))}")
        else:
            good.append(r)
    return good, unmatched, problems


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out, checks, used, pages, skipped = [], [], set(), {}, {}
    for n in inputs:  # 範本內容（母片、頁尾）一份文件只有一筆、每頁一個 locator：歸到每一頁，各頁看到的是該頁的位置 [D154]
        for loc in n["lineage"]["locators"]:
            pages.setdefault(loc["page"], []).append(n if len(n["lineage"]["locators"]) == 1 else {**n, "lineage": {**n["lineage"], "locators": [loc]}})
    clip = lambda s: " ".join(str(s).split())[:cfg["max_element_chars"]]

    for page, nodes in sorted(pages.items()):
        image = next((n for n in nodes if _kind(n) == "page_image"), None)
        if image is None:
            continue
        if image["payload"].get("standalone"):
            skipped[image["id"]] = "單獨上傳的影像檔，整張圖已由圖片描述處理"
            checks.append(Check("info", "page_not_read", image["id"], f"第 {page} 頁未做整頁解讀：{skipped[image['id']]}"))
            continue
        data = ctx.blob.read(image["payload"]["asset"])
        if not cfg["always"] and not reasons(nodes, data, cfg):  # 跳過要留下紀錄，不能靜默 [D152]
            skipped[image["id"]] = "只有文字與原生結構（表格、流程、群組），由上而下排成一欄，沒有圖片、圖形、並排的元素或元素以外的內容"
            checks.append(Check("info", "page_not_read", image["id"], f"第 {page} 頁未做整頁解讀：{skipped[image['id']]}"))
            continue
        box = lambda n: _at(n)["region"]
        elems = sorted((n for n in nodes if _kind(n) in ELEMENTS and "region" in _at(n)), key=lambda n: (box(n)[1], box(n)[0]))
        codes = {f"e{i}": n for i, n in enumerate(elems, 1)}
        code_of = {n["id"]: c for c, n in codes.items()}
        described = {n["payload"]["target"]: n["payload"]["text"] for n in nodes if _kind(n) in ("ocr", "figure")}  # 有描述時蓋過 OCR

        def text_of(n):
            p = n["payload"]
            if _kind(n) == "picture":
                return described.get(n["id"]) or p.get("name", "")
            if _kind(n) == "connector":
                return f"{p.get('from_text') or '?'} {'→' if p.get('directed') else '—'} {p.get('to_text') or '?'}"
            return p.get("text") or p.get("name", "")
        listing = "\n".join(f"{c} [{_kind(n)}] ({', '.join(f'{v:.2f}' for v in box(n))}) {clip(text_of(n))}" for c, n in codes.items())
        judged = [b for b in nodes if _kind(b) == "structure" and b["payload"]["kind"] == "emphasis" and "meaning" in b["payload"]]  # [D145]
        blocks = "\n".join(f"{b['payload']['kind']}：{'、'.join(code_of[m] for m in b['payload']['members'] if m in code_of)}"
                           for b in nodes if _kind(b) == "structure" and b not in judged) or "（無）"
        highlights = "\n".join(f"{'、'.join(code_of.get(m, '（不在元素清單）') for m in b['payload']['members'])}：{b['payload']['signal']}，{meant(b['payload'])}"
                               for b in judged) or "（無）"
        page_ocr = next((n for n in nodes if _kind(n) == "ocr" and n["payload"]["target"] == image["id"]), None)
        # OCR 的文字行落在某個元素的範圍內，就屬於該元素；只列出不在任何元素範圍內的。
        # 不比對字面：OCR 的標點、全形半形與原生文字常有出入。沒有文字的圖形（外框、色塊）不算，它們只是圍住別的東西。
        holders = _holders(elems)
        extra = "\n".join(l["text"] for l in (page_ocr["payload"]["lines"] if page_ocr else []) if not _within(l["bbox"], holders)) or "（無）"

        prompt = cfg["prompt"].format(elements=listing or "（無）", blocks=blocks, ocr_extra=extra, highlights=highlights) + FORMAT
        url = f"data:{image['payload']['media_type']};base64,{base64.b64encode(data).decode()}"
        ask = lambda text: ctx.model.call(cfg["model"], [{"role": "user", "content": [
            {"type": "text", "text": text}, {"type": "image_url", "image_url": {"url": url}}]}], temperature=0, max_tokens=cfg["max_tokens"],
            response_format={"type": "json_schema", "json_schema": {"name": "layout", "schema": SCHEMA}})

        relations, unmatched, problems = _parse(ask(prompt), codes)
        if problems:  # 重問一次，附上問題；仍有問題的關係丟掉
            relations, unmatched, problems = _parse(ask(prompt + "\n\n上一次的輸出有以下問題，請修正後重新輸出：\n" + "\n".join(problems[:10])), codes)
            if problems:
                checks.append(Check("warning", "layout_bad_ref", image["id"]))

        # 標記解讀已經說明過、或已裁決意義的元素，不再重複回報為強調 [D140, D145]
        marked = {m for b in nodes if _kind(b) == "structure" and (b["payload"]["kind"] == "mark" or b in judged) for m in b["payload"]["members"]}
        relations = [r for r in relations if r["kind"] != "emphasis" or not all(codes[m]["id"] in marked for m in r["members"])]

        used.add(image["id"])
        vis = {k: image["payload"][k] for k in ("visibility", "retained_as") if k in image["payload"]}
        ref = lambda n: {"id": n["id"], "rev": n["version"]["rev"]}
        for r in relations:
            members = list({m: codes[m] for m in r["members"]}.values())
            used.update(n["id"] for n in members)
            out.append(Draft("core/node.structure@0", {"origin": "model", **vis, "kind": r["kind"], "members": [n["id"] for n in members]}
                             | ({"note": r["note"]} if r.get("note") else {}), [ref(image), *map(ref, members)]))
        if unmatched:
            out.append(Draft("core/node.figure@0", {"origin": "model", **vis, "target": image["id"], "figure_type": "page",
                                                    "text": "\n".join(unmatched)}, [ref(image)]))
    return StageResult(outputs=out, checks=checks,
                       dropped=[Dropped(n["id"], skipped.get(n["id"], "未被任何關係引用")) for n in inputs if n["id"] not in used])
