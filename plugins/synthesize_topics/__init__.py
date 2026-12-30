"""Synthesize 主題綜合 [D203, D204]：每個群（Cluster 的 relation）綜合成幾句知識，一句一筆 core/knowledge.insight@0。

種類只有三種：summary（這個主題講了什麼，一群最多一筆）、point（一個重點）、conflict（兩筆以上的事實互相矛盾，只標出、不判斷誰對）。
support 只放引用的事實，所以每句的出處（lineage.locators）只到它引用的頁。所屬的群以 payload.topic（群的 label）表示；
relation 本身列為捨棄（交代不變量）。

上下文長度：一群的事實依固定順序（加入的時間、來源、頁、id）排列。正規化後相同的事實併成一個代號，出處列出全部（design 8.2）。
事實依序裝成批，每批不超過 batch_chars 字。
- 只有一批：一次呼叫，產生 summary、point、conflict。順序和提示與改動前相同。
- 多批：先依事實裡的第一個代號（機台、批號）排序再切批，講同一個對象的事實落在同一批。每批一次呼叫，只產生 point 與 conflict，
  引用只能指向該批的事實。再由程式找跨批的 conflict 候選配對，逐對問一次（最多 conflict_pairs_max 對）。
  最後以各批通過核對的句子（不是原始事實）呼叫一次，產生一句 summary；它的 support 是那些句子所引用事實的聯集，
  數字與代號也以這個聯集核對。句子的總字數超過 batch_chars 時不產生 summary，記 warning summary_skipped。
- 一批的回覆不是合格的 JSON（常見原因是超過 max_tokens 被截斷）時，切成兩半各問一次，可以再切。少於 SPLIT 筆時以同樣的提示重問一次。
- 程式彙整 [D248, D249]：同一種紀錄或同一種表格列達到 series_min 筆時，程式寫一筆 point（origin: program），列出筆數、時間或列的範圍、
  每個量的最小與最大和單位。規則在 kmp.series。這些事實不送 LLM，support 列出全部。其餘的事實照舊送 LLM。
  寫法不同的紀錄、值明顯偏離的紀錄不會消失：LLM 沒有寫進 point 或 conflict 時，程式照原文寫成一筆 point。
  有彙整的主題，summary 另外問一次。沒有彙整的主題，提示和沒有這個功能時相同。
- 加入一份文件時，沒有代號的新事實排在最後，有代號的插在同一個代號的位置。插入點之後的批會重問，前面的批命中 gateway 的快取。
- 送出前估計提示的字數，超過 prompt_chars 時不送出，記 warning prompt_too_long。單一事實超過 batch_chars 時，送出的文字截到
  batch_chars，記 warning unit_clipped，support 仍指向它。

程式核對每一句：種類合法；引用的代號存在於這一批；陳述與 note 裡的數字與代號出自引用的事實（kmp.reading.unsupported）。
核對的依據只有引用的事實的文字，不含主題名稱與出處字串；陳述提到引用事實自己的頁或行（「第 7 頁的表格」）時，先去掉這段再核對。
conflict 至少引用兩筆、且出處（來源、頁）不同，而且不能只是圖上的估讀值和精確值差一點（ESTIMATE_SLACK）；summary 最多一筆；每筆事實不是被引用就是列入 dropped。
出處相同的 conflict，引用的每一筆都由程式確認和另一筆互相矛盾（kmp.series.contested）時也通過 [D273]。寫法不同的兩筆、寫明班別或批次的兩筆，程式不確認。
這種 conflict 在頁面上只有一個註腳。句子沒有寫出每一筆的數值時，程式在 note 附上原文。
提示仍寫「不同出處」，沒有改：model 本來就會寫出同一頁的矛盾，改提示會讓每個主題重問一次。
不通過時附上問題重問一次；重問後仍不通過的句子丟棄，記 warning insight_rejected。
重問的結果以第二次為底 [D262]。第一次通過、第二次沒有再講的句子留著，排在後面（merge）。兩次文字相同的句子合成一句，引用取聯集 [D265]。略過的事實合併兩次的，原因以第二次為準，有句子引用的不算略過。
回覆兩次都不是合格的 JSON 時記 warning reply_invalid。
知識的 derived 是引用事實的 derived 的聯集（design 7.4）。
輸出的格式、種類與核對寫在程式裡，不能由設定改變 [D122]。
提示只有主題的名稱，不含群的 note [D260]：note 沒有核對過，可能寫著已被取代或移除的文件的內容，而核對只看數字與代號，擋不下其他文字。
"""
import functools
import heapq
import json
import re
import sys
import unicodedata
from decimal import Decimal

from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult
from kmp.okf import place as on
from kmp.reading import DATE, codes, flat, grams, kind as type_of, unsupported, values
from kmp import series

KINDS = {"summary": "這個主題講了什麼，一句話（最多一筆）",
         "point": "一個具體的重點：做法、規則、結論或數據",
         "conflict": "不同出處對同一個對象的說法不能同時成立。至少引用兩筆不同出處的事實，note 說明各方說法，不判斷誰對"}


def insights_schema(batch: list[str]) -> dict:
    """回覆的格式，batch 是這一批的事實代號。三個限制都來自 stage 9 的實測：
    - 清單有長度上限：沒有上限時 model 可能在 refs 重複列同樣的代號，直到 max_tokens。
    - refs 只能是這一批的代號，而且 refs 在 note 之前，和提示的範例相同。順序相反時 model 把 note 的文字寫進 refs，conflict 全部被核對擋下。"""
    n, ref = len(batch), {"enum": list(batch)}
    return {"type": "object", "required": ["insights", "dropped"], "properties": {
        "insights": {"type": "array", "maxItems": 2 * n + 2, "items": {"type": "object", "required": ["kind", "statement", "refs"], "properties": {
            "kind": {"enum": list(KINDS)}, "statement": {"type": "string"}, "refs": {"type": "array", "items": ref, "minItems": 1, "maxItems": n},
            "note": {"type": "string"}}}},
        "dropped": {"type": "array", "maxItems": n, "items": {"type": "object", "required": ["ref", "reason"], "properties": {
            "ref": ref, "reason": {"type": "string"}}}}}}


SUMMARY = {"type": "object", "required": ["summary"], "properties": {"summary": {"type": "string"}}}
FORMAT = ('\n只輸出 JSON：{"insights": [{"kind": "point", "statement": "一句完整的陳述", "refs": ["f1"], "note": "選填"}], '
          '"dropped": [{"ref": "f2", "reason": "…"}]}。kind 只能是上面列出的種類；refs 與 ref 只能使用上面列出的事實代號。')
FORMAT_SUMMARY = '\n只輸出 JSON：{"summary": "一句話"}'
PAIR = {"type": "object", "required": ["conflict"], "properties": {
    "conflict": {"type": "boolean"}, "statement": {"type": "string"}, "note": {"type": "string"}}}
FORMAT_PAIR = ('\n只輸出 JSON：{"conflict": true, "statement": "一句完整的陳述", "note": "各方的說法"}。'
               '不是矛盾時輸出 {"conflict": false}。statement 與 note 不要寫出事實代號。')
RETRY = "\n\n上一次的回覆有以下問題，請修正後輸出完整的 JSON：\n"


SPLIT = 8  # 一批至少這麼多筆事實時，回覆不合格就切成兩半，不用同樣的提示重問


ESTIMATE_SLACK = 0.05  # 估讀值和精確值相差不超過 5% 時不算矛盾。第 2 組的估讀誤差最大 1.3%（stage 9）


def fill(items: list, size, budget: int) -> list[list]:
    """依序裝滿：每批的 size 總和不超過 budget；單項超過 budget 時自成一批。同樣的輸入得到同樣的批。"""
    out, used = [], 0
    for it in items:
        if out and used + size(it) <= budget:
            out[-1].append(it)
            used += size(it)
        else:
            out.append([it])
            used = size(it)
    return out


def parse(answer: str, key: str) -> dict | None:
    try:
        data = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", answer.strip()))
        return data if isinstance(data, dict) and key in data else None
    except (ValueError, TypeError, AttributeError):
        return None


def order(r: Record) -> tuple:
    """固定的順序：加入的時間、來源、頁、id。新文件的事實排在最後。"""
    loc = (r["lineage"].get("locators") or [{}])[0]
    return r["version"].get("at", ""), loc.get("source", ""), loc.get("page", 0), r["id"]


def agree(a: set, b: set, slack: float) -> bool:
    """a 的每個值在 b 都有相同的值，或反過來。slack：相差不超過這個比例也算相同。"""
    def near(x, y):
        return bool(x & y) or any(abs(i - j) <= Decimal(str(slack)) * max(abs(i), abs(j)) for i in x for j in y if isinstance(i, Decimal) and isinstance(j, Decimal))
    return all(any(near(x, y) for y in b) for x in a) or all(any(near(x, y) for x in a) for y in b)


def merge(first: list[tuple], second: list[tuple]) -> list[tuple]:
    """重問後的句子 (kind, statement, note, refs)：第二次的全部，加上第一次通過而第二次沒有再講的 [D262]。
    point：引用的代號都被第二次的 point 引用過，而且數值都在那些 point 裡，才算再講過。conflict：第二次有一句 conflict 引用了它全部的代號。
    summary：第二次有 summary。
    同一種類（summary 除外）、陳述與 note 都相同的兩句合成一句：文字用第二次的，引用取聯集 [D265]。兩次都通過了核對，所以聯集不用再核對。
    日期先統一寫法再比。只用於比較，輸出的文字不改。"""
    # ponytail: point 只比代號與數值。引用相同、數值相同、意思不同的句子會當成再講過。升級路徑：另比文字的相似度。
    dated = lambda t: DATE.sub(lambda m: "{}-{:0>2}-{:0>2}".format(*m.groups()), unicodedata.normalize("NFKC", t))
    said = lambda x: values(dated(x[1])) | values(dated(x[2]))
    same_text = lambda x, y: x[0] == y[0] != "summary" and all(flat(dated(x[i])) == flat(dated(y[i])) for i in (1, 2))

    def again(x):
        same = [y for y in second if y[0] == x[0]]
        if x[0] == "summary":
            return bool(same)
        if x[0] == "conflict":
            return any(set(x[3]) <= set(y[3]) for y in same)
        near = [y for y in same if set(x[3]) & set(y[3])]
        return set(x[3]) <= {r for y in near for r in y[3]} and said(x) <= {v for y in near for v in said(y)}
    out, kept = list(second), []
    for x in first:
        if (i := next((i for i, y in enumerate(out) if same_text(x, y)), None)) is not None:
            out[i] = (*out[i][:3], list(dict.fromkeys([*out[i][3], *x[3]])))
        elif not again(x):
            kept.append(x)
    return out + kept


def letter(n: int) -> str:
    return (letter(n // 26 - 1) if n >= 26 else "") + chr(65 + n % 26)


def by_code(r: Record) -> tuple:
    """多批時的順序：事實裡第一個代號（機台、批號）、再照 order。同一個對象的事實落在同一批。沒有代號的排在最後。"""
    c = codes(r["payload"]["text"])
    return ((0, c[0]) if c else (1, "")) + order(r)


def rivals(facts: list[dict], close_enough, threshold: float, most: int) -> tuple[int, list[tuple[int, int]]]:
    """跨批 conflict 的候選配對 → (總數, 最相似的 most 對)。相似度高的在前，相同時照位置。條件見 cross()。
    一對是兩筆事實的位置，前面的在先。其中一筆在彙整裡時，不在彙整裡的那筆在先。

    facts：{codes, sources, values, text（遮住數字）, batch, series（彙整的編號，不在彙整時是 None）, guess（含圖上估讀的值）}。
    close_enough(a, b)：兩筆只差估讀的誤差，不是矛盾。只在其中一筆是 guess 時呼叫。

    一群事實是一個整數，第 i 位是 1 代表第 i 筆在內。條件用位元運算套用，所以不列出全部的配對，記憶體不隨平方增加。
    遮住數字後相同的文字是一組，相似度每兩組最多算一次。"""
    # ponytail: 遮住數字後各不相同的文字仍兩兩算相似度，時間 O(組數²)。有上萬種句子時會慢。屆時先用共同的 2-gram 找候選。
    def index(key) -> dict:
        found = {}
        for i, f in enumerate(facts):
            for k in key(f):
                found.setdefault(k, []).append(i)
        return found

    def bits(ids: list[int]) -> int:
        out = bytearray(ids[-1] // 8 + 1)  # ids 由小到大
        for i in ids:
            out[i // 8] |= 1 << i % 8
        return int.from_bytes(out, "little")

    def lookup(groups: dict):
        """key → 位元。只留大的組：每筆事實自己一組時，全部留著要用平方的記憶體。"""
        kept = {k: bits(ids) for k, ids in groups.items() if len(ids) > 64}
        return lambda k: kept.get(k) or bits(groups[k])

    def ones(x: int):
        while x:
            yield (i := (x & -x).bit_length() - 1)
            x &= x - 1
    values_of = [frozenset(f["values"]) for f in facts]
    having, source, equal, batch, valued = (lookup(index(k)) for k in (lambda f: f["codes"], lambda f: f["sources"], lambda f: [frozenset(f["values"])],
                                                                      lambda f: [f["batch"]], lambda f: f["values"]))
    texts, series_of = index(lambda f: [f["text"]]), index(lambda f: [] if f["series"] is None else [f["series"]])
    same_text, in_series = lookup(texts), lookup(series_of)
    outside, guess = (bits([i for i, f in enumerate(facts) if test(f)] or [0]) if any(map(test, facts)) else 0 for test in (lambda f: f["series"] is None, lambda f: f["guess"]))
    empty = bits(index(lambda f: [bool(f["values"])]).get(False) or [0]) if not all(values_of) else 0
    shape = {t: {sys.intern(g) for g in grams(t)} for t in texts}

    def alike(x: str, y: str) -> float:  # 和 kmp.reading.similar 相同
        both = len(shape[x] & shape[y])
        return both / (len(shape[x]) + len(shape[y]) - both)

    total, best = 0, []  # best：(相似度, -a, -b) 的 heap，最差的在最前面

    def offer(s: float, a: int, others: int):
        """others 和 a 都是候選，相似度都是 s。others 由小到大時，順序也由前到後，所以遇到排不進去的就停。"""
        nonlocal total
        total += others.bit_count()
        for b in ones(others) if most > 0 else ():
            item = (s, -a, -b) if b > a or facts[b]["series"] is not None else (s, -b, -a)
            if len(best) < most:
                heapq.heappush(best, item)
            elif item > best[0]:
                heapq.heapreplace(best, item)
            else:
                break

    done = 0
    for t, ids in texts.items():
        found, score = [], functools.cache(lambda other, t=t: alike(t, other))
        for a in (i for i in ids if facts[i]["series"] is None and values_of[i]):
            shared = 0
            for k in facts[a]["codes"]:
                shared |= having(k)
            for k in facts[a]["sources"]:
                shared &= ~source(k)
            shared &= ~equal(values_of[a])
            done |= 1 << a
            found.append((a, shared & outside & ~batch(facts[a]["batch"]) & ~empty & ~done))
            rest = shared & ~outside
            while rest:  # 每個彙整只取一筆：相同的值最多、最相似、最前面
                members = in_series(facts[(rest & -rest).bit_length() - 1]["series"])
                pool, rest = rest & members, rest & ~members
                levels = [pool]  # levels[n]：至少有 n 個相同的值
                for v in values_of[a]:
                    m = valued(v)
                    levels = [pool] + [(levels[n] if n < len(levels) else 0) | levels[n - 1] & m for n in range(1, len(levels) + 1)]
                pool, top = next(x for x in reversed(levels) if x), (-1.0, 0)
                while pool:
                    b = (pool & -pool).bit_length() - 1
                    top = max(top, (score(facts[b]["text"]), -b))
                    pool &= ~same_text(facts[b]["text"])
                s, b = round(top[0], 6), -top[1]
                if values_of[b] and s >= threshold and not ((facts[a]["guess"] or facts[b]["guess"]) and close_enough(a, b)):
                    offer(s, a, 1 << b)
        rest = functools.reduce(int.__or__, (x for _, x in found), 0)
        near = []
        while rest:
            other = facts[(rest & -rest).bit_length() - 1]["text"]
            group = same_text(other)
            rest &= ~group
            if (s := round(score(other), 6)) >= threshold:
                near.append((s, group))
        for a, mine in found:
            for s, group in near:
                others = mine & group
                for b in ones(others if facts[a]["guess"] else others & guess):
                    if close_enough(a, b):
                        others &= ~(1 << b)
                if others:
                    offer(s, a, others)
    return total, [(-a, -b) for _, a, b in sorted(best, reverse=True)]


def synthesize(ctx: StageContext, rel: Record, units: dict[str, Record], cfg: dict) -> dict:
    """一個群 → {drafts, checks, dropped, calls, sizes}。不改動共用的狀態（ctx.map 的規定）。"""
    label, budget = rel["payload"]["label"], cfg["batch_chars"]
    checks, dropped, calls, sizes, drafts = [], [], {"batch": 0, "summary": 0, "pair": 0, "retry": 0, "split": 0}, [], []
    loc = lambda f: (f["lineage"].get("locators") or [{"page": 0}])[0]
    place = lambda f: (loc(f).get("source", ""), loc(f).get("page", 0))
    text = lambda c: " ".join(code[c][0]["payload"]["text"].split())

    def build(facts: list[Record]) -> tuple[dict, dict]:
        """{代號: [事實]}、{代號: 送出的一行}。正規化後相同的事實併成一個代號，出處列出全部（design 8.2）。"""
        src, same = {}, {}
        for f in facts:
            src.setdefault(place(f)[0], letter(len(src)))
            same.setdefault(flat(f["payload"]["text"]), []).append(f)
        code = {f"f{i + 1}": fs for i, fs in enumerate(same.values())}
        where = lambda fs: "〔" + "；".join(dict.fromkeys(f"文件 {src[place(f)[0]]} {on(loc(f))}" for f in fs)) + "〕"  # 有 label 時用 label
        return code, {c: f"{c} {where(fs)} {' '.join(fs[0]['payload']['text'].split())[:budget]}" for c, fs in code.items()}

    def items(code: dict) -> list[dict]:
        """kmp.series 用的事實。表格列由 core.densify.facts 逐列產生，support 的第一筆是表格的 node。"""
        def item(c, fs):
            f, at = fs[0], loc(fs[0])
            rows = re.fullmatch(r"[A-Z]+(\d+):[A-Z]+\1", at.get("range", ""))
            table = f["lineage"]["support"][0]["id"] if f["payload"].get("origin") == "program" and rows and f["lineage"]["support"] else ""
            return {"key": c, "text": f["payload"]["text"], "topic": f["payload"].get("topic", ""), "table": table, "row": int(rows[1]) if table else None,
                    "place": place(f), "estimate": any("chart_estimate" in x["payload"].get("derived", []) for x in fs)}
        return [item(c, fs) for c, fs in code.items() if type_of(fs[0]) == "fact"]

    facts = sorted((units[m] for m in rel["payload"]["members"] if m in units), key=order)
    code, body = build(facts)
    found = series.find(items(code), cfg["series_min"])
    inside = {c: i for i, s in enumerate(found["series"]) for c in s["keys"]}
    if sum(len(b) + 1 for c, b in body.items() if c not in inside) > budget:  # 多批：依代號排序再切批。只有一批時順序不變，提示和改動前相同
        code, body = build(sorted(facts, key=by_code))
        found = series.find(items(code), cfg["series_min"])
        inside = {c: i for i, s in enumerate(found["series"]) for c in s["keys"]}
    for c, fs in code.items():
        if len(t := " ".join(fs[0]["payload"]["text"].split())) > budget:
            checks.append(Check("warning", "unit_clipped", fs[0]["id"], f"事實 {len(t)} 字，送出前 {budget} 字"))

    def ask(step, prompt, schema, key, cache=True, again=True):
        """again：回覆不是合格的 JSON 時，不帶快取以同樣的提示重問一次。"""
        if len(prompt) > cfg["prompt_chars"]:
            checks.append(Check("warning", "prompt_too_long", rel["id"], f"{label}：{step} 提示 {len(prompt)} 字，超過 prompt_chars {cfg['prompt_chars']}，沒有送出"))
            return None
        calls[step] += 1
        sizes.append(len(prompt))
        answer = ctx.model.call(cfg["model"], [{"role": "user", "content": [{"type": "text", "text": prompt}]}], cache=cache, temperature=0,
                                max_tokens=cfg["max_tokens"], response_format={"type": "json_schema", "json_schema": {"name": key, "schema": schema}})
        data = parse(answer, key)
        if data is None and not again:
            return None
        if data is None and cache:
            return ask("retry", prompt, schema, key, cache=False)
        if data is None:
            checks.append(Check("warning", "reply_invalid", rel["id"], f"{label}：{key} 的回覆兩次都不是合格的 JSON（{len(answer)} 字），這一批沒有知識"))
        return data

    def basis(refs) -> str:  # 核對數字與代號的依據：只有引用的事實的文字（design 8.2）。換行分隔：「…12」接「34…」不變成 1234
        return "\n".join(text(c) for c in refs)

    def miss(claim: str, refs, more: str = "") -> list[str]:
        """陳述裡的數字與代號，引用的事實裡沒有的。陳述提到引用事實自己的頁或行（「第 7 頁的表格」）時，先去掉這段再核對。"""
        nums = {n for c in refs for f in code[c] for n in (re.findall(r"\d+", loc(f)["label"]) if loc(f).get("label") else [str(loc(f).get("page", 0))])}
        claim = unicodedata.normalize("NFKC", claim)
        if nums:
            claim = re.sub(rf"第\s*0*(?:{'|'.join(sorted(nums))})\s*(?:頁|張|行|列)", " ", claim)
        return unsupported(claim, basis(refs) + more)

    def only_estimates(refs) -> bool:
        """conflict 引用了圖上估讀的值，而且去掉估讀的誤差之後，各出處的數字都一致。"""
        guess = {c for c in refs if any("chart_estimate" in f["payload"].get("derived", []) for f in code[c])}
        nums = {c: values(text(c)) for c in refs}
        return bool(guess) and all(agree(nums[a], nums[b], ESTIMATE_SLACK if {a, b} & guess else 0) for i, a in enumerate(refs) for b in refs[i + 1:])

    def one_place(refs) -> bool:
        return len({place(code[r][0]) for r in refs}) < 2

    def unsure(refs) -> str:
        """出處相同的 conflict 為什麼不能留。程式確認引用的每一筆都和另一筆互相矛盾時是空字串 [D273]。"""
        sure = series.contested(items(code), refs) if len(refs) > 1 else set()
        return "" if sure and sure == set(refs) else "conflict 至少要引用兩筆、且出處（來源、頁）不同" + (
            f"。同一出處只有 {'、'.join(r for r in refs if r in sure)} 互相矛盾，其他事實不要引用" if sure else "")

    def check(data, batch, allowed):
        """（通過的句子 [(kind, statement, note, refs)], 不通過的 [(句子, 原因)], 問題, model 列為略過的 {代號: 原因}）"""
        good, bad, cited, skip = [], [], set(), {}
        for x in (data or {}).get("insights", []) if isinstance((data or {}).get("insights"), list) else []:
            x = x if isinstance(x, dict) else {}
            kind, refs = x.get("kind"), list(dict.fromkeys(r for r in x.get("refs", []) if isinstance(r, str))) if isinstance(x.get("refs"), list) else []
            st, note = " ".join(str(x.get("statement", "")).split()), " ".join(str(x.get("note", "")).split())
            why = ("種類不在允許的清單" if kind not in allowed else "陳述是空的" if not st else "沒有引用事實" if not refs
                   else f"引用了這一批沒有的代號 {next(r for r in refs if r not in batch)}" if any(r not in batch for r in refs)
                   else "summary 最多一筆" if kind == "summary" and any(k == "summary" for k, *_ in good)
                   else no if kind == "conflict" and one_place(refs) and (no := unsure(refs))
                   else "估讀值和精確值接近，不是矛盾。寫成 point" if kind == "conflict" and only_estimates(refs)
                   else f"含引用的事實裡沒有的 {'、'.join(m[:3])}" if (m := miss(f"{st} {note}", refs))
                   else "")
            if why:
                bad.append((st or json.dumps(x, ensure_ascii=False)[:60], why))
            else:
                if kind == "conflict" and one_place(refs) and any(not values(text(r)) <= values(f"{st} {note}") for r in refs):
                    note = f"{note} 原文：{'　'.join(f'「{text(r)}」' for r in refs)}".strip()
                good.append((kind, st, note, refs))
                cited |= set(refs)
        for d in (data or {}).get("dropped", []) if isinstance((data or {}).get("dropped"), list) else []:
            if isinstance(d, dict) and d.get("ref") in batch and d["ref"] not in cited:
                skip[d["ref"]] = str(d.get("reason", ""))[:100] or "model 略過"
        missing = [c for c in batch if c not in cited and c not in skip]
        problems = [f"「{s[:30]}」：{why}" for s, why in bad] + ([f"這些事實沒有被引用也沒有列入 dropped：{'、'.join(missing)}"] if missing else [])
        return good, bad, problems, skip

    def cross() -> list[tuple]:
        """跨批的 conflict 候選：來源不同、含同一個代號、遮住數字後字元 2-gram Jaccard 不低於 conflict_similarity、數值不同，
        而且落在不同批。彙整的事實不在任何批，每筆其他事實對每個彙整只取最接近的一筆（時間相同的優先）。每個主題最多 conflict_pairs_max 對（相似度高的在前），逐對問 LLM。回傳通過核對的 conflict。"""
        batch_of = {c: k for k, b in enumerate(batches) for c in b}
        names = list(code)
        total, best = rivals([{"codes": codes(t), "sources": {(f["lineage"].get("locators") or [{}])[0].get("source", "") for f in code[c]}, "values": values(t),
                               "text": re.sub(r"\d+(?:[.,]\d+)*", "#", t), "batch": batch_of.get(c), "series": inside.get(c),
                               "guess": any("chart_estimate" in f["payload"].get("derived", []) for f in code[c])} for c in names for t in [text(c)]],
                             lambda a, b: only_estimates([names[a], names[b]]), cfg["conflict_similarity"], cfg["conflict_pairs_max"])
        if total > cfg["conflict_pairs_max"]:
            checks.append(Check("info", "conflict_pairs_truncated", rel["id"], f"{label}：{total} 對候選，只判斷相似度最高的 {cfg['conflict_pairs_max']} 對"))
        out = []
        for a, b in ((names[a], names[b]) for a, b in best):
            prompt = cfg["conflict"]["prompt"].format(topic=label, facts=f"{body[a]}\n{body[b]}", kinds="", statements="") + FORMAT_PAIR

            def verdict(data):
                st, note = (" ".join(str((data or {}).get(k, "")).split()) for k in ("statement", "note"))
                m = miss(f"{st} {note}", [a, b])
                return st, note, "陳述是空的" if not st else f"含引用的事實裡沒有的 {'、'.join(m[:3])}" if m else ""
            data = ask("pair", prompt, PAIR, "conflict")
            if not (data or {}).get("conflict") is True:
                continue
            st, note, why = verdict(data)
            if why:
                again = ask("retry", prompt + RETRY + f"- {why}", PAIR, "conflict")
                if again is not None and again.get("conflict") is not True:  # 重問後判斷不是矛盾
                    continue
                if again is not None:
                    st, note, why = verdict(again)
            if why:
                checks.append(Check("warning", "insight_rejected", rel["id"], f"{label}：跨批 conflict「{st[:40]}」{why}"[:300]))
            else:
                out.append(("conflict", st, note, [a, b]))
        return out

    todo, batches = fill([c for c in code if c not in inside], lambda c: len(body[c]) + 1, budget), []
    accepted = []
    while todo:
        batch = todo.pop(0)
        allowed = ("point", "conflict") if batches or todo or inside else tuple(KINDS)
        kinds = "\n".join(f"- {k}：{KINDS[k]}" for k in allowed)
        prompt = cfg["prompt"].format(topic=label, kinds=kinds, facts="\n".join(body[c] for c in batch), statements="") + FORMAT
        data = ask("batch", prompt, insights_schema(batch), "insights", again=len(batch) < SPLIT)
        if data is None and len(batch) >= SPLIT and len(prompt) <= cfg["prompt_chars"]:
            # 事實多的批，回覆可能超過 max_tokens 被截斷。同樣的提示再問一次也一樣，所以切成兩半各問一次（stage 9 實測）
            todo[:0] = [batch[:len(batch) // 2], batch[len(batch) // 2:]]
            calls["split"] += 1
            continue
        batches.append(batch)
        good, bad, problems, skip = check(data, batch, allowed)
        if problems and data is not None:  # data 是 None 時 ask 已經重問過一次
            again = ask("retry", prompt + RETRY + "\n".join(f"- {p}" for p in problems[:20]), insights_schema(batch), "insights", again=False)  # 沒有合格的回覆時保留第一次通過的句子
            if again is not None:
                more, bad, _, skipped = check(again, batch, allowed)
                good = merge(good, more)
                cited = {r for *_, refs in good for r in refs}
                skip = {c: why for c, why in (skip | skipped).items() if c not in cited}
        accepted += good
        checks += [Check("warning", "insight_rejected", rel["id"], f"{label}：「{s[:40]}」{why}"[:300]) for s, why in bad]
        dropped += [Dropped(f["id"], why) for c, why in skip.items() for f in code[c]]

    if len(batches) + bool(inside) > 1:  # 跨批的 conflict：程式找候選配對，逐對送 LLM 判斷（design 8.2）
        accepted += cross()

    def kept(c) -> bool:
        """這筆事實的數值與大部分文字，已經在引用它的句子裡。"""
        said = " ".join(f"{st} {note}" for _, st, note, refs in accepted if c in refs)
        return values(text(c)) <= values(said) and len(grams(text(c)) & grams(said)) >= series.NEAR * len(grams(text(c)))

    made = [("point", s["statement"], s["note"], s["keys"]) for s in found["series"]]  # 程式寫的句子
    alone = [c for s in found["series"] for c in s["far"]] + [c for c in code if c in found["near"] and not kept(c)]
    made += [("point", text(c), "", [c]) for c in alone]
    back = {f["id"] for c in alone for f in code[c]}
    dropped = [d for d in dropped if d.input_id not in back]

    if (len(batches) > 1 or made) and accepted + made:  # summary 由各批的句子產生
        lines = "\n".join(f"s{i + 1} {st}" for i, (_, st, _, _) in enumerate(accepted + made))
        union = list(dict.fromkeys(r for *_, refs in accepted + made for r in refs))
        counted = "\n" + "\n".join(st for _, st, _, _ in made)  # 彙整的筆數與列號由程式算出，不在事實裡
        # ponytail: 句子的總字數超過 batch_chars 時不產生 summary。升級路徑：句子也分批各產生一句，再逐層綜合到剩一句。
        if len(lines) > budget:
            checks.append(Check("warning", "summary_skipped", rel["id"], f"{label}：{len(accepted + made)} 句共 {len(lines)} 字，超過 batch_chars，沒有產生 summary"))
        else:
            prompt = cfg["summary"]["prompt"].format(topic=label, statements=lines, kinds="", facts="") + FORMAT_SUMMARY

            def verdict(data):
                st = " ".join(str((data or {}).get("summary", "")).split())
                m = miss(st, union, counted)
                return st, "summary 是空的" if not st else f"含引用的事實裡沒有的 {'、'.join(m[:3])}" if m else ""
            data = ask("summary", prompt, SUMMARY, "summary")
            st, why = verdict(data)
            if why and data is not None:
                st, why = verdict(ask("retry", prompt + RETRY + f"- {why}", SUMMARY, "summary"))
            if not why:
                accepted.append(("summary", st, "", union))
            else:
                checks.append(Check("warning", "insight_rejected", rel["id"], f"{label}：summary {why or '沒有回覆'}"[:300]))

    ref = lambda r: {"id": r["id"], "rev": r["version"]["rev"]}
    for origin, (kind, st, note, refs) in [("model", x) for x in accepted] + [("program", x) for x in made]:
        cited = [f for r in refs for f in code[r]]
        derived = sorted({d for f in cited for d in f["payload"].get("derived", [])})  # 取得方式：引用事實的聯集（design 7.4）
        drafts.append(Draft("core/knowledge.insight@0", {"origin": origin, "kind": kind, "statement": st, "topic": label}
                            | ({"note": note} if note else {}) | ({"derived": derived} if derived else {}), [ref(f) for f in cited]))
    dropped.append(Dropped(rel["id"], "群本身不是知識：知識以 topic 指到它，support 只放引用的事實"))
    return {"drafts": drafts, "checks": checks, "dropped": dropped, "calls": calls, "sizes": sizes, "series": [len(s["keys"]) for s in found["series"]]}


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    rels = sorted((r for r in inputs if r["type"] == "core/relation@1" and r["payload"].get("kind") == "related" and r["payload"].get("label")),
                  key=lambda r: r["payload"]["label"])
    units = {r["id"]: r for r in inputs if r["type"].startswith("core/unit.")}
    members = {m for r in rels for m in r["payload"]["members"]}
    out, checks, dropped = [], [], [Dropped(i, "不屬於任何主題") for i in units if i not in members]
    calls, sizes, made = {}, [], []
    for res in ctx.map(lambda rel: synthesize(ctx, rel, units, cfg), rels):
        out += res["drafts"]
        checks += res["checks"]
        dropped += res["dropped"]
        sizes += res["sizes"]
        made += res["series"]
        calls = {k: calls.get(k, 0) + v for k, v in res["calls"].items()}
    if sizes:
        sizes.sort()
        checks.append(Check("info", "model_calls", "synthesize", f"{len(rels)} 群；每批 {calls['batch']}、summary {calls['summary']}、跨批配對 {calls['pair']}、"
                            f"重問 {calls['retry']}、切半 {calls['split']}；提示字數 最大 {sizes[-1]}、中位數 {sizes[len(sizes) // 2]}"))
    if made:
        checks.append(Check("info", "series", "synthesize", f"程式把 {sum(made)} 筆事實彙整成 {len(made)} 筆"))
    return StageResult(outputs=out, checks=checks, dropped=dropped)
