"""Cluster 主題分群 [D144, D199, D200, D204, D258, D259, D260, D261]：由 LLM 把一個 project 的單元分成有名稱的群，一群一筆 core/relation@1（kind: related）。
每個輸入的單元都恰好在一個輸出的群裡。不在任何群裡的單元，下游不會發佈 [D258]。

1. 沿用上一次的群（prev）：id 沒變的單元（id 是內容的雜湊，同一個 id 就是同樣的內容）留在原群，不再問 model。
   群失去成員時（上一次的成員不在這次的輸入，例如文件被取代或移除）[D260]：
   - 不沿用 note：它可能寫著已不存在的內容。提示中只有名稱，之後的執行也不補回。
   - 名稱含有現有成員沒有的數字或代號（kmp.reading.unsupported）時，不沿用這個群：成員走第 2 步，舊名稱不列進「現有主題」。
     成員全部消失時，代號改和還沒有群的單元核對：新版文件的單元 id 全部不同，同一個對象仍可以用原來的名稱。數字一律算沒有依據。
     記 info outdated_label_regrouped。model 組合的名稱（FDC-SPC-MES）也會重新分，但只在失去成員的那一次。
   - 限制：名稱裡數值與代號以外的舊說法（人名、「由值班長核准」）認不出來。沒有失去成員的群不檢查，名稱與 note 可能提到別的群的舊內容。
   另一個例外是暫定的群 [D259]：成員只來自一個來源。第一份文件裡一個對象常只有一筆事實，model 會分錯，沿用就不會改正。
   別的來源的新單元，最相近的暫定成員達到門檻時，那個成員的群不沿用：成員和新單元一起走第 2 步，舊名稱不列進「現有主題」。
   比的是單元的文字，不是主題名稱：分錯的主題，名稱和新內容不像，成員像。有 ctx.embed 時用 cosine（provisional_similarity），
   沒有時用字元 2-gram 的 Jaccard（provisional_similarity_ngram）。一個新單元最多讓一個群重新分。
   每個來源的新單元、每個群的成員各最多比 propose_per_source 筆（和擬主題相同的抽樣）。記 info provisional_regrouped。
   新單元是上一次的群（含「其他內容」）都沒有的單元。成員來自兩個以上來源的群照舊沿用。
2. 其餘的單元（新的、改過的、上次在「其他內容」的、暫定的群放出來的）：
   擬主題 → 合併同義的主題 → 歸類（general-pipeline-formats design 8.1）。
   - 擬主題：每個來源最多取 propose_per_source 筆，依頁平均抽，再依序裝成批（每批不超過 batch_chars 字）。大來源不主導主題。
     前面各批的提議和沿用的主題一起列為「現有主題」，所以後面的批沿用同樣的粒度與名稱（stage 9 實測）。
   - 合併：新主題和全部主題（含沿用的舊主題）比對，相似度達到門檻的配對送 LLM 判斷是否同一件事。重複做到沒有相似的配對，
     最多 merge_rounds 輪。有 ctx.embed 時用名稱與說明的 embedding 的 cosine（merge_similarity），沒有時用字元 2-gram 的 Jaccard
     （merge_similarity_ngram）。每輪一個主題最多和 NEIGHBOURS 個最相近的主題比，併後保留排序在前的名稱與說明（舊主題在前）。
     兩個主題只在它們自己那一對被判斷為同一件事時才合併，所以不會串成一個過大的主題。
   - 重整：沿用的群中單一來源主題的比例超過 reorg_single_source_ratio 時，舊主題之間也比對並合併，記 info topics_reorganized。
   - 歸類：全部的新單元，每批一次。整份主題清單放不進 prompt_chars 時，有 ctx.embed 就先為每個單元挑 assign_candidates 個候選主題，
     提示只列這一批的候選。沒有 ctx.embed 時照舊送整份清單，超過上限時不送出。
     各批互不相依，所以用 ctx.map 同時送出（上限是 KMP_WORKERS）[D261]。全部的候選與分批先算完，結果依批的順序合併，和逐批送出相同。
     擬主題與合併仍逐批送出：擬主題的後一批要看前一批的提議。
3. 程式核對歸類：每個單元恰好出現一次、主題代號存在。不通過時附上問題重問一次；仍不通過的單元是歸類失敗。
4. 還沒有主題的單元放進固定的群「其他內容」：model 寫 null、主題只有它一個成員（含舊群刪到只剩一個）、歸類失敗。
   只有這個群可以只有一個成員，其他的群至少兩個。這個群不沿用，下次重新分。model 或舊群的名稱正規化後和它相同時，不當成主題。
   歸類失敗（核對兩次不通過，或提示太長沒有送出）的每個單元各記一筆 warning unit_not_grouped，寫出原因。處理報告依它列出每個檔的筆數。
   另記一筆 warning units_not_grouped，寫出合計的筆數。整批的 check（prompt_too_long、reply_invalid）的 target 是 cluster，不指到單元。
   群的鍵是 label：名稱正規化（NFKC、小寫、空白）後相同的主題視為同一個，保留排序在前的寫法。
5. 三個 info：topic_sources（每個主題的來源數）、single_source_topics（單一來源主題的比例）、propose_share（各來源佔擬主題批次的比例）。

上下文長度：送出前估計整個提示的字數，超過 prompt_chars 時不送出，記 warning prompt_too_long。單一單元超過 batch_chars 時，
送出的文字截到 batch_chars，記 warning unit_clipped。提示詞固定排序、temperature 0，同樣的輸入命中 gateway 的快取。
embedding 的分數取到小數第 6 位，同分時依主題的固定順序，所以順序穩定。分數用 numpy 成批算，值和逐項相加的公式完全相同（cosines）[D261]。embedding 一律在同一步的 LLM 呼叫之前取，
最後一次呼叫是 LLM，平台記下的 producer model 是 LLM。有 ctx.embed 而呼叫失敗時，錯誤原樣往上傳，
這個單位記為失敗：改用字元 2-gram 時，主題多的 project 幾乎沒有分組，執行卻顯示成功（stage 9 實測：4,078 筆事實有 4,013 筆沒有主題）。
輸出的格式與核對寫在程式裡，不能由設定改變 [D122]。
"""
import json
import math
import operator
import re
import unicodedata
from collections import Counter

import numpy as np

from kmp.contract import Record
from kmp.plugin import Check, Draft, StageContext, StageResult
from kmp.reading import codes, similar, unsupported

TOPICS = {"type": "object", "required": ["topics"], "properties": {"topics": {"type": "array", "items": {
    "type": "object", "required": ["label", "note"], "properties": {"label": {"type": "string"}, "note": {"type": "string"}}}}}}
ASSIGN = {"type": "object", "required": ["assign"], "properties": {"assign": {"type": "array", "items": {
    "type": "object", "required": ["unit", "topic"], "properties": {"unit": {"type": "string"}, "topic": {"type": ["string", "null"]}}}}}}
PAIRS = {"type": "object", "required": ["pairs"], "properties": {"pairs": {"type": "array", "items": {
    "type": "object", "required": ["pair", "same"], "properties": {"pair": {"type": "string"}, "same": {"type": "boolean"}}}}}}
PART = ("\n上面的單元只是全部 {total} 個單元中的 {n} 個。一個對象在這裡只有一個單元時，其他地方可能還有它的單元，仍然給它一個主題。"
        "不要為了湊單元數，把不同的對象併成一個主題。\n")  # 分成多批時才加
GROW = ("\n之後還會加入更多文件。一個對象在這裡只有一個單元時，之後可能還有它的單元，仍然給它一個主題。"
        "不要為了湊單元數，把不同的對象併成一個主題。\n")  # 只有一批時才加：主題建立後會沿用，第一份文件分錯就不會改（D245，stage 9 實測）
OTHER, OTHER_NOTE = "其他內容", "還沒有歸到獨立主題的內容"  # 固定的群：不沿用、不列給 model。下次執行時成員重新分（stage 9 實測）
FORMAT_TOPICS = '\n只輸出 JSON：{"topics": [{"label": "主題名稱", "note": "一句話說明範圍"}]}。沒有需要的主題時輸出 {"topics": []}。'
FORMAT_ASSIGN = ('\n只輸出 JSON：{"assign": [{"unit": "u1", "topic": "t1"}]}。上面每個單元代號恰好出現一次；'
                 "topic 只能用上面列出的主題代號，都不合適時寫 null。")
FORMAT_PAIRS = '\n只輸出 JSON：{"pairs": [{"pair": "p1", "same": true}]}。上面每個配對代號恰好出現一次；同一件事寫 true，不是寫 false。'
RETRY = "\n\n上一次的回覆有以下問題，請修正後輸出完整的 JSON：\n"
SPLIT = 8  # 一批至少這麼多個單元時，回覆不合格就切成兩半各問一次，不用同樣的提示重問。常見原因是超過 max_tokens 被截斷
NEIGHBOURS = 5  # 合併時每輪一個主題最多出現在幾對。只有 1 對時，8 個兩兩相似但不同的主題要 7 輪才比得完（stage 9 實測）
LABEL_MAX = 40  # 主題名稱的字數上限：它是 OKF 主題頁的檔名


def label_of(s) -> str:
    return " ".join(str(s).split())[:LABEL_MAX]


def same(label: str) -> str:
    """label 的比對鍵：NFKC、小寫、去掉空白。"""
    return "".join(unicodedata.normalize("NFKC", label).casefold().split())


def usable(label) -> bool:
    """可以當一般主題的名稱：不是空的，正規化後也不是「其他內容」。"""
    return same(label or "") not in ("", same(OTHER))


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


def sample(units: list[Record], n: int) -> list[Record]:
    """一個來源最多取 n 筆，依頁平均：小的頁全取，其餘的頁平分剩下的名額，頁內取等距的位置（不只取開頭）。確定性。"""
    if len(units) <= n:
        return units
    pages = {}
    for r in units:
        pages.setdefault(place(r)[1], []).append(r)
    quota, left = {}, n
    for i, (p, rs) in enumerate(sorted(pages.items(), key=lambda kv: (len(kv[1]), kv[0]))):
        quota[p] = min(len(rs), left // (len(pages) - i))
        left -= quota[p]
    return sorted((rs[(2 * j + 1) * len(rs) // (2 * quota[p])] for p, rs in pages.items() for j in range(quota[p])), key=place)


def unit_vector(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n else list(v)


def cosines(rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    """每列對每欄的內積，取到小數第 6 位。每個值和 round(sum(map(operator.mul, a, b)), 6) 完全相同 [D261]。
    矩陣相乘的加總順序不同，會有極小的差。n 維單位向量的內積，任何加總順序和真值最多差 n·u（u 是 eps/2），所以兩種算法最多差 n·eps。
    離進位邊界 4·n·eps 以內的值才可能進到不同的一邊：用原公式重算。4 倍是餘裕，也包含乘 1e6 的誤差。"""
    scaled = rows @ cols.T * 1e6
    out = np.rint(scaled) / 1e6
    for i, j in np.argwhere(np.abs(scaled - np.floor(scaled) - 0.5) <= 4e6 * rows.shape[1] * np.finfo(float).eps):
        out[i, j] = round(sum(map(operator.mul, rows[i].tolist(), cols[j].tolist())), 6)
    return out


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    checks, sent = [], []  # sent：每次呼叫的（步驟, 提示字數）
    units = sorted((r for r in inputs if r["type"] == f"core/unit.{cfg['unit']}@0"), key=place)
    by_id = {r["id"]: r for r in units}
    budget = cfg["batch_chars"]

    def text(r: Record) -> str:
        t = " ".join(r["payload"]["text"].split())
        if len(t) > budget:
            checks.append(Check("warning", "unit_clipped", r["id"], f"單元 {len(t)} 字，送出前 {budget} 字"))
        return t[:budget]
    shown = {r["id"]: text(r) for r in units}

    def ask(step: str, prompt: str, schema: dict, key: str, target: str = "cluster", cache: bool = True, again: bool = True, facts: int = 0,
            log: tuple[list, list] = (checks, sent)) -> dict | None:
        """送出一次；facts 是這一批的事實數，寫進 prompt_too_long。提示超過 prompt_chars 時不送出。回覆不是合格的 JSON 時不帶快取重問一次。again=False：不重問，由呼叫者切半。
        log 是記錄 check 與呼叫的地方：在 ctx.map 之內要給自己的清單。"""
        checks, sent = log
        if len(prompt) > cfg["prompt_chars"]:
            checks.append(Check("warning", "prompt_too_long", target, f"{step}：提示 {len(prompt)} 字，超過 prompt_chars {cfg['prompt_chars']}，沒有送出" + (f"。影響 {facts} 筆事實" if facts else "")))
            return None
        sent.append((step, len(prompt)))
        answer = ctx.model.call(cfg["model"], [{"role": "user", "content": [{"type": "text", "text": prompt}]}], cache=cache, temperature=0,
                                max_tokens=cfg["max_tokens"], response_format={"type": "json_schema", "json_schema": {"name": key, "schema": schema}})
        data = parse(answer, key)
        if data is None and not again:
            return None
        if data is None and cache:
            return ask("retry", prompt, schema, key, target, cache=False, log=log)
        if data is None:
            checks.append(Check("warning", "reply_invalid", target, f"{key} 的回覆兩次都不是合格的 JSON（{len(answer)} 字）"))
        return data

    vectors, embed = {}, getattr(ctx, "embed", None)  # 沒有設定 embedding 服務時是 None，改用字元 2-gram

    def vec(texts: list[str]) -> bool:
        """把還沒有向量的文字送 embedding。沒有 ctx.embed 時回傳 False。服務的錯誤不在這裡攔下，由平台決定重試或記為失敗。"""
        todo = list(dict.fromkeys(t for t in texts if t not in vectors))
        if embed and todo:
            got = embed(todo)
            if len(got) != len(todo):
                raise ValueError(f"embedding 送 {len(todo)} 段，回 {len(got)} 個向量")
            vectors.update((t, np.array(unit_vector(v), dtype=float)) for t, v in zip(todo, got))  # 先正規化：cosine 就是內積
        return embed is not None

    matrix = lambda texts: np.stack([vectors[t] for t in texts])

    listing = lambda ts: "\n".join(f"- {g['label']}：{g['note']}" for g in ts) or "（尚無）"
    lines = lambda batch: "\n".join(f"u{i + 1} {shown[r['id']]}" for i, r in enumerate(batch))
    about = lambda g: f"{g['label']}：{g['note']}"
    source = lambda m: place(by_id[m])[0]

    def ranked(texts: list[str], topics: list[dict]) -> list[list[int]] | None:
        """每段文字的主題排名（主題的位置，分數高的在前，同分依主題的順序）。沒有 embedding 時是 None。"""
        if not vec([about(g) for g in topics] + texts):
            return None
        return np.argsort(-cosines(matrix(texts), matrix([about(g) for g in topics])), axis=1, kind="stable").tolist() if topics else [[] for _ in texts]

    # 1. 沿用上一次的群：id 還在的成員留在原群
    old = sorted((r for r in prev if r["type"] == "core/relation@1" and usable(r["payload"].get("label"))), key=lambda r: r["payload"]["label"])
    groups: dict[str, dict] = {}  # 比對鍵 -> {label, note, members, old}
    for r in old:
        g = groups.setdefault(same(r["payload"]["label"]), {"label": r["payload"]["label"], "note": r["payload"].get("note", ""), "members": [], "old": True})
        g["members"] += [m for m in r["payload"]["members"] if m in by_id and m not in g["members"]]
    # 失去成員的群：不沿用 note。名稱含有現有成員沒有的數字或代號時，連群也不沿用 [D260]
    lost = {same(r["payload"]["label"]) for r in old if any(m not in by_id for m in r["payload"]["members"])}
    outdated = set()
    if lost:
        held = {m for g in groups.values() for m in g["members"]}
        loose = " ".join(c for r in units if r["id"] not in held for c in codes(r["payload"]["text"]))  # 只有代號：數字在別的事實也常出現
        for k in lost:
            groups[k]["note"] = ""
            if unsupported(groups[k]["label"], "\n".join(by_id[m]["payload"]["text"] for m in groups[k]["members"]) or loose):
                outdated.add(k)
    # 暫定的群：成員只來自一個來源。別的來源的新單元和它的成員相近時不沿用，連名稱也不留，成員和新單元一起重新分 [D259]
    seen_before = {m for r in prev if r["type"] == "core/relation@1" for m in r["payload"]["members"]}  # 含「其他內容」：重試它的單元不算有新單元
    fresh = {}
    for r in units:
        if r["id"] not in seen_before:
            fresh.setdefault(place(r)[0], []).append(r)
    trial = [(k, m) for k, g in groups.items() if len({source(m) for m in g["members"]}) == 1
             for m in (r["id"] for r in sample(sorted((by_id[m] for m in g["members"]), key=place), cfg["propose_per_source"]))]
    reopened = set()
    if fresh and trial:
        arrived = [r for rs in fresh.values() for r in sample(rs, cfg["propose_per_source"])]
        use_vec = vec([shown[m] for _, m in trial] + [shown[r["id"]] for r in arrived])
        floor = cfg["provisional_similarity" if use_vec else "provisional_similarity_ngram"]
        origins, near = [source(m) for _, m in trial], matrix([shown[m] for _, m in trial]) if use_vec else None
        for r in arrived:
            # 只看最相近的一個成員：一個新單元最多讓一個群重新分，所以上百個彼此相似的群不會全部重來
            # ponytail: 逐對比對，O(新單元 × 暫定群的成員)，兩邊都有取樣的上限。成員上萬時改成向量索引
            text_r, mine = shown[r["id"]], place(r)[0]
            row = cosines(matrix([text_r]), near)[0].tolist() if use_vec else None
            best, k = max(((row[i] if use_vec else round(similar(text_r, shown[m]), 6), k) for i, (k, m) in enumerate(trial) if origins[i] != mine), default=(0, None))
            if k and best >= floor:
                reopened.add(k)
    if outdated:
        moving = sum(len(groups.pop(k)["members"]) for k in outdated)
        checks.append(Check("info", "outdated_label_regrouped", "cluster", f"{len(outdated)} 個主題失去成員，名稱含有現有成員沒有的數字或代號：不沿用名稱，重新分 {moving} 個單元"))
    if reopened := reopened - outdated:
        moving = sum(len(groups.pop(k)["members"]) for k in sorted(reopened))
        checks.append(Check("info", "provisional_regrouped", "cluster", f"重新分 {len(reopened)} 個暫定主題（只有一個來源）的 {moving} 個單元：新單元和它們的成員相近"))
    kept = {m for g in groups.values() for m in g["members"]}
    new = [r for r in units if r["id"] not in kept]
    shares = {}
    failed = {}  # 歸類失敗的單元 → 原因：核對兩次都不通過，或提示太長沒有送出

    if new:
        batches = fill(new, lambda r: len(shown[r["id"]]) + 6, budget)
        # 2. 擬主題：每個來源最多 propose_per_source 筆，每批一次
        by_source = {}
        for r in new:
            by_source.setdefault(place(r)[0], []).append(r)
        picked = sorted((r for rs in by_source.values() for r in sample(rs, cfg["propose_per_source"])), key=place)
        for s, rs in by_source.items():
            shares[s] = sum(place(r)[0] == s for r in picked) / len(picked)
        with_sources = [g for g in groups.values() if g["members"]]  # 沿用的群
        parts = fill(picked, lambda r: len(shown[r["id"]]) + 6, budget)
        while parts:
            batch = parts.pop(0)
            part = PART.format(total=len(new), n=len(batch)) if len(batch) < len(picked) else GROW  # 沒有這段時，第一批把 8 個對象併成一個主題（stage 9 實測）
            make = lambda ts: cfg["propose"]["prompt"].format(topics=listing(ts), units=lines(batch), proposals="") + part + FORMAT_TOPICS
            shown_topics = existing = list(groups.values())
            if len(make(existing)) > cfg["prompt_chars"] and (rank := ranked([shown[r["id"]] for r in batch], existing)):
                # 現有主題太多：只列和這一批最相近的主題（依任一單元的最佳名次），放得下多少列多少
                pos = {}
                for order in rank:
                    for k, i in enumerate(order):
                        pos[i] = min(pos.get(i, k), k)
                best = sorted(pos, key=lambda i: (pos[i], i))
                lo, hi = 0, len(best)  # 二分找放得下的最多個數：多列一個主題，提示只會變長
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    lo, hi = (mid, hi) if len(make([existing[i] for i in sorted(best[:mid])])) <= cfg["prompt_chars"] else (lo, mid - 1)
                shown_topics = [existing[i] for i in sorted(best[:lo])]
            prompt = make(shown_topics)
            data = ask("propose", prompt, TOPICS, "topics", again=len(batch) < SPLIT, facts=len(batch))
            if data is None and len(batch) >= SPLIT and len(prompt) <= cfg["prompt_chars"]:  # 主題多，回覆可能超過 max_tokens
                parts[:0] = [batch[:len(batch) // 2], batch[len(batch) // 2:]]
                continue
            proposals = {(label, " ".join(str(t.get("note", "")).split())) for t in (data or {}).get("topics", []) if isinstance(t, dict) and usable(label := label_of(t.get("label", "")))}
            for label, note in sorted(proposals):  # 名稱正規化後相同的提議：保留先提出的，同一批中保留排序在前的寫法
                groups.setdefault(same(label), {"label": label, "note": note, "members": [], "old": False})

        # 3. 合併：相似的配對送 LLM 判斷，重複到沒有相似的配對或到達輪數上限
        lone = sum(len({source(m) for m in g["members"]}) == 1 for g in with_sources)
        reorg = len(with_sources) > 1 and lone / len(with_sources) > cfg["reorg_single_source_ratio"]
        judged, moved = set(), []
        for rnd in range(cfg["merge_rounds"] + 1 if reorg or any(not g["old"] for g in groups.values()) else 0):
            topics = [g for g in groups.values() if g["old"]] + sorted((g for g in groups.values() if not g["old"]), key=lambda g: g["label"])
            use_vec = vec([about(g) for g in topics])
            named = [set(codes(g["label"])) for g in topics]  # 名稱都有代號而且沒有相同的代號：不同的對象，不必問（stage 9：800 台機台的名稱兩兩相似）
            # ponytail: 兩兩比對，O(主題數²)。重整時 800 個主題約 32 萬對；主題上萬時改成向量索引找近鄰。一次只算一個主題對後面各主題的分數，不建整個方陣
            table = matrix([about(g) for g in topics]) if use_vec else None
            found = sorted((-s, i, j) for i in range(len(topics)) for row in [cosines(table[i:i + 1], table[i + 1:])[0].tolist() if use_vec else None]
                           for j in range(i + 1, len(topics))
                           if (reorg or not (topics[i]["old"] and topics[j]["old"]))
                           and (about(topics[i]), about(topics[j])) not in judged and not (named[i] and named[j] and not named[i] & named[j])
                           and (s := row[j - i - 1] if use_vec else round(similar(about(topics[i]), about(topics[j])), 6)) >= cfg["merge_similarity" if use_vec else "merge_similarity_ngram"])
            if not found:
                break
            if rnd == cfg["merge_rounds"]:
                checks.append(Check("warning", "merge_rounds_reached", "cluster", f"合併 {rnd} 輪後仍有 {len(found)} 對相似的主題沒有判斷"))
                break
            seen, pairs, gone = [0] * len(topics), [], set()
            for _, i, j in found:  # 相似度高的在前。沒有輪到的配對留到下一輪
                if seen[i] < NEIGHBOURS and seen[j] < NEIGHBOURS:
                    pairs.append((i, j))
                    seen[i], seen[j] = seen[i] + 1, seen[j] + 1
            for chunk in fill(pairs, lambda p: len(about(topics[p[0]])) + len(about(topics[p[1]])) + 10, budget):
                code = {f"p{k + 1}": p for k, p in enumerate(chunk)}
                prompt = cfg["merge"]["prompt"].format(topics="", units="", proposals="\n".join(
                    f"{c} {about(topics[i])} ／ {about(topics[j])}" for c, (i, j) in code.items())) + FORMAT_PAIRS
                verdict = {a.get("pair"): a.get("same") is True for a in (ask("merge", prompt, PAIRS, "pairs", f"merge:{topics[chunk[0][0]]['label']}") or {})
                           .get("pairs", []) if isinstance(a, dict)}
                for c, (i, j) in code.items():
                    judged.add((about(topics[i]), about(topics[j])))
                    # 沒有回答的配對當成不同。j 已併入別的主題時不再併：甲＝乙、乙＝丙不代表甲＝丙，甲與丙要自己比過
                    if verdict.get(c) and i not in gone and j not in gone:
                        gone.add(j)
                        a, b = topics[i], topics[j]
                        a["members"] += [m for m in b["members"] if m not in a["members"]]
                        del groups[same(b["label"])]
                        if a["old"] and b["old"] and b["members"]:
                            moved.append(f"{b['label']} → {a['label']}")
        if moved:
            checks.append(Check("info", "topics_reorganized", "cluster", f"單一來源主題 {lone}/{len(with_sources)}，超過 reorg_single_source_ratio "
                                f"{cfg['reorg_single_source_ratio']}；合併的舊主題：{'、'.join(moved)}"[:500]))

        # 4. 歸類：主題依（沿用的在前、新的依名稱）固定排序，每批一次；核對不通過時附上問題重問一次。
        # 先算完全部的候選與分批（含 embedding），再用 ctx.map 同時送出，結果依批的順序合併 [D261]
        topics = [g for g in groups.values() if g["old"]] + sorted((g for g in groups.values() if not g["old"]), key=lambda g: g["label"])

        def assign(batch: list[Record], listed: list[dict]) -> tuple[list, list, list, list]:
            """歸類一批，回傳（checks, sent, [(主題, 單元 id)], [(失敗的單元 id, 原因)]）。不改動共用的狀態（ctx.map 的規定）。"""
            checks, sent, placed, missed = [], [], [], []
            mine = {f"u{i + 1}": r for i, r in enumerate(batch)}
            codes = {f"t{i + 1}": g for i, g in enumerate(listed)}
            prompt = cfg["assign"]["prompt"].format(topics="\n".join(f"{c} {about(g)}" for c, g in codes.items()) or "（無）",
                                                    units=lines(batch), proposals="") + FORMAT_ASSIGN

            def check(data):
                got, bad, problems, seen = {}, {}, [], set()  # bad：單元代號 → 原因，寫進 check，所以不含回覆的文字
                for a in (data or {}).get("assign", []):
                    u, t = (a.get("unit"), a.get("topic")) if isinstance(a, dict) else (None, None)
                    if u not in mine:
                        problems.append(f"不存在的單元代號 {u}")
                    elif u in seen:
                        problems.append(f"{u} 出現不只一次")
                        bad[u] = "重問後仍出現不只一次"
                    elif t is not None and t not in codes:
                        problems.append(f"{u} 的主題代號 {t} 不存在")
                        bad[u] = "重問後主題代號仍不存在"
                    else:
                        got[u] = t
                    seen.add(u)
                missing = [u for u in mine if u not in seen]
                problems += [f"{u} 沒有出現" for u in missing]
                return {u: t for u, t in got.items() if u not in bad}, bad | dict.fromkeys(missing, "重問後仍沒有這個單元"), problems

            data = ask("assign", prompt, ASSIGN, "assign", again=len(batch) < SPLIT, facts=len(batch), log=(checks, sent))
            if data is None and len(prompt) > cfg["prompt_chars"]:
                return checks, sent, placed, [(r["id"], "提示太長，沒有送出") for r in batch]
            if data is None and len(batch) >= SPLIT:  # 單元多，回覆可能超過 max_tokens
                halves = assign(batch[:len(batch) // 2], listed), assign(batch[len(batch) // 2:], listed)
                return tuple(sum(parts, []) for parts in zip((checks, sent, placed, missed), *halves))
            got, bad, problems = check(data)
            if data is None:
                bad = dict.fromkeys(bad, "回覆兩次都不是合格的 JSON")
            if problems and data is not None:  # data 是 None 時 ask 已經重問過一次
                retry = prompt + RETRY + "\n".join(f"- {p}" for p in problems[:20])
                again = ask("retry", retry, ASSIGN, "assign", log=(checks, sent))
                if again is not None:
                    got, bad, problems = check(again)
                else:
                    bad = dict.fromkeys(bad, "重問的提示太長，沒有送出" if len(retry) > cfg["prompt_chars"] else "重問的回覆不是合格的 JSON")
            placed += [(codes[t], mine[u]["id"]) for u, t in got.items() if t is not None]
            missed += [(mine[u]["id"], why) for u, why in bad.items()]
            return checks, sent, placed, missed

        whole = lambda batch: cfg["assign"]["prompt"].format(topics="\n".join(f"t{i + 1} {about(g)}" for i, g in enumerate(topics)) or "（無）",
                                                             units=lines(batch), proposals="") + FORMAT_ASSIGN
        jobs = []  # （單元, 列出的主題）
        for batch in batches:
            rank = ranked([shown[r["id"]] for r in batch], topics) if len(whole(batch)) > cfg["prompt_chars"] else None
            if rank is None:  # 放得下，或沒有 embedding：整份清單（放不下時 ask 記 prompt_too_long）
                jobs.append((batch, topics))
                continue
            # 兩層歸類：每個單元的前 assign_candidates 個主題是候選。依序加入單元，提示放不下時另起一批
            sub, picked_topics = [], set()
            for r, order in zip(batch, rank):
                cand = picked_topics | set(order[:cfg["assign_candidates"]])
                listed = lambda ids: [topics[i] for i in sorted(ids)]
                size = len(cfg["assign"]["prompt"].format(topics="\n".join(f"t{i + 1} {about(g)}" for i, g in enumerate(listed(cand))),
                                                          units=lines(sub + [r]), proposals="") + FORMAT_ASSIGN)
                if sub and size > cfg["prompt_chars"]:
                    jobs.append((sub, listed(picked_topics)))
                    sub, cand = [], set(order[:cfg["assign_candidates"]])
                sub.append(r)
                picked_topics = cand
            if sub:
                jobs.append((sub, [topics[i] for i in sorted(picked_topics)]))
        for notes, asked, placed, missed in ctx.map(lambda job: assign(*job), jobs):
            checks += notes
            sent += asked
            failed.update(missed)
            for g, m in placed:
                g["members"].append(m)

    # 5. 一般主題至少兩個成員。其餘的單元都放進「其他內容」，不在任何群裡的單元不會發佈 [D258]。沒有新單元時也要做：舊群可能刪到只剩一個成員
    groups = {k: g for k, g in groups.items() if len(set(g["members"])) > 1}
    has = {m for g in groups.values() for m in g["members"]}
    if left := [r["id"] for r in units if r["id"] not in has]:
        groups[same(OTHER)] = {"label": OTHER, "note": OTHER_NOTE, "members": left}

    origin = "model" if sent else "program"  # 全部沿用上一次的群時沒有問 model
    out, spread = [], []
    for g in sorted(groups.values(), key=lambda g: g["label"]):
        members = sorted(dict.fromkeys(g["members"]), key=lambda m: place(by_id[m]))
        spread.append(len({source(m) for m in members}))
        out.append(Draft("core/relation@1", {"origin": origin, "kind": "related", "members": members, "label": g["label"], "note": g["note"]},
                         [{"id": m, "rev": by_id[m]["version"]["rev"]} for m in members]))
    if failed:  # 一個單元一筆，處理報告才對得到檔。原因只用上面幾句固定的短句：一次可能失敗上千筆，每次讀執行紀錄都會讀到它們
        checks += [Check("warning", "unit_not_grouped", i, failed[i]) for i in sorted(failed)]
        checks.append(Check("warning", "units_not_grouped", "cluster", f"{len(units)} 筆事實中有 {len(failed)} 筆歸類失敗，沒有真正分類，放在「{OTHER}」。例如 {min(failed)}"))
    if spread:
        checks.append(Check("info", "topic_sources", "cluster", "每個主題的來源數：" + "、".join(
            f"{n} 個來源 {spread.count(n)} 個主題" for n in sorted(set(spread)))))
        checks.append(Check("info", "single_source_topics", "cluster", f"單一來源的主題 {spread.count(1)}/{len(spread)}（{spread.count(1) / len(spread):.3f}）"))
    if shares:
        top = sorted(shares.items(), key=lambda kv: (-kv[1], kv[0]))
        checks.append(Check("info", "propose_share", "cluster", "擬主題批次中各來源的比例：" + "、".join(f"{s} {v:.3f}" for s, v in top[:10])
                            + (f"、其他 {len(top) - 10} 個來源 {sum(v for _, v in top[10:]):.3f}" if len(top) > 10 else "")))
    if sent:
        calls, sizes = Counter(step for step, _ in sent), sorted(n for _, n in sent)
        checks.append(Check("info", "model_calls", "cluster", f"擬主題 {calls['propose']}、合併 {calls['merge']}、歸類 {calls['assign']}、"
                            f"重問 {calls['retry']}；提示字數 最大 {sizes[-1]}、中位數 {sizes[len(sizes) // 2]}；"
                            f"沿用 {len(kept)} 個單元、新問 {len(new)} 個"))
    return StageResult(outputs=out, checks=checks)
