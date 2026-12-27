"""把 Extract 的共用 node 寫成可讀的文字，給 Densify 的 plugin 共用（plugin 之間不能互相 import）。只用標準函式庫。

元素之間的關係轉成句子（流程的方向、圖說歸屬、被強調的元素、疊在上面的標記 [D140]），其餘 node 取它的文字。
上下標與刪除線寫進文字；範本上每頁重複的頁首頁尾、只表示版面的關係回傳空字串。
長擷圖切成重疊的片時（core.extract.image），每一行 OCR 文字只歸給一片（tile_lines），重疊區的文字不會讀到兩次。
另有 model 輸出對原文的核對（flat、unsupported），原子事實與標示的裁決共用 [D139, D145]。
"""
import datetime
import re
import unicodedata
from decimal import Decimal, localcontext

from kmp import tables

WRAP = {"sup": ("^", ""), "sub": ("_", ""), "strike": ("~~", "~~（已刪除）")}
MARKS = {"check": "打勾", "cross": "打叉", "circle": "圈起來", "frame": "框起來", "underline": "畫底線", "arrow": "箭頭指向",
         "highlight": "以色塊標示", "other": "標記"}


DATE = re.compile(r"(?<!\d)(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})(?:\s*日)?(?!\d)")
SCAN = re.compile(  # 依序試：次方（10^-6）、數字、英數代號。整個 token 比對，不比子字串
    r"(?P<base>\d+(?:\.\d+)?)\s*\^\s*(?P<exp>[-+]?\d+)"
    r"|(?P<sign>(?<![A-Za-z0-9_.)%\]])[-+])?(?P<num>\d{1,3}(?:,\d{3})+(?!\d)(?:\.\d+)?|\d+(?:\.\d+)?(?:[eE][-+]?\d+)?|(?<!\d)\.\d+)"
    r"(?P<suffix>\s*(?:%|萬|万|億|亿|千))?"
    r"|(?P<code>[A-Za-z][A-Za-z0-9_]*(?:-[A-Za-z0-9_]+)*)")
UNIT = re.compile(r"[ \t]*([A-Za-zμΩ°]+)(?![A-Za-z0-9_-])")  # 緊接在數字後的單位。後面接 - 或數字的字是代號，不是單位
WORD = re.compile(r"[A-Za-zμΩ°]+")
SCALE = {"萬": 10 ** 4, "万": 10 ** 4, "億": 10 ** 8, "亿": 10 ** 8, "千": 10 ** 3}
ESTIMATE = re.compile(r"(?:≈|(?<![合契條条簽签節节公])[約约]\s*[為为是有在]?)\s*$")  # 估讀值的標記 [design 7.4]。「約為 94」和「約 94」相同，「合約為 94」不是估讀
UNVERIFIED = "〔未核對〕"  # 圖片描述中沒有核對過的數值 [D150, design 7.4]


def flat(text: str) -> str:
    """比對原文前的正規化：NFKC、小寫、去掉所有空白。"""
    return "".join(unicodedata.normalize("NFKC", text).lower().split())


def _tokens(text: str, percent: bool, dates: bool, source: bool) -> list[dict]:
    """text 裡的日期、數字與代號，依出現的順序。每個 token 的 keys 是比對用的值：同一個值的不同寫法有相同的 key。

    來源端（source）另外收：量級字的原數（1.2 萬也收 1.2）、日期的年月日（dates 開啟時）。
    """
    text = unicodedata.normalize("NFKC", text).replace("−", "-")
    out = []

    def add(m, end, keys, unit=None, kind="num"):
        before = text[:m.start()].rstrip()
        out.append({"start": m.start(), "text": m[0].strip(), "full": text[m.start():end].strip(), "keys": keys, "unit": unit, "kind": kind,
                    "est": bool(ESTIMATE.search(before[-4:])), "unverified": before.endswith(UNVERIFIED)})

    for m in DATE.finditer(text):
        y, mo, d = map(int, m.groups())
        try:
            datetime.date(y, mo, d)
        except ValueError:
            continue  # 不是日期：當成一般的數字
        surface = "".join(m[0].split())
        keys = {("date", y, mo, d)} if dates else {("date", surface)}
        add(m, m.end(), keys | ({Decimal(y), Decimal(mo), Decimal(d)} if dates and source else set()), kind="date")
        text = text[:m.start()] + " " * len(m[0]) + text[m.end():]  # 位置不變，日期的數字不再被當成數字
    for m in SCAN.finditer(text):
        if m["code"]:
            add(m, m.end(), {m["code"].casefold()}, kind="code")
            continue
        try:
            with localcontext() as c:
                c.prec = 60
                if m["base"]:
                    v = Decimal(m["base"]) ** int(m["exp"])
                else:
                    v = Decimal(m["num"].replace(",", "")) * (-1 if m["sign"] == "-" else 1)
                suffix = (m["suffix"] or "").strip()
                keys = {v * SCALE[suffix]} | ({v} if source else set()) if suffix in SCALE else {v}
                if percent and suffix == "%":
                    keys.add(v / 100)  # 15.3% 等於 0.153
        except ArithmeticError:  # 超出 Decimal 範圍的次方：只能比寫法
            keys = {m[0]}
        unit = UNIT.match(text, m.end())
        add(m, unit.end() if unit else m.end(), keys, unit[1].casefold() if unit else None)
    return sorted(out, key=lambda t: t["start"])


def unsupported(claim: str, source: str, *, percent: bool = True, dates: bool = True) -> list[str]:
    """claim 裡的數字、日期與英數代號（含數字的字串、全大寫的縮寫）之中，來源文字沒有依據的，依出現的順序回報 claim 的寫法 [design 7.1]。

    - 整個 token 比對：5 不因 15.3 通過，EX-1 不因 EX-12 通過。
    - 數值正規化後比對：千分位、尾零、科學記號、次方、正負號、中文量級字（萬、億、千）。
    - 不含數字的代號（ET）可以由來源代號的開頭整段（ET-97）支持。
    - percent：15.3% 等於 0.153。dates：2026-01-05、2026/1/5、2026年1月5日 相同，日期也提供年月日。兩者放寬比對，可以關掉。
    - 單位：同一個數在來源帶了別的單位，而陳述的單位不在來源任何地方時才擋。表格事實的單位常在表頭。
    - 估讀值：來源只以「≈」「約」寫出的數值，陳述也要帶「≈」或「約」[design 7.4]。
    - 來源中標了「〔未核對〕」的數值不算依據。
    數值對但關係錯的陳述（方向相反、中文數字「三倍」）仍會通過（design 第 13 節）。
    """
    index, codes = {}, set()
    for t in _tokens(source, percent, dates, True):
        if t["kind"] == "code":
            codes |= t["keys"]
        elif not t["unverified"]:
            for k in t["keys"]:
                index.setdefault(k, []).append(t)
    words = {w.casefold() for w in WORD.findall(unicodedata.normalize("NFKC", source))}
    miss = []
    for t in _tokens(claim, percent, dates, False):
        if t["kind"] == "code":
            name = t["text"]
            if name.isalpha() and any(c.startswith(name.casefold() + "-") for c in codes):
                continue  # 「ET 機台」出自 ET-97：代號開頭整段的字母。含數字的代號仍要完全相同
            if (any(ch.isdigit() for ch in name) or (len(name) > 1 and name.isupper())) and not t["keys"] & codes:
                miss.append(name)
            continue
        found = [s for k in t["keys"] for s in index.get(k, [])]
        units = {s["unit"] for s in found if s["unit"]}
        if (not found or (not t["est"] and all(s["est"] for s in found))
                or (t["unit"] and units and t["unit"] not in units and t["unit"] not in words)):
            miss.append(t["full"] if t["unit"] and units and t["unit"] not in units else t["text"])
    return miss


def grams(text: str) -> set[str]:
    """字元 2-gram 的集合（先 flat）。只有一個字時是那個字。"""
    t = flat(text)
    return {t[i:i + 2] for i in range(len(t) - 1)} or {t}


def similar(a: str, b: str) -> float:
    """字元 2-gram 的 Jaccard。Cluster 合併主題與 Synthesize 找 conflict 候選共用（design 8.1、8.2）。"""
    x, y = grams(a), grams(b)
    return len(x & y) / len(x | y)


def codes(text: str) -> list[str]:
    """text 裡的英數代號（含數字的字串、全大寫的縮寫），小寫，依出現的順序、不重複。規則和 unsupported 核對的代號相同。"""
    return list(dict.fromkeys(k for t in _tokens(text, False, False, False) if t["kind"] == "code"
                              and (any(ch.isdigit() for ch in t["text"]) or (len(t["text"]) > 1 and t["text"].isupper())) for k in t["keys"]))


def values(text: str) -> set:
    """text 裡數字與日期正規化後的值（1,234 與 1234.0 相同）。代號裡的數字不算。"""
    return {frozenset(t["keys"]) for t in _tokens(text, False, False, False) if t["kind"] != "code"}


def unverified(text: str, values: list[str]) -> str:
    """在 values 每一次出現的前面加「〔未核對〕」。以 NFKC 比對（全形也算），值要整個對上：93 不標 1993 裡的 93。原文的字不變。"""
    pieces = [unicodedata.normalize("NFKC", ch) for ch in text]
    at, pos = {}, 0  # NFKC 後的位置 -> 原文的位置
    for i, p in enumerate(pieces):
        at[pos], pos = i, pos + len(p)
    starts = set()
    for v in dict.fromkeys(unicodedata.normalize("NFKC", v) for v in values if v):
        after = r"(?!\d)(?![.,/:]\d)" if v[0].isdigit() else r"(?![A-Za-z0-9_])(?![-_][A-Za-z0-9])"  # 數字後可以黏單位
        starts |= {at[m.start()] for m in re.finditer(rf"(?<![A-Za-z0-9_])(?<![A-Za-z0-9][-.,/:]){re.escape(v)}{after}", "".join(pieces))
                   if m.start() in at}
    for i in sorted(starts, reverse=True):
        text = text[:i] + UNVERIFIED + text[i:]
    return text


def meant(p: dict) -> str:
    """裁決過的意義 [D145]：由上下文推得的用推測的語氣。"""
    return ("可能表示" if p["basis"] == "context" else "表示") + p["meaning"]


def kind(node) -> str:
    return node["type"].split("@")[0].split("/")[-1].split(".")[-1]


def marked(text: str, spans: list[dict]) -> str:
    """把上下標與刪除線寫進文字：10^-6、~~45 sccm~~（已刪除）。超連結附上網址。"""
    # ponytail: 粗體、顏色等強調不寫進文字，留給原子事實判斷它的意義。
    for s in sorted(spans, key=lambda s: -s["start"]):
        before, after = "".join(WRAP[m][0] for m in s["marks"] if m in WRAP), "".join(WRAP[m][1] for m in s["marks"] if m in WRAP)
        after += f"（{s['link']}）" if "link" in s else ""
        text = text[:s["start"]] + before + text[s["start"]:s["end"]] + after + text[s["end"]:]
    return text


TILE = re.compile(r"tile:\d+/\d+ ([xy]):(\d+)-(\d+)")  # core.extract.image 的片：沿哪一軸、起、迄（像素）


def _overlap(prev: list[str], nxt: list[str]) -> int:
    """前一片的結尾與後一片的開頭最長的重疊行數。兩端的行可能被切線切到，只讀出一部分：一行包含另一行就算相同。"""
    same = lambda a, b: a == b or bool(a and b and (a in b or b in a))
    for m in range(min(len(prev), len(nxt)), 0, -1):
        p, q = prev[-m:], nxt[:m]
        # ponytail: 只有一行重疊時要求完全相同，免得短的片段誤配。兩片的重疊區沒有讀到任何完整的行時會重複一行
        if p[1:-1] == q[1:-1] and (same(p[0], q[0]) and same(p[-1], q[-1]) if m > 1 else p[0] == q[0]):
            return m
    return 0


def tile_lines(inputs: list[dict]) -> dict[str, list[str]]:
    """長擷圖各片的 OCR：{ocr 的 id: 歸給這一片的行}。不是片的 OCR 不在其中。

    片的位置在 locator 的 anchor（「tile:2/12 y:1641-3585」）。OCR 的每一行都有位置時，行的中心落在哪一片的範圍就歸給哪一片：
    相鄰兩片以重疊區的中線為界。被切線切到的行在另一片完整出現，而且它的中心離那一片的邊比較遠，所以留下的是完整的那一行。
    有一行沒有位置時，改比對相鄰兩片的文字：後一片去掉和前一片結尾重疊的行，重疊的最後一行留後一片的（前一片的可能被切到）。
    """
    groups = {}
    for n in inputs:
        loc = next(iter(n.get("lineage", {}).get("locators") or [{}])) if kind(n) == "ocr" else {}
        if m := TILE.match(loc.get("anchor", "")):
            groups.setdefault((loc.get("source"), loc["page"], m[1]), []).append((int(m[2]), int(m[3]), n))
    kept = {}
    for (_, _, axis), tiles in groups.items():
        tiles.sort(key=lambda t: t[0])
        lines = [t[2]["payload"]["lines"] for t in tiles]
        if all(len(l.get("bbox") or ()) == 4 for ls in lines for l in ls):
            i = 1 if axis == "y" else 0
            for k, (a, b, n) in enumerate(tiles):
                lo = (a + tiles[k - 1][1]) / 2 if k else float("-inf")
                hi = (tiles[k + 1][0] + b) / 2 if k + 1 < len(tiles) else float("inf")
                kept[n["id"]] = [l["text"] for l in lines[k] if lo <= a + (b - a) * (l["bbox"][i] + l["bbox"][i + 2]) / 2 < hi]
            continue
        texts = [[l["text"] for l in ls] for ls in lines]
        head, tail = [0] * len(tiles), [0] * len(tiles)
        for k in range(1, len(tiles)):
            if m := _overlap(texts[k - 1], texts[k]):
                tail[k - 1], head[k] = 1, m - 1
        for k, (_, _, n) in enumerate(tiles):
            kept[n["id"]] = texts[k][head[k]:len(texts[k]) - tail[k]]
    return kept


def reader(inputs: list[dict]):
    """回傳 text(node) -> str。inputs 是同一次執行的全部 node：關係的成員要用其他 node 的文字稱呼。"""
    tiles = tile_lines(inputs)
    label = {n["id"]: " ".join(n["payload"]["text"].split())[:40] for n in inputs if n["payload"].get("text")}
    label |= {n["payload"]["target"]: label[n["id"]] for n in inputs if kind(n) in ("ocr", "figure") and n["id"] in label}  # 圖片以它的描述代表
    name = lambda i: f"「{label.get(i, '圖形')}」"
    grids = {n["id"]: n["payload"] for n in inputs if kind(n) == "table"}

    def cell(table: str, c: dict) -> str:  # 被標示的儲存格：列的第一格、欄的表頭、內容
        p = grids.get(table)
        if p is None:
            return f"第 {c['row'] + 1} 列第 {c['col'] + 1} 欄"
        g = tables.layout(p["cells"])
        row, head = g.get((c["row"], 0), {}).get("text", ""), tables.header(g, p["header_rows"], c["col"])
        return "／".join(x for x in (row, head) if x) + f"：{g.get((c['row'], c['col']), {}).get('text') or '（空白）'}"

    def text(n) -> str:
        p, what = n["payload"], kind(n)
        if what == "ocr":  # 整頁影像的 OCR 與原生文字重複，只取圖片的。長擷圖的片只取歸給它的行
            shown = "\n".join(tiles[n["id"]]) if n["id"] in tiles else p["text"]
            return f"圖中文字（OCR）：{shown}" if p.get("target_type") == "picture" and shown else ""
        if what == "figure":  # 描述中沒有核對過的數值標成〔未核對〕[D150, design 7.4]
            shown = unverified(p.get("text", ""), p.get("unsupported", []))
            return f"頁面上另有（僅來自整頁解讀）：{shown}" if p.get("figure_type") == "page" else shown
        if what == "structure":
            m, note = [name(i) for i in p["members"]], f"（{p['note']}）" if p.get("note") else ""
            if p["kind"] == "flow":
                return "\n".join(f"流程：{e.get('from_text') or '?'} {'→' if e.get('directed') else '—'} {e.get('to_text') or '?'}"
                                 for e in p.get("edges", []))
            if p["kind"] == "mark":  # 疊在其他元素上的標記 [D140]；members 的最後一個是被標記的元素
                where = (f"表格（列：{p['cell'].get('row_header') or p['cell']['row']}；欄：{p['cell'].get('col_header') or p['cell']['col']}）"
                         if "cell" in p else "" if "checked" in p else name(p["members"][-1]))
                if "checked" in p:
                    return (f"方格勾選{'：' + where if where else ''}：已勾選{'、'.join(f'「{o}」' for o in p['checked']) or '（無）'}"
                            + (f"；未勾選{'、'.join(f'「{o}」' for o in p['unchecked'])}" if p.get("unchecked") else ""))
                return f"被{MARKS[p['mark']]}：{where}" + (f"的「{p['target_text']}」" if p.get("target_text") else "") + note
            if p["origin"] != "model":  # 程式劃出的群組、外框、格內圖片：成員的文字已各自列出
                return ""
            if p["kind"] == "caption_of" and len(m) > 1:
                return f"{m[0]}說明的是{'、'.join(m[1:])}{note}"
            if p["kind"] == "emphasis" and "meaning" in p:  # 裁決過意義的標示 [D145]
                where = ("、".join(cell(p["members"][0], c) for c in p["cells"]) if p.get("cells")
                         else f"「{p['target_text']}」" if p.get("target_text") else "")
                basis = f"（依據頁面上的「{p['evidence']}」）" if p.get("evidence") else ""
                return f"{'、'.join(m)}{'中' + where if where else ''}（{p.get('signal', '標示')}：{meant(p)}）{basis}"
            if p["kind"] == "emphasis":
                return f"被強調：{'、'.join(m)}{note}"
            return f"同一組：{'、'.join(m)}{note}" if p["kind"] == "group" and len(m) > 1 else ""
        if what == "text":
            if p["role"] in ("header", "footer"):
                return ""
            return ("〔備忘稿〕" if p.get("retained_as") == "notes" else "") + marked(p["text"], p.get("spans", []))
        return p.get("text", "")
    return text
