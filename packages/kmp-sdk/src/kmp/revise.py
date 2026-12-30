"""人改過的 payload：重算同一筆紀錄裡重複的內容，並拒絕互相矛盾的值 [D288]。只用標準函式庫。

表格一格的值同時在 `cells[].text`、`cells[].value` 與 payload 的 `text`。人通常只改 `cells[].text`，其他兩處由這裡重算。
規則：先確認能從原本的紀錄算出原本的值，才用同一個算法算新的值。算不出來、或有兩種可能時，丟出 ValueError 並說明怎麼改。
"""
import datetime
import re
from decimal import Decimal

from kmp import sheets, tables

_NUM = re.compile(r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)?(?:\.\d+)?(?<=\d)(?:[eE][+-]?\d+)?")
_ISO = re.compile(r"（(\d{4}-\d{2}-\d{2}(?:T[\d:]+)?|\d{2}:\d{2}:\d{2})）$")  # kmp.tables.display 加在日期後面的 ISO 8601
_DATES = (datetime.date, datetime.time)


def revise(type_: str, olds: list[dict], new: dict) -> dict:
    """回傳可以存的 payload。new 要先通過該 type 的 schema。olds：人可能看著改的 payload，原始的在前，現在生效的在後。補上的內容沒有 olds。"""
    fix = {"core/node.table@0": _table, "core/node.ocr@0": _ocr, "core/node.chart@0": _chart, "core/node.text@0": _respan}.get(type_)
    return fix(olds, new) if fix else new


def _pick(olds: list[dict], new: dict, key: str, made, what: str):
    """重複的內容（key）最後的值。made：由其他欄位算出的值。new 帶的是舊的值或算出的值時用 made，其他的值是矛盾。"""
    if new[key] != made and new[key] not in [o[key] for o in olds]:
        raise ValueError(f"{key} 和 {what} 的內容不一致。請只改 {what}，平台會重算 {key}")
    return made


# ---- 文字 ----

def spans(old: str, new: str, marks: list[dict]) -> list[dict]:
    """文字改了之後，標記（上標、連結等）的新位置。改動的那一段和標記只有部分重疊時，丟出 ValueError。"""
    n = min(len(old), len(new))
    head = next((i for i in range(n) if old[i] != new[i]), n)
    tail = next((i for i in range(n - head) if old[-1 - i] != new[-1 - i]), n - head)
    end, shift, out = len(old) - tail, len(new) - len(old), []
    for m in marks:
        a, b = m["start"], m["end"]
        if a <= head and b >= end and (end > head or a < head < b):  # 改動在標記裡面：標記跟著變長或變短
            b += shift
        elif a >= end:
            a, b = a + shift, b + shift
        elif b > head:
            a = b
        if a >= b:
            raise ValueError(f"文字的改動和標記（{'、'.join(m['marks'])}，第 {m['start']} 到 {m['end']} 字）重疊，算不出新的位置。請同時改 spans")
        out.append(m | {"start": a, "end": b})
    return out


def _respan(olds: list[dict], new: dict) -> dict:
    """new（一段文字或一格）的 spans：文字改了而 spans 沒有改時，重算位置。"""
    if not new.get("spans"):
        return new
    if not any(o["text"] == new["text"] for o in olds) and (old := next((o for o in reversed(olds) if o.get("spans") == new["spans"]), None)):
        new = new | {"spans": spans(old["text"], new["text"], new["spans"])}
    if any(not 0 <= s["start"] < s["end"] <= len(new["text"]) for s in new["spans"]):
        raise ValueError("spans 的位置超出文字的範圍")
    return new


# ---- OCR 與圖表 ----

def _ocr(olds, new):
    """OCR：text 是各行接起來的字。只改 text、行數不變時，把每一行寫回 lines。"""
    joined = lambda p: "\n".join(line["text"] for line in p["lines"])
    if any(o["lines"] == new["lines"] and o["text"] == new["text"] for o in olds):
        return new
    if olds and joined(olds[0]) != olds[0]["text"]:
        raise ValueError("這筆 OCR 的 text 不是由 lines 接起來的，平台無法重算。請退回這一筆，再補上一筆正確的")
    if any(o["lines"] == new["lines"] for o in olds) and new["text"] not in [o["text"] for o in olds]:
        rows = new["text"].split("\n")
        if len(rows) != len(new["lines"]):
            raise ValueError("text 的行數和 lines 不同，算不出每一行的位置。請改 lines，平台會重算 text")
        return new | {"lines": [line | {"text": t} for line, t in zip(new["lines"], rows)]}
    return new | {"text": _pick(olds, new, "text", joined(new), "lines")}


def _chart(olds, new):
    """圖表：text 由標題、座標軸與 series 寫成。寫法不是平台的（例如帶數字格式的 Excel 圖表）時，不能改這些欄位。"""
    parts = lambda p: {k: p.get(k) for k in ("text", "title", "axes", "series")}
    if any(parts(o) == parts(new) for o in olds) or (not new.get("series") and all(not o.get("series") for o in olds)):
        return new
    if olds and tables.chart_text(olds[0]) != olds[0]["text"]:
        raise ValueError("這張圖表的 text 帶有原檔的數字格式，平台無法重算。請退回這一筆，再補上一筆正確的")
    return new | {"text": _pick(olds, new, "text", tables.chart_text(new), "title、axes、series")}


# ---- 表格 ----

def _table(olds, new):
    raw = olds[0] if olds else None
    at = [{(c["row"], c["col"]): c for c in o["cells"]} for o in olds]
    places = [(c["row"], c["col"]) for c in new["cells"]]
    if len(set(places)) < len(places) or any(r >= new["rows"] or c >= new["cols"] for r, c in places):
        raise ValueError("cells 有重複的位置，或超出 rows、cols")
    if raw and "layout" in raw and (raw["rows"], raw["cols"]) != (new["rows"], new["cols"]):
        raise ValueError("試算表的表不能增減列與欄：每一列對應原檔的列號。漏讀的列請另外補上一筆")
    typed = any("value" in c for p in (*olds, new) for c in p["cells"])
    if raw and typed and not any("value" in c for c in raw["cells"]):
        raise ValueError("這張表的 cells 沒有 value 欄位，請只改 text")
    column = {}  # 欄 -> 資料列裡其他值的種類，判斷文字或數字用
    for c in (raw or new)["cells"]:
        if c["row"] >= (raw or new)["header_rows"] and (k := _kind(c)):
            column.setdefault(c["col"], {}).setdefault(k, set()).add(c["row"])
    cells = []
    for c in new["cells"]:
        was = [g[c["row"], c["col"]] for g in at if (c["row"], c["col"]) in g]
        same = lambda o, *keys: all(o.get(k) == c.get(k) and type(o.get(k)) is type(c.get(k)) for k in keys)
        where = f"第 {c['row'] + 1} 列第 {c['col'] + 1} 欄"
        try:
            c = _respan(was, c)
            if not any(same(o, "text", "value", "date") for o in was):
                prior = next((o for o in reversed(was) if o["text"] == c["text"]), None)
                if not prior:
                    c = {k: v for k, v in c.items() if k != "formula"}  # 人寫的值不是公式算出來的
                if "value" in c and not any(same(o, "value", "date") for o in was):
                    if not _agree(c["text"], c["value"], c.get("date", False)):
                        raise ValueError(f"text「{c['text']}」和 value「{c['value']}」不一致")
                elif typed:
                    others = {k for k, rows in column.get(c["col"], {}).items() if rows - {c["row"]}} if c["row"] >= new["header_rows"] else {"text"}
                    value, date = (prior["value"], prior.get("date")) if prior else _value(was[-1] if was else {}, c["text"], others)
                    c = {k: v for k, v in c.items() if k != "date"} | {"value": value} | ({"date": True} if date else {})
        except ValueError as exc:
            raise ValueError(f"{where}：{exc}") from None
        cells.append(c)
    if not raw or raw["header_rows"] != new["header_rows"]:
        cells = [{k: v for k, v in c.items() if k != "header"} | ({"header": True} if c["row"] < new["header_rows"] else {}) for c in cells]
    new = new | {"cells": cells}
    if any(all(o[k] == new[k] for k in ("cells", "text", "rows", "cols", "header_rows")) for o in olds):
        return new  # 只改了別的欄位
    both = (tables.sheet_readable, tables.readable) if "layout" in new else (tables.readable, tables.sheet_readable)
    ways = [w for w in both if (w(raw) == raw["text"] if raw else w(new) == new["text"])]
    if not ways:
        raise ValueError("平台算不出這張表的 text（它不是由 cells 照平台的寫法產生）。" + ("請退回這一筆，再補上一筆正確的" if raw else "請用 kmp.tables.finish 產生"))
    return new | {"text": _pick(olds, new, "text", ways[0](new), "cells")}


def _kind(c: dict) -> str | None:
    """一格的值的種類：number、date、bool、text。空值與空值字樣是 None。"""
    if c.get("date"):
        return "date"
    v = c.get("value")
    return "text" if isinstance(v, str) and v.strip().casefold() not in tables.NULL_WORDS else None if isinstance(v, str) else sheets.kind(v)


def _number(text: str) -> tuple[str, Decimal, str] | None:
    """（前面的字, 數字, 後面的字）。不是恰好一個數字時是 None。"""
    found = [m for m in _NUM.finditer(text.strip()) if m[0]]
    if len(found) != 1:
        return None
    m, t = found[0], text.strip()
    return t[:m.start()], Decimal(m[0].replace(",", "")), t[m.end():]


def _factor(n: tuple, value) -> Decimal | None:
    """顯示的數字乘上多少是 value：1，或百分比的 1/100。顯示時捨去的位數不算不同。都不是時是 None。"""
    before, shown, after = n
    near = abs(Decimal(1).scaleb(shown.as_tuple().exponent)) / 2
    for f in ([Decimal("0.01")] if after.lstrip().startswith("%") else [Decimal(1)]):
        if abs(Decimal(repr(value)) / f - shown) <= near:
            return f
    return None


def _real(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _agree(text: str, value, date: bool) -> bool:
    """人同時給了 text 與 value 時，兩者是不是同一個值。看不出來時是 False。"""
    if date:
        when, iso = sheets.parse(str(value)), _ISO.search(text)
        shown = sheets.parse(iso[1] if iso else text)
        return isinstance(when, _DATES) and isinstance(shown, _DATES) and tables.iso(when) == value == tables.iso(shown)
    if value is None:
        return not text.strip() or text.startswith("#")  # 空白，或 Excel 的錯誤值
    if isinstance(value, bool):
        return sheets.parse(text) is value
    if _real(value):
        return bool(n := _number(text)) and _factor(n, value) is not None
    return value == text


def _value(old: dict, text: str, column: set[str]) -> tuple[object, bool]:
    """人把一格的顯示文字改成 text 之後的（value, 是不是日期）。old 是這一格原本的樣子，column 是同一欄其他值的種類。"""
    ask = "。請同時給 value"
    t, was = text.strip(), old.get("value")
    if not t:
        return None, False
    if t.casefold() in tables.NULL_WORDS:
        return text, False
    if old.get("date"):
        iso, before = _ISO.search(t), _ISO.search(old["text"])
        if iso and before and (iso[1] == before[1] or t[:iso.start()] == old["text"][:before.start()]):
            raise ValueError(f"「{t}」括號前後的日期不同。請寫成 2026-03-16 這種寫法")
        new, prior = sheets.parse(iso[1] if iso else t), sheets.parse(was)
        if type(new) is not type(prior):
            raise ValueError(f"原本是日期或時間「{was}」，看不出「{t}」是哪一個。請寫成 2026-03-16 這種寫法{ask}")
        return tables.iso(new), True
    if _real(was):
        a, b = _number(old["text"]), _number(t)
        f = _factor(a, was) if a else None
        if f and b and (a[0], a[2]) == (b[0], b[2]):
            v = b[1] * f
            return (int(v) if v == v.to_integral_value() and b[1].as_tuple().exponent >= 0 and f == 1 else float(v)), False
        if f == 1 and not a[0] and not a[2] and _real(v := sheets.parse(t)):
            return v, False
        if not re.search(r"\d", t):
            return text, False  # 數字改成文字，例如「停機」
        raise ValueError(f"原本是「{old['text']}」（value {was}），算不出「{t}」的 value。請保留原來的寫法，只改數字{ask}")
    v = sheets.parse(t)
    if isinstance(was, bool):
        if isinstance(v, bool):
            return v, False
        raise ValueError(f"原本是 {old['text']}，請寫 TRUE 或 FALSE{ask}")
    if isinstance(v, str) or column == {"text"} or (isinstance(was, str) and not column):
        return text, False
    if column == {sheets.kind(v)}:  # 同一欄的其他值都是這一種
        return (tables.iso(v), True) if isinstance(v, _DATES) else (v, False)
    raise ValueError(f"看不出「{t}」是文字還是{'日期' if isinstance(v, _DATES) else '數字'}，同一欄的值沒有一致的種類{ask}")
