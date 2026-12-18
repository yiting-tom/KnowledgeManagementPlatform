"""Cluster 主題分群 [D144, D199, D200, D204]：由 LLM 把一個 project 的單元分成有名稱的群，一群一筆 core/relation@1（kind: related）。

1. 沿用上一次的群（prev）：id 沒變的單元（id 是內容的雜湊，同一個 id 就是同樣的內容）留在原群，不再問 model。
2. 其餘的單元（新的、改過的、上次沒成群的）依序裝成批，每批不超過 batch_chars 字：
   擬主題（每批一次）→ 合併同義的提議（提議也分批，只有一批單元時不合併）→ 歸類（每批一次）。
3. 程式核對歸類：每個單元恰好出現一次、主題代號存在。不通過時附上問題重問一次；仍不通過的單元不歸群，記 warning unit_not_grouped。
4. 只有一個成員的群不產出。群的鍵是 label：名稱正規化（NFKC、小寫、空白）後相同的主題視為同一個，保留排序在前的寫法。

上下文長度：送出前估計整個提示的字數，超過 prompt_chars 時不送出，記 warning prompt_too_long。單一單元超過 batch_chars 時，
送出的文字截到 batch_chars，記 warning unit_clipped。提示詞固定排序、temperature 0，同樣的輸入命中 gateway 的快取。
輸出的格式與核對寫在程式裡，不能由設定改變 [D122]。
"""
import json
import re
import unicodedata

from kmp.contract import Record
from kmp.plugin import Check, Draft, StageContext, StageResult

TOPICS = {"type": "object", "required": ["topics"], "properties": {"topics": {"type": "array", "items": {
    "type": "object", "required": ["label", "note"], "properties": {"label": {"type": "string"}, "note": {"type": "string"}}}}}}
ASSIGN = {"type": "object", "required": ["assign"], "properties": {"assign": {"type": "array", "items": {
    "type": "object", "required": ["unit", "topic"], "properties": {"unit": {"type": "string"}, "topic": {"type": ["string", "null"]}}}}}}
FORMAT_TOPICS = '\n只輸出 JSON：{"topics": [{"label": "主題名稱", "note": "一句話說明範圍"}]}。沒有需要的主題時輸出 {"topics": []}。'
FORMAT_ASSIGN = ('\n只輸出 JSON：{"assign": [{"unit": "u1", "topic": "t1"}]}。上面每個單元代號恰好出現一次；'
                 "topic 只能用上面列出的主題代號，都不合適時寫 null。")
RETRY = "\n\n上一次的回覆有以下問題，請修正後輸出完整的 JSON：\n"
LABEL_MAX = 40  # 主題名稱的字數上限：它是 OKF 主題頁的檔名


def label_of(s) -> str:
    return " ".join(str(s).split())[:LABEL_MAX]


def same(label: str) -> str:
    """label 的比對鍵：NFKC、小寫、去掉空白。"""
    return "".join(unicodedata.normalize("NFKC", label).casefold().split())


def place(r: Record) -> tuple:
    """固定的順序：來源、頁、id。"""
    loc = (r["lineage"].get("locators") or [{}])[0]
    return loc.get("source", ""), loc.get("page", 0), r["id"]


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
        return data if isinstance(data.get(key), list) else None
    except (ValueError, TypeError, AttributeError):
        return None


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    checks, calls, sizes = [], {"propose": 0, "merge": 0, "assign": 0, "retry": 0}, []
    units = sorted((r for r in inputs if r["type"] == f"core/unit.{cfg['unit']}@0"), key=place)
    by_id = {r["id"]: r for r in units}
    budget = cfg["batch_chars"]

    def text(r: Record) -> str:
        t = " ".join(r["payload"]["text"].split())
        if len(t) > budget:
            checks.append(Check("warning", "unit_clipped", r["id"], f"單元 {len(t)} 字，送出前 {budget} 字"))
        return t[:budget]
    shown = {r["id"]: text(r) for r in units}

    def ask(step: str, prompt: str, schema: dict, key: str, target: str, cache: bool = True) -> dict | None:
        """送出一次；提示超過 prompt_chars 時不送出。回覆不是合格的 JSON 時不帶快取重問一次。"""
        if len(prompt) > cfg["prompt_chars"]:
            checks.append(Check("warning", "prompt_too_long", target, f"{step}：提示 {len(prompt)} 字，超過 prompt_chars {cfg['prompt_chars']}，沒有送出"))
            return None
        calls[step] += 1
        sizes.append(len(prompt))
        answer = ctx.model.call(cfg["model"], [{"role": "user", "content": [{"type": "text", "text": prompt}]}], cache=cache, temperature=0,
                                max_tokens=cfg["max_tokens"], response_format={"type": "json_schema", "json_schema": {"name": key, "schema": schema}})
        data = parse(answer, key)
        if data is None and cache:
            return ask("retry", prompt, schema, key, target, cache=False)
        return data

    def topics_of(data) -> list[tuple[str, str]]:
        return [(label_of(t["label"]), " ".join(str(t.get("note", "")).split())) for t in (data or {}).get("topics", [])
                if isinstance(t, dict) and label_of(t.get("label", ""))]

    listing = lambda ts: "\n".join(f"- {l}：{n}" for l, n in ts) or "（尚無）"
    lines = lambda batch: "\n".join(f"u{i + 1} {shown[r['id']]}" for i, r in enumerate(batch))

    # 1. 沿用上一次的群：id 還在的成員留在原群
    old = sorted((r for r in prev if r["type"] == "core/relation@1" and r["payload"].get("label")), key=lambda r: r["payload"]["label"])
    groups: dict[str, dict] = {}  # 比對鍵 -> {label, note, members}
    for r in old:
        g = groups.setdefault(same(r["payload"]["label"]), {"label": r["payload"]["label"], "note": r["payload"].get("note", ""), "members": []})
        g["members"] += [m for m in r["payload"]["members"] if m in by_id and m not in g["members"]]
    kept = {m for g in groups.values() for m in g["members"]}
    new = [r for r in units if r["id"] not in kept]

    if new:
        existing = [(g["label"], g["note"]) for g in groups.values()]
        batches = fill(new, lambda r: len(shown[r["id"]]) + 6, budget)
        # 2. 擬主題：每批一次
        proposals = []
        for batch in batches:
            prompt = cfg["propose"]["prompt"].format(topics=listing(existing), units=lines(batch), proposals="") + FORMAT_TOPICS
            proposals += topics_of(ask("propose", prompt, TOPICS, "topics", batch[0]["id"]))
        # 3. 合併同義的提議：提議也依字數分批，每批一次
        # ponytail: 合併只做一輪。落在不同批的同義提議不會被合併（只有名稱正規化後相同的會）；提議很多時改成逐層合併到剩一批。
        if len(batches) > 1 and proposals:
            merged = []
            for chunk in fill(sorted(set(proposals)), lambda t: len(t[0]) + len(t[1]) + 4, budget):
                prompt = cfg["merge"]["prompt"].format(topics=listing(existing), proposals=listing(chunk), units="") + FORMAT_TOPICS
                merged += topics_of(ask("merge", prompt, TOPICS, "topics", f"merge:{chunk[0][0]}")) or chunk  # 合併失敗時保留原提議
            proposals = merged
        for label, note in sorted(set(proposals)):
            groups.setdefault(same(label), {"label": label, "note": note, "members": []})
        # 4. 歸類：主題依（沿用的在前、新的依名稱）固定排序，每批一次；核對不通過時附上問題重問一次
        topics = [g for g in groups.values() if g["label"] in {l for l, _ in existing}] + \
            sorted((g for g in groups.values() if g["label"] not in {l for l, _ in existing}), key=lambda g: g["label"])
        codes = {f"t{i + 1}": g for i, g in enumerate(topics)}
        topic_lines = "\n".join(f"{c} {g['label']}：{g['note']}" for c, g in codes.items()) or "（無）"
        # ponytail: 主題清單整份放進每一批的提示。主題多到提示超過 prompt_chars 時這一批不送出、記 prompt_too_long；
        # 之後改成兩層（先挑候選主題，再歸類）或依主題分段。
        for batch in batches:
            mine = {f"u{i + 1}": r for i, r in enumerate(batch)}
            prompt = cfg["assign"]["prompt"].format(topics=topic_lines, units=lines(batch), proposals="") + FORMAT_ASSIGN

            def check(data):
                got, bad, problems, seen = {}, set(), [], set()
                for a in (data or {}).get("assign", []):
                    u, t = (a.get("unit"), a.get("topic")) if isinstance(a, dict) else (None, None)
                    if u not in mine:
                        problems.append(f"不存在的單元代號 {u}")
                    elif u in seen:
                        problems.append(f"{u} 出現不只一次")
                        bad.add(u)
                    elif t is not None and t not in codes:
                        problems.append(f"{u} 的主題代號 {t} 不存在")
                        bad.add(u)
                    else:
                        got[u] = t
                    seen.add(u)
                missing = [u for u in mine if u not in seen]
                problems += [f"{u} 沒有出現" for u in missing]
                return {u: t for u, t in got.items() if u not in bad}, bad | set(missing), problems

            data = ask("assign", prompt, ASSIGN, "assign", batch[0]["id"])
            if data is None and len(prompt) > cfg["prompt_chars"]:
                continue  # 沒有送出：這一批的單元這次不歸群
            got, bad, problems = check(data)
            if problems and data is not None:  # data 是 None 時 ask 已經重問過一次
                again = ask("retry", prompt + RETRY + "\n".join(f"- {p}" for p in problems[:20]), ASSIGN, "assign", batch[0]["id"])
                if again is not None:
                    got, bad, problems = check(again)
            for u, t in got.items():
                if t is not None:
                    codes[t]["members"].append(mine[u]["id"])
            checks += [Check("warning", "unit_not_grouped", mine[u]["id"], "歸類兩次都沒有通過核對") for u in sorted(bad)]

    origin = "model" if any(calls.values()) else "program"  # 全部沿用上一次的群時沒有問 model
    out = []
    for g in sorted(groups.values(), key=lambda g: g["label"]):
        members = sorted(dict.fromkeys(g["members"]), key=lambda m: place(by_id[m]))
        if len(members) < 2:  # 只有一個成員的群不產出：那個單元自成一群（A1 5.4）
            continue
        out.append(Draft("core/relation@1", {"origin": origin, "kind": "related", "members": members, "label": g["label"], "note": g["note"]},
                         [{"id": m, "rev": by_id[m]["version"]["rev"]} for m in members]))
    if any(calls.values()):
        sizes.sort()
        checks.append(Check("info", "model_calls", "cluster", f"擬主題 {calls['propose']}、合併 {calls['merge']}、歸類 {calls['assign']}、"
                            f"重問 {calls['retry']}；提示字數 最大 {sizes[-1]}、中位數 {sizes[len(sizes) // 2]}；"
                            f"沿用 {len(kept)} 個單元、新問 {len(new)} 個"))
    return StageResult(outputs=out, checks=checks)
