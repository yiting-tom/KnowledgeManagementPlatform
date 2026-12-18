"""Synthesize 主題綜合 [D203, D204]：每個群（Cluster 的 relation）綜合成幾句知識，一句一筆 core/knowledge.insight@0。

種類只有三種：summary（這個主題講了什麼，一群最多一筆）、point（一個重點）、conflict（不同出處互相矛盾，只標出、不判斷誰對）。
support 只放引用的事實，所以每句的出處（lineage.locators）只到它引用的頁。所屬的群以 payload.topic（群的 label）表示；
relation 本身列為捨棄（交代不變量）。

上下文長度：一群的事實依固定順序（加入的時間、來源、頁、id）依序裝成批，每批不超過 batch_chars 字。
- 只有一批：一次呼叫，產生 summary、point、conflict。
- 多批：每批一次呼叫，只產生 point 與 conflict，引用只能指向該批的事實。再以各批通過核對的句子（不是原始事實）呼叫一次，
  產生一句 summary；它的 support 是那些句子所引用事實的聯集，數字與代號也以這個聯集核對。句子的總字數超過 batch_chars 時
  不產生 summary，記 warning summary_skipped。
- 新的事實排在最後，所以加入一份文件時，前面裝滿的批不變（提示相同，命中 gateway 的快取），只有最後一批與新增的批重問。
- 送出前估計提示的字數，超過 prompt_chars 時不送出，記 warning prompt_too_long。單一事實超過 batch_chars 時，送出的文字截到
  batch_chars，記 warning unit_clipped，support 仍指向它。

程式核對每一句：種類合法；引用的代號存在於這一批；陳述與 note 裡的數字與代號出自引用的事實（kmp.reading.unsupported）；
conflict 至少引用兩筆、且出處（來源、頁）不同；summary 最多一筆；每筆事實不是被引用就是列入 dropped。
不通過時附上問題重問一次；重問後仍不通過的句子丟棄，記 warning insight_rejected。
輸出的格式、種類與核對寫在程式裡，不能由設定改變 [D122]。
"""
import json
import re

from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult
from kmp.reading import unsupported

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


def synthesize(ctx: StageContext, rel: Record, units: dict[str, Record], cfg: dict) -> dict:
    """一個群 → {drafts, checks, dropped, calls, sizes}。不改動共用的狀態（ctx.map 的規定）。"""
    label, budget = rel["payload"]["label"], cfg["batch_chars"]
    topic = label + (f"：{rel['payload']['note']}" if rel["payload"].get("note") else "")
    checks, dropped, calls, sizes, drafts = [], [], {"batch": 0, "summary": 0, "retry": 0}, [], []
    facts = sorted((units[m] for m in rel["payload"]["members"] if m in units), key=order)
    code = {f"f{i + 1}": f for i, f in enumerate(facts)}
    src = {}
    for f in facts:
        src.setdefault((f["lineage"].get("locators") or [{}])[0].get("source", ""), letter(len(src)))
    place = lambda f: ((loc := (f["lineage"].get("locators") or [{}])[0]).get("source", ""), loc.get("page", 0))
    where = lambda f: f"〔文件 {src[place(f)[0]]} 第 {place(f)[1]} 頁〕"
    body = {}
    for c, f in code.items():
        t = " ".join(f["payload"]["text"].split())
        if len(t) > budget:
            checks.append(Check("warning", "unit_clipped", f["id"], f"事實 {len(t)} 字，送出前 {budget} 字"))
        body[c] = f"{c} {where(f)} {t[:budget]}"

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

    def basis(refs) -> str:  # 核對數字與代號的依據：主題名稱、引用的事實與它們的出處
        return label + "".join(code[c]["payload"]["text"] + where(code[c]) for c in refs)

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
                   else "conflict 至少要引用兩筆、且出處（來源、頁）不同" if kind == "conflict" and len({place(code[r]) for r in refs}) < 2
                   else f"含引用的事實裡沒有的 {'、'.join(miss[:3])}" if (miss := unsupported(f"{st} {note}", basis(refs)))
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

    batches = fill(list(code), lambda c: len(body[c]) + 1, budget)
    allowed = ("point", "conflict") if len(batches) > 1 else tuple(KINDS)
    kinds = "\n".join(f"- {k}：{KINDS[k]}" for k in allowed)
    # ponytail: 多批時每批各自找 conflict，兩筆矛盾的事實落在不同批時偵測不到。升級路徑：以各批的句子再問一次跨批的衝突，
    # 或先依對象（代號、機台）把事實排在一起再切批。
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
        dropped += [Dropped(code[c]["id"], why) for c, why in skip.items()]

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
                miss = unsupported(st, basis(union))
                return st, "summary 是空的" if not st else f"含引用的事實裡沒有的 {'、'.join(miss[:3])}" if miss else ""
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
        drafts.append(Draft("core/knowledge.insight@0", {"origin": "model", "kind": kind, "statement": st, "topic": label} | ({"note": note} if note else {}),
                            [ref(code[r]) for r in refs]))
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
        checks.append(Check("info", "model_calls", "synthesize", f"{len(rels)} 群；每批 {calls['batch']}、summary {calls['summary']}、"
                            f"重問 {calls['retry']}；提示字數 最大 {sizes[-1]}、中位數 {sizes[len(sizes) // 2]}"))
    return StageResult(outputs=out, checks=checks, dropped=dropped)
