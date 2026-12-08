"""Densify 原子事實 [D139]：把每一頁拆成一句一件事、可以單獨閱讀的陳述（core/unit.fact），位置精確到它依據的元素。

- 表格由程式逐列拆：每個資料列一筆，寫成「表頭：值」，空白寫「無」，合併儲存格的值註明同上、同左，位置指到該列。不呼叫 model。
- 其餘內容一頁呼叫一次 model，回覆事實與它引用的元素代號。程式核對：引用的代號存在、事實裡的數字與代號出自引用的元素。
  不通過的不產出並記 warning；一頁沒有任何事實通過時記 error。頁單元（core.densify.basic）仍在，內容不會因此消失。
- 每個輸入不是被引用，就是列為略過並附原因；兩者皆非的由框架記 input_unaccounted。
輸出的格式與核對寫在程式裡，不能由設定改變 [D122]。
"""
import json
import re

from kmp import tables
from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult
from kmp.reading import kind, meant, reader, unsupported

SCHEMA = {"type": "object", "required": ["facts", "skipped"], "properties": {
    "facts": {"type": "array", "items": {"type": "object", "required": ["text", "refs"], "properties": {
        "text": {"type": "string"}, "refs": {"type": "array", "items": {"type": "string"}, "minItems": 1}}}},
    "skipped": {"type": "array", "items": {"type": "object", "required": ["ref", "reason"], "properties": {
        "ref": {"type": "string"}, "reason": {"type": "string"}}}}}}
FORMAT = """
只輸出 JSON：{"facts": [{"text": "一句完整的陳述", "refs": ["n1"]}], "skipped": [{"ref": "n2", "reason": "…"}]}
refs 與 ref 只能使用上面列出的代號。"""
TAGS = {"hidden_container": "〔隱藏的投影片〕", "notes": "〔備忘稿〕"}  # 作者保留、但不在畫面上的內容 [D129]


def _col(n: int) -> str:
    return (_col((n - 1) // 26) if n > 26 else "") + chr(65 + (n - 1) % 26)


def rows_of(p: dict) -> list[tuple[int, str]] | None:
    """表格的每個資料列 ->（列, 「表頭：值；…」）。判斷不出表頭時回傳 None。"""
    # ponytail: 只認最上方的表頭（可多層）。表頭在左側、左右各有表頭、一張表有好幾段的，整張保留，等有樣本再決定怎麼拆。
    grid, head = tables.layout(p["cells"]), p["header_rows"]
    heads = [tables.header(grid, head, c) for c in range(p["cols"])]
    if not head or not any(heads):
        return None
    out = []
    for r in range(head, p["rows"]):
        parts = []
        for c, name in enumerate(heads):
            d = grid.get((r, c), {"text": "", "row": r, "col": c})
            tint = d.get("fill", {}).get("name")
            value = (" ".join(d["text"].split()) or "無") + (f"（{tint}底）" if tint and tint not in "黑白灰" else "")  # 空白代表「無」
            value += "（同上）" if d["row"] < r else "（同左）" if d["col"] < c else ""  # 合併儲存格的值適用於它涵蓋的每一格
            parts.append(f"{name or f'第 {c + 1} 欄'}：{value}")
        out.append((r, "；".join(parts)))
    return out


def _parse(answer: str) -> dict | None:
    try:
        data = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", answer.strip()))
        return data if isinstance(data["facts"], list) and isinstance(data.get("skipped", []), list) else None
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out, checks, dropped, text, pages = [], [], [], reader(inputs), {}
    for n in inputs:
        pages.setdefault(n["lineage"]["locators"][0]["page"], []).append(n)
    ref = lambda n: {"id": n["id"], "rev": n["version"]["rev"]}

    def fact(body: str, nodes: list[Record], topic: str, origin: str, support: list[dict]) -> Draft:
        kept = list(dict.fromkeys(n["payload"]["retained_as"] for n in nodes if n["payload"].get("visibility") == "retained"))
        tag = "".join(TAGS[k] for k in kept if k in TAGS and TAGS[k] not in body)
        return Draft("core/unit.fact@0", {"origin": origin, "text": tag + body, "topic": topic}
                     | ({"visibility": "retained", "retained_as": kept[0]} if kept else {}), support)

    for page, nodes in sorted(pages.items()):
        title = next((n for role in ("title", "heading") for n in nodes if kind(n) == "text" and n["payload"]["role"] == role), None)
        topic = " ".join(title["payload"]["text"].split()) if title else ""
        lead, listed, folded = f"{topic}：" if topic else "", {}, set()
        # 裁決過意義的儲存格 [D145]：表格 id -> [(標示, 涵蓋的格)]；寫進該列事實的句尾
        judged = {}
        for e in nodes:
            if kind(e) == "structure" and e["payload"]["kind"] == "emphasis" and "meaning" in e["payload"] and e["payload"].get("cells"):
                judged.setdefault(e["payload"]["members"][0], []).append(e)
        for n in nodes:
            if kind(n) == "table":  # 表格本來就是結構化的：程式拆不會漏列、不會改數字 [D139]
                loc, rows = n["lineage"]["locators"][0], rows_of(n["payload"])
                if rows is None:
                    checks.append(Check("warning", "table_header_unclear", n["id"], f"第 {page} 頁：判斷不出表頭，整張表保留為一筆"))
                    out.append(fact(lead + n["payload"]["text"], [n], topic, "program", [ref(n)]))
                    continue
                grid, head = tables.layout(n["payload"]["cells"]), n["payload"]["header_rows"]
                for r, line in rows:
                    ys, xs = loc.get("grid", {}).get("ys", []), loc.get("grid", {}).get("xs", [])
                    within = {"range": f"A{r + 1}:{_col(n['payload']['cols'])}{r + 1}"} | (
                        {"region": [xs[0], ys[r], xs[-1], ys[r + 1]]} if len(ys) > r + 1 and xs else {})  # 影像上看不到的列只有 range
                    here = [(e, [c["col"] for c in e["payload"]["cells"] if c["row"] == r]) for e in judged.get(n["id"], [])]
                    here = [(e, cols) for e, cols in here if cols]
                    tail = "".join(f"；{'、'.join(tables.header(grid, head, c) or f'第 {c + 1} 欄' for c in cols)}"
                                   f"的{e['payload'].get('signal', '標示')}{meant(e['payload'])}" for e, cols in here)
                    folded |= {e["id"] for e, _ in here}
                    out.append(fact(f"{lead}{line}{tail}", [n], topic, "program", [ref(n) | {"within": within}, *(ref(e) for e, _ in here)]))
        for n in nodes:
            if kind(n) == "table" or n["id"] in folded:
                continue
            elif t := text(n):
                listed[f"n{len(listed) + 1}"] = (n, t)
            else:
                dropped.append(Dropped(n["id"], "沒有可讀的文字（版面關係、頁首頁尾、整頁影像的 OCR）"))
        if not listed:
            continue
        role = lambda n: n["payload"].get("role") or kind(n)
        prompt = cfg["prompt"].format(topic=topic or "（無）", nodes="\n".join(f"{c} [{role(n)}] {t}" for c, (n, t) in listed.items())) + FORMAT
        ask = lambda cache=True: _parse(ctx.model.call(cfg["model"], [{"role": "user", "content": [{"type": "text", "text": prompt}]}], cache=cache, temperature=0,
                                                       max_tokens=cfg["max_tokens"],
                                                       response_format={"type": "json_schema", "json_schema": {"name": "facts", "schema": SCHEMA}}))
        data = ask() or ask(False) or {"facts": [], "skipped": []}  # 回覆不是合格的 JSON 時重問一次
        # ponytail: 核對不通過的事實直接丟掉，不帶著問題重問；實測丟掉的比例高時再加。
        good, problems, cited = 0, [], set()
        for f in data["facts"]:
            refs = f.get("refs") if isinstance(f, dict) else None
            body = " ".join(str(f.get("text", "")).split()) if isinstance(f, dict) else ""
            if not body or not isinstance(refs, list) or not refs or any(c not in listed for c in refs):
                problems.append(f"引用不存在的代號或格式不符：{json.dumps(f, ensure_ascii=False)[:60]}")
            elif bad := unsupported(body, topic + "".join(listed[c][1] for c in refs)):
                problems.append(f"「{body[:30]}」含引用的元素裡沒有的 {'、'.join(bad[:3])}")
            else:
                members = [listed[c][0] for c in dict.fromkeys(refs)]
                good, cited = good + 1, cited | {n["id"] for n in members}
                out.append(fact(body, members, topic, "model", [ref(n) for n in members]))
        for s in data["skipped"]:
            if isinstance(s, dict) and s.get("ref") in listed and listed[s["ref"]][0]["id"] not in cited:
                dropped.append(Dropped(listed[s["ref"]][0]["id"], str(s.get("reason", ""))[:100] or "model 略過"))
        anchor = (title or next(iter(listed.values()))[0])["id"]
        if problems:
            checks.append(Check("warning", "fact_rejected", anchor, f"第 {page} 頁：{len(problems)} 筆事實未通過核對；{problems[0]}"))
        if not good:
            checks.append(Check("error", "no_fact", anchor, f"第 {page} 頁：有內容但沒有任何事實通過核對"))
    return StageResult(outputs=out, checks=checks, dropped=dropped)
