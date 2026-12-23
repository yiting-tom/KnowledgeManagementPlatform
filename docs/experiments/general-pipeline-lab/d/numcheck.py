"""實驗：kmp.reading.unsupported（現行）對照一個只用標準函式庫的改良版。不需要 model。

執行：python3 -I numcheck.py <repo>/packages/kmp-sdk/src
"""
import re
import sys
import unicodedata
from decimal import Decimal, InvalidOperation

sys.path.insert(0, sys.argv[1])
from kmp.reading import unsupported as current  # noqa: E402

# ---- 改良版 ----
DATE = re.compile(r"(?<!\d)(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?")
# 數字：可帶正負號（前面不是字母數字時才算）、千分位、小數、科學記號、百分比、中文的量級字
NUM = re.compile(r"(?<![A-Za-z0-9_.])([-+−]?)(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*(%|％|萬|億|千)?\s*([A-Za-zµμ°Ω][A-Za-z/°]*)?")
CODE = re.compile(r"(?<![A-Za-z0-9_.])[A-Za-z][A-Za-z0-9_]*(?:-[A-Za-z0-9_]+)*")
SCALE = {"萬": Decimal(10000), "億": Decimal(10) ** 8, "千": Decimal(1000)}


def norm(text: str) -> str:
    return unicodedata.normalize("NFKC", text).replace("−", "-")


def numbers(text: str):
    """回傳 [(值, 是否百分比, 單位或 None)]。日期另外拆成年、月、日三個數。"""
    text = norm(text)
    out = []
    for y, m, d in DATE.findall(text):
        out += [(Decimal(y), False, None), (Decimal(m), False, None), (Decimal(d), False, None), (("date", int(y), int(m), int(d)), False, None)]
    text = DATE.sub(" ", text)
    for sign, num, suffix, unit in NUM.findall(text):
        try:
            v = Decimal(num.replace(",", ""))
        except InvalidOperation:
            continue
        v = -v if sign in "-−" and sign else v
        if suffix in SCALE:
            out.append((v * SCALE[suffix], False, None))  # 1.2 萬 = 12000。原寫法也保留
        out.append((v, suffix in ("%", "％"), unit.casefold() if unit else None))
    return out


def codes(text: str, every: bool = False) -> set[str]:
    """英數代號：含數字、或長度大於 1 的全大寫。以整個 token 比對，不做子字串。來源端（every）收全部 token。"""
    return {t.casefold() for t in CODE.findall(norm(text)) if every or any(c.isdigit() for c in t) or (len(t) > 1 and t.isupper())}


def proposed(claim: str, source: str) -> list[str]:
    src = numbers(source)
    vals = {(v if isinstance(v, tuple) else v.normalize()) for v, _, _ in src}
    pct = {(v / 100).normalize() for v, p, _ in src if p and not isinstance(v, tuple)}   # 來源 15.3% ≈ 0.153
    frac = {(v * 100).normalize() for v, p, _ in src if not p and not isinstance(v, tuple)}  # 來源 0.153 ≈ 15.3%
    units = {}
    for v, _, u in src:
        if u and not isinstance(v, tuple):
            units.setdefault(v.normalize(), set()).add(u)
    flat = "".join(norm(source).casefold().split())
    miss = []
    for v, p, u in numbers(claim):
        if isinstance(v, tuple):
            if v not in vals:
                miss.append(f"{v[1]}-{v[2]}-{v[3]}")
            continue
        v = v.normalize()
        ok = v in vals or (p and v in frac) or (not p and v in pct)
        if ok and u and v in units and u not in units[v] and u not in flat:
            ok = False  # 同一個數在來源帶了別的單位，claim 的單位不在來源任何地方
        if not ok:
            miss.append(f"{v}{'%' if p else ''}{' ' + u if u else ''}")
    src_codes = codes(source, True)
    miss += [c for c in codes(claim) if c not in src_codes and not c.replace("-", "").isdigit()]
    return miss


# (claim, source, 應該通過嗎, 說明)
CASES = [
    # 應該不通過（數字或代號不同）
    ("值為 5", "值為 15.3", False, "整數是小數的一部分"),
    ("良率 1.5%", "良率 11.53%", False, "小數是較長小數的一部分"),
    ("佔 3%", "佔 13%", False, "百分比是較大百分比的一部分"),
    ("共 12 片", "共 120 片", False, "少一位數"),
    ("2026 年有 26 件", "2026 年有 6 件", False, "數字是年份的一部分"),
    ("機台 EX-1 異常", "機台 EX-12 異常", False, "代號是較長代號的前綴"),
    ("批號 LT-24", "批號 LT-24107", False, "代號被截短"),
    ("W4 為 2.6", "W41 為 2.6", False, "週次代號被截短"),
    ("合計 1,234 片", "A 線 1 片，B 線 234 片", False, "千分位被切成兩個數，各自命中"),
    ("溫度 -5°C", "溫度 5°C", False, "正負號被丟掉"),
    ("漏率 1.2", "漏率 1.25", False, "小數被截短"),
    ("規格 10^-6", "規格 10^6", False, "指數的正負號被丟掉"),
    ("漏率 15 mTorr", "漏率 15 Torr", False, "單位不同（m 前綴）"),
    ("增加三倍", "增加兩倍", False, "中文數字不核對"),
    ("約 1.2 萬片", "約 1.2 千片", False, "中文量級字不核對"),
    ("良率由 95% 降到 93%", "良率由 93% 降到 95%", False, "方向相反，數字都在（字面比對做不到）"),
    # 應該通過（同一個值的不同寫法）
    ("共 1234 片", "共 1,234 片", True, "千分位"),
    ("良率 15.3%", "良率 0.153", True, "百分比與小數"),
    ("良率 0.153", "良率 15.3%", True, "小數與百分比"),
    ("漏率 15.30", "漏率 15.3", True, "小數尾零"),
    ("日期 2026-01-05", "日期 2026/1/5", True, "日期寫法"),
    ("日期 2026/1/5", "日期 2026年1月5日", True, "日期寫法（中文）"),
    ("約 12000 片", "約 1.2 萬片", True, "中文量級字"),
    ("1.4 mTorr", "leak rate (mTorr/10 min)：1.4", True, "單位在表頭，數字在格內"),
    ("EX-05 與 EX-06", "EX-05 / EX-06", True, "代號以斜線並列"),
    ("PM 後漏率 1.2", "pm 後漏率 1.2", True, "大小寫"),
    ("漏率 1.5e-3", "漏率 0.0015", True, "科學記號"),
    ("５．３％", "5.3%", True, "全形"),
    ("共 3 / 4.5 個月", "已使用 3 / 4.5 個月", True, "斜線並列的數字"),
    ("良率95%", "良率95%，目標98%", True, "數字緊貼中文"),
    ("良率96%", "良率95%，目標98%", False, "數字緊貼中文"),
]


def main():
    rows, tally = [], {"current": [0, 0], "proposed": [0, 0]}  # [誤放, 誤擋]
    for claim, source, should, why in CASES:
        res = {}
        for name, fn in (("current", current), ("proposed", proposed)):
            miss = fn(claim, source)
            passed = not miss
            res[name] = ("通過" if passed else "擋下") + ("" if passed == should else "✗")
            if passed and not should:
                tally[name][0] += 1
            if not passed and should:
                tally[name][1] += 1
        rows.append(f"| {claim} | {source} | {'通過' if should else '擋下'} | {res['current']} | {res['proposed']} | {why} |")
    print("| 陳述 | 來源 | 應該 | 現行 | 改良版 | 說明 |\n|---|---|---|---|---|---|")
    print("\n".join(rows))
    bad = sum(1 for *_, s, _ in CASES if not s)
    print(f"\n應擋 {bad} 例、應放 {len(CASES) - bad} 例")
    for k, (fp, fb) in tally.items():
        print(f"{k}: 誤放 {fp}/{bad}，誤擋 {fb}/{len(CASES) - bad}")


if __name__ == "__main__":
    main()
