"""E1：產生含各種 number format 的合成 xlsx（1900 與 1904 兩份），給 LibreOffice 轉 CSV 當參照。"""
import datetime as dt
import sys
from openpyxl import Workbook

OUT = sys.argv[1]

CASES = [  # (值, number format)
    (0.153, "0.0%"), (0.153, "0%"), (0.15349, "0.00%"),
    (1234.5, "#,##0.00"), (1234.5, "#,##0"), (1234567.891, "#,##0.000"),
    (0.30000000000000004, "General"), (123456789012, "General"), (1234567890123456, "General"),
    (0.000012345, "General"), (1e-10, "General"),
    (42, "0000"), (42, "00000"), (123456, "0.00E+00"),
    (-1234.5, "#,##0.00;[Red](#,##0.00)"), (-5, "0;-0;\"zero\""), (0, "0;-0;\"zero\""),
    (1234.5, "\"NT$\"#,##0"), (1234.5, "[$$-409]#,##0.00"), (1234.5, "_(* #,##0.00_);_(* (#,##0.00);_(* \"-\"??_);_(@_)"),
    (0.5, "# ?/?"), (1.25, "# ??/??"),
    (1234.5, "#,##0.0,\"K\""), (1234567, "#,##0,,\"M\""),
    (dt.datetime(2026, 1, 5), "yyyy/m/d"), (dt.datetime(2026, 1, 5), "yyyy-mm-dd"),
    (dt.datetime(2026, 1, 5), "m/d/yyyy"), (dt.datetime(2026, 1, 5), "d-mmm-yy"),
    (dt.datetime(2026, 1, 5), "mmmm d, yyyy"), (dt.datetime(2026, 1, 5), "ddd"),
    (dt.datetime(2026, 1, 5, 13, 7, 9), "yyyy-mm-dd hh:mm:ss"), (dt.datetime(2026, 1, 5, 13, 7, 9), "h:mm AM/PM"),
    (dt.time(13, 7, 9), "h:mm:ss"), (dt.time(13, 7), "hh:mm"),
    (dt.timedelta(hours=27, minutes=30), "[h]:mm"),
    (dt.datetime(2026, 1, 5), "[$-zh-TW]e/m/d"), (dt.datetime(2026, 1, 5), "[$-404]e\"年\"m\"月\"d\"日\""),
    (dt.datetime(2026, 1, 5), "mm-dd-yy"),  # 內建 14 號在 openpyxl 的寫法。Excel 依系統地區顯示
    ("00123", "@"), ("ABC", "General"), (True, "General"),
]


def build(path, epoch1904):
    wb = Workbook()
    if epoch1904:
        wb.epoch = dt.datetime(1904, 1, 1)  # openpyxl 3.1：CALENDAR_MAC_1904
    ws = wb.active
    ws.title = "fmt"
    for i, (v, f) in enumerate(CASES, 1):
        ws.cell(i, 1, f)
        c = ws.cell(i, 2, v)
        c.number_format = f
    wb.save(path)


if __name__ == "__main__":
    from openpyxl.utils.datetime import CALENDAR_MAC_1904
    build(OUT + "/fmt1900.xlsx", False)
    wb = Workbook(); wb.epoch = CALENDAR_MAC_1904
    build(OUT + "/fmt1904.xlsx", True)
    print(len(CASES), "cases")
