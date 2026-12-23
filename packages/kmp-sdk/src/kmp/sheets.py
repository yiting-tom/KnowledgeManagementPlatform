"""資料清單的共用規則（general-pipeline-formats design 5）。Extract、Densify、Compose 共用（plugin 之間不能互相 import）。只用標準函式庫。

- `parse`：csv 的一格字串 → 數字、日期、布林或原字串。
- `judge`：一張表（二維陣列）是資料清單（list）或報表（report），design 5.4 的規則 4、5。
- `cells`：表格 node 的 payload →（表頭, 資料列）。
- `listing`：一張清單 → 表名、每欄的 rdb 欄名與型別與值、統計。Densify 的表說明與 Compose 的 rdb、表卡都由它算，所以三者一致。
- `describe`：表說明（事實的文字）。`card`：表卡（Markdown）。`preview`：頁單元裡清單的可讀文字只留前段。

隱私：表說明與表卡帶樣本列與最常見的值，資料的內容會進入檢索的文字。sample_rows、top_values 設成 0 時不帶（design 5.1）。
"""
import datetime
import hashlib
import json
import re
import unicodedata
from collections import Counter
from decimal import Decimal

from kmp import okf, tables
from kmp.compose import column_names

FIXED = ("source", "page", "row")  # rdb 每列都有的欄：來源版本、頁（sheet 的序號）、原檔的列號
PART = "sheets"                    # rdb 部件的名稱（<project>/okf-knowledge 的契約）
NULL_WORDS = tables.NULL_WORDS
TOTAL_WORDS = ("小計", "合計", "總計", "Total", "Subtotal")
LIST_MIN_ROWS, SAME, BAND_MAX, EDGE = 20, 0.9, 4, 2  # design 5.4：資料列下限、同型比例、表頭帶最多幾列、邊緣可空表頭的欄數
CATEGORY_MAX = 10  # 不同值不超過這個數的欄是類別欄：列出最常見的值（design 5.1）
CLIP = 60          # 表說明中一個值最多幾個字
PREVIEW = 3000     # 頁單元裡清單的可讀文字最多幾個字。全部的列在 rdb

_NUM = re.compile(r"[+-]?(?:(?:\d{1,3}(?:,\d{3})+|0|[1-9]\d*)(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?")
_DATE = re.compile(r"(\d{4})([-/.])(\d{1,2})\2(\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?")
_TIME = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2}))?")
_RANGE = re.compile(r"([A-Z]+)(\d+):([A-Z]+)(\d+)")


def parse(s: str):
    """csv 的一格 → int、float、bool、date、datetime、time，或原字串。空白回傳 None。前後空白不算。

    - 以 0 開頭的整數（00123，料號、郵遞區號）、千分位不規則的數字（12,34）、不存在的日期是文字。
    - 百分比寫成小數：95.2% → 0.952。超出 float 範圍的數字是文字。
    """
    t = s.strip()
    if not t:
        return None
    if t.casefold() in ("true", "false"):
        return t.casefold() == "true"
    body = t[:-1].rstrip() if t.endswith("%") else t
    if _NUM.fullmatch(body):
        plain = body.replace(",", "")
        if body is not t:
            return float(Decimal(plain) / 100)
        if re.fullmatch(r"[+-]?\d+", plain):
            return int(plain)
        v = float(plain)
        return v if v not in (float("inf"), float("-inf")) else t
    try:
        if m := _DATE.fullmatch(t):
            y, mo, d = int(m[1]), int(m[3]), int(m[4])
            return datetime.date(y, mo, d) if m[5] is None else datetime.datetime(y, mo, d, int(m[5]), int(m[6]), int(m[7] or 0))
        if m := _TIME.fullmatch(t):
            return datetime.time(int(m[1]), int(m[2]), int(m[3] or 0))
    except ValueError:
        return t  # 2026-02-30：不是日期
    return t


def kind(v, null_words=NULL_WORDS, raw: bool = False) -> str | None:
    """判斷用的型別：number、date、bool、text。空值與空值字樣是 None。raw：字串一律是文字（表頭帶用）。"""
    if isinstance(v, str):
        if not v.strip() or (not raw and v.strip().casefold() in null_words):
            return None
        if raw:
            return "text"
        v = parse(v)
    if v is None:
        return None
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, (int, float)):
        return "number"
    return "date" if isinstance(v, (datetime.date, datetime.time, datetime.timedelta)) else "text"


def _band(rows: list[list], null_words) -> int:
    """表頭帶的列數（design 4.6）：從頂端起連續都是文字的列，下一列開始有數字或日期，最多 4 列。找不到時是 1 列。
    第二列起含空值字樣（N/A、-）的列是資料，不是表頭：開頭幾列的數字欄剛好都是 N/A 時，表頭帶不會延伸到資料裡。"""
    nulls = [any(isinstance(v, str) and v.strip() and v.strip().casefold() in null_words for v in r) for r in rows]
    for k in range(1, min(BAND_MAX, len(rows) - 1, next((i for i in range(1, len(rows)) if nulls[i]), len(rows))) + 1):
        if all(kind(v, raw=True) in ("text", None) for r in rows[:k] for v in r) and \
                any(kind(v, null_words) in ("number", "date") for v in rows[k]):
            return k
    return 1


def judge(rows: list[list], *, head: int | None = None, merged: bool = False, formulas: list[list] = (), null_words=NULL_WORDS,
          total_words=TOTAL_WORDS, min_rows: int = LIST_MIN_ROWS) -> tuple[str, int, list[str]]:
    """一張表是資料清單或報表（design 5.4 的規則 4、5）。規則 1 到 3（layout_overrides、csv、Excel 的 Table 物件）由呼叫者先判斷。

    rows：表頭帶加資料列。值可以是 openpyxl 讀出的型別，也可以是 csv 的字串。head：已知的表頭列數，沒有時以表頭帶規則判斷。
    merged：資料區有合併的 cell。formulas：與 rows 同形的 formula 字串（沒有時是 None）。
    回傳（list 或 report, 表頭列數, 不成立的條件）。
    """
    width = max(map(len, rows), default=0)
    rows = [list(r) + [None] * (width - len(r)) for r in rows]
    h = head if head is not None else _band(rows, null_words)
    data = rows[h:]
    words = [re.compile(rf"(?i)\b{re.escape(w)}\b" if w.isascii() else re.escape(w)) for w in total_words]
    total = next((i for i, r in enumerate(data) if any(isinstance(v, str) and any(w.search(v) for w in words) for v in r)), None)
    # ponytail: 有 SUM、SUBTOTAL 就算總計列，不檢查它是否指向同欄上方。誤判時用 layout_overrides
    if total is not None or any(re.match(r"=\s*(SUM|SUBTOTAL)\s*\(", f or "", re.I) for r in formulas[h:] for f in r):
        return "report", h, [f"有總計列（第 {h + total + 1} 列）" if total is not None else "有 SUM、SUBTOTAL 的 formula"]
    fails = [f"表頭 {h} 列"] if h != 1 else []
    if len(data) < min_rows:
        fails.append(f"資料 {len(data)} 列，少於 {min_rows} 列")
    if merged:
        fails.append("資料區有合併的 cell")
    for c in range(width):
        ks = [k for r in data if (k := kind(r[c], null_words))]
        if ks and (n := Counter(ks).most_common(1)[0][1]) / len(ks) < SAME:
            fails.append(f"第 {c + 1} 欄同型 {n / len(ks):.0%}")
    top = rows[h - 1] if h else [None] * width
    fails += [f"第 {c + 1} 欄是空表頭" for c in range(EDGE, width - EDGE) if kind(top[c], raw=True) is None][:1]
    return ("list" if not fails else "report"), h, fails


def cells(p: dict, typed: bool = False) -> tuple[list[str], list[list]]:
    """表格 node 的 payload →（表頭, 資料列）。值是 cell 的原文（不合併空白），沒有 cell 的格是空字串。
    typed：帶原始的值的 cell（xlsx）寫成 {"text", "value"}（日期另帶 "date": true），型別來自 cell，不由字串猜。可以寫成 JSON。"""
    grid, head = tables.layout(p["cells"]), p["header_rows"]
    item = lambda d: {k: d[k] for k in ("text", "value", "date") if k in d} if typed and "value" in d else d["text"]
    return ([tables.header(grid, head, c) for c in range(p["cols"])],
            [[item(grid[r, c]) if (r, c) in grid else "" for c in range(p["cols"])] for r in range(head, p["rows"])])


def value(v):
    """cells() 的一格 → 值。xlsx 的格取原始的值（日期轉回 date），csv 的字串由 parse 判斷。"""
    if isinstance(v, dict):
        return parse(v["value"]) if v.get("date") and v["value"] is not None else v["value"]
    return parse(v) if isinstance(v, str) else v


def letter(n: int) -> str:
    """第 n 欄（從 1 起算）的欄名：1 → A，27 → AA。"""
    return (letter((n - 1) // 26) if n > 26 else "") + chr(65 + (n - 1) % 26)


def table_name(source: str, sheet: str, range_: str) -> str:
    """rdb 的表名：sheet 名稱的英數字加上（來源版本、sheet、範圍）的雜湊。同一個 project 的不同檔、同一檔的不同表都不同名。
    符合 kmp.types.IDENT。同一個來源版本重跑時不變。"""
    # ponytail: 雜湊取 10 碼（40 位元）。一個 project 有上百萬張表時才可能撞名，那時改成加序號並檢查重複
    slug = "_".join(re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKC", sheet).lower()))[:20].rstrip("_")
    base = slug if slug[:1].isalpha() else "t" + (f"_{slug}" if slug else "")
    return f"{base}_{hashlib.sha1(chr(31).join((source, sheet, range_)).encode()).hexdigest()[:10]}"


def _blank(row) -> bool:
    return all(not _shown(v).strip() for v in row)


def _shown(v) -> str:
    """一格的原文：xlsx 的格是顯示的寫法，csv 是原字串。"""
    return v["text"] if isinstance(v, dict) else v if isinstance(v, str) else tables.show(v)


def listing(headers: list[str], rows: list[list], *, source: str, sheet: str, range_: str, total: int | None = None,
            null_words=NULL_WORDS, hidden_rows=None) -> dict:
    """一張清單 → {name, sheet, range, total, records: [(原檔的列號, [值])], columns: [欄], hidden}。空白列不在 records。

    rows 是表格的全部資料列（含空白列），最後一列是範圍的最後一列。值是 csv 的字串或 cells(typed=True) 的格。
    hidden_rows：表內隱藏的列（從範圍的第一列起算，從 0 起），只在 hidden: include 時給。回傳的 hidden 是原檔的列號集合，沒有給時是 None。
    每欄：label（原表頭，空的是「第 N 欄」）、name（rdb 欄名）、
    type（rdb 型別）、kind（數字、日期、文字、布林）、values（rdb 的值，與 records 同序）、shown（原文）、nonnull、distinct、
    min、max（原文）、top（[(原文, 次數)]，類別欄才有）、formats（顯示的寫法）、notes（column_as_text）。
    """
    m = _RANGE.fullmatch(range_)
    first = int(m[4]) - len(rows) + 1
    records = [(first + i, r) for i, r in enumerate(rows) if not _blank(r)]
    names, columns = column_names(headers, FIXED + ("row_hidden",)), []
    for c, head in enumerate(headers):
        raw = [r[c] if c < len(r) else None for _, r in records]
        parsed = [value(v) for v in raw]
        notes = []
        values, typ = tables.column(parsed, null_words, notes)
        dated = typ == "text" and any(v is not None for v in values) and \
            all(isinstance(p, (datetime.date, datetime.time)) for p, v in zip(parsed, values) if v is not None)
        if typ == "text" and not dated:  # 型別混雜、寫成文字的欄存原文，不存 show() 的寫法（1,234 不變成 1234）。日期欄存 ISO 8601
            values = [None if v is None else _shown(raw[i]) if isinstance(raw[i], (str, dict)) else v for i, v in enumerate(values)]
        keep = [(v, _shown(raw[i]).strip()) for i, v in enumerate(values) if v is not None]
        col = {"label": (head or f"第 {c + 1} 欄")[:256], "name": names[c], "type": typ or "text", "values": values,
               "shown": [_shown(v) if v is not None else "" for v in raw],
               "kind": "日期" if dated else {"bigint": "數字", "double precision": "數字", "boolean": "布林"}.get(typ, "文字"),
               "nonnull": len(keep), "distinct": len({v for v, _ in keep}), "notes": notes,
               "formats": [f for f, hit in (("百分比", lambda s: s.endswith("%")), ("千分位", lambda s: "," in s))
                           if typ in ("bigint", "double precision") and any(hit(s) for _, s in keep)]}
        if keep and (col["kind"] in ("數字", "日期")):
            col["min"], col["max"] = min(keep)[1], max(keep)[1]
        if keep and col["distinct"] <= CATEGORY_MAX and col["distinct"] < len(keep):
            col["top"] = Counter(s for _, s in keep).most_common(3)
        columns.append(col)
    return {"name": table_name(source, sheet, range_), "sheet": sheet, "range": range_, "total": total, "records": records,
            "columns": columns, "first_col": m[1], "last_col": m[3],
            "hidden": None if hidden_rows is None else {int(m[2]) + j for j in hidden_rows}}


def _clip(v: str) -> str:
    v = " ".join(str(v).split())
    return v if len(v) <= CLIP else v[:CLIP] + "…"


def _size(t: dict) -> str:
    n = len(t["records"])
    return f"{n:,} 列" + (f"。只讀前 {n:,} 列，原有 {t['total']:,} 列。select 的計數與加總只涵蓋前 {n:,} 列" if t["total"] else "")


def _stats(col: dict, top_values: int) -> list[str]:
    out = [f"非空 {col['nonnull']:,}", f"相異 {col['distinct']:,}"]
    if "min" in col:
        out.append(f"最小 {_clip(col['min'])}，最大 {_clip(col['max'])}")
    if top_values and col.get("top"):
        out.append("最常見 " + "、".join(f"{_clip(v)}（{k:,} 次）" for v, k in col["top"][:top_values]))
    out += [f"顯示為{f}" for f in col["formats"]]
    return out


def describe(t: dict, sample_rows: int = 3, top_values: int = 3) -> str:
    """表說明（core.densify.facts 的 origin: program 事實）。數字都是程式算的，值寫原文，所以 Synthesize 引用時能通過 kmp.reading 的核對。"""
    lines = [f"資料清單：表 {t['name']}（sheet「{t['sheet']}」，範圍 {t['range']}），{_size(t)}。資料列存在 rdb 部件 {PART}，以 select 查詢。",
             "欄位："]
    lines += [f"- {_clip(c['label'])}（rdb 欄名 {c['name']}，{c['kind']}）：{'；'.join(_stats(c, top_values))}" for c in t["columns"]]
    if sample_rows and t["records"]:
        lines.append(f"樣本（前 {min(sample_rows, len(t['records']))} 列）：")
        lines += [f"- 第 {n} 列：" + "；".join(f"{_clip(c['label'])}：{_clip(c['shown'][i]) or '（空白）'}" for c in t["columns"])
                  for i, (n, _) in enumerate(t["records"][:sample_rows])]
    return "\n".join(lines)


def card(t: dict, sample_rows: int = 3, top_values: int = 3) -> str:
    """表卡（Markdown）：表說明、樣本列、select 的範例。不列全部的列。來源的值以 okf.text 跳脫，不會切開表格或變成連結。"""
    md = lambda v: okf.text(_clip(v)) if str(v).strip() else " "
    cols = t["columns"]
    out = [f"# 表 {t['name']}", "",
           f"資料清單，sheet「{okf.text(t['sheet'])}」，範圍 {t['range']}，{_size(t)}。",
           f"資料列存在這份成品的 rdb 部件 `{PART}`。以 MCP 的 `select` 查詢，固定欄 `source`、`page`、`row` 指回來源、sheet 與原檔的列。",
           "", "## 欄位", "", "| 原表頭 | rdb 欄名 | 型別 | 說明 |", "|---|---|---|---|"]
    out += [f"| {md(c['label'])} | `{c['name']}` | {c['kind']}（{c['type']}） | {okf.text('；'.join(_stats(c, top_values)))} |" for c in cols]
    if sample_rows and t["records"]:
        out += ["", f"## 樣本（前 {min(sample_rows, len(t['records']))} 列）", "",
                "| 列 | " + " | ".join(md(c["label"]) for c in cols) + " |", "|---|" + "---|" * len(cols)]
        out += [f"| {n} | " + " | ".join(md(c["shown"][i]) for c in cols) + " |" for i, (n, _) in enumerate(t["records"][:sample_rows])]
    shown = ["row", *(c["name"] for c in cols[:4])]
    example = [{"table": t["name"], "columns": shown, "order_by": [["row", "asc"]], "limit": 20}]
    if num := next((c for c in cols if c["type"] in ("bigint", "double precision")), None):
        group = next((c for c in cols if c.get("top") and c is not num), None)
        example.append({"table": t["name"], "aggregate": [{"fn": "count", "as": "n"}, {"fn": "avg", "column": num["name"], "as": "average"}]}
                       | ({"group_by": [group["name"]]} if group else {}))
    out += ["", "## select 的範例", "", okf.fence("\n".join(json.dumps(e, ensure_ascii=False) for e in example))]
    if t["total"]:
        out += ["", f"注意：select 的計數與加總只涵蓋前 {len(t['records']):,} 列。原檔有 {t['total']:,} 列。"]
    return "\n".join(out) + "\n"


def preview(p: dict, budget: int = PREVIEW) -> str:
    """頁單元裡一張清單的可讀文字：只留前段，尾端說明全部的列在 rdb。逐列的文字不進檢索的段落（段落有大小上限）。"""
    text = p["text"]
    if len(text) <= budget:
        return text
    n = p.get("total_rows") or p["rows"] - p["header_rows"]
    return text[:max(text.rfind("\n", 0, budget), 0)] + f"\n〔資料清單共 {n:,} 列，這裡只列前段。全部的列在 rdb 部件 {PART}，以 select 查詢〕"
