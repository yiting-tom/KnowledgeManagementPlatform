"""E2：同一組 (值, number format) 交給 ssf（SheetJS 的 Python 移植）、q2numfmt、一個最小格式化函式，與 LibreOffice 的「依顯示存檔」CSV 比較。
用法：uv run --isolated --no-project --with openpyxl --with ssf --with q2numfmt python e2_compare_formatters.py fmt1900.xlsx lo/fmt1900.csv
"""
import csv
import datetime as dt
import re
import sys
import traceback

from openpyxl import load_workbook

# 以 Excel（en-US）的規則推出的期望顯示。和 LibreOffice 不同的列另外註記。None 表示不確定。
EXCEL = {
    "d-mmm-yy": "5-Jan-26", "h:mm AM/PM": "1:07 PM", "mm-dd-yy": None,  # 內建 14：依系統地區
    "[$-zh-TW]e/m/d": None, '[$-404]e"年"m"月"d"日"': None,
}


def mini(v, f):
    """提案 7.2 節規則的最小實作：General、0/0.00/#,##0、百分比、科學記號、常見日期、@、補零。其他退回 General。"""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        m = {"yyyy": "%Y", "yy": "%y", "mm": "%m", "m": "%-m", "dd": "%d", "d": "%-d", "hh": "%H", "h": "%-H", "ss": "%S"}
        g = f.split(";")[0]
        if re.fullmatch(r"[ymdhs:/\- ]+", g):
            out, i = "", 0
            toks = re.findall(r"yyyy|yy|mm|m|dd|d|hh|h|ss|.", g)
            seen_h = False
            for t in toks:
                if t in ("h", "hh"):
                    seen_h = True
                if t in ("mm", "m") and seen_h:
                    out += v.strftime("%M")
                    continue
                out += v.strftime(m[t]) if t in m else t
            return out
        return v.isoformat(sep=" ")
    if isinstance(v, dt.timedelta):
        return str(v)
    if isinstance(v, str):
        return v
    g = f.split(";")[0]
    if g == "General":
        return str(int(v)) if float(v).is_integer() else format(v, ".15g")
    if re.fullmatch(r"0+", g):
        return str(round(v)).zfill(len(g))
    if mt := re.fullmatch(r"(#,##)?0(\.0+)?(%)?", g):
        x = v * 100 if mt.group(3) else v
        d = len(mt.group(2) or ".")-1
        s = f"{x:,.{d}f}" if mt.group(1) else f"{x:.{d}f}"
        return s + (mt.group(3) or "")
    if mt := re.fullmatch(r"0(\.0+)?E\+00", g):
        d = len(mt.group(1) or ".")-1
        a, e = f"{v:.{d}E}".split("E")
        return f"{a}E{int(e):+03d}"
    return "FALLBACK:" + (str(int(v)) if float(v).is_integer() else format(v, ".15g"))


def run_ssf(v, f):
    import ssf
    s = ssf.SSF()  # 需要 babel<2.13
    if isinstance(v, (dt.datetime, dt.date, dt.time, dt.timedelta)):
        v = to_serial(v)
    return s.format(f, v)


def run_q2(v, f):
    import q2numfmt
    fn = getattr(q2numfmt, "format_number", None) or getattr(q2numfmt, "format", None)
    if isinstance(v, (dt.time, dt.timedelta)):
        v = to_serial(v)
    return fn(v, f)


def to_serial(v):
    if isinstance(v, dt.timedelta):
        return v.total_seconds() / 86400
    if isinstance(v, dt.time):
        return (v.hour * 3600 + v.minute * 60 + v.second) / 86400
    if isinstance(v, dt.datetime):
        d = v - dt.datetime(1899, 12, 30)
        return d.days + d.seconds / 86400
    return v


def safe(fn, v, f):
    try:
        return str(fn(v, f))
    except Exception as e:
        return f"ERR:{type(e).__name__}"


if __name__ == "__main__":
    ws = load_workbook(sys.argv[1]).active
    lo = [r[1] for r in csv.reader(open(sys.argv[2], encoding="utf-8"))]
    try:
        import q2numfmt
        print("q2numfmt API:", [n for n in dir(q2numfmt) if not n.startswith("_")])
    except Exception:
        traceback.print_exc()
    score = {"mini": 0, "ssf": 0, "q2": 0}
    n = 0
    print("| format | raw (openpyxl) | LibreOffice | Excel 期望 | mini | ssf | q2numfmt |")
    print("|---|---|---|---|---|---|---|")
    for i, row in enumerate(ws.iter_rows(min_row=1)):
        f, v = row[0].value, row[1].value
        ref = EXCEL[f] if f in EXCEL else lo[i]
        outs = {"mini": safe(mini, v, f), "ssf": safe(run_ssf, v, f), "q2": safe(run_q2, v, f)}
        if ref is not None:
            n += 1
            for k, o in outs.items():
                score[k] += o.strip() == ref.strip()
        print(f"| `{f}` | `{v!r}` | `{lo[i]}` | `{ref}` | `{outs['mini']}` | `{outs['ssf']}` | `{outs['q2']}` |")
    print("\n有確定參照的列：", n, "。相符數：", score)
