"""表格的共用工具，給各種格式的 Extract plugin 使用 [D134, D137, D140]。只用標準函式庫，不碰影像：影像由 plugin 自己讀。

三種來源的表格（原生表格、試算表、由辨識引擎從圖片還原的表格 [D143]）用同一套表頭判斷、可讀文字與底色規則，
下游才能用同一種方式處理 `core/node.table`。
"""
import colorsys
import datetime
import functools
import math
import re
from decimal import ROUND_HALF_UP, Decimal, localcontext
from fractions import Fraction

HUES = ((15, "紅"), (45, "橙"), (70, "黃"), (170, "綠"), (260, "藍"), (330, "紫"), (361, "紅"))  # 色相（度）的上限 -> 名稱
PALE = 0.12  # 飽和度低於這個值當作沒有色彩（黑、灰、白）
LINE = 0.6   # 邊界佔表格寬（或高）的比例超過這個值算是格線


def _hsv(hex_: str):
    return colorsys.rgb_to_hsv(*(int(hex_[i:i + 2], 16) / 255 for i in (0, 2, 4)))


def color(hex_: str) -> dict:
    """{"name", "hex"}。名稱依色相決定，淺色與深色同名（淺紅、深紅都是紅）；沒有色彩的依明暗分成黑、灰、白。"""
    h, sat, v = _hsv(hex_)
    name = ("黑" if v < 0.25 else "白" if v > 0.85 else "灰") if sat < PALE or v < 0.15 else next(n for limit, n in HUES if h * 360 < limit)
    return {"name": name, "hex": f"#{hex_}"}


def layout(cells: list[dict]) -> dict:
    """{(列, 欄): 涵蓋它的儲存格}。合併區只在起點格出現，這裡展開成每一格。"""
    return {(r, c): d for d in cells for r in range(d["row"], d["row"] + d.get("rowspan", 1)) for c in range(d["col"], d["col"] + d.get("colspan", 1))}


def header_rows(rows: int, cells: list[dict]) -> int:
    # ponytail: 第一列當表頭（含它往下合併的列）；只有一列時沒有表頭。多層表頭但第一列沒有合併的情況判斷不出來。
    return max((d.get("rowspan", 1) for d in cells if d["row"] == 0), default=0) if rows > 1 else 0


def header(grid: dict, head_rows: int, col: int) -> str:
    """某一欄的表頭文字；多層表頭以「 / 」相連。"""
    return " / ".join(dict.fromkeys(grid[r, col]["text"] for r in range(head_rows) if (r, col) in grid and grid[r, col]["text"]))


def readable(p: dict) -> str:
    """每個資料列一行，每格帶表頭。底色常用來表示狀態（紅黃綠燈），寫進文字。黑白灰多半只是裝飾，不寫。"""
    grid, head_rows = layout(p["cells"]), p["header_rows"]

    def value(r, c):
        d = grid.get((r, c), {"text": ""})
        tint = d.get("fill", {}).get("name")
        return d["text"] + (f"（{tint}底）" if tint and tint not in "黑白灰" else "")
    heads = [header(grid, head_rows, c) for c in range(p["cols"])]
    return "\n".join(" | ".join(f"{heads[c]}: {value(r, c)}" if heads[c] else value(r, c) for c in range(p["cols"])) for r in range(head_rows, p["rows"]))


def sheet_readable(p: dict) -> str:
    """試算表的寫法：不寫空白列與底色，隱藏的格加「（隱藏）」。"""
    grid, head_rows, cols = layout(p["cells"]), p["header_rows"], range(p["cols"])
    heads = [header(grid, head_rows, c) for c in cols]
    mark = lambda r, c: grid[r, c]["text"] + ("（隱藏）" if grid[r, c].get("hidden") else "") if (r, c) in grid else ""
    return "\n".join(" | ".join(f"{heads[c]}: {mark(r, c)}" if heads[c] else mark(r, c) for c in cols)
                     for r in range(head_rows, p["rows"]) if any((r, c) in grid for c in cols))


def finish(rows: int, cols: int, cells: list[dict], head_rows: int | None = None) -> dict:
    """`core/node.table` 的 payload（不含 origin）：標出表頭，並產生每列帶表頭的可讀文字。"""
    head_rows = header_rows(rows, cells) if head_rows is None else head_rows
    for d in cells:
        if d["row"] < head_rows:
            d["header"] = True
    p = {"rows": rows, "cols": cols, "header_rows": head_rows, "cells": cells}
    return p | {"text": readable(p)}


def chart_text(p: dict) -> str:
    """`core/node.chart` 的可讀文字：標題、座標軸的標題、每個數列一行。散佈圖與泡泡圖的點是 (x, y)，其餘是 類別=數值。"""
    def point(q):
        if "x" in q:
            return f"({show(q['x'])}, {show(q['y'])}" + (f", 大小 {show(q['size'])})" if "size" in q else ")")
        return f"{q.get('category')}={show(q.get('y'))}"
    axes = p.get("axes") or {}
    return "\n".join(([p["title"]] if p.get("title") else [])
                     + [f"{label}：{axes[k]['title']}" for k, label in (("category", "橫軸"), ("value", "縱軸")) if axes.get(k, {}).get("title")]
                     + [f"{s.get('name')}: {', '.join(map(point, s['points']))}" for s in p.get("series", [])])


def lines(profile) -> list[float]:
    """影像上貫穿表格的線的位置：格線，或兩種底色的交界。

    profile：沿著表格的高（找橫線）或寬（找直線），每個像素位置上「與前一個像素明暗不同」的像素所佔的比例，0–255。
    """
    groups = []
    for i, v in enumerate(profile):
        if i and v > 255 * LINE:  # 第 0 個沒有前一個像素可比
            groups[-1].append(i) if groups and i - groups[-1][-1] <= 3 else groups.append([i])
    return [sum(g) / len(g) for g in groups]


def snap(found: list[float], nominal: list[float], limit: float) -> list[float]:
    """把檔案裡的格線位置對到影像上找到的線。對不上時回傳檔案裡的位置。

    轉圖時列會被文字撐高，檔案裡的列高只是下限：第一條線對齊後，依序取之後的線。影像上少的（表格底部沒有線、
    或超出頁面）以檔案裡的大小接續，超出 limit 的不列出，所以回傳的可能比 nominal 短。
    """
    gaps = [b - a for a, b in zip(nominal, nominal[1:])]
    start = next((i for i, v in enumerate(found) if abs(v - nominal[0]) <= min(gaps) / 2), None)
    out = found[start:start + len(nominal)] if start is not None else []
    if len(out) < 2 or any(b - a < 0.8 * g for a, b, g in zip(out, out[1:], gaps)):  # 沒找到，或夾著不是格線的線
        return nominal
    for g in gaps[len(out) - 1:]:
        if out[-1] + g > limit + 1e-6:
            break
        out.append(out[-1] + g)
    return out


def keep_fills(seen: dict, cells: list[dict], head_rows: int) -> None:
    """seen 是從影像取樣的 {(列, 欄): 六碼色碼}；只把有意義的寫進儲存格的 fill [D134]。已經有 fill 的格不動。

    不算有意義的：表頭；沒有色彩的（白、灰）；與同一列大多數的格同色，而且還有別的列也是這個顏色（隔列變色、整張表同色）。
    整列同色、但只有這一列是這個顏色，視為被標示的一列。
    """
    same = lambda a, b: all(abs(int(a[i:i + 2], 16) - int(b[i:i + 2], 16)) <= 16 for i in (0, 2, 4))
    plain = lambda hex_: _hsv(hex_)[1] < PALE
    seen = {k: v for k, v in seen.items() if k[0] >= head_rows}
    row_color = {}
    for r in {r for r, _ in seen}:  # 每一列最多格用的顏色；平手時取沒有色彩的
        mine = [v for (rr, _), v in seen.items() if rr == r]
        row_color[r] = max(mine, key=lambda v: (sum(same(v, o) for o in mine), plain(v)))
    for d in cells:
        hex_ = seen.get((d["row"], d["col"]))
        if hex_ is None or "fill" in d or plain(hex_):
            continue
        base = row_color[d["row"]]
        if not same(hex_, base) or (len(row_color) >= 3 and sum(same(base, o) for o in row_color.values()) == 1):
            d["fill"] = color(hex_)


# ---- Excel 的顯示寫法：依 ECMA-376 的 number format 產生顯示字串 [design 7.2] ----

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
COLORS = re.compile(r"(?i)black|blue|cyan|green|magenta|red|white|yellow|color\s*\d+")
CONDITION = re.compile(r"(<=|>=|<>|<|>|=)\s*(-?\d+(?:\.\d+)?)")
OPS = {"<": Decimal.__lt__, ">": Decimal.__gt__, "=": Decimal.__eq__, "<=": Decimal.__le__, ">=": Decimal.__ge__, "<>": Decimal.__ne__}
LOCALE_BUILTIN = ("mm-dd-yy", "m/d/yy h:mm")  # openpyxl 對內建 14、22 號（短日期）的寫法。Excel 依看的人的地區顯示
# ponytail: openpyxl 只給格式字串，分不出內建 14 號與自訂的 mm-dd-yy，兩者都當成依地區而變。
SERIAL_MAX = 2958466  # 9999-12-31 的下一天


class _Unreadable(ValueError):
    pass


@functools.lru_cache(maxsize=4096)  # 同一個格式字串在一份檔裡重複很多次。回傳的清單不可以改
def _parse(fmt: str) -> list[list[tuple]]:
    """格式字串切成區段，每個區段是 token 的清單：("lit", 字)、("ph", 0#?)、(".",)、(",",)、("%",)、("/",)、("@",)、("E", 正負號)、
    ("date", 代碼)、("ampm", 原字)、("elapsed", h|m|s)、("general",)、("cond", 運算子, 值)、("locale",)。"""
    sections, cur, i = [], [], 0
    while i < len(fmt):
        c, low = fmt[i], fmt[i:].lower()
        if c == '"':
            end = fmt.find('"', i + 1)
            if end < 0:
                raise _Unreadable(fmt)
            cur.append(("lit", fmt[i + 1:end]))
            i = end + 1
        elif c in "\\_*":  # \x 是字面值。_x 是一個空白（佔 x 的寬度）。*x 重複填滿，不寫
            cur += [("lit", fmt[i + 1:i + 2])] if c == "\\" else [("lit", " ")] if c == "_" else []
            i += 2
        elif c == "[":
            end = fmt.find("]", i)
            if end < 0:
                raise _Unreadable(fmt)
            body, i = fmt[i + 1:end], end + 1
            if re.fullmatch(r"(?i)h+|m+|s+", body):
                cur.append(("elapsed", body[0].lower()))
            elif m := CONDITION.fullmatch(body):
                cur.append(("cond", m[1], Decimal(m[2])))
            elif body.startswith("$"):  # [$NT$-404] 是貨幣符號。[$-404] 只標地區
                sym = body[1:].split("-")[0]
                cur.append(("lit", sym) if sym else ("locale",))
            elif not COLORS.fullmatch(body):
                raise _Unreadable(fmt)
        elif c == ";":
            sections.append(cur)
            cur, i = [], i + 1
        elif low.startswith("general"):
            cur.append(("general",))
            i += 7
        elif low.startswith("am/pm") or low.startswith("a/p"):
            n = 5 if low.startswith("am/pm") else 3
            cur.append(("ampm", fmt[i:i + n]))
            i += n
        elif c in "eE" and fmt[i + 1:i + 2] in ("+", "-") and any(t[0] == "ph" for t in cur):
            cur.append(("E", fmt[i + 1]))
            i += 2
        elif c.lower() in "ymdhse":
            n = len(low) - len(low.lstrip(c.lower()))
            cur.append(("date", c.lower() * n))
            i += n
        elif c in "0#?":
            cur.append(("ph", c))
            i += 1
        elif c in ".,%/@":
            cur.append((c,))
            i += 1
        elif c.isascii() and c.isalpha():  # Excel 不接受沒有引號的其他字母
            raise _Unreadable(fmt)
        else:
            cur.append(("lit", c))
            i += 1
    sections.append(cur)
    if len(sections) > 4:
        raise _Unreadable(fmt)
    return sections


def _general(v) -> str:
    """General：整數寫全部位數，小數最多 15 位有效數字，絕對值小於 1e-5 時寫科學記號。

    刻意和 Excel 不同：Excel 依欄寬縮短，關鍵字搜尋就查不到完整的料號。
    """
    if isinstance(v, int):
        return str(v)
    if not math.isfinite(v):
        return str(v)
    d = Decimal(repr(v))
    if d == d.to_integral_value():
        return str(int(d))
    d = d.quantize(Decimal(1).scaleb(d.adjusted() - 14), ROUND_HALF_UP)
    if (a := d.adjusted()) < -5:
        return f"{d.scaleb(-a).normalize():f}E-{-a:02d}"
    return f"{d.normalize():f}"


def _iso(value) -> str:
    """日期與時間的 ISO 8601。經過時間寫成小時數。"""
    if isinstance(value, datetime.timedelta):
        return _general(value / datetime.timedelta(hours=1))
    if isinstance(value, datetime.time):
        return _round(datetime.datetime.combine(datetime.date(2000, 1, 1), value), 0).time().isoformat()
    if not isinstance(value, datetime.datetime):
        return value.isoformat()
    value = _round(value, 0)
    return value.date().isoformat() if value.time() == datetime.time() else value.isoformat()


iso = _iso  # 公開的名稱：core.extract.sheet 在顯示的寫法後面加「（ISO 8601）」時用


def _round(value: datetime.datetime, digits: int) -> datetime.datetime:
    unit = 10 ** (6 - digits)
    return value.replace(microsecond=0) + datetime.timedelta(microseconds=(value.microsecond + unit // 2) // unit * unit)


def _is_date(section) -> bool:
    return any(t[0] in ("date", "ampm", "elapsed") for t in section)


def _digits(placeholders: str, digits: str, thousands: bool = False) -> str:
    """整數的數字填進佔位符：0 補 0，? 補空白，# 不補。多出的數字放在最前面。"""
    if thousands:
        need = len(placeholders) - placeholders.find("0") if "0" in placeholders else 0
        return re.sub(r"\B(?=(?:\d{3})+$)", ",", digits.rjust(need, "0"))
    pad = "".join({"0": "0", "?": " ", "#": ""}[p] for p in placeholders[:max(len(placeholders) - len(digits), 0)])
    return pad + digits


def _mantissa(toks: list[tuple], v: Decimal) -> list[str]:
    """沒有科學記號、沒有分數的數字區段（v 已是絕對值，已乘上百分比與縮放）。回傳每個 token 的輸出。"""
    dot = next((i for i, t in enumerate(toks) if t[0] == "."), len(toks))
    phs = [i for i, t in enumerate(toks) if t[0] == "ph"]
    ints, fracs = [i for i in phs if i < dot], [i for i in phs if i > dot]
    thousands = any(t[0] == "," and any(j < i for j in ints) and any(dot > j > i for j in ints) for i, t in enumerate(toks))
    q = v.quantize(Decimal(1).scaleb(-len(fracs)), ROUND_HALF_UP)
    whole, frac = (f"{q:f}".split(".") + [""])[:2]
    whole = "" if whole == "0" else whole
    out = [t[1] if t[0] == "lit" else t[0] if t[0] in (".", "%") else "" for t in toks]
    if ints:
        out[ints[0]] = _digits("".join(toks[i][1] for i in ints), whole, thousands)
    elif fracs and whole:  # .00 的 12.5 寫成 12.50
        out[dot] = whole + "."
    keep = len(frac.rstrip("0"))  # 小數尾端的 0：# 不寫，? 寫空白
    for n, i in enumerate(fracs):
        out[i] = frac[n] if n < keep or toks[i][1] == "0" else " " if toks[i][1] == "?" else ""
    return out


def _number(section: list[tuple], v: Decimal) -> str:
    toks = [t for t in section if t[0] not in ("cond", "locale")]
    v *= Decimal(100) ** sum(t[0] == "%" for t in toks)
    e = next((i for i, t in enumerate(toks) if t[0] == "E"), len(toks))
    body, tail = toks[:e], toks[e:]
    phs = [i for i, t in enumerate(body) if t[0] == "ph"]
    for i, t in enumerate(body):  # 數字後面的逗號：每個除以 1000
        if t[0] == "," and phs and phs[0] < i and not any(j > i for j in phs):
            v /= 1000
            body[i] = ("lit", "")
    if not tail:
        return "".join(_mantissa(body, v))
    dot = next((i for i, t in enumerate(body) if t[0] == "."), len(body))
    ints = [body[i][1] for i in phs if i < dot]
    decimals, step = sum(1 for i in phs if i > dot), len(ints) if "#" in ints and len(ints) > 1 else 1
    width = max(len(ints), 1)

    def exponent(x: Decimal) -> int:  # 工程記號（##0.0E+0）的指數是整數位數的倍數
        return 0 if not x else x.adjusted() // step * step if step > 1 else x.adjusted() - (width - 1)
    power = exponent(v)
    m = v.scaleb(-power).quantize(Decimal(1).scaleb(-decimals), ROUND_HALF_UP)
    if m >= Decimal(10) ** width:  # 捨入後進位：9.999 -> 1.00E+01
        power = exponent(m.scaleb(power))
        m = v.scaleb(-power).quantize(Decimal(1).scaleb(-decimals), ROUND_HALF_UP)
    exp_digits = "".join(t[1] for t in tail[1:] if t[0] == "ph")
    sign = "-" if power < 0 else "+" if tail[0][1] == "+" else ""
    rest = "".join(t[1] for t in tail[1:] if t[0] == "lit")
    return "".join(_mantissa(body, m)) + "E" + sign + str(abs(power)).rjust(exp_digits.count("0"), "0") + rest


def _fraction(section: list[tuple], v: Decimal) -> str:
    toks = [t for t in section if t[0] not in ("cond", "locale")]
    slash = next(i for i, t in enumerate(toks) if t[0] == "/")
    end = slash + 1
    while end < len(toks) and (toks[end][0] == "ph" or (toks[end][0] == "lit" and toks[end][1].isdigit())):
        end += 1
    den_toks, start = toks[slash + 1:end], slash
    if not den_toks:
        raise _Unreadable("分數沒有分母")
    while start > 0 and toks[start - 1][0] == "ph":
        start -= 1
    nums, ints = "".join(t[1] for t in toks[start:slash]), "".join(t[1] for t in toks[:start] if t[0] == "ph")
    whole = int(v) if ints else 0
    rest = v - whole
    if all(t[0] == "lit" for t in den_toks):  # 固定分母：# ?/8
        d = int("".join(t[1] for t in den_toks))
        n = int((rest * d).quantize(Decimal(1), ROUND_HALF_UP))
    else:
        f = Fraction(rest).limit_denominator(10 ** len(den_toks) - 1)
        n, d = f.numerator, f.denominator
    if ints and n == d:
        whole, n = whole + 1, 0
    dens = "".join(t[1] for t in den_toks if t[0] == "ph")
    if ints and n == 0:  # 沒有分數部分：分數的位置留白
        frac = " " * (len(nums) + 1 + len(dens)) if "?" in nums + dens else ""
        if whole == 0:
            return "0" + frac
    else:
        frac = _digits(nums, str(n)) + "/" + (str(d).ljust(len(dens)) if "?" in dens else str(d))
    first = next(i for i, t in enumerate(toks) if t[0] == "ph")
    out = [_digits(ints, str(whole) if whole else "") if i == first < start else t[1] if t[0] == "lit" else "" for i, t in enumerate(toks[:start])]
    return "".join(out) + frac + "".join(t[1] for t in toks[end:] if t[0] == "lit")


def _to_datetime(value, epoch1904: bool):
    """(datetime, 從 0 起算的秒數)。序號 60（1900 不存在的 2 月 29 日）與超出範圍時回傳 None。"""
    base = datetime.datetime(1904, 1, 1) if epoch1904 else datetime.datetime(1899, 12, 30)
    if isinstance(value, datetime.timedelta):
        return base + value, value.total_seconds()
    if isinstance(value, datetime.time):
        value = datetime.datetime.combine(base.date(), value)
    elif not isinstance(value, datetime.datetime):
        if isinstance(value, datetime.date):
            value = datetime.datetime.combine(value, datetime.time())
        else:  # 日期序號
            if not 0 <= value < SERIAL_MAX or (not epoch1904 and 60 <= value < 61):
                return None
            if not epoch1904 and value < 60:
                base += datetime.timedelta(days=1)  # Excel 把 1900 當成閏年：60 之前的序號少算一天
            return base + datetime.timedelta(days=value), value * 86400
    return value, (value - base).total_seconds()


def _date(section: list[tuple], fmt: str, value, epoch1904: bool, notes) -> str:
    got = _to_datetime(value, epoch1904)
    if got is None:
        notes is not None and notes.append("date_out_of_range")
        return _general(value)
    when, seconds = got
    toks = [t for t in section if t[0] != "cond"]
    codes = [i for i, t in enumerate(toks) if t[0] in ("date", "elapsed")]

    def minute(i):  # m 在 h 之後或 s 之前時是分鐘
        k = codes.index(i)
        return len(toks[i][1]) <= 2 and ((k > 0 and toks[codes[k - 1]][1][0] == "h") or (k + 1 < len(codes) and toks[codes[k + 1]][1][0] == "s"))
    sub = 0
    for i, t in enumerate(toks):
        if t[0] == "." and i and toks[i - 1][0] == "date" and toks[i - 1][1][0] == "s":
            sub = len(list(x for x in toks[i + 1:i + 4] if x == ("ph", "0")))
    if fmt.strip() in LOCALE_BUILTIN or fmt.lstrip().startswith("*") or ("locale",) in toks:  # 依地區而變：只寫 ISO 8601
        when = _round(when, 0)
        day = any(t[0] == "date" and t[1][0] in "yde" or (t[1][0] == "m" and not minute(i)) for i, t in enumerate(toks) if t[0] == "date")
        clock = any(t[0] in ("elapsed", "ampm") or t[1][0] in "hs" or minute(i) for i, t in enumerate(toks) if t[0] in ("date", "elapsed", "ampm"))
        return "T".join(([when.date().isoformat()] if day or not clock else []) + ([when.time().isoformat()] if clock else []))
    when, seconds = _round(when, sub), round(seconds * 10 ** sub) / 10 ** sub
    twelve, out, skip = any(t[0] == "ampm" for t in toks), [], 0
    for i, t in enumerate(toks):
        if skip:
            skip -= 1
            continue
        kind, code = t[0], t[1] if len(t) > 1 else ""
        if kind == "date":
            c, n = code[0], len(code)
            if c in "ye":
                out.append(f"{when.year % 100:02d}" if c == "y" and n <= 2 else f"{when.year:04d}")
            elif c == "m" and minute(i):
                out.append(f"{when.minute:0{n}d}")
            elif c == "m":
                out.append(str(when.month) if n == 1 else f"{when.month:02d}" if n == 2 else MONTHS[when.month - 1][:3] if n == 3
                           else MONTHS[when.month - 1][0] if n == 5 else MONTHS[when.month - 1])
            elif c == "d":
                out.append(str(when.day) if n == 1 else f"{when.day:02d}" if n == 2 else DAYS[when.weekday()][:3] if n == 3 else DAYS[when.weekday()])
            elif c == "h":
                h = (when.hour % 12 or 12) if twelve else when.hour
                out.append(f"{h:0{min(n, 2)}d}")
            else:
                out.append(f"{when.second:0{min(n, 2)}d}")
                if sub:
                    out.append("." + f"{when.microsecond:06d}"[:sub])
                    skip = 1 + sub
        elif kind == "elapsed":
            out.append(str(int(seconds // {"h": 3600, "m": 60, "s": 1}[code])))
        elif kind == "ampm":
            am = when.hour < 12
            out.append(code.split("/")[0 if am else 1])
        elif kind == "lit":
            out.append(code)
        elif kind in ("/", ".", ",", "%"):
            out.append(kind)
        elif kind == "ph":
            out.append("0")
        elif kind == "general":
            raise _Unreadable(fmt)
    return "".join(out)


def _pick(sections: list[list[tuple]], v) -> tuple[list[tuple], bool]:
    """依值挑區段。回傳（區段, 是否寫負號）。"""
    conds = [next((t for t in s if t[0] == "cond"), None) for s in sections]
    if any(conds[:2]):
        # ponytail: 條件區段一律保留負號。Excel 在條件區段的負號規則沒有查證，遇到實例再改。
        d = Decimal(repr(v)) if isinstance(v, float) else Decimal(v)
        for s, c in zip(sections[:2], conds[:2]):
            if c and OPS[c[1]](d, c[2]):
                return s, True
        rest = [s for s, c in zip(sections, conds) if not c]
        if not rest:
            raise _Unreadable("沒有符合的區段")
        return rest[0], True
    if len(sections) == 1 or v > 0 or (v == 0 and len(sections) == 2):
        return sections[0], len(sections) == 1
    return (sections[1], False) if v < 0 else (sections[2], False)


def _show(value, fmt: str, epoch1904: bool, notes) -> str:
    sections = _parse(fmt)
    text = sections[3] if len(sections) == 4 else sections[-1] if len(sections) > 1 and ("@",) in sections[-1] else None
    nums = sections[:3] if len(sections) == 4 else sections[:-1] if text is not None else sections
    if isinstance(value, str):
        text = text if text is not None else nums[0] if len(nums) == 1 and ("@",) in nums[0] else None
        return value if text is None else "".join(value if t[0] == "@" else t[1] if t[0] == "lit" else "" for t in text)
    if isinstance(value, (datetime.date, datetime.time, datetime.timedelta)):
        return _date(nums[0], fmt, value, epoch1904, notes) if _is_date(nums[0]) else _iso(value)
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    section, signed = _pick(nums, value)
    if _is_date(section):
        return _date(section, fmt, value, epoch1904, notes)
    sign = "-" if signed and value < 0 else ""
    if ("@",) in section and not any(t[0] in ("ph", "general") for t in section):  # 文字格式的數字照 General
        return _general(value)
    if ("general",) in section:
        return sign + "".join(_general(abs(value)) if t[0] == "general" else t[1] if t[0] == "lit" else "" for t in section)
    with localcontext() as c:
        c.prec = 1000  # float 最大約 1.8e308，quantize 不會超過精度
        v = abs(Decimal(repr(value)) if isinstance(value, float) else Decimal(value))
        fraction = any(t[0] == "/" for t in section) and any(t[0] == "ph" for t in section)
        return sign + (_fraction(section, v) if fraction else _number(section, v))


def show(value, fmt: str | None = "General", *, epoch1904: bool = False, notes: list | None = None) -> str:
    """儲存格的值依 number format 寫成 Excel 顯示的字 [design 7.2]。只用標準函式庫。

    - value：openpyxl 讀出的值（數字、文字、布林、datetime、date、time、timedelta、None），或日期序號。
    - epoch1904：workbook 用 1904 日期系統。只在 value 是日期序號時有影響。
    - notes：給了清單時，記下 number_format_fallback（讀不懂的格式，退回 General）與 date_out_of_range（寫原始序號）。
    捨入用 ROUND_HALF_UP，科學記號寫大寫 E。依地區而變的日期格式（內建 14、22 號、開頭有 *、[$-...]）只寫 ISO 8601。
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    try:
        return _show(value, fmt or "General", epoch1904, notes)
    except _Unreadable:
        notes is not None and notes.append("number_format_fallback")
        return value if isinstance(value, str) else _iso(value) if isinstance(value, (datetime.date, datetime.time, datetime.timedelta)) else _general(value)


@functools.lru_cache(maxsize=4096)
def date_format(fmt: str | None) -> str | None:
    """number format 是日期或時間時回傳種類：date、time、datetime、elapsed。不是時回傳 None。只看第一個區段。"""
    try:
        section = [t for t in _parse(fmt or "General")[0] if t[0] != "cond"]
    except _Unreadable:
        return None
    if any(t[0] == "elapsed" for t in section):
        return "elapsed"
    if not _is_date(section):
        return None
    codes = [i for i, t in enumerate(section) if t[0] == "date"]
    def minute(i):  # 同 _date：m 在 h 之後或 s 之前時是分鐘
        k = codes.index(i)
        return section[i][1][0] == "m" and len(section[i][1]) <= 2 and \
            ((k > 0 and section[codes[k - 1]][1][0] == "h") or (k + 1 < len(codes) and section[codes[k + 1]][1][0] == "s"))
    day = any(section[i][1][0] in "yde" or (section[i][1][0] == "m" and not minute(i)) for i in codes)
    clock = any(t[0] == "ampm" for t in section) or any(section[i][1][0] in "hs" or minute(i) for i in codes)
    return "datetime" if day and clock else "time" if clock else "date"


def serial(value, fmt: str | None, epoch1904: bool = False):
    """Excel 的日期序號依 number format 轉成 date、time、datetime、timedelta。不是日期格式時原樣回傳。
    序號 60（1900 不存在的 2 月 29 日）與超出範圍的序號回傳 None（呼叫者寫原始序號，留 date_out_of_range）。"""
    kind = date_format(fmt) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    if kind is None:
        return value
    if kind == "elapsed":
        return datetime.timedelta(days=value)
    got = _to_datetime(value, epoch1904)
    if got is None:
        return None
    when = _round(got[0], 0)
    return when.date() if kind == "date" else when.time() if kind == "time" else when


def display(value, fmt: str | None = "General", *, epoch1904: bool = False, notes: list | None = None) -> str:
    """cell 的可讀文字（design 7.2）：show 的寫法。日期與時間的寫法和 ISO 8601 不同時，後面加「（ISO 8601）」。
    格式依地區而變時 show 已寫成 ISO 8601，不重複。經過時間（[h]:mm）不加。core.extract.sheet 與 pptx 內嵌的 workbook 共用。"""
    shown = show(value, fmt, epoch1904=epoch1904, notes=notes)
    when = value if isinstance(value, (datetime.date, datetime.time)) else \
        serial(value, fmt, epoch1904) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    if isinstance(when, (datetime.date, datetime.time)) and shown != (iso_ := _iso(when)):
        return f"{shown}（{iso_}）"
    return shown


# ---- rdb 欄型別的正規化 [design 5.3] ----

NULL_WORDS = frozenset({"", "-", "—", "n/a", "#n/a", "na", "無"})  # design 5.4 的空值字樣。比對前去掉空白、轉小寫
BIGINT = 2 ** 63


def column(values: list, null_words=NULL_WORDS, notes: list | None = None) -> tuple[list, str | None]:
    """一欄的值正規化成同一種 JSON 型別，寫進 rdb part 前用（formats._check_rows 拒絕混合的型別）。

    回傳（值, 型別）。型別是 text、bigint、double precision、boolean，全部是空值時是 None。
    空值字樣與 NaN 寫成 None。有任何小數時整欄的數字轉成 float。日期寫成 ISO 8601，經過時間寫成小時數。
    仍有兩種型別、或整數超出 bigint 時，整欄寫成文字，notes 記 column_as_text。
    """
    out = []
    for v in values:
        if v is None or (isinstance(v, str) and v.strip().casefold() in null_words) or (isinstance(v, float) and not math.isfinite(v)):
            out.append(None)
        elif isinstance(v, (datetime.date, datetime.time)):
            out.append(_iso(v))
        elif isinstance(v, datetime.timedelta):
            out.append(v / datetime.timedelta(hours=1))
        else:
            out.append(v)
    kinds = {bool if isinstance(v, bool) else float if isinstance(v, (int, float)) and any(type(x) is float for x in out) else type(v)
             for v in out if v is not None}
    if kinds == {float}:
        return [None if v is None else float(v) for v in out], "double precision"
    if len(kinds) > 1 or any(type(v) is int and not -BIGINT <= v < BIGINT for v in out):
        notes is not None and notes.append("column_as_text")
        return [None if v is None else show(v) for v in out], "text"
    kind = next(iter(kinds), None)
    return out, {str: "text", int: "bigint", bool: "boolean", None: None}[kind]
