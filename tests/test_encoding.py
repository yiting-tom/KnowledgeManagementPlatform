"""kmp.safety.decode_text 的編碼偵測（design 4.2，A14）。

案例的產生方式照研究 general-pipeline-lab/b/enc_exp.py 與 final_cascade.py：6 種文字 × 4 種長度 × 12 種編碼，編不出來的組合略過，共 213 例。
每例的結果分三種：ok（解碼後與原文相同）、reject（拒收）、WRONG（解碼成功但文字不同，也就是無聲亂碼）。文字是虛構的。
"""
import collections

import pytest

from kmp import safety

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
ENCS = ["utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "cp950", "gbk", "gb18030", "shift_jis", "euc-jp", "euc-kr", "cp1252"]
LENGTHS = [20, 60, 400, 3000]  # 字數
# 研究的串接也有的 1 例：中英混合 20 字的 EUC-JP 剛好是合法的 cp950。雙位元組字只有 5 個，少於 looks_gb 要的 8 個
KNOWN_WRONG = {("mix-TW", 20, "euc-jp")}


def cases():
    for lang, base in TEXTS.items():
        for n in LENGTHS:
            text = (base * (n // len(base) + 1))[:n]
            for enc in ENCS:
                try:
                    yield lang, n, enc, text, text.encode(enc)
                except UnicodeEncodeError:
                    continue


CASES = list(cases())


def verdict(data: bytes, text: str) -> str:
    try:
        got, _ = safety.decode_text(data)
    except safety.Rejected:
        return "reject"
    return "ok" if got.lstrip("\ufeff") == text else "WRONG"


def test_213_cases_meet_the_bar():
    """至少 124 例正確，無聲亂碼最多 1 例（design 4.2，研究 2.14）。"""
    count = collections.Counter(verdict(data, text) for *_, text, data in CASES)
    assert len(CASES) == 213
    assert count["ok"] >= 124 and count["WRONG"] <= 1, dict(count)


@pytest.mark.parametrize("lang, n, enc, text, data", [
    pytest.param(*c, id=f"{c[0]}-{c[1]}-{c[2]}",
                 marks=[pytest.mark.xfail(strict=True, reason="已知的無聲亂碼（研究 2.14）")] if c[:3] in KNOWN_WRONG else [])
    for c in CASES])
def test_no_silent_garbage(lang, n, enc, text, data):
    assert verdict(data, text) != "WRONG"


def test_english_utf16_without_bom():
    for enc in ("utf-16-le", "utf-16-be"):
        assert safety.decode_text(EN.encode(enc)) == (EN, enc)


@pytest.mark.parametrize("n", [10, 20, 60, len(CN)])
def test_gbk_of_ten_chars_or_more_is_rejected(n):
    e = pytest.raises(safety.Rejected, safety.decode_text, CN[:n].encode("gbk")).value
    assert e.code == "text_encoding_unknown" and "GBK" in str(e) and "UTF-8" in str(e) and CN[:2] not in str(e)


def test_configured_gbk_reads_gbk():
    """使用者確定檔案是 GBK 時，把 gbk 放在 cp950 之前。"""
    assert safety.decode_text(CN.encode("gbk"), ("utf-8", "gbk", "cp950")) == (CN, "gbk")


def test_traditional_chinese_in_cp950():
    assert safety.decode_text(TW.encode("cp950")) == (TW, "cp950")
