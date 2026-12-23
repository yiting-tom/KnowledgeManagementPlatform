"""Synthesize 主題綜合 [D203, D204]：每個群（Cluster 的 relation）綜合成幾句知識，一句一筆 core/knowledge.insight@0。

種類只有三種：summary（這個主題講了什麼，一群最多一筆）、point（一個重點）、conflict（不同出處互相矛盾，只標出、不判斷誰對）。
support 只放引用的事實，所以每句的出處（lineage.locators）只到它引用的頁。所屬的群以 payload.topic（群的 label）表示；
relation 本身列為捨棄（交代不變量）。

上下文長度：一群的事實依固定順序（加入的時間、來源、頁、id）排列。正規化後相同的事實併成一個代號，出處列出全部（design 8.2）。
事實依序裝成批，每批不超過 batch_chars 字。
- 只有一批：一次呼叫，產生 summary、point、conflict。順序和提示與改動前相同。
- 多批：先依事實裡的第一個代號（機台、批號）排序再切批，講同一個對象的事實落在同一批。每批一次呼叫，只產生 point 與 conflict，
  引用只能指向該批的事實。再由程式找跨批的 conflict 候選配對，逐對問一次（最多 conflict_pairs_max 對）。
  最後以各批通過核對的句子（不是原始事實）呼叫一次，產生一句 summary；它的 support 是那些句子所引用事實的聯集，
  數字與代號也以這個聯集核對。句子的總字數超過 batch_chars 時不產生 summary，記 warning summary_skipped。
- 加入一份文件時，沒有代號的新事實排在最後，有代號的插在同一個代號的位置。插入點之後的批會重問，前面的批命中 gateway 的快取。
- 送出前估計提示的字數，超過 prompt_chars 時不送出，記 warning prompt_too_long。單一事實超過 batch_chars 時，送出的文字截到
  batch_chars，記 warning unit_clipped，support 仍指向它。

程式核對每一句：種類合法；引用的代號存在於這一批；陳述與 note 裡的數字與代號出自引用的事實（kmp.reading.unsupported）。
核對的依據只有引用的事實的文字，不含主題名稱與出處字串；陳述提到引用事實自己的頁或行（「第 7 頁的表格」）時，先去掉這段再核對。
conflict 至少引用兩筆、且出處（來源、頁）不同；summary 最多一筆；每筆事實不是被引用就是列入 dropped。
不通過時附上問題重問一次；重問後仍不通過的句子丟棄，記 warning insight_rejected。
知識的 derived 是引用事實的 derived 的聯集（design 7.4）。
輸出的格式、種類與核對寫在程式裡，不能由設定改變 [D122]。
"""
import json
import re
import unicodedata

from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult
from kmp.okf import place as on
from kmp.reading import codes, flat, similar, unsupported, values

KINDS = {"summary": "這個主題講了什麼，一句話（最多一筆）",
         "point": "一個具體的重點：做法、規則、結論或數據",
         "conflict": "不同出處對同一個對象的說法互相矛盾。至少引用兩筆不同出處的事實，note 說明各方說法，不判斷誰對"}
INSIGHTS = {"type": "object", "required": ["insights", "dropped"], "properties": {
    "insights": {"type": "array", "items": {"type": "object", "required": ["kind", "statement", "refs"], "properties": {
        "kind": {"enum": list(KINDS)}, "statement": {"type": "string"}, "note": {"type": "string"},
        "refs": {"type": "array", "items": {"type": "string"}, "minItems": 1}}}},
    "dropped": {"type": "array", "items": {"type": "object", "required": ["ref", "reason"], "properties": {
        "ref": {"type": "string"}, "reason": {"type": "string"}}}}}}
SUMMARY = {"type": "object", "required": ["summary"], "properties": {"summary": {"type": "string"}}}
FORMAT = ('\n只輸出 JSON：{"insights": [{"kind": "point", "statement": "一句完整的陳述", "refs": ["f1"], "note": "選填"}], '
          '"dropped": [{"ref": "f2", "reason": "…"}]}。kind 只能是上面列出的種類；refs 與 ref 只能使用上面列出的事實代號。')
FORMAT_SUMMARY = '\n只輸出 JSON：{"summary": "一句話"}'
PAIR = {"type": "object", "required": ["conflict"], "properties": {
    "conflict": {"type": "boolean"}, "statement": {"type": "string"}, "note": {"type": "string"}}}
FORMAT_PAIR = ('\n只輸出 JSON：{"conflict": true, "statement": "一句完整的陳述", "note": "各方的說法"}。'
               '不是矛盾時輸出 {"conflict": false}。statement 與 note 不要寫出事實代號。')
RETRY = "\n\n上一次的回覆有以下問題，請修正後輸出完整的 JSON：\n"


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


def letter(n: int) -> str:
    return (letter(n // 26 - 1) if n >= 26 else "") + chr(65 + n % 26)


def by_code(r: Record) -> tuple:
    """多批時的順序：事實裡第一個代號（機台、批號）、再照 order。同一個對象的事實落在同一批。沒有代號的排在最後。"""
    c = codes(r["payload"]["text"])
    return ((0, c[0]) if c else (1, "")) + order(r)


def synthesize(ctx: StageContext, rel: Record, units: dict[str, Record], cfg: dict) -> dict:
    """一個群 → {drafts, checks, dropped, calls, sizes}。不改動共用的狀態（ctx.map 的規定）。"""
    label, budget = rel["payload"]["label"], cfg["batch_chars"]
    topic = label + (f"：{rel['payload']['note']}" if rel["payload"].get("note") else "")
    checks, dropped, calls, sizes, drafts = [], [], {"batch": 0, "summary": 0, "pair": 0, "retry": 0}, [], []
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

    facts = sorted((units[m] for m in rel["payload"]["members"] if m in units), key=order)
    code, body = build(facts)
    if sum(len(b) + 1 for b in body.values()) > budget:  # 多批：依代號排序再切批。只有一批時順序不變，提示和改動前相同
        code, body = build(sorted(facts, key=by_code))
    for c, fs in code.items():
        if len(t := " ".join(fs[0]["payload"]["text"].split())) > budget:
            checks.append(Check("warning", "unit_clipped", fs[0]["id"], f"事實 {len(t)} 字，送出前 {budget} 字"))

    def ask(step, prompt, schema, key, cache=True):
        if len(prompt) > cfg["prompt_chars"]:
            checks.append(Check("warning", "prompt_too_long", rel["id"], f"{label}：{step} 提示 {len(prompt)} 字，超過 prompt_chars {cfg['prompt_chars']}，沒有送出"))
            return None
        calls[step] += 1
        sizes.append(len(prompt))
        answer = ctx.model.call(cfg["model"], [{"role": "user", "content": [{"type": "text", "text": prompt}]}], cache=cache, temperature=0,
                                max_tokens=cfg["max_tokens"], response_format={"type": "json_schema", "json_schema": {"name": key, "schema": schema}})
        data = parse(answer, key)
        return ask("retry", prompt, schema, key, cache=False) if data is None and cache else data

    def basis(refs) -> str:  # 核對數字與代號的依據：只有引用的事實的文字（design 8.2）。換行分隔：「…12」接「34…」不變成 1234
        return "\n".join(text(c) for c in refs)

    def miss(claim: str, refs) -> list[str]:
        """陳述裡的數字與代號，引用的事實裡沒有的。陳述提到引用事實自己的頁或行（「第 7 頁的表格」）時，先去掉這段再核對。"""
        nums = {n for c in refs for f in code[c] for n in (re.findall(r"\d+", loc(f)["label"]) if loc(f).get("label") else [str(loc(f).get("page", 0))])}
        claim = unicodedata.normalize("NFKC", claim)
        if nums:
            claim = re.sub(rf"第\s*0*(?:{'|'.join(sorted(nums))})\s*(?:頁|張|行|列)", " ", claim)
        return unsupported(claim, basis(refs))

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
                   else "conflict 至少要引用兩筆、且出處（來源、頁）不同" if kind == "conflict" and len({place(code[r][0]) for r in refs}) < 2
                   else f"含引用的事實裡沒有的 {'、'.join(m[:3])}" if (m := miss(f"{st} {note}", refs))
                   else "")
            if why:
                bad.append((st or json.dumps(x, ensure_ascii=False)[:60], why))
            else:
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
        而且落在不同批。每個主題最多 conflict_pairs_max 對（相似度高的在前），逐對問 LLM。回傳通過核對的 conflict。"""
        batch_of = {c: k for k, b in enumerate(batches) for c in b}
        srcs = {c: {(f["lineage"].get("locators") or [{}])[0].get("source", "") for f in fs} for c, fs in code.items()}
        nums = {c: values(text(c)) for c in code}
        masked = {c: re.sub(r"\d+(?:[.,]\d+)*", "#", text(c)) for c in code}
        index = {}
        for c in code:
            for k in codes(text(c)):
                index.setdefault(k, []).append(c)
        # ponytail: 同一個代號的事實兩兩比對，O(n²)。一個代號有上千筆事實時會變慢；屆時先依遮住數字後的文字分桶。
        pairs = {(a, b) for cs in index.values() for i, a in enumerate(cs) for b in cs[i + 1:]}
        found = sorted((-s, int(a[1:]), int(b[1:]), a, b) for a, b in pairs
                       if batch_of[a] != batch_of[b] and not srcs[a] & srcs[b] and nums[a] and nums[b] and nums[a] != nums[b]
                       and (s := round(similar(masked[a], masked[b]), 6)) >= cfg["conflict_similarity"])
        if len(found) > cfg["conflict_pairs_max"]:
            checks.append(Check("info", "conflict_pairs_truncated", rel["id"], f"{label}：{len(found)} 對候選，只判斷相似度最高的 {cfg['conflict_pairs_max']} 對"))
        out = []
        for *_, a, b in found[:cfg["conflict_pairs_max"]]:
            prompt = cfg["conflict"]["prompt"].format(topic=topic, facts=f"{body[a]}\n{body[b]}", kinds="", statements="") + FORMAT_PAIR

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

    batches = fill(list(code), lambda c: len(body[c]) + 1, budget)
    allowed = ("point", "conflict") if len(batches) > 1 else tuple(KINDS)
    kinds = "\n".join(f"- {k}：{KINDS[k]}" for k in allowed)
    accepted = []
    for batch in batches:
        prompt = cfg["prompt"].format(topic=topic, kinds=kinds, facts="\n".join(body[c] for c in batch), statements="") + FORMAT
        data = ask("batch", prompt, INSIGHTS, "insights")
        good, bad, problems, skip = check(data, batch, allowed)
        if problems and data is not None:  # data 是 None 時 ask 已經重問過一次
            again = ask("retry", prompt + RETRY + "\n".join(f"- {p}" for p in problems[:20]), INSIGHTS, "insights")
            if again is not None:
                good, bad, _, skip = check(again, batch, allowed)
        accepted += good
        checks += [Check("warning", "insight_rejected", rel["id"], f"{label}：「{s[:40]}」{why}"[:300]) for s, why in bad]
        dropped += [Dropped(f["id"], why) for c, why in skip.items() for f in code[c]]

    if len(batches) > 1:  # 跨批的 conflict：程式找候選配對，逐對送 LLM 判斷（design 8.2）
        accepted += cross()

    if len(batches) > 1 and accepted:  # summary 由各批的句子產生
        lines = "\n".join(f"s{i + 1} {st}" for i, (_, st, _, _) in enumerate(accepted))
        union = list(dict.fromkeys(r for *_, refs in accepted for r in refs))
        # ponytail: 句子的總字數超過 batch_chars 時不產生 summary。升級路徑：句子也分批各產生一句，再逐層綜合到剩一句。
        if len(lines) > budget:
            checks.append(Check("warning", "summary_skipped", rel["id"], f"{label}：{len(accepted)} 句共 {len(lines)} 字，超過 batch_chars，沒有產生 summary"))
        else:
            prompt = cfg["summary"]["prompt"].format(topic=topic, statements=lines, kinds="", facts="") + FORMAT_SUMMARY

            def verdict(data):
                st = " ".join(str((data or {}).get("summary", "")).split())
                m = miss(st, union)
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
    for kind, st, note, refs in accepted:
        cited = [f for r in refs for f in code[r]]
        derived = sorted({d for f in cited for d in f["payload"].get("derived", [])})  # 取得方式：引用事實的聯集（design 7.4）
        drafts.append(Draft("core/knowledge.insight@0", {"origin": "model", "kind": kind, "statement": st, "topic": label}
                            | ({"note": note} if note else {}) | ({"derived": derived} if derived else {}), [ref(f) for f in cited]))
    dropped.append(Dropped(rel["id"], "群本身不是知識：知識以 topic 指到它，support 只放引用的事實"))
    return {"drafts": drafts, "checks": checks, "dropped": dropped, "calls": calls, "sizes": sizes}


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    rels = sorted((r for r in inputs if r["type"] == "core/relation@1" and r["payload"].get("kind") == "related" and r["payload"].get("label")),
                  key=lambda r: r["payload"]["label"])
    units = {r["id"]: r for r in inputs if r["type"].startswith("core/unit.")}
    members = {m for r in rels for m in r["payload"]["members"]}
    out, checks, dropped = [], [], [Dropped(i, "不屬於任何主題") for i in units if i not in members]
    calls, sizes = {}, []
    for res in ctx.map(lambda rel: synthesize(ctx, rel, units, cfg), rels):
        out += res["drafts"]
        checks += res["checks"]
        dropped += res["dropped"]
        sizes += res["sizes"]
        calls = {k: calls.get(k, 0) + v for k, v in res["calls"].items()}
    if sizes:
        sizes.sort()
        checks.append(Check("info", "model_calls", "synthesize", f"{len(rels)} 群；每批 {calls['batch']}、summary {calls['summary']}、跨批配對 {calls['pair']}、"
                            f"重問 {calls['retry']}；提示字數 最大 {sizes[-1]}、中位數 {sizes[len(sizes) // 2]}"))
    return StageResult(outputs=out, checks=checks, dropped=dropped)
