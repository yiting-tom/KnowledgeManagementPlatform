"""找出可以由程式彙整的事實 [D248、D249]。core.synthesize.topics 用。只用標準函式庫，不呼叫 model。

一個序列是同一個主題裡，除了時間、鍵與量的數字之外，文字完全相同的事實。所以：
- 單位、對象、種類（實際值、目標值、上限）、判定、儲存格底色不同的，不會在同一個序列。
- 寫了別的內容的紀錄（警報、停機、處置，或任何多出來的字）不會在同一個序列。這裡不用關鍵字清單。

數字分三種：
- 時間（日期、時刻、第 N 次）與鍵（表格裡每列都不同的代號）：辨認是哪一筆。沒有任何一個時不彙整，因為分不出重複量測和矛盾。
- 量：前面有名稱、後面緊接單位和標點（或結尾）的數字。表格裡是整欄都是同一種寫法、同一個單位的數字。
- 其他數字：當成文字，要完全相同。

不彙整：估讀值，同一欄的寫法混雜，同一對象同一時間有不同的值（兩筆都留給 LLM）。
"""
import re
import statistics
import unicodedata
from decimal import Decimal

from kmp.reading import _tokens, codes, similar

LIST_MAX = 50      # 序列不超過這個筆數時，note 逐筆列出原值。和 OKF 頁一個清單的上限相同
FACTS_MAX = 2000   # 一筆彙整最多幾筆事實。平台一段最多 4,096 筆依據，一筆事實至少帶一筆上游
PLACES_MAX = 300   # 一筆彙整最多幾個（來源、頁）。平台一段的 meta 最多 64 KB
FAR = 3            # 離四分位數超過 3 倍四分位距的值另外單獨列出（Tukey 的 far out）
NEAR = 0.5         # 遮住數字後 2-gram Jaccard 不低於這個值的句子，算是同一種紀錄的不同寫法

_TIME = re.compile(
    r"(?<![\dA-Za-z.,/:-])(?:\d{4}([-/.])\d{1,2}\1\d{1,2}(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?"
    r"|(?:\d{4} ?年 ?)?\d{1,2} ?月(?: ?\d{1,2} ?日)?|\d{4} ?年|\d{2}/\d{2}(?: \d{1,2}:\d{2})?|\d{1,2}:\d{2}(?::\d{2})?)(?![\dA-Za-z/:]|[.,]\d)"
    r"|第 ?\d+ ?[次筆回輪期週周天日季年]")
_CELL = re.compile(r"([-+]?(?:\d{1,3}(?:,\d{3})+|0|[1-9]\d*)(?:\.\d+)?(?:[eE][-+]?\d+)?) ?([^\d]{0,12})")
_NUM = re.compile(r"[-+]?[\d.,]*\d(?:[eE][-+]?\d+)?")
_KEY = re.compile(r"(?=[^A-Za-z]*[A-Za-z])(?=\D*\d)[A-Za-z0-9][A-Za-z0-9_./#-]*")  # 代號：英文字母和數字都有
_MARK = re.compile(r"（(?:同上|同左)）")        # core.densify.facts 對合併儲存格的註記
_TINT = re.compile(r"(（[^（）]*底）)$")        # 同上，儲存格的底色
_UNIT = re.compile(r"[A-Za-zμµΩ°℃%‰²³·/ ]{0,12}|[^\s，。；、,;：:]{0,4}(?:/[^\s，。；、,;：:]{1,4})?")
_STOP = "，。；、,;!?！？()（）「」\0"


def _norm(s: str) -> str:
    """NFKC，但保留全形的標點：彙整的句子照原文的寫法。這些標點正規化後長度不變，所以位置和 _tokens 相同。"""
    return " ".join("".join(c if c in "，；：！？（）" else unicodedata.normalize("NFKC", c) for c in s).replace("−", "-").split())


def _time(s: str) -> dict:
    return {"kind": "id", "text": s, "skeleton": re.sub(r"\d+", "#", s).replace(" ", ""), "sort": tuple(map(int, re.findall(r"\d+", s)))}


def _sentence(item: dict) -> dict | None:
    """一句事實 → {parts, …}。parts 是文字與數字的位置依序排列。有估讀值時是 None。"""
    text = _norm(item["text"])
    if item["estimate"] or re.search(r"\d\D{0,6}(?:左右|上下)", text):
        return None
    marks = [(m.start(), m.end(), _time(m[0])) for m in _TIME.finditer(text)]
    blank = text
    for a, b, _ in marks:
        blank = blank[:a] + "\0" * (b - a) + blank[b:]
    nums = [t for t in _tokens(blank, False, False, False) if t["kind"] == "num"]
    if any(t["est"] or t["unverified"] for t in nums):
        return None
    for i, t in enumerate(nums):
        m = _NUM.match(t["text"])
        if not m:
            continue
        a, b = t["start"], t["start"] + len(m[0])
        prev = nums[i - 1]["start"] + len(nums[i - 1]["text"]) if i else 0
        name = re.split(f"[{re.escape(_STOP)}]", blank[prev:a])[-1].strip()
        after = re.match(f"[^{re.escape(_STOP)}]*", blank[b:])[0].rstrip(".")
        # ponytail: 只認「名稱、數字、單位、標點」的寫法。同一個子句有兩個數字（由 85 降到 80）時當成文字，不彙整
        if name and not re.search(r"\d", after) and _UNIT.fullmatch(after.strip()) and not after.strip().startswith(("號", "号")) and "的" not in after:
            for c in codes(name):  # 開頭的代號是對象，不是量的名稱
                name = re.sub(rf"^{re.escape(c)}\s*", "", name, flags=re.I)
            name = re.sub(r"^的|(?:[為为是]|[:：=])\s*$", "", name).strip()
            value = next(iter(t["keys"]))
            if isinstance(value, Decimal):
                marks.append((a, b, {"kind": "num", "text": m[0], "value": value, "name": name, "unit": after.strip()}))
    parts, pos = [], 0
    for a, b, slot in sorted(marks, key=lambda x: x[0]):
        parts += [text[pos:a], slot]
        pos = b
    return _record(item, parts + [text[pos:]], codes(text))


def _record(item: dict, parts: list, names: list[str]) -> dict:
    slots = [p for p in parts if isinstance(p, dict)]
    form = tuple(p.replace(" ", "") if isinstance(p, str) else p.get("skeleton", "\0") for p in parts)
    who = frozenset(names) | {(p["skeleton"], p["sort"]) if "skeleton" in p else p["text"].lower() for p in slots if p["kind"] == "id"}
    return item | {"parts": parts, "form": form, "who": who, "id": tuple(p["sort"] for p in slots if p["kind"] == "id"),
                   "nums": [p for p in slots if p["kind"] == "num"], "codes": frozenset(names)}


def _plain(texts: list[str]) -> bool:
    """一組數字的寫法一致：科學記號全有或全無，千分位全用或全不用。"""
    big = [t for t in texts if "," in t or re.match(r"[-+]?\d{4}", t)]
    return len({"e" in t.lower() for t in texts}) == 1 and len({"," in t for t in big}) <= 1


def _split(item: dict) -> tuple[str, list[tuple[str, str]]] | None:
    """「主題：表頭：值；…」→（主題, [(表頭, 值)]）。"""
    text, lead = _norm(item["text"]), _norm(item["topic"])
    body = text[len(lead) + 1:] if lead and text.startswith(lead + "：") else text
    cells = [c.partition("：") for c in body.split("；")]
    return (lead if body != text else "", [(k.strip(), _MARK.sub("", v).strip()) for k, _, v in cells]) if all(s for _, s, _ in cells) else None


def _rows(group: list[tuple[dict, str, list]]) -> list[dict]:
    """主題與表頭相同的表的列（同一張表，或它的新舊版本）。每一欄看全部的列決定是時間、鍵、量或文字。鍵在每一張表裡都不重複。"""
    kinds, n = [], len(group)
    for c in range(len(group[0][2])):
        raw = [_TINT.sub("", cells[c][1]).strip() for _, _, cells in group]
        got = [v for v in raw if v != "無"]
        nums = [_CELL.fullmatch(v) for v in got]
        if got and all(_TIME.fullmatch(v) for v in got) and len({_time(v)["skeleton"] for v in got}) == 1:
            kinds.append("time")
        elif got and all(nums) and len({m[2].strip() for m in nums}) == 1 and _plain([m[1] for m in nums]):
            kinds.append("num")
        elif len(got) == n > 1 and len({(it["table"], v) for (it, _, _), v in zip(group, got)}) == n and sum(bool(_KEY.fullmatch(v)) for v in got) > n / 2:
            kinds.append("key")
        else:
            kinds.append("text")
    out = []
    for item, lead, cells in group:
        parts, names = [f"{lead}：" if lead else ""], []
        for k, (name, value) in zip(kinds, cells):
            tint = (m := _TINT.search(value)) and m[1] or ""
            v = _TINT.sub("", value).strip()
            parts[-1] += ("；" if len(parts) > 1 or parts[0] not in ("", f"{lead}：") else "") + f"{name}："
            if v == "無" or k == "text" or (k == "key" and not _KEY.fullmatch(v)):
                parts[-1] += value
                names += codes(value)
            elif k == "num":
                m = _CELL.fullmatch(v)
                unit = m[2].strip()
                parts += [{"kind": "num", "text": m[1], "value": Decimal(m[1].replace(",", "")), "name": name, "unit": unit}, (f" {unit}" if unit else "") + tint]
            else:
                parts += [_time(v) if k == "time" else {"kind": "id", "text": v, "sort": (item["row"] or 0, v), "key": True}, tint]
        out.append(_record(item, parts, names))
    return out


def _contested(records: list[dict]) -> set[str]:
    """同一對象、同一時間、同一個量有不同的值的事實。同一個來源內，其他文字也要相同才算（一張表可以一列一個項目）。"""
    seen, bad = {}, set()
    for r in records:
        for p in r["nums"] if r["who"] else ():
            seen.setdefault((r["who"], p["name"], p["unit"]), []).append((p["value"], r["place"][0], r["form"], r["key"]))
    for same in seen.values():
        if len({v for v, *_ in same}) < 2:
            continue
        by_form, by_source = {}, {}
        for v, source, form, _ in same:
            by_form.setdefault(form, set()).add(v)
            by_source.setdefault(source, set()).add(v)
        for v, source, form, key in same:
            if len(by_form[form]) > 1 or any(s != source and vs != {v} for s, vs in by_source.items()):
                bad.add(key)
    return bad


def _show(texts: list[str]) -> str:
    return texts[0] if texts[0] == texts[-1] else f"〔{texts[0]} 至 {texts[-1]}〕"


def _write(rs: list[dict]) -> dict:
    """一個序列 → {keys, statement, note, far}。數字都照原文的寫法。"""
    body, far = [], set()
    for i, part in enumerate(rs[0]["parts"]):
        if isinstance(part, str):
            body.append(part)
            continue
        col = [r["parts"][i] for r in rs]
        if part["kind"] == "num":
            order = sorted(col, key=lambda p: p["value"])
            q1, _, q3 = statistics.quantiles([p["value"] for p in col], n=4, method="inclusive") if len(col) > 1 else (part["value"],) * 3
            far |= {r["key"] for r, p in zip(rs, col) if not q1 - FAR * (q3 - q1) <= p["value"] <= q3 + FAR * (q3 - q1)}
        else:
            order = sorted(col, key=lambda p: p["sort"])
        body.append(_show([p["text"] for p in order]))
    row = [r["row"] for r in rs if r["row"]]
    what = f"{len(rs):,} 筆同一種表格列" + (f"（表格第 {min(row)} 至 {max(row)} 列之間）" if row and len({r['table'] for r in rs}) == 1 else "") if rs[0]["table"] else f"{len(rs):,} 筆同樣寫法的紀錄"
    label = lambda r: "，".join(p["text"] for p in r["parts"] if isinstance(p, dict) and p["kind"] == "id")
    names = [p["name"] or f"第 {i + 1} 個數值" for i, p in enumerate(rs[0]["nums"])]
    units = [p["unit"] for p in rs[0]["nums"]]
    heads = "、".join(n + (f"（{u}）" if u else "") for n, u in zip(names, units))
    if len(rs) <= LIST_MAX:
        note = f"逐筆的值，依序是 {heads}。\n" + "\n".join(f"{label(r)}：" + "、".join(p["text"] for p in r["nums"]) for r in rs)
    else:
        ends = [(n, *(f(rs, key=lambda r: r["nums"][i]["value"]) for f in (min, max))) for i, n in enumerate(names)]
        note = "。".join(f"{n}：最小 {a['nums'][i]['text']}（{label(a)}），最大 {b['nums'][i]['text']}（{label(b)}）" for i, (n, a, b) in enumerate(ends)) + "。逐筆的值見本主題的依據。"
    return {"keys": [r["key"] for r in rs], "statement": f"{what}：{''.join(body).rstrip('。. ')}。〔 〕內是最小到最大。", "note": note, "far": [r["key"] for r in rs if r["key"] in far]}


def find(items: list[dict], least: int) -> dict:
    """items：[{key, text, topic, table（表格的 id，句子是空字串）, row（表格的列號或 None）, place（來源, 頁）, estimate}]，文字不重複。
    回傳 {series: [{keys, statement, note, far}], near: 沒有進入序列、但和某個序列同表或寫法相近的 key}。least 是 0 時不彙整。"""
    none = {"series": [], "near": set()}
    if not least or len(items) < least:
        return none
    tables, records = {}, []
    for it in items:
        if it["table"] and not it["estimate"] and (got := _split(it)):
            tables.setdefault((got[0], tuple(k for k, _ in got[1])), []).append((it, *got))
        elif not it["table"] and (r := _sentence(it)):
            records.append(r)
    for family, g in tables.items():
        records += [r | {"family": family} for r in _rows(g)]
    bad, groups = _contested(records), {}
    for r in records:
        if r["key"] not in bad and r["nums"] and r["id"]:
            groups.setdefault((bool(r["table"]), r["form"]), []).append(r)
    series, used, forms = [], set(), []
    for (_, form), rs in sorted(groups.items(), key=lambda g: (g[0][0], "\1".join(g[0][1]))):
        if len(rs) < least or not all(_plain([r["nums"][i]["text"] for r in rs]) for i in range(len(rs[0]["nums"]))):
            continue
        rs.sort(key=lambda r: (r["place"][0] if r["table"] else "", r["place"][1] if r["table"] else 0, r["id"], r["key"]))
        seg, places = [], set()
        for r in rs:
            if len(seg) == FACTS_MAX or len(places | {r["place"]}) > PLACES_MAX:
                series.append(_write(seg))
                seg, places = [], set()
            seg.append(r)
            places.add(r["place"])
        series.append(_write(seg))
        used |= {r["key"] for r in rs}
        forms.append(("".join(form), rs[0]["codes"], {x for r in rs if r["table"] for x in (r["table"], r["family"])}))
    near = set()
    if series:
        shape, family = {r["key"]: "".join(r["form"]) for r in records}, {r["key"]: r.get("family") for r in records}
        same_table = {t for _, _, ts in forms for t in ts}
        for it in items:
            if it["key"] in used:
                continue
            text = shape.get(it["key"]) or re.sub(r"\d+(?:[.,]\d+)*", "#", _norm(it["text"]))
            names = set(codes(_norm(it["text"])))
            if it["table"] in same_table or family.get(it["key"]) in same_table or any(not ts and names >= cs and similar(text, f) >= NEAR for f, cs, ts in forms):
                near.add(it["key"])
    return {"series": series, "near": near}
