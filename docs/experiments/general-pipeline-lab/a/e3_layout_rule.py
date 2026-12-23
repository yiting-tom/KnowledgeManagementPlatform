"""E3：提案 5.4 節的清單判斷規則（規則 3）套在合成表上，看誤判。另測 csv.Sniffer.has_header 與 rdb 的型別一致檢查。
表以 Python 的值表示：第 0 列起是表頭帶，之後是資料列。merged 是資料區有沒有合併。
"""
import csv
import datetime as dt
import io
import random

random.seed(7)
MIN_ROWS, SAME = 20, 0.9


def typ(v):
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, (int, float)):
        return "number"
    if isinstance(v, (dt.date, dt.datetime)):
        return "date"
    return "text"


def header_band(rows, max_band=4):
    """4.6 節：從頂端往下，連續的列都是文字，下一列開始有數字或日期，最多 4 列。找不到時退回 1 列。"""
    for k in range(1, max_band + 1):
        if k >= len(rows):
            break
        band_text = all(typ(v) in ("text", None) for r in rows[:k] for v in r)
        nxt_has_num = any(typ(v) in ("number", "date") for v in rows[k])
        if band_text and nxt_has_num:
            return k
    return 1


def judge(rows, merged=False):
    h = header_band(rows)
    data, head = rows[h:], rows[h - 1]
    fails = []
    if h != 1:
        fails.append(f"表頭 {h} 列")
    if len(data) < MIN_ROWS:
        fails.append(f"資料 {len(data)} 列")
    if merged:
        fails.append("資料區有合併")
    for c in range(len(head)):
        ts = [typ(r[c]) for r in data if typ(r[c])]
        if ts:
            top = max(set(ts), key=ts.count)
            if ts.count(top) / len(ts) < SAME:
                fails.append(f"第 {c + 1} 欄同型 {ts.count(top) / len(ts):.0%}")
    if any(v in (None, "") for v in head):
        fails.append("空表頭")
    return ("清單" if not fails else "報表"), fails


def d(i):
    return dt.date(2026, 1, 1) + dt.timedelta(days=i)


CASES = {}
CASES["A1 乾淨的清單（100 列）"] = ("清單", [["批號", "日期", "機台", "良率"]] + [[f"L{i:04d}", d(i), f"T{i % 5}", round(random.uniform(0.9, 0.99), 3)] for i in range(100)])
CASES["A2 清單，良率欄 12% 是 N/A"] = ("清單", [["批號", "日期", "機台", "良率"]] + [[f"L{i:04d}", d(i), f"T{i % 5}", "N/A" if i % 8 == 0 else 0.95] for i in range(100)])
CASES["A3 清單，只有 15 列"] = ("清單", [["批號", "日期", "機台", "良率"]] + [[f"L{i:04d}", d(i), f"T{i % 5}", 0.95] for i in range(15)])
CASES["A4 清單，第一欄是空表頭的序號"] = ("清單", [[None, "批號", "良率"]] + [[i + 1, f"L{i:04d}", 0.95] for i in range(50)])
CASES["A5 清單，日期欄 20% 是文字寫的日期"] = ("清單", [["批號", "日期", "良率"]] + [[f"L{i:04d}", f"2026/1/{i % 28 + 1}" if i % 5 == 0 else d(i), 0.95] for i in range(50)])
CASES["A6 全文字的清單（術語表）"] = ("清單", [["術語", "定義"]] + [[f"T{i}", "一段很長的定義文字，說明這個術語的意義與使用情境。" * 2] for i in range(60)])
CASES["A7 清單，表頭是年份數字"] = ("清單", [["產品", 2024, 2025, 2026]] + [[f"P{i}", i * 10, i * 11, i * 12] for i in range(30)])
CASES["R1 兩層表頭的報表（30 列）"] = ("報表", [["產品", "2025", "2025", "2026", "2026"], ["產品", "Q1", "Q2", "Q1", "Q2"]] + [[f"P{i}", i, i, i, i] for i in range(30)])
CASES["R2 一層表頭，夾小計列的報表（30 列）"] = ("報表", [["區域", "產品", "營收"]] + [r for g in range(6) for r in ([[f"R{g}", f"P{j}", 100 + j] for j in range(4)] + [[f"R{g}", "小計", 410]])])
CASES["R3 交叉表（產品 × 月份，25 列）"] = ("報表", [["產品", "1月", "2月", "3月"]] + [[f"P{i}", i, i + 1, i + 2] for i in range(25)])
CASES["R4 key-value 表單（25 列）"] = ("報表", [["欄位", "值"]] + [[f"k{i}", [1.5, "文字", d(i)][i % 3]] for i in range(25)])
CASES["R5 報表，資料區有合併"] = ("報表", [["區域", "產品", "營收"]] + [[f"R{i // 4}", f"P{i}", 100] for i in range(24)])
MERGED = {"R5 報表，資料區有合併"}


def sniff(rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    for r in rows:
        w.writerow(["" if v is None else v for v in r])
    s = buf.getvalue()
    try:
        return csv.Sniffer().has_header(s)
    except csv.Error as e:
        return f"錯誤：{e}"


SNIFF = {
    "S1 英文表頭、數字資料": [["id", "qty", "price"]] + [[i, i * 2, i * 1.5] for i in range(30)],
    "S2 中文表頭、全文字資料（長度不一）": [["批號", "機台", "備註"]] + [[f"L{i}", f"T{i % 5}", "正常" if i % 3 else "需複查"] for i in range(30)],
    "S3 沒有表頭的數字資料": [[i, i * 2, i * 1.5] for i in range(30)],
    "S4 沒有表頭的文字資料（長度固定）": [[f"L{i:04d}", f"T{i % 5}"] for i in range(30)],
    "S5 表頭是年份": [["產品", "2024", "2025"]] + [[f"P{i}", i, i] for i in range(30)],
    "S6 中文表頭、固定長度代碼": [["料號", "站點"]] + [[f"A{i:05d}", f"S{i % 9}"] for i in range(30)],
}

if __name__ == "__main__":
    print("## 規則判斷\n\n| 表 | 真相 | 判斷 | 不成立的條件 |\n|---|---|---|---|")
    wrong = 0
    for name, (truth, rows) in CASES.items():
        got, fails = judge(rows, name in MERGED)
        wrong += got != truth
        print(f"| {name} | {truth} | {got}{'' if got == truth else ' ✗'} | {'、'.join(fails) or '—'} |")
    print(f"\n誤判 {wrong} / {len(CASES)}")
    print("\n## csv.Sniffer.has_header\n\n| 檔 | 真相 | 結果 |\n|---|---|---|")
    truth = {"S3": False, "S4": False}
    for name, rows in SNIFF.items():
        print(f"| {name} | {truth.get(name[:2], True)} | {sniff(rows)} |")
