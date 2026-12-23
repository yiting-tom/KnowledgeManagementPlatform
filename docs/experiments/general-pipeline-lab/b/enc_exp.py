"""編碼偵測實驗。合成文字 x 編碼 x 長度，比較：
 P  = 提案的串接（BOM → 嚴格 UTF-8 → UTF-16 NUL 樣式 → cp950 → 拒收）
 P2 = P 加上 GBK/Big5 的位元組範圍判斷（只用標準函式庫）
 CN = charset-normalizer, CD = chardet（有安裝才跑）
用法：python enc_exp.py
"""
import codecs, sys, unicodedata, random

TW = ("本手冊說明虛構設備的日常保養流程。操作人員每週應檢查冷卻水的流量，並記錄於保養表。"
      "若流量低於每分鐘十二公升，請先關閉電源，再通知維修單位。濾網每三個月更換一次，"
      "更換後須重新校正壓力感測器。溫度超過攝氏八十五度時，系統會自動停機並發出警報。")
CN = ("本手册说明虚构设备的日常保养流程。操作人员每周应检查冷却水的流量，并记录于保养表。"
      "若流量低于每分钟十二公升，请先关闭电源，再通知维修单位。滤网每三个月更换一次，"
      "更换后须重新校正压力传感器。温度超过摄氏八十五度时，系统会自动停机并发出警报。")
JP = ("このマニュアルは架空の装置の日常点検手順を説明します。作業者は毎週冷却水の流量を確認し、"
      "点検表に記録してください。流量が毎分十二リットルを下回った場合は、電源を切ってから"
      "保守担当に連絡してください。フィルターは三か月ごとに交換します。")
EN = ("This manual describes the daily maintenance of a fictional unit. Operators check the "
      "coolant flow every week and record it in the log. If the flow drops below 12 L/min, "
      "switch off the power and call the service team. Replace the filter every three months.")
MIX = "Lot A-17 的良率為 93.5%，比上週高 1.2%。Step 3: 把 recipe 改成 v2。"
KR = "이 설명서는 가상 장치의 일상 점검 절차를 설명합니다. 작업자는 매주 냉각수 유량을 확인합니다."

TEXTS = {"zh-TW": TW, "zh-CN": CN, "ja": JP, "en": EN, "mix-TW": MIX, "ko": KR}
ENCS = ["utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "cp950", "gbk", "gb18030",
        "shift_jis", "euc-jp", "euc-kr", "cp1252"]
LENGTHS = [20, 60, 400, 3000]  # 字數


def bad_ratio(s):
    """不可列印（控制字元、私用區、未指派、替代字元）的比例。"""
    bad = sum(1 for c in s if (unicodedata.category(c) in ("Cc", "Co", "Cn", "Cs") and c not in "\t\n\r")
              or c == "\ufffd")
    return bad / max(1, len(s))


def utf16_guess(b):
    if len(b) < 4:
        return None
    ev, od = b[0::2], b[1::2]
    ze, zo = ev.count(0) / len(ev), od.count(0) / len(od)
    if zo > 0.3 and ze < 0.05: return "utf-16-le"
    if ze > 0.3 and zo < 0.05: return "utf-16-be"
    return None


def proposal(b, extra=False):
    for bom, enc in ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16")):
        if b.startswith(bom):
            return enc
    try:
        b.decode("utf-8"); return "utf-8"
    except UnicodeDecodeError:
        pass
    if (g := utf16_guess(b)):
        try:
            if bad_ratio(b.decode(g)) < 0.02: return g
        except UnicodeDecodeError:
            pass
    try:
        s = b.decode("cp950")
    except UnicodeDecodeError:
        return None
    if bad_ratio(s) > 0.02:
        return None
    if extra and looks_gb(b):
        return None  # 拒收：位元組樣式像 GB 系列
    return "cp950"


def looks_gb(b):
    """Big5 的第二位元組約四成落在 0x40-0x7E。GB2312 的常用字兩個位元組都在 0xA1-0xFE。
    雙位元組字的第二位元組幾乎都不在 0x40-0x7E 時，判成 GB 系列。"""
    i, low, n = 0, 0, 0
    while i < len(b) - 1:
        if b[i] >= 0x81:
            n += 1
            if 0x40 <= b[i + 1] <= 0x7E: low += 1
            i += 2
        else:
            i += 1
    return n >= 8 and low / n < 0.08


def same(dec, enc):
    """把偵測結果與實際編碼視為同一個的規則（解碼結果一樣就算對）。"""
    return dec is not None


def run():
    try:
        from charset_normalizer import from_bytes
    except ImportError:
        from_bytes = None
    try:
        import chardet
    except ImportError:
        chardet = None
    rows = []
    for lang, base in TEXTS.items():
        for n in LENGTHS:
            text = (base * (n // len(base) + 1))[:n]
            for enc in ENCS:
                try:
                    b = text.encode(enc)
                except UnicodeEncodeError:
                    continue
                res = {}
                for name, fn in (("P", lambda b: proposal(b)), ("P2", lambda b: proposal(b, True))):
                    g = fn(b)
                    res[name] = verdict(b, g, text)
                if from_bytes:
                    best = from_bytes(b).best()
                    res["CN"] = verdict(b, best.encoding if best else None, text)
                if chardet:
                    res["CD"] = verdict(b, chardet.detect(b)["encoding"], text)
                rows.append((lang, n, enc, res))
    return rows


def verdict(b, enc, text):
    """ok=解碼後與原文相同，reject=判斷不出，WRONG=解碼成功但文字不同（無聲亂碼）。"""
    if not enc:
        return "reject"
    try:
        s = b.decode(enc)
    except (UnicodeDecodeError, LookupError):
        return "reject"
    return "ok" if s.lstrip("\ufeff") == text else "WRONG"


if __name__ == "__main__":
    rows = run()
    names = sorted({k for *_, r in rows for k in r})
    from collections import Counter
    tot = {k: Counter() for k in names}
    for lang, n, enc, r in rows:
        for k, v in r.items():
            tot[k][v] += 1
    print("total cases", len(rows))
    for k in names:
        print(k, dict(tot[k]))
    print("\n-- WRONG or reject per method (lang, len, enc) --")
    for k in names:
        bad = [(l, n, e, r[k]) for l, n, e, r in rows if k in r and r[k] != "ok"]
        print(f"[{k}] {len(bad)}")
        for x in bad:
            print("   ", x)
