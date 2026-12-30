"""Compose plugin 共用的規則，給各 Compose 共用（plugin 之間不能互相 import）。只用標準函式庫。

- 頁單元的出處與文件：`where`、`documents`。
- 代號形狀的實體：`entities`（規則見 CODE）、`mentions`（每個實體出現在哪些行）。
- 表格：`tables` 取 Densify 頁單元帶的結構化表格；`column_names` 把原表頭轉成表格部件可用的安全欄名。
  `row_line` 把一列寫成和頁文字相同的一行；`cell_text`、`md_cell` 把一格寫成文字、Markdown 表格的一格。
- 輸出大小：`listing` 把清單接成一段文字，太長時只取前段並寫明。
"""
import hashlib
import json
import re
import unicodedata
from itertools import zip_longest

# 代號：以連字號分段、整串同時含大寫字母與數字（EX-07、LT-24107、8D-2026-0412）；日期 2026-11-20 沒有字母，不算
CODE = re.compile(r"(?<![A-Za-z0-9_-])(?=[A-Z0-9-]*[A-Z])(?=[A-Z0-9-]*[0-9])[A-Z0-9]+(?:-[A-Z0-9]+)+(?![A-Za-z0-9_-])")


PAIR_MAX = 50  # 表格的一列最多取幾個實體建關係，依鍵排序取前面的 [D276]
LINE_MAX = 1000  # 表格的一列寫成一行時最多幾個字
SECTION_BYTES = 30000  # 檔案的一節或檢索段落的一份清單最多幾個位元組。檢索索引一筆的 meta 上限是 65,536


def where(r: dict) -> tuple[str, int]:
    """（來源版本 id, 頁）。"""
    loc = r["lineage"]["locators"][0]
    return loc["source"], loc["page"]


def documents(pages: list[dict]) -> tuple[list[dict], dict[str, list[dict]], dict[str, str]]:
    """（依來源、頁序排好的頁單元, {來源: [頁單元]}, {來源: 標題}）。標題取第一頁第一個非空行；Compose 看不到來源檔名。"""
    pages = sorted(pages, key=where)
    docs: dict[str, list[dict]] = {}
    for r in pages:
        docs.setdefault(where(r)[0], []).append(r)
    title = {src: next((l.strip() for r in rs for l in r["payload"]["text"].splitlines() if l.strip()), src) for src, rs in docs.items()}
    return pages, docs, title


def entities(line: str, kinds: dict, terms: dict) -> list[tuple[str, str, str]]:
    """一行文字裡的實體 [(鍵 <種類>:<代號>, 種類, 代號)]。種類由代號的第一段查 kinds，查不到為 code；terms 的詞不分大小寫。"""
    found = {(f"{kinds.get(c.split('-')[0], 'code')}:{c}", kinds.get(c.split("-")[0], "code"), c) for c in CODE.findall(line)}
    found |= {(f"{k}:{t}", k, t) for t, k in terms.items() if t.lower() in line.lower()}
    return sorted(found)


def cell_text(v) -> str:
    """表格的一格 → 文字。空值是空字串。"""
    return "" if v is None else str(v)


def md_cell(v) -> str:
    """表格的一格 → Markdown 表格的一格：換行換成空白，跳脫 |。"""
    return _one_line(cell_text(v)).replace("|", "\\|")


def _one_line(s: str) -> str:
    return re.sub(r"\s*[\r\n]+\s*", " ", s)


def row_line(headers: list, values: list) -> str:
    """表格的一列 → 「表頭: 值 | 表頭: 值」，和頁文字裡的列相同 [D276]。"""
    return " | ".join(f"{h}: {cell_text(v)}" if h else cell_text(v) for h, v in zip_longest(headers, values))


def listing(items: list[str], sep: str, rest: str, limit: float = SECTION_BYTES) -> tuple[str, bool]:
    """（以 sep 接成的文字, 有沒有截斷）。項目寫成 JSON 的總大小超過 limit 位元組時，只取前面的，並寫明其餘的在哪裡（rest）。"""
    size = 0
    for n, item in enumerate(items):
        size += len(json.dumps(item, ensure_ascii=False).encode())
        if size > limit:
            return sep.join(items[:n]) + ("" if sep == "、" else "\n\n") + f"（太長，這裡只列前面的。{rest}）", True
    return sep.join(items), False


def mentions(pages: list[dict], kinds: dict, terms: dict, rows: bool = False) -> dict[str, dict]:
    """{實體鍵: {kind, code, lines: [(頁單元, 那一行)], related: {同一行出現的其他實體鍵}}}，依鍵排序。

    rows：也從表格的列（tables）找 [D286]。整列算一行，表頭裡的實體也算，和頁文字裡的列相同。每個實體多兩個欄位：
    - rows：lines 裡來自 tables 的 {(頁單元 id, 那一行)}。這種行最多 LINE_MAX 個字，換行換成空白。
    - cut：它所在的列超過 PAIR_MAX 個實體，related 只算前 PAIR_MAX 個。
    同一頁的文字已經有這一列的全部實體與關係時，不再算一次。不比對文字，因為頁文字的列可能多了底色的註記。
    """
    out = {}
    for r in pages:
        near: dict[str, set] = {}  # 這一頁的文字：實體鍵 → 同一行的實體鍵
        for line in (l.strip() for l in r["payload"]["text"].splitlines()):
            ents = entities(line, kinds, terms)
            for key, kind, code in ents:
                e = out.setdefault(key, {"kind": kind, "code": code, "lines": [], "related": set()})
                e["lines"].append((r, line))
                e["related"] |= {k for k, _, _ in ents if k != key}
                near.setdefault(key, set()).update(k for k, _, _ in ents)
        for line in (row_line(t["headers"], v) for t in tables(r) for v in t["rows"]) if rows else ():
            ents = entities(line, kinds, terms)
            keys = {k for k, _, _ in ents}
            if all(keys <= near.get(k, set()) for k in keys):
                continue
            line = _one_line(line).strip()
            line = line if len(line) <= LINE_MAX else line[:LINE_MAX - 1] + "…"
            pairs = {k for k, _, _ in ents[:PAIR_MAX]}
            for key, kind, code in ents:
                e = out.setdefault(key, {"kind": kind, "code": code, "lines": [], "related": set()})
                e["lines"].append((r, line))
                e.setdefault("rows", set()).add((r["id"], line))
                e["related"] |= pairs - {key} if key in pairs else set()
                e["cut"] = e.get("cut", False) or len(ents) > PAIR_MAX
    if rows:
        for e in out.values():
            e.setdefault("rows", set())
            e.setdefault("cut", False)
    return dict(sorted(out.items()))


def tables(r: dict) -> list[dict]:
    """頁單元帶的結構化表格（core.densify.basic 0.5 起）：[{node, headers, rows}]；舊的頁單元沒有，回傳空清單。"""
    return r["payload"].get("tables", [])


def column_names(headers: list[str], reserved=()) -> list[str]:
    """原表頭 → 安全欄名（符合 kmp.types.IDENT），與 headers 同序。決定性：同樣的輸入永遠得到同樣的輸出。

    - 先做 NFKC，取英數字小寫、以 _ 相連：「Leak rate (mTorr/10 min)」→ leak_rate_mtorr_10_min。
    - 含英數以外的字（中文等）時，加上原表頭雜湊的前 6 碼：「良率」→ h_<雜湊>，「CD 量測」→ cd_<雜湊>。
    - 空表頭為 col_<第幾欄>。不是字母開頭時加 c_。
    - 與前面的欄名、reserved 或 rid 重複時，依序加 _2、_3…。
    """
    taken, out, last = {"rid", *reserved}, [], {}  # last：這個名字用到的序號，重複上千次時不必從 2 找起
    for n, head in enumerate(headers):
        text = unicodedata.normalize("NFKC", head or "").strip()
        base = "_".join(re.findall(r"[a-z0-9]+", text.lower()))[:32].rstrip("_")
        if re.search(r"[^\x00-\x7f]", text):  # 有字被丟掉：加雜湊，免得不同的表頭變成同一個名字
            base = f"{base or 'h'}_{hashlib.sha1(text.encode()).hexdigest()[:6]}"
        base = base or f"col_{n + 1}"
        base = base if base[0].isalpha() else f"c_{base}"
        name, k = base, last.get(base, 2)
        while name in taken:
            name, k = f"{base}_{k}", k + 1
        last[base] = k
        taken.add(name)
        out.append(name)
    return out
