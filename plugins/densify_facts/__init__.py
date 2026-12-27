"""Densify 原子事實 [D139]：把每一頁拆成一句一件事、可以單獨閱讀的陳述（core/unit.fact），位置精確到它依據的元素。

- 表格由程式逐列拆：每個資料列一筆，寫成「表頭：值」，空白寫「無」，合併儲存格的值註明同上、同左，位置指到該列。不呼叫 model。
- 資料清單（layout: list，general-pipeline-formats design 5.1、5.2）不逐列拆：程式產生一筆表說明（kmp.sheets.describe）。
  平均長度超過 long_text_chars 的文字欄，與鍵欄一起逐列產生事實。頁上只剩 sheet 名稱時不問 model。
- 其餘內容一頁呼叫一次 model，回覆事實與它引用的元素代號。程式核對：引用的代號存在、事實裡的數字與代號出自引用的元素。
  引用的元素沒有依據時，改引用同一頁有依據、而且文字相近的元素，記 info fact_refs_repaired（stage 9 實測）。
  不通過的不產出並記 warning；一頁沒有任何事實（含表格的事實）時記 error。頁單元（core.densify.basic）仍在，內容不會因此消失。
- 頁上除了表格只剩主題（例如 sheet 名稱）時不問 model：主題已是每列事實的開頭。還有其他小標題時照常問。
- 回覆不是合格的 JSON 時，元素分成兩半，每一半問一次。仍失敗的一半記 error fact_reply_invalid。
- 每個輸入不是被引用，就是列為略過並附原因；兩者皆非的由框架記 input_unaccounted。
輸出的格式與核對寫在程式裡，不能由設定改變 [D122]。
"""
import json
import re

from kmp import sheets, tables
from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult
from kmp.reading import grams, kind, meant, reader, unsupported

NEAR = 0.5  # 改引用別的元素時，事實的字元 2-gram 至少有這個比例出現在那個元素裡。只有數字剛好相同的元素不算依據


def schema(codes: list[str]) -> dict:
    """回覆的格式，codes 是這次送出的元素代號。refs 只能是這些代號。清單有長度上限：沒有上限時 model 可能重複列同樣的代號，直到 max_tokens（stage 9 實測）。"""
    n, ref = len(codes), {"enum": list(codes)}
    return {"type": "object", "required": ["facts", "skipped"], "properties": {
        "facts": {"type": "array", "items": {"type": "object", "required": ["text", "refs"], "properties": {
            "text": {"type": "string"}, "refs": {"type": "array", "items": ref, "minItems": 1, "maxItems": n}}}},
        "skipped": {"type": "array", "maxItems": n, "items": {"type": "object", "required": ["ref", "reason"], "properties": {
            "ref": ref, "reason": {"type": "string"}}}}}}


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


def listing(n: Record, lead: str, topic: str, cfg: dict, fact, ref) -> list[Draft]:
    """一張資料清單：一筆表說明，加上長文字欄的逐列事實（design 5.1、5.2）。"""
    loc = n["lineage"]["locators"][0]
    sheet = loc.get("anchor", "").removeprefix("sheet:")
    t = sheets.listing(*sheets.cells(n["payload"], typed=True), source=loc["source"], sheet=sheet, range_=loc["range"],
                       total=n["payload"].get("total_rows"), hidden_rows=n["payload"].get("hidden_rows"))
    out = [fact(sheets.describe(t, cfg["sample_rows"], cfg["top_values"]), [n], topic, "program", [ref(n)])]
    # ponytail: 門檻 long_text_chars 沒有依據（design 5.2）。長文字欄很多時一列一筆事實可能很長，要量測後再決定要不要每欄各一筆
    long = [c for c in t["columns"] if c["kind"] == "文字" and c["nonnull"]
            and sum(len(c["shown"][i]) for i, v in enumerate(c["values"]) if v is not None) / c["nonnull"] > cfg["long_text_chars"]]
    if not long:
        return out
    key = next((c for c in t["columns"] if c not in long and c["nonnull"] == c["distinct"] == len(t["records"])), t["columns"][0])
    for i, (row, _) in enumerate(t["records"]):
        parts = [f"{c['label']}：{c['shown'][i]}" for c in [key] + [c for c in long if c is not key]
                 if c is key or c["values"][i] is not None]
        if len(parts) > (key not in long):
            within = {"range": f"{t['first_col']}{row}:{t['last_col']}{row}", "anchor": f"sheet:{sheet} row:{row}"}
            out.append(fact(lead + " ".join("；".join(parts).split()), [n], topic, "program", [ref(n) | {"within": within}]))
    return out


def derived(nodes: list[Record]) -> list[str]:
    """事實的取得方式（design 7.4 第 3、4 點）：引用 OCR 讀出的 node（OCR 文字、影像表格、掃描頁）是 ocr，引用圖片描述是 figure，
    描述裡有「≈」時另加 chart_estimate。原生的文字、表格與 chart 沒有。"""
    out = set()
    for n in nodes:
        if kind(n) == "ocr" or n["payload"].get("origin") == "ocr":
            out.add("ocr")
        if kind(n) == "figure":
            out |= {"figure"} | ({"chart_estimate"} if "≈" in n["payload"].get("text", "") else set())
    return sorted(out)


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
        got = derived(nodes)  # 只在有值時加欄位：原生內容的事實 payload 不變，id 不變
        return Draft("core/unit.fact@0", {"origin": origin, "text": tag + body, "topic": topic}
                     | ({"visibility": "retained", "retained_as": kept[0]} if kept else {}) | ({"derived": got} if got else {}), support)

    for page, nodes in sorted(pages.items()):
        shown = next((l["label"] for n in nodes if (l := n["lineage"]["locators"][0]).get("label")), f"第 {page} 頁")  # txt、md：第 N 行起
        title = next((n for role in ("title", "heading") for n in nodes if kind(n) == "text" and n["payload"]["role"] == role), None)
        topic = " ".join(title["payload"]["text"].split()) if title else ""
        lead, listed, folded = f"{topic}：" if topic else "", {}, set()
        # 裁決過意義的儲存格 [D145]：表格 id -> [(標示, 涵蓋的格)]；寫進該列事實的句尾
        judged = {}
        for e in nodes:
            if kind(e) == "structure" and e["payload"]["kind"] == "emphasis" and "meaning" in e["payload"] and e["payload"].get("cells"):
                judged.setdefault(e["payload"]["members"][0], []).append(e)
        lists = [n for n in nodes if kind(n) == "table" and n["payload"].get("layout") == "list"]
        before = len(out)
        for n in lists:
            out += listing(n, lead, topic, cfg, fact, ref)
        for n in nodes:
            if kind(n) == "table" and n["payload"].get("layout") != "list":  # 表格本來就是結構化的：程式拆不會漏列、不會改數字 [D139]
                loc, rows = n["lineage"]["locators"][0], rows_of(n["payload"])
                if rows is None:
                    checks.append(Check("warning", "table_header_unclear", n["id"], f"{shown}：判斷不出表頭，整張表保留為一筆"))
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
        tabled = len(out) - before  # 程式由表格產生的事實
        if tabled and all(n is title for n, _ in listed.values()):  # 頁上只剩主題（sheet 名稱）。其他小標題可能帶內容
            dropped += [Dropped(n["id"], "只有標題，表格已由程式處理") for n, _ in listed.values()]
            continue
        if not listed:
            continue
        role = lambda n: n["payload"].get("role") or kind(n)
        anchor = (title or next(iter(listed.values()))[0])["id"]

        def ask(codes: list[str]) -> tuple[dict | None, int]:
            prompt = cfg["prompt"].format(topic=topic or "（無）", nodes="\n".join(f"{c} [{role(listed[c][0])}] {listed[c][1]}" for c in codes)) + FORMAT
            reply = ctx.model.call(cfg["model"], [{"role": "user", "content": [{"type": "text", "text": prompt}]}], temperature=0, max_tokens=cfg["max_tokens"],
                                   response_format={"type": "json_schema", "json_schema": {"name": "facts", "schema": schema(codes)}})
            return _parse(reply), len(reply)

        # 回覆不是合格的 JSON（常見原因是超過 max_tokens 被截斷）：節點分成兩半，每一半問一次。只剩一個節點時不再分。
        # ponytail: 只分一次。一半仍失敗時記 fact_reply_invalid，不再往下分。這一半的內容仍在頁單元裡。
        answers, invalid = [], 0
        data, size = ask(codes := list(listed))
        for part in [codes] if data or len(codes) == 1 else [codes[:len(codes) // 2], codes[len(codes) // 2:]]:
            if part is not codes:
                data, size = ask(part)
            if data:
                answers.append((data, set(part)))
            else:
                invalid += 1
                checks.append(Check("error", "fact_reply_invalid", anchor,
                                    f"{shown}：{len(part)} 個元素的回覆不是合格的 JSON（{size} 字），可能超過 max_tokens（{cfg['max_tokens']}）"))
        # ponytail: 核對不通過的事實直接丟掉，不帶著問題重問；實測丟掉的比例高時再加。
        good, problems, cited, repaired = 0, [], set(), 0
        basis = lambda refs: "\n".join([topic, *(listed[c][1] for c in refs)])  # 換行分隔：「…12」接「34…」不變成 1234

        def repoint(body: str, refs: list[str], asked: set[str]) -> list[str] | None:
            """引用錯了元素（stage 9 實測：全部引用標題行）：同一頁文字最接近、單獨就有依據的元素，沒有時是在原引用之外補一個元素。"""
            # ponytail: 最多補一個元素。依據分在兩個以上未引用的元素時照舊丟掉
            want = grams(body)
            near = lambda r: len(want & grams(basis(r))) / len(want)
            for options in ([[c] for c in listed if c in asked], [[*refs, c] for c in listed if c in asked and c not in refs]):
                if found := [r for r in options if near(r) >= NEAR and not unsupported(body, basis(r))]:
                    return max(found, key=near)
            return None
        for f, asked in ((f, asked) for data, asked in answers for f in data["facts"]):
            refs = f.get("refs") if isinstance(f, dict) else None
            body = " ".join(str(f.get("text", "")).split()) if isinstance(f, dict) else ""
            if not body or not isinstance(refs, list) or not refs or any(c not in asked for c in refs):
                problems.append(f"引用不存在的代號或格式不符：{json.dumps(f, ensure_ascii=False)[:60]}")
                continue
            if (bad := unsupported(body, basis(refs))) and (fix := repoint(body, refs, asked)):
                refs, bad, repaired = fix, [], repaired + 1
            if bad:
                problems.append(f"「{body[:30]}」含引用的元素裡沒有的 {'、'.join(bad[:3])}")
            else:
                members = [listed[c][0] for c in dict.fromkeys(refs)]
                good, cited = good + 1, cited | {n["id"] for n in members}
                out.append(fact(body, members, topic, "model", [ref(n) for n in members]))
        for s in (s for data, _ in answers for s in data["skipped"]):
            if isinstance(s, dict) and s.get("ref") in listed and listed[s["ref"]][0]["id"] not in cited:
                dropped.append(Dropped(listed[s["ref"]][0]["id"], str(s.get("reason", ""))[:100] or "model 略過"))
        if problems:
            checks.append(Check("warning", "fact_rejected", anchor, f"{shown}：{len(problems)} 筆事實未通過核對；{problems[0]}"))
        if repaired:
            checks.append(Check("info", "fact_refs_repaired", anchor, f"{shown}：{repaired} 筆事實引用的元素沒有它的數字或代號，改由程式加上同一頁有依據的元素"))
        if not good and not invalid and not tabled:  # 回覆不合格的已經記了 fact_reply_invalid。表格已產生事實的頁不算沒有事實
            checks.append(Check("error", "no_fact", anchor, f"{shown}：有內容但沒有任何事實通過核對"))
    return StageResult(outputs=out, checks=checks, dropped=dropped)
