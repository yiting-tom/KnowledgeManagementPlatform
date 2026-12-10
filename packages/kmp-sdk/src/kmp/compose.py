"""Compose plugin 共用的規則，給各 Compose 共用（plugin 之間不能互相 import）。只用標準函式庫。

- 頁單元的出處與文件：`where`、`documents`。
- 代號形狀的實體：`entities`（規則見 CODE）、`mentions`（每個實體出現在哪些行）。
- 表格：`tables` 取 Densify 頁單元帶的結構化表格；`column_names` 把原表頭轉成表格部件可用的安全欄名。
"""
import hashlib
import re
import unicodedata

# 代號：以連字號分段、整串同時含大寫字母與數字（EX-07、LT-24107、8D-2026-0412）；日期 2026-11-20 沒有字母，不算
CODE = re.compile(r"(?<![A-Za-z0-9_-])(?=[A-Z0-9-]*[A-Z])(?=[A-Z0-9-]*[0-9])[A-Z0-9]+(?:-[A-Z0-9]+)+(?![A-Za-z0-9_-])")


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


def mentions(pages: list[dict], kinds: dict, terms: dict) -> dict[str, dict]:
    """{實體鍵: {kind, code, lines: [(頁單元, 那一行)], related: {同一行出現的其他實體鍵}}}，依鍵排序。"""
    out = {}
    for r in pages:
        for line in (l.strip() for l in r["payload"]["text"].splitlines()):
            ents = entities(line, kinds, terms)
            for key, kind, code in ents:
                e = out.setdefault(key, {"kind": kind, "code": code, "lines": [], "related": set()})
                e["lines"].append((r, line))
                e["related"] |= {k for k, _, _ in ents if k != key}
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
    taken, out = {"rid", *reserved}, []
    for n, head in enumerate(headers):
        text = unicodedata.normalize("NFKC", head or "").strip()
        base = "_".join(re.findall(r"[a-z0-9]+", text.lower()))[:32].rstrip("_")
        if re.search(r"[^\x00-\x7f]", text):  # 有字被丟掉：加雜湊，免得不同的表頭變成同一個名字
            base = f"{base or 'h'}_{hashlib.sha1(text.encode()).hexdigest()[:6]}"
        base = base or f"col_{n + 1}"
        base = base if base[0].isalpha() else f"c_{base}"
        name, k = base, 2
        while name in taken:
            name, k = f"{base}_{k}", k + 1
        taken.add(name)
        out.append(name)
    return out
