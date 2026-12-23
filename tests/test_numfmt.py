"""Excel 的顯示寫法 kmp.tables.show（design 7.2）與 rdb 欄型別的正規化 kmp.tables.column（design 5.3）。

CASES 來自研究的 docs/experiments/general-pipeline-lab/a/e1_make_formats.py 與 a/lo/fmt1900.csv、fmt1904.csv：
參照是 LibreOffice 依顯示存的 CSV。d-mmm-yy 與 h:mm AM/PM 的參照照 a/e4_pptx_show.py 用 Excel 的寫法。
三個依地區而變的日期格式不計分（LOCALE）。這 38 個格式在 1900 與 1904 兩份 CSV 的參照相同。
"""
import ast
import datetime as dt
from pathlib import Path

import pytest

from kmp import tables
from kmp.tables import column, show
from kmp_platform.formats import _check_rows

D, T = dt.datetime(2026, 1, 5), dt.datetime(2026, 1, 5, 13, 7, 9)
CASES = [  # (值, number format, 參照)
    (0.153, "0.0%", "15.3%"), (0.153, "0%", "15%"), (0.15349, "0.00%", "15.35%"),
    (1234.5, "#,##0.00", "1,234.50"), (1234.5, "#,##0", "1,235"), (1234567.891, "#,##0.000", "1,234,567.891"),
    (0.30000000000000004, "General", "0.3"), (123456789012, "General", "123456789012"), (1234567890123456, "General", "1234567890123456"),
    (0.000012345, "General", "0.000012345"), (1e-10, "General", "1E-10"),
    (42, "0000", "0042"), (42, "00000", "00042"), (123456, "0.00E+00", "1.23E+05"),
    (-1234.5, "#,##0.00;[Red](#,##0.00)", "(1,234.50)"), (-5, '0;-0;"zero"', "-5"), (0, '0;-0;"zero"', "zero"),
    (1234.5, '"NT$"#,##0', "NT$1,235"), (1234.5, "[$$-409]#,##0.00", "$1,234.50"),
    (1234.5, '_(* #,##0.00_);_(* (#,##0.00);_(* "-"??_);_(@_)', " 1,234.50 "),
    (0.5, "# ?/?", " 1/2"), (1.25, "# ??/??", "1  1/4 "),
    (1234.5, '#,##0.0,"K"', "1.2K"), (1234567, '#,##0,,"M"', "1M"),
    (D, "yyyy/m/d", "2026/1/5"), (D, "yyyy-mm-dd", "2026-01-05"), (D, "m/d/yyyy", "1/5/2026"), (D, "d-mmm-yy", "5-Jan-26"),
    (D, "mmmm d, yyyy", "January 5, 2026"), (D, "ddd", "Mon"),
    (T, "yyyy-mm-dd hh:mm:ss", "2026-01-05 13:07:09"), (T, "h:mm AM/PM", "1:07 PM"),
    (dt.time(13, 7, 9), "h:mm:ss", "13:07:09"), (dt.time(13, 7), "hh:mm", "13:07"),
    (dt.timedelta(hours=27, minutes=30), "[h]:mm", "27:30"),
    ("00123", "@", "00123"), ("ABC", "General", "ABC"), (True, "General", "TRUE"),
]
LOCALE = [(D, "[$-zh-TW]e/m/d"), (D, '[$-404]e"年"m"月"d"日"'), (D, "mm-dd-yy")]  # 內建 14 號在 openpyxl 的寫法


def test_case_count():
    assert len(CASES) == 38


@pytest.mark.parametrize("value, fmt, expected", CASES)
def test_matches_reference(value, fmt, expected):
    assert show(value, fmt) == expected


def serial(value, epoch1904):
    """openpyxl 換算前的日期序號。"""
    base = dt.datetime(1904, 1, 1) if epoch1904 else dt.datetime(1899, 12, 30)
    if isinstance(value, dt.time):
        value = dt.datetime.combine(base.date(), value)
    return (value - base) / dt.timedelta(days=1) if isinstance(value, dt.datetime) else value / dt.timedelta(days=1)


@pytest.mark.parametrize("epoch1904", [False, True])
@pytest.mark.parametrize("value, fmt, expected", [c for c in CASES if isinstance(c[0], (dt.datetime, dt.time, dt.timedelta))])
def test_dates_from_serial_numbers(value, fmt, expected, epoch1904):
    """儲存格裡存的是序號：1900 與 1904 兩種日期系統都要得到同樣的顯示。"""
    assert show(serial(value, epoch1904), fmt, epoch1904=epoch1904) == expected


def test_serial_numbers_of_the_reference_files():
    """fmt1900.csv 與 fmt1904.csv 中 [$-zh-TW]e/m/d 的那一列是原始序號：46027 與 44565 都是 2026-01-05。"""
    assert show(46027, "yyyy-mm-dd") == show(44565, "yyyy-mm-dd", epoch1904=True) == "2026-01-05"


@pytest.mark.parametrize("value, fmt", LOCALE + [(D, "*yyyy/m/d"), (T, "m/d/yy h:mm"), (T, "[$-F400]h:mm:ss AM/PM")])
def test_locale_dependent_dates_are_iso(value, fmt):
    expected = {"m/d/yy h:mm": "2026-01-05T13:07:09", "[$-F400]h:mm:ss AM/PM": "13:07:09"}.get(fmt, "2026-01-05")
    assert show(value, fmt) == expected


@pytest.mark.parametrize("value, fmt, expected", [
    (1234.5, "#,##0", "1,235"),                   # ROUND_HALF_UP，不是四捨六入五成雙
    (2.5, "0", "3"), (1.005, "0.00", "1.01"), (0.125, "0.00", "0.13"),
    (-1234.5, "#,##0.00", "-1,234.50"),            # 一個區段：負號寫在前面
    (0.00012345, "0.00e+00", "1.23E-04"),          # 科學記號一律大寫 E
    (123456, "##0.0E+0", "123.5E+3"),              # 工程記號：指數是 3 的倍數
    (9.999, "0.00E+00", "1.00E+01"),               # 捨入後進位
    (1500, '[>=1000]#,##0.0,"K";0', "1.5K"), (999, '[>=1000]#,##0.0,"K";0', "999"),
    (0.5, "[<1]0.00;[<10]0.0;0", "0.50"), (5, "[<1]0.00;[<10]0.0;0", "5.0"), (50, "[<1]0.00;[<10]0.0;0", "50"),
    (0.3, "# ?/8", " 2/8"), (2, "# ?/?", "2    "), (0.75, "?/?", "3/4"),
    ("abc", '0;-0;0;"[" @ "]"', "[ abc ]"), ("abc", "0.00", "abc"),
    (None, "0.00", ""), (False, "0", "FALSE"),
    (1 / 3, "General", "0.333333333333333"),      # General：小數最多 15 位有效數字
    (1e20, "General", "100000000000000000000"),   # General：整數寫全部位數（刻意和 Excel 不同）
    (-0.5, "General", "-0.5"), (12345678901234567890, "General", "12345678901234567890"),
    (0.5, ".00", ".50"), (12.5, ".00", "12.50"), (0, "#", ""),
    (dt.time(13, 7, 9, 600000), "h:mm:ss", "13:07:10"), (dt.time(13, 7, 9, 126000), "h:mm:ss.00", "13:07:09.13"),
    (1.1458333333333333, "[h]:mm", "27:30"), (0.5, "h:mm", "12:00"),
    (D, "dddd, mmmm d", "Monday, January 5"), (D, "mmmmm", "J"), (T, "h:mm a/p", "1:07 p"),
    (D, "General", "2026-01-05"), (T, "0.00", "2026-01-05T13:07:09"),  # 日期的值配上不是日期的格式：ISO 8601
    (1234.5, '"$"General', "$1234.5"),
    (42, "00,000", "00,042"), (5, "@", "5"), (-5, '0;"neg"', "neg"),
])
def test_more_formats(value, fmt, expected):
    assert show(value, fmt) == expected


@pytest.mark.parametrize("value, expected", [(59, "1900-02-28"), (61, "1900-03-01"), (1, "1900-01-01")])
def test_serials_around_the_1900_leap_bug(value, expected):
    assert show(value, "yyyy-mm-dd") == expected


@pytest.mark.parametrize("value", [60, -1, 3e6])
def test_serial_60_and_out_of_range_keep_the_number(value):
    """序號 60 是不存在的 1900-02-29。它與超出範圍的序號寫原始序號，留 date_out_of_range（研究 2.5）。"""
    notes = []
    assert show(value, "yyyy-mm-dd", notes=notes) == show(value, "General") and notes == ["date_out_of_range"]


@pytest.mark.parametrize("fmt", ["0.0 kg", '"unclosed 0', "[DBNum1]0", "0;0;0;@;0", "[Blink]0"])
def test_unreadable_formats_fall_back_to_general(fmt):
    notes = []
    assert show(1234.5, fmt, notes=notes) == "1234.5" and notes == ["number_format_fallback"]


def test_show_imports_only_the_standard_library():
    import sys
    tree = ast.parse(Path(tables.__file__).read_text(encoding="utf-8"))
    names = {n.split(".")[0] for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
             for n in ([a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""])}
    assert names <= set(sys.stdlib_module_names)


# ---- rdb 欄型別的正規化（design 5.3）----

def rows(table, values):
    return [{"rid": f"r{i}", "payload": {"table": table, "values": {"c": v}}} for i, v in enumerate(values)]


@pytest.mark.parametrize("values, expected, kind, notes", [
    ([1, 0.95, 2, None], [1.0, 0.95, 2.0, None], "double precision", []),                  # int 與 float 混合
    ([1, 2, 3], [1, 2, 3], "bigint", []),
    (["", " ", "-", "—", "N/A", "#N/A", "NA", "無", "n/a", 5], [None] * 9 + [5], "bigint", []),  # 空值字樣
    ([D, T, dt.date(2026, 2, 1)], ["2026-01-05", "2026-01-05T13:07:09", "2026-02-01"], "text", []),
    ([dt.time(13, 7, 9, 600000)], ["13:07:10"], "text", []),
    ([dt.timedelta(hours=27, minutes=30)], [27.5], "double precision", []),                  # 經過時間寫成小時數
    ([True, False, None], [True, False, None], "boolean", []),
    ([1, "abc", 2.5, True, D], ["1", "abc", "2.5", "TRUE", "2026-01-05"], "text", ["column_as_text"]),  # 仍混合時寫成文字
    ([1, 2 ** 63], ["1", "9223372036854775808"], "text", ["column_as_text"]),               # 超出 bigint
    ([float("nan"), 1.5], [None, 1.5], "double precision", []),
    ([None, "N/A"], [None, None], None, []),
])
def test_column(values, expected, kind, notes):
    got = []
    out, typ = column(values, notes=got)
    assert out == expected and typ == kind and got == notes
    assert [type(v) for v in out] == [type(v) for v in expected]
    assert not _check_rows(rows("t", out))


def test_mixed_column_is_rejected_without_normalizing():
    """對照：沒有正規化時 _check_rows 拒絕（研究 2.10）。"""
    assert _check_rows(rows("t", [1, 0.95]))
    assert not _check_rows(rows("t", column([1, 0.95])[0]))


def test_null_words_can_be_changed():
    assert column(["-", "x"], null_words={"x"})[0] == ["-", None]
