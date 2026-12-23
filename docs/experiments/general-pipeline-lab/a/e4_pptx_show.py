"""E4：pptx plugin 現有的 _show（複製自 plugins/extract_pptx/__init__.py 第 321 到 327、401 到 402 行）對 E1 各格式的輸出，與 E2 的參照比較。"""
import csv, sys
from openpyxl import load_workbook

def _num(v):
    return "" if v is None else str(int(v)) if float(v).is_integer() else str(v)

def _show(v, fmt=""):
    if v is None:
        return ""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return f"{v * 100:g}%" if fmt.endswith("%") else _num(v)
    return str(v).strip()

EXCEL = {"d-mmm-yy": "5-Jan-26", "h:mm AM/PM": "1:07 PM", "mm-dd-yy": None, "[$-zh-TW]e/m/d": None, '[$-404]e"年"m"月"d"日"': None}
ws = load_workbook(sys.argv[1]).active
lo = [r[1] for r in csv.reader(open(sys.argv[2], encoding="utf-8"))]
ok = n = 0
for i, row in enumerate(ws.iter_rows()):
    f, v = row[0].value, row[1].value
    ref = EXCEL[f] if f in EXCEL else lo[i]
    out = _show(v, f)
    if ref is not None:
        n += 1; ok += out.strip() == ref.strip()
    if ref is None or out.strip() != ref.strip():
        print(f"| `{f}` | `{ref}` | `{out}` |")
print(f"相符 {ok}/{n}")
