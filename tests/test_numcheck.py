"""數字核對 kmp.reading.unsupported（design 7.1、7.4）。

前 31 個案例改寫自研究的 docs/experiments/general-pipeline-lab/d/numcheck.py。案例是研究者設計的句子，不是真實資料。
"""
import pytest

from kmp.reading import unsupported

KNOWN = "design 第 13 節：數值對但關係錯的陳述（中文數字、方向相反）是已知的限制，這次不實作第二層核對"

# (陳述, 來源, 說明)
BLOCK = [
    ("值為 5", "值為 15.3", "整數是小數的一部分"),
    ("良率 1.5%", "良率 11.53%", "小數是較長小數的一部分"),
    ("佔 3%", "佔 13%", "百分比是較大百分比的一部分"),
    ("共 12 片", "共 120 片", "少一位數"),
    ("2026 年有 26 件", "2026 年有 6 件", "數字是年份的一部分"),
    ("機台 EX-1 異常", "機台 EX-12 異常", "代號是較長代號的前綴"),
    ("批號 LT-24", "批號 LT-24107", "代號被截短"),
    ("W4 為 2.6", "W41 為 2.6", "週次代號被截短"),
    ("合計 1,234 片", "A 線 1 片，B 線 234 片", "千分位被切成兩個數，各自命中"),
    ("溫度 -5°C", "溫度 5°C", "正負號被丟掉"),
    ("漏率 1.2", "漏率 1.25", "小數被截短"),
    ("規格 10^-6", "規格 10^6", "指數的正負號被丟掉"),
    ("漏率 15 mTorr", "漏率 15 Torr", "單位不同（m 前綴）"),
    pytest.param("增加三倍", "增加兩倍", "中文數字不核對", marks=pytest.mark.xfail(strict=True, reason=KNOWN)),
    ("約 1.2 萬片", "約 1.2 千片", "中文量級字不核對"),
    pytest.param("良率由 95% 降到 93%", "良率由 93% 降到 95%", "方向相反，數字都在", marks=pytest.mark.xfail(strict=True, reason=KNOWN)),
    ("良率96%", "良率95%，目標98%", "數字緊貼中文"),
    # 研究之外另加的
    ("溫度 5°C", "溫度 -5°C", "來源是負數，陳述丟掉正負號"),
    ("偏差 +3", "偏差 -3", "正負號相反"),
    ("規格 10^6", "規格 10^-6", "指數的正負號相反"),
    ("規格 1e-6", "規格 10^6", "科學記號對次方"),
    ("約 1.2 億", "約 1.2 萬", "中文量級字不同"),
    ("共 12000 片", "共 1.2 億片", "量級字換算後不同"),
    ("機台 EX-12 異常", "機台 EX-1 異常", "代號比來源的長"),
    ("機台 EX-1 異常", "機台 EX-1A 異常", "代號是較長代號的前綴（字母結尾）"),
    ("漏率 15 Torr", "漏率 15 mTorr", "陳述的單位是來源單位的一部分"),
]
PASS = [
    ("共 1234 片", "共 1,234 片", "千分位"),
    ("良率 15.3%", "良率 0.153", "百分比與小數"),
    ("良率 0.153", "良率 15.3%", "小數與百分比"),
    ("漏率 15.30", "漏率 15.3", "小數尾零"),
    ("日期 2026-01-05", "日期 2026/1/5", "日期寫法"),
    ("日期 2026/1/5", "日期 2026年1月5日", "日期寫法（中文）"),
    ("約 12000 片", "約 1.2 萬片", "中文量級字"),
    ("1.4 mTorr", "leak rate (mTorr/10 min)：1.4", "單位在表頭，數字在格內"),
    ("EX-05 與 EX-06", "EX-05 / EX-06", "代號以斜線並列"),
    ("PM 後漏率 1.2", "pm 後漏率 1.2", "大小寫"),
    ("漏率 1.5e-3", "漏率 0.0015", "科學記號"),
    ("５．３％", "5.3%", "全形"),
    ("共 3 / 4.5 個月", "已使用 3 / 4.5 個月", "斜線並列的數字"),
    ("良率95%", "良率95%，目標98%", "數字緊貼中文"),
    # 研究之外另加的
    ("溫度 -5°C", "溫度−5°C", "Unicode 的減號"),
    ("溫度 -5°C", "溫度：-5 °C", "正負號與單位之間的空白"),
    ("規格 1e-6", "規格 10^-6", "科學記號對負的次方"),
    ("規格 10^-6", "規格 0.000001", "次方對小數"),
    ("約 1.2 萬片", "約 12,000 片", "量級字對千分位"),
    ("產能 3 億", "產能 3億", "量級字前的空白"),
    ("機台 EX-1 異常", "EX-1、EX-12 異常", "代號完全相同"),
    ("1.2 萬片", "1.2 萬片", "量級字原樣"),
    ("範圍 3-5 點", "範圍 3–5 點", "連字號的範圍不是負數"),
    ("日期 2026年1月5日", "2026-01-05 量測", "日期寫法（中文對 ISO）"),
]


@pytest.mark.parametrize("claim, source, why", BLOCK)
def test_blocks(claim, source, why):
    assert unsupported(claim, source), why


@pytest.mark.parametrize("claim, source, why", PASS)
def test_passes(claim, source, why):
    assert unsupported(claim, source) == [], why


def test_reports_the_claim_tokens_as_written():
    """回報陳述裡的寫法，依出現的順序。來源是空字串時回報全部的數字與代號（tests/conformance/extract_score.py 這樣用）。"""
    assert unsupported("溫度 -5°C、EX-1 共 1,234 片", "溫度 5°C") == ["-5", "EX-1", "1,234"]
    assert unsupported("管制圖：UCL 85、LCL 45", "") == ["UCL", "85", "LCL", "45"]
    assert unsupported("漏率 15 mTorr", "漏率 15 Torr") == ["15 mTorr"]


@pytest.mark.parametrize("claim, source", [("良率 15.3%", "良率 0.153"), ("良率 0.153", "良率 15.3%")])
def test_percent_rule_can_be_turned_off(claim, source):
    assert unsupported(claim, source) == []
    assert unsupported(claim, source, percent=False)
    assert unsupported("良率 15.3%", "良率 15.3%", percent=False) == []


@pytest.mark.parametrize("claim, source", [("日期 2026-01-05", "日期 2026/1/5"), ("日期 2026/1/5", "日期 2026年1月5日"),
                                           ("2026 年", "日期 2026-01-05")])
def test_date_rule_can_be_turned_off(claim, source):
    assert unsupported(claim, source) == []
    assert unsupported(claim, source, dates=False)
    assert unsupported("日期 2026/1/5", "日期 2026/1/5", dates=False) == []


def test_invalid_dates_are_plain_numbers():
    assert unsupported("2026/13/45", "2026/13/45") == []
    assert unsupported("比例 2026/13", "比例 2026/13/45") == []


# 研究 2.18 的情況：來源的表格只有估讀值「≈45%」（design 7.4 第 1 點）
ESTIMATE = "| 月份 | 良率 |\n| 1月 | ≈45% |\n| 2月 | 47% |"


@pytest.mark.parametrize("claim, ok", [
    ("1月良率為45%", False),        # 估計值寫成確定的值
    ("1月良率約45%", True),
    ("1月良率 ≈ 45%", True),
    ("1月良率約為 45%", True),       # stage 9 實測：model 寫「約為」，整批估讀值的事實都被丟掉
    ("1月良率約是45%", True),
    ("合約為 45%", False),          # 「合約」的約不是估讀
    ("1月良率為46%", False),        # 數值本身不同
    ("2月良率為47%", True),         # 確定的值不受影響
])
def test_estimates_must_stay_estimates(claim, ok):
    assert (unsupported(claim, ESTIMATE) == []) is ok


def test_estimate_rule_only_when_every_occurrence_is_estimated():
    assert unsupported("良率為45%", "1月 ≈45%，2月實測 45%") == []
    assert unsupported("良率為 45%", "約 45%") == ["45%"]
    assert unsupported("良率約 0.45", "≈45%") == []


def test_unverified_figure_values_are_not_support():
    """〔未核對〕的數值（design 7.4 第 2 點）不能當成依據。"""
    assert unsupported("壓力 93 mTorr", "圖中壓力〔未核對〕93 mTorr") == ["93"]
    assert unsupported("壓力 92 mTorr", "圖中壓力 92 mTorr，〔未核對〕93") == []


def test_code_family_is_supported_by_its_members():
    """stage 9 實測：摘要寫「ET 機台」，事實寫 ET-97，摘要因此整句被丟掉。只放寬不含數字、而且是代號開頭整段的字。"""
    assert unsupported("本主題記錄 ET 機台的巡檢", "ET-97 的讀值為 5") == []
    assert unsupported("ETX 機台", "ET-97") == ["ETX"]
    assert unsupported("ET-9 機台", "ET-97") == ["ET-9"]
