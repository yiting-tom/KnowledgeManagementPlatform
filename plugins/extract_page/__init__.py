"""Extract 整頁解讀：視覺 model 看整頁影像，只回答元素之間的關係 [D119, D121]。

提示詞列出該頁每個元素的代號（e1、e2…）、類型、位置與文字；輸出以 JSON Schema 限定為關係清單，成員只能是代號。
引用不存在的代號時重問一次，仍有就丟掉該筆關係並記 warning。每筆關係一筆 core/node.structure（origin: model）[D133]。
頁面上沒有元素對應的內容，產出為以頁面影像為對象的 core/node.figure（figure_type: page）：它是 model 對這張影像的描述。
輸出的格式與引用檢查寫在程式裡，不能由設定改變 [D122]。位置來自框架算好的 lineage.locators [D135]。
"""
import base64
import json
import re

from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult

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
    out, checks, used, pages = [], [], set(), {}
    for n in inputs:
        pages.setdefault(_at(n)["page"], []).append(n)
    clip = lambda s: " ".join(str(s).split())[:cfg["max_element_chars"]]

    for page, nodes in sorted(pages.items()):
        image = next((n for n in nodes if _kind(n) == "page_image"), None)
        if image is None:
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
        blocks = "\n".join(f"{b['payload']['kind']}：{'、'.join(code_of[m] for m in b['payload']['members'] if m in code_of)}"
                           for b in nodes if _kind(b) == "structure") or "（無）"
        page_ocr = next((n for n in nodes if _kind(n) == "ocr" and n["payload"]["target"] == image["id"]), None)
        # OCR 的文字行落在某個元素的範圍內，就屬於該元素；只列出不在任何元素範圍內的。
        # 不比對字面：OCR 的標點、全形半形與原生文字常有出入。沒有文字的圖形（外框、色塊）不算，它們只是圍住別的東西。
        holders = [box(n) for n in elems if _kind(n) not in ("shape", "connector")]
        within = lambda b: any(h[0] <= (b[0] + b[2]) / 2 <= h[2] and h[1] <= (b[1] + b[3]) / 2 <= h[3] for h in holders)
        page_ocr = next((n for n in nodes if _kind(n) == "ocr" and n["payload"]["target"] == image["id"]), None)
        extra = "\n".join(l["text"] for l in (page_ocr["payload"]["lines"] if page_ocr else []) if not within(l["bbox"])) or "（無）"

        prompt = cfg["prompt"].format(elements=listing or "（無）", blocks=blocks, ocr_extra=extra) + FORMAT
        url = f"data:{image['payload']['media_type']};base64,{base64.b64encode(ctx.blob.read(image['payload']['asset'])).decode()}"
        ask = lambda text: ctx.model.call(cfg["model"], [{"role": "user", "content": [
            {"type": "text", "text": text}, {"type": "image_url", "image_url": {"url": url}}]}], temperature=0, max_tokens=cfg["max_tokens"],
            response_format={"type": "json_schema", "json_schema": {"name": "layout", "schema": SCHEMA}})

        relations, unmatched, problems = _parse(ask(prompt), codes)
        if problems:  # 重問一次，附上問題；仍有問題的關係丟掉
            relations, unmatched, problems = _parse(ask(prompt + "\n\n上一次的輸出有以下問題，請修正後重新輸出：\n" + "\n".join(problems[:10])), codes)
            if problems:
                checks.append(Check("warning", "layout_bad_ref", image["id"]))

        # 標記解讀已經說明過的元素，不再重複回報為強調 [D140]
        marked = {m for b in nodes if _kind(b) == "structure" and b["payload"]["kind"] == "mark" for m in b["payload"]["members"]}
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
                       dropped=[Dropped(n["id"], "未被任何關係引用") for n in inputs if n["id"] not in used])
