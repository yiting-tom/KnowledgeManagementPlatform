"""Densify 原子事實 [D139]：把每一頁拆成一句一件事、可以單獨閱讀的陳述（core/unit.fact），位置精確到它依據的元素。

- 表格由程式逐列拆：每個資料列一筆，寫成「表頭：值」，空白寫「無」（程式在那一格讀到標記時寫看到的標記，例如「紅色方塊」），合併儲存格的值註明同上、同左，位置指到該列。不呼叫 model。
- 資料清單（layout: list，general-pipeline-formats design 5.1、5.2）不逐列拆：程式產生一筆表說明（kmp.sheets.describe）。
  平均長度超過 long_text_chars 的文字欄，與鍵欄一起逐列產生事實。頁上只剩 sheet 名稱時不問 model。
- 程式讀出的標記（core.extract.marks 的 structure，kind: mark、origin: program）由程式寫成事實，一個標記一句，不放進提示 [D290]。
  例外：標記在沒有文字的儲存格時，寫進那一列的事實，不另外寫一句。否則一句寫「無」，一句寫「紅色」，綜合時會當成矛盾。
  model 改寫時會引用標記卻漏掉它的顏色，沒有 check 會發現。只寫看得到的東西，不解釋意思。support 是被標記的元素與標記。
  一頁超過 MARKED 句時，其餘的每 JOINED 句合成一筆，記 info fact_marks_joined。內容不會少。model 讀出的標記照舊送給 model。
- 各頁互不相依，所以用 ctx.map 同時處理（上限是 KMP_WORKERS），結果依頁序合併，和逐頁處理相同 [D270]。
- 其餘內容一頁呼叫一次 model，回覆事實與它引用的元素代號。程式核對：引用的代號存在、事實裡的數字與代號出自引用的元素。
  引用的元素沒有依據時，改引用同一頁有依據、而且文字相近的元素，記 info fact_refs_repaired（stage 9 實測）。
  一頁沒有任何事實（含表格的事實）時記 error no_fact。頁單元（core.densify.basic）仍在，內容不會因此消失。
- 版面的字不進事實：在三頁以上同一個位置重複的文字，帶頁碼的不問 model，不帶頁碼的只在第一次出現的頁問（_running）。
  句首的元素代號與自己這一頁的頁碼由程式去掉（_clean）。去不掉的當成不通過。
- 不通過的事實、沒有被引用也沒有略過的元素，附上問題向 model 重問一次。每頁最多一次。重問的回覆同樣要通過核對。
  仍不通過的每一筆記一個 warning fact_rejected，帶整句與原因。
- 正文是標題以外、有 LOST_WORDS 個詞以上的元素。重問後正文仍沒有被引用也沒有略過時，程式用它的原文補一筆事實（origin: program），
  記 warning fact_content_lost [D265]。原文可能缺前後文。比較短的不補，只有框架的 input_unaccounted。
  model 略過正文時也重問，仍略過的記 warning fact_content_skipped，帶它的理由。
- 一頁沒有任何 model 事實時記 error no_fact，即使程式補了原文：整頁失敗要有人看。例外：頁上剛好一個正文，而且已補上 [D265]。
- 頁上除了表格只剩主題（例如 sheet 名稱）時不問 model：主題已是每列事實的開頭。還有其他小標題時照常問。
- 回覆不是合格的 JSON 時，元素分成兩半，每一半問一次。仍失敗的一半記 error fact_reply_invalid。
- 每個輸入不是被引用，就是列為略過並附原因；兩者皆非的由框架記 input_unaccounted。
- 圖表的描述有數值沒有名稱時（core.extract.figure 的 unpaired），model 看不到這些數值：描述去掉那幾行與提到它們的句子，
  同一張圖的 OCR 去掉數字。OCR 依高度排列，和類別的順序不同，model 會依它配對而配錯。依據裡沒有這些數值，寫了也不會通過核對。
  這些數值由程式寫成一筆事實，並說明沒有對應的項目，排列的順序也沒有意義。同一頁別的元素寫了的配對照常使用。
輸出的格式與核對寫在程式裡，不能由設定改變 [D122]。
"""
import json
import re
import unicodedata

from kmp import sheets, tables
from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult
from kmp.reading import flat, grams, kind, meant, reader, unsupported, unverified

BOXES = "□☐▢❏❑"  # 文字裡的方格，和 core.extract.marks 相同
NEAR = 0.5  # 改引用別的元素時，事實的字元 2-gram 至少有這個比例出現在那個元素裡。只有數字剛好相同的元素不算依據
# 沒有交代的元素至少有這麼多詞才算遺失正文。一個漢字、一個英文單字、一個數字各算一個詞。
# 依據：sample-02 沒有交代的 40 個元素中，條列的正文都有 10 個詞以上，圖上的標籤與短句（wafer、② Impact zone）都在 7 個以下。
# ponytail: 只看長度。短的正文（「leak rate 超 spec 64%」）遺失時不補原文。元素有一筆事實就算有交代，同一個元素少掉的其他事實只有 fact_rejected
LOST_WORDS = 8
# 一頁的標記最多各寫成幾筆事實。超過時每 JOINED 句合成一筆，標記多的頁才不會佔滿分群的抽樣。
# ponytail: 兩個值沒有依據。合成的簡報一頁最多 8 個標記。有標記更多的真實簡報後再量
MARKED, JOINED = 20, 10
RUNNING_PAGES = 3  # 至少在這麼多頁的同一個位置重複，才算每頁重複的版面文字


def _words(text: str) -> int:
    return len(re.findall(r"[\u3400-\u9fff]|\d+(?:\.\d+)?|[^\W\d\u3400-\u9fff]+", unicodedata.normalize("NFKC", text)))


def _running(nodes: list[Record]) -> set[str]:
    """每頁重複的版面文字（範本以外、作者自己貼的頁首頁尾與頁碼）的 id：遮住自己的頁碼後文字相同、位置相同，在 RUNNING_PAGES 頁以上出現。
    帶頁碼的每一頁都算。不帶頁碼的第一次出現不算，內容不會因此消失。"""
    # ponytail: 頁碼要等於實際的頁次，位置要相同（四捨五入到百分之一）。頁碼從別的數起算、或沒有位置的格式認不出來，照舊送給 model。
    # 「Step 1」「Step 2」「Step 3」剛好在第 1、2、3 頁的同一個位置時，會被當成頁碼而不問（主題除外）。
    seen = {}
    for n in nodes:
        loc = n["lineage"]["locators"][0]
        if kind(n) == "text" and "region" in loc:
            masked = re.sub(rf"(?<!\d)0*{loc['page']}(?!\d)", "\0", flat(n["payload"]["text"]))
            seen.setdefault((masked, *(round(v, 2) for v in loc["region"])), {})[loc["page"]] = n["id"]
    return {i for (masked, *_), at in seen.items() if len(at) >= RUNNING_PAGES
            for page, i in at.items() if "\0" in masked or page != min(at)}


CODE = r"(?<![A-Za-z0-9_-])n\d+(?![A-Za-z0-9_-])"  # 元素代號。區分大小寫：N2 是原文的字


def _clean(body: str, page: int, source: str) -> str:
    """去掉 model 寫進句子的版面用語：括號裡與句首的元素代號、自己這一頁的頁碼。原文有同樣的字時不動。"""
    # ponytail: 只處理不影響句意的位置。句子中間的代號（「甲是 n1 的主題」）留著，由 _leaked 擋下後重問
    many = rf"{CODE}(?:\s*(?:與|和|及|、|,|，)\s*{CODE})*"
    if _leaked(body, source):
        body = re.sub(rf"\s*[（(]\s*{many}\s*[)）]", "", body)
        body = re.sub(rf"^(根據|依據)?\s*{many}\s*(?:所示的?|描述了?|顯示了?|說明了?|指出|記載|的)?\s*[，,：:]?\s*(?=\S)", lambda m: f"{m[1]} " if m[1] else "", body)
    own = rf"第\s*0*{page}\s*[頁页]"
    if not re.search(own, source):
        body = re.sub(rf"^(?:在)?{own}\s*(?:記載|列出|說明|顯示|的)?\s*[，,：:]?\s*(?=\S)", "", body)
        body = re.sub(rf"\s*在?{own}", "", body)
    return body.strip()


def _leaked(body: str, source: str) -> list[str]:
    """句子裡的元素代號，原文沒有同樣的字的。"""
    return [c for c in dict.fromkeys(re.findall(CODE, body)) if not re.search(rf"(?<![A-Za-z0-9_-]){c}(?![A-Za-z0-9_-])", source)]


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
refs 與 ref 只能使用上面列出的代號。代號只寫在 refs 與 ref，不要寫進 text。"""
RETRY = """

你上一次的回覆有以下問題。這一次只處理這些問題：facts 只放修正後的句子，以及沒有交代的元素的事實。其他事實已經收下，不要再輸出。
"""
TAGS = {"hidden_container": "〔隱藏的投影片〕", "notes": "〔備忘稿〕"}  # 作者保留、但不在畫面上的內容 [D129]


def _col(n: int) -> str:
    return (_col((n - 1) // 26) if n > 26 else "") + chr(65 + (n - 1) % 26)


def rows_of(p: dict, drawn: dict[tuple[int, int], str]) -> list[tuple[int, str]] | None:
    """表格的每個資料列 ->（列, 「表頭：值；…」）。判斷不出表頭時回傳 None。drawn：沒有文字的儲存格 -> 程式在那一格看到的標記。"""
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
            value = (" ".join(d["text"].split()) or drawn.get((d["row"], d["col"])) or "無") + (f"（{tint}底）" if tint and tint not in "黑白灰" else "")  # 空白代表「無」
            value += "（同上）" if d["row"] < r else "（同左）" if d["col"] < c else ""  # 合併儲存格的值適用於它涵蓋的每一格
            parts.append(f"{name or f'第 {c + 1} 欄'}：{value}")
        out.append((r, "；".join(parts)))
    return out


DREW = {"check": "用勾標出", "cross": "用叉標出", "circle": "用圈標出", "frame": "用框標出", "underline": "用底線標出", "arrow": "用箭頭指向",
        "highlight": "用色塊標出", "other": "標出"}
IN_CELL = {"check": "勾", "cross": "叉", "circle": "圓圈", "frame": "框", "underline": "底線", "arrow": "箭頭指向這一格", "highlight": "色塊"}


def colored(p: dict) -> str:
    """有顏色的標記：「紅色方塊」。有圖例時加上圖例的字。"""
    return f"{p['color']}色{p['shape']}" + (f"（和「{' '.join(p['like'].split())}」旁邊的圖形同色）" if p.get("like") else "")


def in_cells(table: Record, marks: list[Record]) -> dict[tuple[int, int], list[Record]]:
    """沒有文字的儲存格（起點）-> 只標到這一格的標記。這些標記寫進那一列的事實，不另外寫一句 [D290]。"""
    # ponytail: 標到整列的、有勾選結果的、在表頭的標記照舊另外寫一句
    grid, out = tables.layout(table["payload"]["cells"]), {}
    for m in marks:
        p = m["payload"]
        if p["members"][-1] != table["id"] or "cell" not in p or "checked" in p or p.get("note") or p["cell"]["row"] < table["payload"]["header_rows"]:
            continue
        at = p["cell"]["row"], p["cell"]["col"]
        d = grid.get(at, {"text": "", "row": at[0], "col": at[1]})
        if not d["text"].strip() and (p.get("color") or p["mark"] in IN_CELL):
            out.setdefault((d["row"], d["col"]), []).append(m)
    return out


def seen(mark: Record, nodes: dict[str, Record]) -> tuple[str, list[Record]]:
    """程式讀出的一個標記 ->（看得到的事實, 它標到的元素）。nodes：id -> 這一頁的元素，圖片的 id 對到它的描述或 OCR。只寫看得到的，不解釋意思 [D290]。"""
    p, line = mark["payload"], lambda s: " ".join(s.split())
    target = nodes.get(p["members"][-1])
    # 最後一個是被標記的元素。勾選另有選項的文字。其餘是標記本身
    on = [nodes[i] for i in p["members"] if i in nodes and (nodes[i] is target or "checked" in p and nodes[i]["id"] == i)]
    text = target["payload"].get("text", "") if target else ""
    # 圖片與圖表的文字是描述，可能很長：只取開頭
    whole = line(text) if target and kind(target) == "text" else line(text)[:40]
    part = line(p.get("target_text", ""))
    cell = p.get("cell")
    where = f"表格（列：{cell.get('row_header') or cell['row'] + 1}；欄：{cell.get('col_header') or cell['col'] + 1}）" if cell else f"「{whole or '圖形'}」"
    if "checked" in p:
        ask = line(re.split(f"[{BOXES}]", text)[0]).rstrip(":： ") if not cell and re.search(f"[{BOXES}]", text) else ""  # 「是否空腹：□是 □否」的題目
        said = [f"{word}{'、'.join(f'「{o}」' for o in p[key])}" for key, word in (("checked", "已勾選"), ("unchecked", "未勾選")) if p.get(key)]
        return f"{where if cell else ask or '方格勾選'}：{'；'.join(said)}", on
    if p.get("color"):
        beside = "" if cell or p["shape"] == "底色" else "旁邊"
        return f"{where}{beside}的{p['shape']}是{p['color']}色" + (f"，和「{line(p['like'])}」旁邊的圖形同色" if p.get("like") else ""), on
    note = f"（{p['note']}）" if p.get("note") else ""
    if cell:
        return f"文件{DREW[p['mark']]}{where}" + (f"的「{part}」" if part else "") + note, on
    around = next((s for s in map(line, re.split(r"(?<=[。；;！？!?\n])", text)) if part and part in s), whole)  # 標到的字所在的那一句
    return f"文件{DREW[p['mark']]}「{part or whole or '圖形'}」{note}" + (f"，原文是「{around}」" if part and flat(around) != flat(part) else ""), on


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


def _sizes(text: str) -> list[float]:
    """text 裡每個數值的絕對值，依出現的順序：讀得懂千分位與指數（1.2e3、1.2×10³）。負號不算，OCR 常漏掉它。代號裡的數字不算。"""
    text = re.sub(r"[−–]", "-", unicodedata.normalize("NFKC", text))
    return [float(m[1].replace(",", "") + "e" + (m[2] or m[3] or "0")) for m in AMOUNT.finditer(text)]


# 前面可以有正負號。緊接在英數或「英數-」後面的是代號（KT-31），不是數值
AMOUNT = re.compile(r"(?<![A-Za-z0-9_.,])(?<![A-Za-z0-9]-)[-+]?(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?:[eE]([-+]?\d+)|\s*[x×]\s*10\s*\^?\s*([-+]?\d+))?")


def withheld(inputs: list[Record]) -> list[Record]:
    """有 unpaired 的圖表：描述與同一張圖的 OCR 換成不含那些數值的文字。其他 node 不變。"""
    # ponytail: 描述以句號、分號與換行切句，提到這些數值的整句都拿掉，剛好有相同數字的句子也是。原文仍在頁單元
    loose = {n["payload"]["target"]: {x for g in n["payload"]["unpaired"] for v in g["values"] for x in _sizes(v)}
             for n in inputs if kind(n) == "figure" and n["payload"].get("unpaired")}

    def described(p: dict) -> str:
        gone, out = {i for g in p["unpaired"] for i in range(g["lines"][0], g["lines"][1] + 1)}, []
        for i, line in enumerate(p["text"].split("\n")):
            if i not in gone:
                out.append(line if line.lstrip().startswith("|") else  # 同一張圖的其他表格有名稱
                           "".join(s for s in re.split(r"(?<=[。；;！？!?])|(?<=\.\s)", line) if not loose[p["target"]] & {*_sizes(s)}))
        return "\n".join(out).strip()

    def read(line: str, target: str) -> str:
        """去掉值與刻度：以數字開頭的行整行去掉，其他的行去掉那些數值。"""
        plain = re.sub(r"[−–]", "-", unicodedata.normalize("NFKC", line))
        if re.match(r"\W*\d", plain):
            return ""
        return AMOUNT.sub("", plain).strip() if loose[target] & {*_sizes(line)} else line

    def one(n: Record) -> Record:
        p = n["payload"]
        if p.get("target") not in loose or kind(n) not in ("figure", "ocr"):
            return n
        if kind(n) == "ocr":
            return n | {"payload": p | {"text": "\n".join(t for l in p["text"].split("\n") if (t := read(l, p["target"]))),
                                        "lines": [l | {"text": t} for l in p["lines"] if (t := read(l["text"], p["target"]))]}}
        return n | {"payload": p | {"text": described(p)}} if p.get("unpaired") else n
    return [one(n) for n in inputs] if loose else inputs


def unnamed(p: dict, ocr: str = "") -> list[str]:
    """沒有名稱的數值，每一組一句。只說有哪些值，不說大小。排列和描述、OCR 的順序都不同，讀的人才不會照順序配對。"""
    def mixed(vals: list[str]) -> list[str]:
        """只有兩個值時只有兩種排列，可能和 OCR 的相同，但不會和描述的相同。"""
        sizes, base = [x for v in vals for x in _sizes(v)[:1]], sorted(vals)
        order = [x for x in _sizes(ocr) if x in sizes]
        turns = [t for k in range(len(base)) if (t := base[k:] + base[:k]) != vals]
        return next((t for t in turns if [x for v in t for x in _sizes(v)[:1]] != order), turns[0] if turns else vals)
    known = {x for g in p["unpaired"] for v in g["values"] for x in _sizes(v)}
    first = p["text"].split("\n")[0].strip("#* ")
    title = "" if any(g["lines"][0] == 0 for g in p["unpaired"]) or len(first) > 80 or known & {*_sizes(first)} else first
    return [("／".join(dict.fromkeys(x for x in (title, g["label"]) if x)) or "圖表") + f"：圖上的值有 "
            + unverified("、".join(mixed(g["values"])), p.get("unsupported", [])) + "。圖片描述沒有寫出每個值屬於哪一個項目，這裡的順序也不代表項目的順序" for g in p["unpaired"]]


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
    loose = {n["id"]: n for n in inputs if kind(n) == "figure" and n["payload"].get("unpaired")}  # 原文
    read = {n["payload"].get("target"): n["payload"]["text"] for n in inputs if kind(n) == "ocr"} if loose else {}
    inputs = withheld(inputs)
    text, pages = reader(inputs), {}
    running = _running(inputs)
    for n in inputs:
        pages.setdefault(n["lineage"]["locators"][0]["page"], []).append(n)
    ref = lambda n: {"id": n["id"], "rev": n["version"]["rev"]}

    def fact(body: str, nodes: list[Record], topic: str, origin: str, support: list[dict]) -> Draft:
        kept = list(dict.fromkeys(n["payload"]["retained_as"] for n in nodes if n["payload"].get("visibility") == "retained"))
        tag = "".join(TAGS[k] for k in kept if k in TAGS and TAGS[k] not in body)
        got = derived(nodes)  # 只在有值時加欄位：原生內容的事實 payload 不變，id 不變
        return Draft("core/unit.fact@0", {"origin": origin, "text": tag + body, "topic": topic}
                     | ({"visibility": "retained", "retained_as": kept[0]} if kept else {}) | ({"derived": got} if got else {}), support)

    def one(item: tuple[int, list[Record]]) -> tuple[list, list, list]:
        """拆一頁，回傳這一頁的（outputs, checks, dropped）。不改動共用的狀態（ctx.map 的規定）：text、running 在送出之前已算完，只讀。"""
        (page, nodes), out, checks, dropped = item, [], [], []
        shown = next((l["label"] for n in nodes if (l := n["lineage"]["locators"][0]).get("label")), f"第 {page} 頁")  # txt、md：第 N 行起
        title = next((n for role in ("title", "heading") for n in nodes if kind(n) == "text" and n["payload"]["role"] == role), None)
        topic = " ".join(title["payload"]["text"].split()) if title else ""
        lead, listed, folded = f"{topic}：" if topic else "", {}, set()
        # 裁決過意義的儲存格 [D145]：表格 id -> [(標示, 涵蓋的格)]；寫進該列事實的句尾
        judged = {}
        for e in nodes:
            if kind(e) == "structure" and e["payload"]["kind"] == "emphasis" and "meaning" in e["payload"] and e["payload"].get("cells"):
                judged.setdefault(e["payload"]["members"][0], []).append(e)
        marks = [n for n in nodes if kind(n) == "structure" and n["payload"]["kind"] == "mark" and n["payload"]["origin"] == "program"]
        lists = [n for n in nodes if kind(n) == "table" and n["payload"].get("layout") == "list"]
        for n in lists:
            out += listing(n, lead, topic, cfg, fact, ref)
        for n in nodes:
            if kind(n) == "table" and n["payload"].get("layout") != "list":  # 表格本來就是結構化的：程式拆不會漏列、不會改數字 [D139]
                loc, drawn = n["lineage"]["locators"][0], in_cells(n, marks)
                rows = rows_of(n["payload"], {at: "、".join(dict.fromkeys(colored(m["payload"]) if m["payload"].get("color") else IN_CELL[m["payload"]["mark"]] for m in ms))
                                              for at, ms in drawn.items()})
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
                    cells = dict.fromkeys((d["row"], d["col"]) for c in range(n["payload"]["cols"]) for d in [grid.get((r, c), {"row": r, "col": c})])
                    inside = [m for at in cells for m in drawn.get(at, [])]
                    folded |= {e["id"] for e, _ in here} | {m["id"] for m in inside}
                    # 標記就在這一列：位置和表格的這一列相同，事實才留得住列的位置
                    whole = {k: v for k, v in loc.items() if k not in ("source", "page", "grid")} | within
                    out.append(fact(f"{lead}{line}{tail}", [n], topic, "program",
                                    [ref(n) | {"within": within}, *(ref(m) | {"within": whole} for m in inside), *(ref(e) for e, _ in here)]))
        for n in nodes:
            if n["id"] in loose:
                out += [fact(lead + body, [loose[n["id"]]], topic, "program", [ref(n)]) for body in unnamed(loose[n["id"]]["payload"], read.get(n["payload"]["target"], ""))]
        tabled = len(out)  # 程式由表格與沒有名稱的數值產生的事實
        if marks:
            by_id = {n["payload"]["target"]: n for n in nodes if kind(n) in ("ocr", "figure") and text(n)} | {n["id"]: n for n in nodes}
            lines = {}  # 句子 -> 依據。同樣的句子只寫一次
            for m in marks:
                body, on = seen(m, by_id)
                if m["id"] not in folded:  # 已寫進表格那一列的不重複
                    lines.setdefault(body, {}).update({n["id"]: n for n in [*on, m]})
                folded.add(m["id"])
                # 標記本身（符號 ✓，或貼上去的勾的描述與 OCR）也不問。勾選的題目與選項，句子已經全部寫出：
                # model 只看到「是否空腹：□是 □否」時會寫「是」已勾選（在匯出的 PDF 實測）
                *drawn, last = m["payload"]["members"]
                told = {n["id"] for n in on if kind(n) == "text"} if "checked" in m["payload"] else set()
                for n in nodes:
                    if n["id"] not in folded and n is not title and (n["id"] in told or n["id"] in drawn and kind(n) == "text" or n["payload"].get("target") in drawn):
                        folded.add(n["id"])
                        dropped += [] if n["id"] in told else [Dropped(n["id"], "是標記本身，已由程式寫成事實")]
            lines = list(lines.items())
            rest = [lines[i:i + JOINED] for i in range(MARKED, len(lines), JOINED)]
            for some in [*([x] for x in lines[:MARKED]), *rest]:
                on = {i: n for _, ns in some for i, n in ns.items()}
                out.append(fact(lead + "；".join(body for body, _ in some), list(on.values()), topic, "program", [ref(n) for n in on.values()]))
            if rest:
                checks.append(Check("info", "fact_marks_joined", marks[0]["id"], f"{shown}：有 {len(lines)} 句標記，第 {MARKED + 1} 句起每 {JOINED} 句合成一筆事實"))
        for n in nodes:
            if kind(n) == "table" or n["id"] in folded:
                continue
            elif n["id"] in running and n is not title:
                dropped.append(Dropped(n["id"], "每頁重複的版面文字"))
            elif t := text(n):
                listed[f"n{len(listed) + 1}"] = (n, t)
            elif n["id"] in loose:
                continue  # 只有沒有名稱的數值，已由程式寫成事實
            else:
                dropped.append(Dropped(n["id"], "沒有可讀的文字（版面關係、頁首頁尾、整頁影像的 OCR）"))
        if out and all(n is title for n, _ in listed.values()):  # 頁上只剩主題（sheet 名稱）。其他小標題可能帶內容
            dropped += [Dropped(n["id"], "只有標題，表格已由程式處理") for n, _ in listed.values() if all(s["id"] != n["id"] for d in out for s in d.support)]
            return out, checks, dropped
        if not listed:
            return out, checks, dropped
        role = lambda n: n["payload"].get("role") or kind(n)
        anchor = (title or next(iter(listed.values()))[0])["id"]

        def ask(codes: list[str], more: str = "", only: list[str] | None = None) -> tuple[dict | None, int]:
            prompt = cfg["prompt"].format(topic=topic or "（無）", nodes="\n".join(f"{c} [{role(listed[c][0])}] {listed[c][1]}" for c in codes)) + FORMAT + more
            reply = ctx.model.call(cfg["model"], [{"role": "user", "content": [{"type": "text", "text": prompt}]}], temperature=0, max_tokens=cfg["max_tokens"],
                                   response_format={"type": "json_schema", "json_schema": {"name": "facts", "schema": schema(only or codes)}})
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
        basis = lambda refs: "\n".join([topic, *(listed[c][1] for c in refs)])  # 換行分隔：「…12」接「34…」不變成 1234

        def repoint(body: str, refs: list[str], asked: set[str]) -> list[str] | None:
            """引用錯了元素（stage 9 實測：全部引用標題行）：同一頁文字最接近、單獨就有依據的元素，沒有時是在原引用之外補一個元素。"""
            # ponytail: 最多補一個元素。依據分在兩個以上未引用的元素時照舊丟掉
            want = grams(body)
            near = lambda r: len(want & grams(basis(r))) / len(want)
            alone, added = [[c] for c in listed if c in asked], [[*refs, c] for c in listed if c in asked and c not in refs]
            for options in (added, alone) if near(refs) >= NEAR else (alone, added):  # 原引用的文字相近時它是依據的一部分，留著
                if found := [r for r in options if near(r) >= NEAR and not unsupported(body, basis(r))]:
                    return max(found, key=near)
            return None

        def judge(data: dict, asked: set[str]) -> tuple[list, list, dict]:
            """（通過的事實 [(句子, 引用, 是否改過引用)], 不通過的 [(句子, 引用, 缺的字, 原因)], 略過的 {代號: 原因}）"""
            good, bad = [], []
            for f in data["facts"]:
                refs = f.get("refs") if isinstance(f, dict) else None
                body = " ".join(str(f.get("text", "")).split()) if isinstance(f, dict) else ""
                if not body or not isinstance(refs, list) or not refs or any(c not in asked for c in refs):
                    bad.append((body or json.dumps(f, ensure_ascii=False)[:200], [], [], "引用不存在的代號或格式不符"))
                    continue
                refs = list(dict.fromkeys(refs))
                body, fix = _clean(body, page, basis(refs)), None
                if leak := _leaked(body, basis(refs)):
                    bad.append((body, refs, leak, f"句子寫了元素代號 {'、'.join(leak)}"))
                elif (miss := unsupported(body, basis(refs))) and not (fix := repoint(body, refs, asked)):
                    bad.append((body, refs, miss, f"含引用的元素裡沒有的 {'、'.join(miss)}"))
                else:
                    good.append((body, fix or refs, bool(fix)))
            return good, bad, {s["ref"]: str(s.get("reason", ""))[:100] or "model 略過" for s in data.get("skipped", [])
                               if isinstance(s, dict) and s.get("ref") in asked}

        good, bad, skip, codes = [], [], {}, [c for c in listed if any(c in asked for _, asked in answers)]
        for data, asked in answers:
            g, b, s = judge(data, asked)
            good, bad, skip = good + g, bad + b, skip | s
        cited = lambda: {c for _, refs, _ in good for c in refs}
        left = lambda: [c for c in codes if c not in skip and listed[c][0] is not title and c not in cited()]  # 主題已寫在每筆事實

        def content(some) -> list[str]:
            """some 之中沒有被引用的正文（LOST_WORDS）。標題不算。同一張圖的 OCR 與描述，有一個被引用就算有交代。"""
            pictures = {listed[c][0]["payload"].get("target") for c in cited()} - {None}
            return [c for c in some if c not in cited() and _words(listed[c][1]) >= LOST_WORDS and role(listed[c][0]) not in ("title", "heading")
                    and listed[c][0]["payload"].get("target") not in pictures]
        doubt = content(skip)  # model 會把備忘稿與操作步驟當成沒有資訊而略過（實測）
        new = left() + doubt
        if bad or new:
            lines = [f"- 「{body}」（{'、'.join(refs) or '沒有合格的引用'}）：{why}" for body, refs, _, why in bad]
            lines += [f"- 這些元素沒有被任何通過的事實引用，也沒有略過：{'、'.join(left())}"] if left() else []
            lines += [f"- 這些元素有內容，卻被略過：{'、'.join(doubt)}。請改寫成事實。真的沒有資訊時才再略過"] if doubt else []
            # 沒有限制時 model 會重寫整頁（實測），所以引用只能是有問題的元素，也只收引用了 new、或改正了某一句的事實
            about = {*new, *(c for _, refs, *_ in bad for c in refs)}
            data, _ = ask(codes, RETRY + "\n".join(lines), [c for c in codes if c in about])
            fixed, again, more = judge(data, set(codes)) if data else ([], [], {})
            shape = lambda t: grams(re.sub(r"\d+(?:\.\d+)?", "#", t))
            # t 講了和 b 同一件事：除了 b 缺的字，數字與代號都在，文字相近
            same = lambda b, t: set(unsupported(b[0], t)) <= set(b[2]) and len(shape(b[0]) & shape(t)) >= NEAR * len(shape(t))
            fixed = [g for g in fixed if set(g[1]) & set(new) or any(same(b, g[0]) for b in bad)]
            repeated = {b[0] for b in again}
            bad = [b for b in bad if b[0] not in repeated and not any(same(b, t) for t, *_ in fixed)] + again
            have = {flat(t) for t, *_ in good}
            good += [g for g in fixed if flat(g[0]) not in have]
            # 事實沒有通過的元素有內容，model 重問時才改成略過的不算
            skip |= {c: why for c, why in more.items() if not any(c in refs for _, refs, *_ in bad)}
        for body, refs, _ in good:
            members = [listed[c][0] for c in refs]
            out.append(fact(body, members, topic, "model", [ref(n) for n in members]))
        dropped += [Dropped(listed[c][0]["id"], why) for c, why in skip.items() if c not in cited()]
        checks += [Check("warning", "fact_rejected", anchor, f"{shown}：「{body}」{why}") for body, _, _, why in bad]
        if repaired := sum(fix for *_, fix in good):
            checks.append(Check("info", "fact_refs_repaired", anchor, f"{shown}：{repaired} 筆事實引用的元素沒有它的數字或代號，改由程式加上同一頁有依據的元素"))
        excerpt = lambda c: " ".join(listed[c][1].split())[:200]
        lost = content(left())
        for c in lost:  # 內容不能消失：用原文補一筆 [D265]
            n, body = listed[c]
            out.append(fact(lead + " ".join(body.split()), [n], topic, "program", [ref(n)]))
            checks.append(Check("warning", "fact_content_lost", n["id"], f"{shown}：重問後仍沒有事實，已由程式用原文補上，可能缺前後文：{excerpt(c)}"))
        checks += [Check("warning", "fact_content_skipped", listed[c][0]["id"], f"{shown}：重問後 model 仍略過（{skip[c]}）：{excerpt(c)}")
                   for c in content(doubt) if c in skip]
        only = lost and len(content(listed)) == 1  # 頁上唯一的正文已補上：只有一句話的頁很常見，不算整頁失敗 [D265]
        if not good and not invalid and not tabled and not only:  # 回覆不合格的已經記了 fact_reply_invalid。表格已產生事實的頁不算沒有事實
            checks.append(Check("error", "no_fact", anchor, f"{shown}：有內容但沒有任何事實通過核對"))
        return out, checks, dropped

    result = StageResult()
    for out, checks, dropped in ctx.map(one, sorted(pages.items())):  # 各頁互不相依，同時問。結果依頁序合併，和逐頁問相同 [D270]
        result.outputs += out
        result.checks += checks
        result.dropped += dropped
    return result
