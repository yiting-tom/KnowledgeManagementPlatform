"""csv 的 Extract：core.extract.sheet（design 4.7、5.4、6），與清單或報表的判斷 kmp.sheets.judge。以假的 ctx 執行，不呼叫 model，不連線。

測試資料都由這裡的程式產生，內容是虛構的。12 張表與 6 個 csv 照研究 general-pipeline-lab/a/e3_layout_rule.py。
"""
import csv
import datetime as dt
import io
import random

import pytest

from kmp import office, safety, sheets

from .conformance.extract import violations
from .test_plugins import feed, kind, make_ctx, plugin, records

loc = lambda r: r["lineage"]["locators"][0]
codes = lambda result: {c.code for c in result.checks}


def extract(data, name="a.csv", **cfg):
    """回傳（result, records, blobs）。data 是 str 時以 UTF-8 編碼。"""
    manifest, module, defaults = plugin("extract_sheet")
    blobs = {"src": data.encode() if isinstance(data, str) else data}
    src = {"id": "src", "type": "core/source@1", "version": {"rev": 1}, "payload": {"filename": name}}
    result = module.run(make_ctx(blobs), [src], [], defaults | cfg)
    return result, records(result, manifest, [src]), blobs


def rejected(data, name="a.csv", **cfg) -> safety.Rejected:
    with pytest.raises(safety.Rejected) as err:
        extract(data, name, **cfg)
    return err.value


def table(recs) -> dict:
    (t,) = [r for r in recs if kind(r) == "table"]
    return t


def grid(t) -> tuple[list[str], list[list[str]]]:
    """（表頭, 資料列），空格是空字串。"""
    return sheets.cells(t["payload"])


def check(result, code):
    return next(c for c in result.checks if c.code == code)


def to_csv(rows, delimiter=",") -> str:
    buf = io.StringIO()
    csv.writer(buf, delimiter=delimiter, lineterminator="\n").writerows([["" if v is None else v for v in r] for r in rows])
    return buf.getvalue()


ROWS = [["機台", "良率", "備註"], ["EX-07", "95.2", "正常"], ["EX-08", "0.95", "需複查, 第二次"], ["EX-09", "N/A", ""]]


# ---- 5.1 manifest 與頁 ----

def test_manifest_declares_formats_and_config():
    manifest, _, defaults = plugin("extract_sheet")
    assert manifest["formats"] == ["csv", "xlsx", "xlsm", "xls"] and manifest["models"] == [] and manifest["deterministic"]  # xls：第 8 階段
    assert {"core/node.chart@0", "core/node.picture@0"} <= set(manifest["output_types"])
    props = manifest["config_schema"]["properties"]
    assert set(props) == set(defaults) and tuple(props["encodings"]["items"]["enum"]) == safety.ENCODINGS
    assert defaults["list_max_rows"] == 200_000 and defaults["max_cols"] == 256 and defaults["on_limit"] == "reject"
    assert (defaults["max_cells"], defaults["hidden"], defaults["comments"]) == (1_000_000, "exclude", "include")
    assert props["max_cells"]["maximum"] == 1_000_000 and props["max_pixels"]["maximum"] == 89478485  # 安全上限只能調低


def test_one_page_with_container_title_and_table():
    result, recs, blobs = extract(to_csv(ROWS))
    assert [kind(r) for r in recs] == ["container", "text", "table"]
    container, title, t = recs
    assert container["payload"]["kind"] == "sheet" and container["payload"]["title"] == "CSV"
    assert title["payload"] == {"origin": "program", "visibility": "visible", "text": "CSV", "role": "title"}
    for r in recs:  # 頁層級的 label：sheet「名稱」。page 只用來排序與分組
        assert loc(r)["page"] == 1 and loc(r)["kind"] == "sheet" and loc(r)["label"] == "sheet「CSV」"
    assert loc(t)["anchor"] == "sheet:CSV" and loc(t)["range"] == "A1:C4"
    assert t["payload"]["layout"] == "list" and t["payload"]["header_rows"] == 1
    assert grid(t) == (["機台", "良率", "備註"], [["EX-07", "95.2", "正常"], ["EX-08", "0.95", "需複查, 第二次"], ["EX-09", "N/A", ""]])
    assert "機台: EX-07 | 良率: 95.2 | 備註: 正常" in t["payload"]["text"]
    assert violations(recs, blobs.__getitem__) == []
    layout = check(result, "table_layout")
    assert layout.level == "info" and "A1:C4" in layout.detail and "list" in layout.detail and "csv" in layout.detail


# ---- 4.7 的情況 ----

@pytest.mark.parametrize("delimiter", [",", ";", "\t", "|"])
def test_delimiters(delimiter):
    result, recs, _ = extract(to_csv(ROWS, delimiter))
    assert grid(table(recs))[0] == ["機台", "良率", "備註"] and grid(table(recs))[1][1] == ["EX-08", "0.95", "需複查, 第二次"]
    assert "csv_dialect_guessed" not in codes(result)


def test_semicolon_and_cp950():
    """spec 的情境：分號分隔、cp950 編碼。欄位正確切開，文字沒有亂碼。"""
    _, recs, _ = extract(to_csv(ROWS, ";").encode("cp950"))
    assert grid(table(recs)) == grid(table(extract(to_csv(ROWS))[1]))


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "utf-16-le"])
def test_bom_and_utf16(encoding):
    """UTF-8 的 BOM 不進第一個表頭。UTF-16 有 BOM 或沒有 BOM（英文為主）都讀得出來。"""
    rows = [["lot", "yield"], ["L1", "0.95"], ["L2", "0.96"]]
    _, recs, _ = extract(to_csv(rows).encode(encoding))
    assert grid(table(recs)) == (["lot", "yield"], [["L1", "0.95"], ["L2", "0.96"]])


def test_quotes_and_newlines_inside_a_cell_and_crlf():
    raw = 'a,b\r\n"x, y","line1\r\nline2"\r\n"say ""hi""",5" wafer\r\n'
    result, recs, _ = extract(raw)
    t = table(recs)
    assert grid(t)[1] == [["x, y", "line1\nline2"], ['say "hi"', '5" wafer']]
    assert loc(t)["range"] == "A1:B3"  # 列號是 csv 的第幾筆紀錄（用 Excel 開啟時的列），欄內換行不多算一列


def test_unclosed_quote_is_rejected_with_the_line():
    err = rejected('a,b\n1,2\n"x,3\n4,5\n')
    assert err.code == "corrupt_file" and "引號" in str(err) and "4,5" not in str(err)


def test_stray_quote_after_a_closed_quote_is_read_leniently():
    result, recs, _ = extract('a,b\n"x"y,1\n2,3\n')
    assert grid(table(recs))[1][0] == ["xy", "1"] and "csv_quote_lenient" in codes(result)


def test_ragged_rows_are_padded_and_reported():
    raw = "a,b,c\n1,2,3\n4\n5,6,7,8,9\n" + "1,2,3\n" * 5
    result, recs, _ = extract(raw)
    heads, rows = grid(table(recs))
    assert heads == ["a", "b", "c", "", ""] and rows[1] == ["4", "", "", "", ""] and rows[2] == ["5", "6", "7", "8", "9"]
    warning = check(result, "csv_ragged")
    assert warning.level == "warning" and "2 列" in warning.detail and "3" in warning.detail and "4" in warning.detail


def test_single_column_csv_guesses_the_dialect():
    result, recs, _ = extract("代號\nA1\nA2\n")
    assert grid(table(recs)) == (["代號"], [["A1"], ["A2"]]) and "csv_dialect_guessed" in codes(result)


E3_CSV = {  # 研究 E3 的 6 個 csv：前 4 個有表頭（S1、S2、S5、S6），S3、S4 沒有
    "S1": [["id", "qty", "price"]] + [[i, i * 2, i * 1.5] for i in range(30)],
    "S2": [["批號", "機台", "備註"]] + [[f"L{i}", f"T{i % 5}", "正常" if i % 3 else "需複查"] for i in range(30)],
    "S5": [["產品", "2024", "2025"]] + [[f"P{i}", i, i] for i in range(30)],
    "S6": [["料號", "站點"]] + [[f"A{i:05d}", f"S{i % 9}"] for i in range(30)],
    "S3": [[i, i * 2, i * 1.5] for i in range(30)],
    "S4": [[f"L{i:04d}", f"T{i % 5}"] for i in range(30)],
}


@pytest.mark.parametrize("name", list(E3_CSV))
def test_header_rule_on_the_research_csvs(name):
    """預設第一列是表頭。第一列都是數字或日期、且和下面同型時才判成沒有表頭（S3）。
    S4（沒有表頭的文字資料）判成有表頭：規則刻意只看數字與日期（design 4.7），這是已知的誤判。"""
    _, recs, _ = extract(to_csv(E3_CSV[name]))
    t = table(recs)
    assert t["payload"]["header_rows"] == (0 if name == "S3" else 1)
    if name == "S3":
        heads, rows = grid(t)
        assert heads == ["", "", ""] and rows[0] == ["0", "0", "0.0"] and loc(t)["range"] == "A1:C30"


def test_chinese_and_year_headers():
    """spec 的情境：第一列是「機台,良率」，下面是文字與數字，第一列是表頭。表頭是年份的也是。"""
    for rows in ([["機台", "良率"], ["EX-07", "0.95"]], [["產品", "2024", "2025"], ["P1", "1", "2"]]):
        assert table(extract(to_csv(rows))[1])["payload"]["header_rows"] == 1


def test_dates_in_the_first_row_mean_no_header():
    rows = [["2026-01-05", "1"], ["2026-01-06", "2"], ["2026-01-07", "3"]]
    assert table(extract(to_csv(rows))[1])["payload"]["header_rows"] == 0


@pytest.mark.parametrize("value", ["=SUM(A1:A3)", "+886-2", "-5", "@user", '=HYPERLINK("http://example.invalid","x")'])
def test_formula_like_values_are_kept_verbatim(value):
    _, recs, _ = extract(to_csv([["欄", "值"], ["甲", value]]))
    t = table(recs)
    assert grid(t)[1] == [["甲", value]] and f"值: {value}" in t["payload"]["text"]


def test_preamble_rows_become_text_and_the_header_follows():
    """表頭在第二列之後：開頭的說明列（非空的格少於常見欄數的三分之一）輸出成文字，表頭從下一列起。"""
    raw = "良率週報\n匯出時間：2026-01-05\n\n批號,機台,良率,備註\n" + "".join(f"L{i},T{i % 3},0.9{i},ok\n" for i in range(5))
    result, recs, _ = extract(raw)
    texts = [r["payload"]["text"] for r in recs if kind(r) == "text" and r["payload"]["role"] == "body"]
    assert texts == ["良率週報", "匯出時間：2026-01-05"]
    assert [loc(r)["anchor"] for r in recs if kind(r) == "text" and r["payload"]["role"] == "body"] == ["sheet:CSV row:1", "sheet:CSV row:2"]
    t = table(recs)
    assert grid(t)[0] == ["批號", "機台", "良率", "備註"] and loc(t)["range"] == "A4:D9"
    assert "csv_preamble" in codes(result)


def test_blank_lines_keep_the_row_numbers():
    """中間的空白列沒有 cell，列號不變。表格的第 r 列就是原檔的第（起點 + r）列。"""
    _, recs, _ = extract("a,b\n1,2\n\n3,4\n\n\n")
    t = table(recs)
    assert loc(t)["range"] == "A1:B4" and t["payload"]["rows"] == 4
    assert grid(t)[1] == [["1", "2"], ["", ""], ["3", "4"]] and "a: | b:" not in t["payload"]["text"]


@pytest.mark.parametrize("data", [b"", b"   \n\r\n", "\ufeff".encode("utf-8"), b"\xff\xfe"])
def test_empty_file_is_rejected(data):
    assert rejected(data).code == "empty_file"


@pytest.mark.parametrize("data, code", [(b"PK\x03\x04" + b"\x00" * 30, "format_mismatch"),   # 改名的 xlsx
                                        (b"a,b\n\x01\x02,3\n", "format_mismatch"),             # 二進位
                                        (("说明,数量,备注\n" * 20).encode("gbk"), "text_encoding_unknown")])  # 簡體中文 GBK
def test_wrong_content_is_rejected(data, code):
    err = rejected(data)
    assert err.code == code and "说明" not in str(err)


def test_header_only():
    result, recs, _ = extract("批號,良率\n")
    t = table(recs)
    assert grid(t) == (["批號", "良率"], []) and t["payload"]["layout"] == "list" and "no_data_rows" in codes(result)


def test_control_characters_are_removed():
    result, recs, _ = extract("a,b\n1\x1fx,2\x0b\n")  # NUL 等 0x00 到 0x08 是二進位，由 kmp.safety 拒收
    assert grid(table(recs))[1] == [["1x", "2"]] and "control_chars_removed" in codes(result)


def test_long_cell_is_kept_whole():
    long = "很長的說明" * 40_000  # 20 萬字，超過 csv 模組預設的欄位上限 131,072
    _, recs, _ = extract(to_csv([["代號", "說明"], ["A", long]]))
    assert grid(table(recs))[1][0][1] == long


def test_wide_table_is_rejected_or_truncated():
    rows = [[f"c{i}" for i in range(300)], [str(i) for i in range(300)]]
    err = rejected(to_csv(rows))
    assert err.code == "too_many_cols" and "300" in str(err) and "256" in str(err) and "c1" not in str(err)
    result, recs, _ = extract(to_csv(rows), on_limit="truncate")
    assert table(recs)["payload"]["cols"] == 256 and check(result, "sheet_truncated").level == "warning"
    assert extract(to_csv(rows), max_cols=300)[1]  # 調高上限時照常讀


def test_too_many_rows_rejects_or_truncates_and_says_so_in_three_places():
    raw = to_csv([["批號", "良率"]] + [[f"L{i}", f"0.9{i}"] for i in range(8)])
    err = rejected(raw, list_max_rows=5)
    assert err.code == "too_many_rows" and "8" in str(err) and "5" in str(err) and "L1" not in str(err)
    result, recs, _ = extract(raw, list_max_rows=5, on_limit="truncate")
    t = table(recs)
    assert len(grid(t)[1]) == 5 and t["payload"]["total_rows"] == 8 and loc(t)["range"] == "A1:B6"
    warning = check(result, "sheet_truncated")
    assert warning.level == "warning" and "8" in warning.detail and "5" in warning.detail
    note = [r["payload"]["text"] for r in recs if kind(r) == "text" and r["payload"]["role"] == "body"]
    assert note == ["〔已截斷：本 sheet 有 8 列，只讀前 5 列〕"]  # 頁上的文字。表說明與表卡見 test_plugins、test_compose_sheets
    assert extract(raw, list_max_rows=8)[0].checks == extract(raw)[0].checks  # 剛好等於上限：不截斷


def test_layout_overrides_turn_a_csv_into_a_report():
    raw = to_csv([["區域", "營收"], ["北", "1"], ["小計", "1"]])
    result, recs, _ = extract(raw, "季報.csv", layout_overrides=[{"file": "季報*.csv", "layout": "report"}])
    assert table(recs)["payload"]["layout"] == "report" and "layout_overrides" in check(result, "table_layout").detail
    assert table(extract(raw, "其他.csv", layout_overrides=[{"file": "季報*.csv", "layout": "report"}])[1])["payload"]["layout"] == "list"
    result, _, _ = extract(raw, "季報.csv", layout_overrides=[{"file": "*", "layout": "report"}], report_max_rows=1)
    assert check(result, "large_report").level == "warning"


def test_never_calls_a_model_or_reads_other_files():
    _, module, defaults = plugin("extract_sheet")
    ctx = make_ctx({"src": to_csv(ROWS).encode()})
    module.run(ctx, [{"id": "src", "type": "core/source@1", "version": {"rev": 1}, "payload": {"filename": "a.csv"}}], [], defaults)
    assert ctx.calls == []


# ---- 5.2 清單或報表的判斷（design 5.4）：研究 E3 的 12 張合成表 ----

random.seed(7)


def d(i):
    return dt.date(2026, 1, 1) + dt.timedelta(days=i)


CASES = {  # 名稱 -> (真相, 表)。表以 Python 的值表示：第 0 列起是表頭帶，之後是資料列
    "A1 乾淨的清單（100 列）": ("list", [["批號", "日期", "機台", "良率"]] + [[f"L{i:04d}", d(i), f"T{i % 5}", round(random.uniform(0.9, 0.99), 3)] for i in range(100)]),
    "A2 清單，良率欄 12% 是 N/A": ("list", [["批號", "日期", "機台", "良率"]] + [[f"L{i:04d}", d(i), f"T{i % 5}", "N/A" if i % 8 == 0 else 0.95] for i in range(100)]),
    "A3 清單，只有 15 列": ("list", [["批號", "日期", "機台", "良率"]] + [[f"L{i:04d}", d(i), f"T{i % 5}", 0.95] for i in range(15)]),
    "A4 清單，第一欄是空表頭的序號": ("list", [[None, "批號", "良率"]] + [[i + 1, f"L{i:04d}", 0.95] for i in range(50)]),
    "A5 清單，日期欄 20% 是文字寫的日期": ("list", [["批號", "日期", "良率"]] + [[f"L{i:04d}", f"2026/1/{i % 28 + 1}" if i % 5 == 0 else d(i), 0.95] for i in range(50)]),
    "A6 全文字的清單（術語表）": ("list", [["術語", "定義"]] + [[f"T{i}", "一段很長的定義文字，說明這個術語的意義與使用情境。" * 2] for i in range(60)]),
    "A7 清單，表頭是年份數字": ("list", [["產品", 2024, 2025, 2026]] + [[f"P{i}", i * 10, i * 11, i * 12] for i in range(30)]),
    "R1 兩層表頭的報表（30 列）": ("report", [["產品", "2025", "2025", "2026", "2026"], ["產品", "Q1", "Q2", "Q1", "Q2"]] + [[f"P{i}", i, i, i, i] for i in range(30)]),
    "R2 一層表頭，夾小計列的報表（30 列）": ("report", [["區域", "產品", "營收"]] + [r for g in range(6) for r in ([[f"R{g}", f"P{j}", 100 + j] for j in range(4)] + [[f"R{g}", "小計", 410]])]),
    "R3 交叉表（產品 × 月份，25 列）": ("report", [["產品", "1月", "2月", "3月"]] + [[f"P{i}", i, i + 1, i + 2] for i in range(25)]),
    "R4 key-value 表單（25 列）": ("report", [["欄位", "值"]] + [[f"k{i}", [1.5, "文字", d(i)][i % 3]] for i in range(25)]),
    "R5 報表，資料區有合併": ("report", [["區域", "產品", "營收"]] + [[f"R{i // 4}", f"P{i}", 100] for i in range(24)]),
}
MERGED = {"R5 報表，資料區有合併"}
# 規則判斷不出的兩張（design 5.4 刻意保留的取捨，不調整案例）：A3 少於 list_min_rows（20 列），R3 交叉表的每一欄都同型
KNOWN_WRONG = {"A3 清單，只有 15 列", "R3 交叉表（產品 × 月份，25 列）"}


def strings(rows):
    """同一張表經過 csv：每個值都變成字串（日期寫成 ISO 8601），空值是空字串。"""
    return list(csv.reader(io.StringIO(to_csv(rows))))


@pytest.mark.parametrize("as_csv", [False, True])
def test_judge_the_twelve_research_tables(as_csv):
    wrong = set()
    print(f"\n| 表 | 真相 | 判斷 | 不成立的條件 |（{'csv 字串' if as_csv else '二維陣列'}）")
    for name, (truth, rows) in CASES.items():
        got, head, fails = sheets.judge(strings(rows) if as_csv else rows, merged=name in MERGED)
        print(f"| {name} | {truth} | {got} | {'、'.join(fails) or '—'} |")
        if got != truth:
            wrong.add(name)
    print(f"相符 {len(CASES) - len(wrong)} / {len(CASES)}")
    assert wrong == KNOWN_WRONG
    assert sheets.judge(CASES["R2 一層表頭，夾小計列的報表（30 列）"][1])[0] == "report"  # tasks 5.2 的完成條件
    assert sheets.judge(CASES["A2 清單，良率欄 12% 是 N/A"][1])[0] == "list"


def test_judge_spec_scenarios_and_reasons():
    yields = [["批號", "良率"]] + [[f"L{i}", "N/A" if i % 25 < 3 else 0.9 + i / 10000] for i in range(300)]  # 300 列，12% 是 N/A
    assert sheets.judge(yields)[0] == "list"
    layout, head, fails = sheets.judge(CASES["R2 一層表頭，夾小計列的報表（30 列）"][1])
    assert (layout, head) == ("report", 1) and "總計列" in fails[0] and "第 6 列" in fails[0]
    layout, head, fails = sheets.judge(CASES["R1 兩層表頭的報表（30 列）"][1])
    assert (layout, head) == ("report", 2) and "表頭 2 列" in fails
    middle = [["批號", "機台", "良率", None, "備註", "站點", "人員"]] + [[f"L{i}", "T1", 0.9, "x", "ok", "S1", "甲"] for i in range(30)]
    assert sheets.judge(middle)[2] == ["第 4 欄是空表頭"]  # 左右邊緣 1 到 2 欄以外的空表頭
    edge = [[None, "批號", "良率", None]] + [[i, f"L{i}", 0.9, "x"] for i in range(30)]
    assert sheets.judge(edge)[0] == "list"
    total_en = [["Region", "Revenue"]] + [[f"R{i}", i] for i in range(25)] + [["Grand total", 300]]
    assert sheets.judge(total_en)[0] == "report"
    plain = [["批號", "良率"]] + [[f"L{i}", 0.9] for i in range(25)]
    formulas = [[None, None]] * 25 + [[None, "=SUM(B2:B25)"]]
    assert sheets.judge(plain)[0] == "list" and sheets.judge(plain, formulas=formulas)[0] == "report"


@pytest.mark.parametrize("text, value", [("1", 1), ("-5", -5), ("0.95", 0.95), ("1,234", 1234), ("1,234.5", 1234.5), ("95.2%", 0.952),
                                         ("1.5e-3", 0.0015), ("TRUE", True), ("false", False), ("2026-01-05", dt.date(2026, 1, 5)),
                                         ("2026/1/5", dt.date(2026, 1, 5)), ("2026-01-05 08:30", dt.datetime(2026, 1, 5, 8, 30)),
                                         ("08:30:15", dt.time(8, 30, 15)), ("00123", "00123"), ("12,34", "12,34"), ("EX-07", "EX-07"),
                                         ("2026-02-30", "2026-02-30"), ("=1+1", "=1+1"), ("1e999", "1e999"), ("", None), ("  ", None)])
def test_parse_csv_values(text, value):
    got = sheets.parse(text)
    assert got == value and type(got) is type(value)


def test_table_schema_declares_layout_and_total_rows():
    """kmp.types：table 的選填欄位 layout（list 或 report）與 total_rows（截斷前的資料列數）。"""
    from jsonschema import Draft202012Validator
    from kmp.types import SCHEMAS
    schema = SCHEMAS["core/node.table@0"]
    base = {"origin": "native", "rows": 1, "cols": 1, "header_rows": 1, "cells": [], "text": ""}
    assert {"layout", "total_rows"} <= set(schema["properties"])
    assert not list(Draft202012Validator(schema).iter_errors(base | {"layout": "list", "total_rows": 9}))
    assert list(Draft202012Validator(schema).iter_errors(base | {"layout": "table"}))
    assert list(Draft202012Validator(schema).iter_errors(base | {"total_rows": -1}))


def test_delimiters_inside_quotes_do_not_mislead():
    """引號內的分號不會讓分隔符號判斷錯（csv.Sniffer 在這個例子判斷錯）。"""
    raw = '"a""; DROP TABLE items; --",select,Name,name\n"x\'; --",1,=1+1,@b\n'
    _, recs, _ = extract(raw)
    assert grid(table(recs)) == (['a"; DROP TABLE items; --', "select", "Name", "name"], [["x'; --", "1", "=1+1", "@b"]])


# ---- 第 6 階段：xlsx、xlsm（design 4.6、7.2）。workbook 由 openpyxl 產生，openpyxl 寫不出的部分直接改 zip 裡的 XML ----

import re  # noqa: E402
import runpy  # noqa: E402
import zipfile  # noqa: E402
from pathlib import Path  # noqa: E402

from openpyxl import Workbook  # noqa: E402
from openpyxl.comments import Comment  # noqa: E402
from openpyxl.utils.datetime import CALENDAR_MAC_1904  # noqa: E402

LAB = Path(__file__).resolve().parents[1] / "docs/experiments/general-pipeline-lab/a"
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


def book(build=None, **sheets_) -> bytes:
    """openpyxl 產生的 workbook。sheets_：{sheet 名稱: 列的清單}，依序建立。build(wb) 再做其他設定。"""
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in (sheets_ or {"Sheet": []}).items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
    if build:
        build(wb)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def patch(data: bytes, **edits) -> bytes:
    """改 zip 的 part。鍵是 part 的路徑（/ 寫成 __，. 寫成 _dot_），值是 bytes（新的內容）、函式（舊內容 → 新內容）或 None（刪掉）。"""
    edits = {k.replace("__", "/").replace("_dot_", "."): v for k, v in edits.items()}
    src, out = zipfile.ZipFile(io.BytesIO(data)), io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            if item.filename in edits:
                new = edits.pop(item.filename)
                if new is not None:
                    dst.writestr(item.filename, new(src.read(item.filename)) if callable(new) else new)
            else:
                dst.writestr(item, src.read(item.filename))
        for name, new in edits.items():
            dst.writestr(name, new)
    return out.getvalue()


def xl(data: bytes, name="a.xlsx", **cfg):
    return extract(data, name, **cfg)


def of(recs, k, page=None) -> list[dict]:
    return [r for r in recs if kind(r) == k and (page is None or loc(r)["page"] == page)]


def at_cell(t, row, col) -> dict | None:
    return next((c for c in t["payload"]["cells"] if (c["row"], c["col"]) == (row, col)), None)


def lots(n=25, start=0):
    return [["批號", "日期", "良率"]] + [[f"L{i:04d}", dt.date(2026, 1, 1) + dt.timedelta(days=i), 0.9 + i / 1000] for i in range(start, start + n)]


def test_xlsx_one_page_per_sheet_and_hidden_sheet_keeps_the_numbers():
    """spec：第 2 個 sheet 隱藏時，第 3 個 sheet 的頁碼是 3，第 2 頁沒有內容。check 帶位置，不帶名稱。"""
    def hide(wb):
        wb["機密名單"].sheet_state = "hidden"
    data = book(hide, 甲=[["a", "b"], [1, 2]], 機密名單=[["x"]], 丙=[["c"]])
    result, recs, blobs = xl(data)
    assert [(loc(r)["page"], r["payload"]["title"]) for r in of(recs, "container")] == [(1, "甲"), (3, "丙")]
    assert {loc(r)["label"] for r in recs if loc(r)["page"] == 3} == {"sheet「丙」"}
    skipped = check(result, "hidden_sheet_skipped")
    assert "第 2 個" in skipped.detail and "機密名單" not in skipped.detail and "機密名單" not in str(recs)
    assert not violations(recs, blobs.__getitem__)
    _, recs, _ = xl(data, hidden="include")
    hidden = [r for r in recs if loc(r)["page"] == 2]
    assert hidden and all(r["payload"]["visibility"] == "retained" and r["payload"]["retained_as"] == "hidden_container" for r in hidden)
    manifest, module, _ = plugin("densify_basic")
    (unit,) = module.run(make_ctx({}), [r for r in hidden if kind(r) != "container"], [], {}).outputs
    assert unit.payload["text"].startswith("〔隱藏的 sheet〕")


def test_merged_cells_and_a_two_level_header():
    """spec：前兩列是合併的分類與欄名，第三列開始是數字時 header_rows 是 2。合併的值只在左上角，其他格沒有 cell。"""
    def merge(wb):
        wb.active.merge_cells("A1:A2")
        wb.active.merge_cells("B1:C1")
    rows = [["機台", "膜厚", None], [None, "中心", "邊緣"]] + [[f"CVD-{i}", 45 + i, 44 + i] for i in range(3)]
    _, recs, _ = xl(book(merge, 量測=rows))
    (t,) = of(recs, "table")
    p = t["payload"]
    assert p["header_rows"] == 2 and p["layout"] == "report"
    assert at_cell(t, 0, 0)["rowspan"] == 2 and at_cell(t, 0, 1)["colspan"] == 2 and at_cell(t, 0, 2) is None and at_cell(t, 1, 0) is None
    assert sheets.cells(p)[0] == ["機台", "膜厚 / 中心", "膜厚 / 邊緣"]
    assert "機台: CVD-0 | 膜厚 / 中心: 45 | 膜厚 / 邊緣: 44" in p["text"]


def test_freeze_panes_hint_the_header_rows():
    """第二列是年份（數字）時，表頭帶規則只認第一列。凍結窗格在第 2 列之下時，表頭是 2 列。"""
    rows = [["產品", "年度", "年度"], [None, 2025, 2026]] + [[f"P{i}", i, i + 1] for i in range(5)]
    result, recs, _ = xl(book(量=rows))
    assert of(recs, "table")[0]["payload"]["header_rows"] == 1 and "header_guessed" not in codes(result)

    def freeze(wb):
        wb.active.freeze_panes = "A3"
    _, recs, _ = xl(book(freeze, 量=rows))
    assert of(recs, "table")[0]["payload"]["header_rows"] == 2
    result, recs, _ = xl(book(數=[[1, 2], [3, 4], [5, 6]]))
    assert of(recs, "table")[0]["payload"]["header_rows"] == 1 and "header_guessed" in codes(result)


def test_several_tables_in_one_sheet():
    """spec：三列空白隔開的兩塊是兩張表，各自帶 range。左右並排的不合併。只隔一列空白、欄相同、下方第一列有數字的上下兩塊併成一張。"""
    def build(wb):
        ws = wb.create_sheet("多表")
        for r, row in enumerate([["機台", "良率"]] + [[f"T{i}", 0.9] for i in range(4)], 1):
            ws.cell(r, 1, row[0]), ws.cell(r, 2, row[1])
            ws.cell(r, 5, f"右{r}"), ws.cell(r, 6, r)                    # E:F，隔一欄空白
        for r, row in enumerate([["站點", "人員", "數量"]] + [[f"S{i}", "甲", i] for i in range(3)], 9):
            for c, v in enumerate(row, 1):
                ws.cell(r, c, v)
        ws2 = wb.create_sheet("接續")
        for r, row in enumerate([["批號", "數量"], ["A", 1], ["B", 2], None, ["C", 3], ["D", 4]], 1):
            if row:
                ws2.cell(r, 1, row[0]), ws2.cell(r, 2, row[1])
    result, recs, _ = xl(book(build))
    assert [loc(t)["range"] for t in of(recs, "table", 2)] == ["A1:B5", "E1:F5", "A9:C12"]  # 第 1 頁是 openpyxl 的預設 sheet
    assert [loc(t)["range"] for t in of(recs, "table", 3)] == ["A1:B6"]
    assert len([c for c in result.checks if c.code == "table_layout"]) == 4


def test_formula_cached_value_and_missing_cache():
    """spec：formula 是 =B2*C2、快取值 1.5 時 text 是 1.5，formula 另存，表格的 text 不含 formula。
    沒有快取值（openpyxl 產生的檔）時 text 留空、value 是 null，不當成 0，留 formula_without_cache。"""
    rows = [["單價", "數量", "金額", "稅"], [0.5, 3, "=A2*B2", "=C2*0.05"]]
    data = patch(book(價=rows), xl__worksheets__sheet1_dot_xml=lambda x: x.replace(b"<f>A2*B2</f><v></v>", b"<f>A2*B2</f><v>1.5</v>"))
    result, recs, _ = xl(data)
    (t,) = of(recs, "table")
    assert at_cell(t, 1, 2) == {"row": 1, "col": 2, "text": "1.5", "value": 1.5, "formula": "=A2*B2"}
    assert at_cell(t, 1, 3) == {"row": 1, "col": 3, "text": "", "value": None, "formula": "=C2*0.05"}
    assert "A2*B2" not in t["payload"]["text"] and "金額: 1.5" in t["payload"]["text"]
    assert "1 個 formula" in check(result, "formula_without_cache").detail and "cache_may_be_stale" in codes(result)


def test_error_values_are_kept_as_written():
    rows = [["機台", "良率", "比"], ["T1", "#N/A", "#DIV/0!"], ["T2", 0.9, "#VALUE!"]]
    _, recs, _ = xl(book(錯=rows))
    (t,) = of(recs, "table")
    assert [at_cell(t, 1, c)["text"] for c in (1, 2)] == ["#N/A", "#DIV/0!"] and at_cell(t, 1, 1)["value"] is None


def test_serial_60_out_of_range_and_the_1904_system():
    """序號 60 是不存在的 1900-02-29：寫原始序號，留 date_out_of_range。openpyxl 自己讀會變成 1900-02-28。1904 的 workbook 換算正確。"""
    def build(wb):
        ws = wb.create_sheet("日")
        for r, (v, f) in enumerate([(59, "yyyy-mm-dd"), (60, "yyyy-mm-dd"), (3000000, "yyyy-mm-dd"), (46027.5, "General")], 1):
            ws.cell(r, 1, "v"), ws.cell(r, 2, v)
            ws.cell(r, 2).number_format = f
    result, recs, _ = xl(book(build))
    (t,) = of(recs, "table")
    got = [(at_cell(t, r, 1)["text"], at_cell(t, r, 1)["value"], at_cell(t, r, 1).get("date")) for r in range(4)]
    assert got == [("1900-02-28", "1900-02-28", True), ("60", 60, None), ("3000000", 3000000, None), ("46027.5", 46027.5, None)]
    assert "2 個日期序號" in check(result, "date_out_of_range").detail

    def mac(wb):
        wb.epoch = CALENDAR_MAC_1904
        ws = wb.create_sheet("日")
        ws.append(["日期", "時間"])
        ws.append([dt.datetime(2026, 1, 5), dt.time(13, 7)])
        ws["A2"].number_format, ws["B2"].number_format = "yyyy/m/d", "h:mm"
    (t,) = of(xl(book(mac))[1], "table")
    assert (at_cell(t, 1, 0)["text"], at_cell(t, 1, 0)["value"]) == ("2026/1/5（2026-01-05）", "2026-01-05")
    assert (at_cell(t, 1, 1)["text"], at_cell(t, 1, 1)["value"]) == ("13:07（13:07:00）", "13:07:00")


def test_cell_types_text_numbers_leading_zeros_bool_rich_text_and_links():
    """文字型的數字與前導零照原字串、型別是文字。很大與很小的數照 General。富文字取全文。超連結放在 spans。"""
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont

    def build(wb):
        ws = wb.create_sheet("型")
        ws.append(["欄", "值"])
        for v in ["00123", "123", True, 1e20, 1.5e-7, 123456789012345, None]:  # Excel 只存 15 位有效數字
            ws.append(["x", v])
        ws["A9"], ws["B9"] = "x", CellRichText(["普通", TextBlock(InlineFont(b=True), "粗體")])
        ws["B3"].number_format = "@"
        ws["A2"].hyperlink = "https://example.com/spec"
    (t,) = of(xl(book(build))[1], "table")
    got = [(at_cell(t, r, 1)["text"], at_cell(t, r, 1)["value"]) for r in (1, 2, 3, 4, 5, 6, 8)]
    assert got == [("00123", "00123"), ("123", "123"), ("TRUE", True), ("100000000000000000000", 1e20), ("1.5E-07", 1.5e-7),
                   ("123456789012345", 123456789012345), ("普通粗體", "普通粗體")]
    assert at_cell(t, 7, 1) is None  # 空的 cell 沒有輸出
    assert at_cell(t, 1, 0)["spans"] == [{"start": 0, "end": 1, "marks": ["link"], "link": "https://example.com/spec"}]


def test_not_output_validation_named_ranges_properties_and_conditional_formats():
    """資料驗證的清單、命名範圍、文件屬性不輸出。條件式格式不處理，留 info。"""
    from openpyxl.formatting.rule import CellIsRule
    from openpyxl.styles import PatternFill
    from openpyxl.workbook.defined_name import DefinedName
    from openpyxl.worksheet.datavalidation import DataValidation

    def build(wb):
        ws = wb.active
        wb.properties.creator, wb.properties.lastModifiedBy, wb.properties.company = "作者乙乙", "修改者丙丙", "某公司丁丁"
        dv = DataValidation(type="list", formula1='"選項戊戊,選項己己"')
        ws.add_data_validation(dv)
        dv.add("B2")
        wb.defined_names["範圍庚庚"] = DefinedName("範圍庚庚", attr_text="清單!$A$1:$A$5")
        ws.conditional_formatting.add("C2:C26", CellIsRule(operator="lessThan", formula=["0.91"], fill=PatternFill("solid", fgColor="FF0000")))
    result, recs, _ = xl(book(build, 清單=lots()))
    text = str([r["payload"] for r in recs]) + str([c.detail for c in result.checks])
    assert not [w for w in ("作者乙乙", "修改者丙丙", "某公司丁丁", "選項戊戊", "範圍庚庚") if w in text]
    assert "conditional_format_ignored" in codes(result)


def test_chart_from_the_referenced_cells_from_the_cache_and_without_values():
    """openpyxl 寫的 chart 只有參照、沒有快取：讀參照的 cell。有快取時用快取。都沒有時 warning chart_no_values。"""
    from openpyxl.chart import BarChart, Reference

    def build(wb):
        ws = wb.create_sheet("圖")
        for row in [["週", "良率"], ["W1", 0.91], ["W2", 0.935], ["W3", 0.92]]:
            ws.append(row)
        for r in range(2, 5):
            ws.cell(r, 2).number_format = "0.0%"
        ch = BarChart()
        ch.title = "週良率"
        ch.add_data(Reference(ws, min_col=2, min_row=1, max_row=4), titles_from_data=True)
        ch.set_categories(Reference(ws, min_col=1, min_row=2, max_row=4))
        ws.add_chart(ch, "D2")
    data = book(build)
    result, recs, blobs = xl(data)
    (c,) = of(recs, "chart")
    assert c["payload"]["kind"] == "bar" and c["payload"]["title"] == "週良率" and loc(c)["range"].startswith("D2")
    assert c["payload"]["series"] == [{"name": "良率", "points": [{"category": "W1", "y": 0.91}, {"category": "W2", "y": 0.935},
                                                                {"category": "W3", "y": 0.92}]}]
    assert "良率: W1=91.0%, W2=93.5%, W3=92.0%" in c["payload"]["text"] and not violations(recs, blobs.__getitem__)
    cache = (b'<numCache><formatCode>General</formatCode><ptCount val="2"/><pt idx="1"><v>7</v></pt>'
             b'<pt idx="0"><v>5</v></pt></numCache></numRef>')  # 參照指到不存在的 sheet：只有快取讀得到
    cached = patch(data, xl__charts__chart1_dot_xml=lambda x: re.sub(rb"<val><numRef><f>[^<]*</f></numRef>",
                                                                       b"<val><numRef><f>'nowhere'!$B$2:$B$3</f>" + cache, x))
    (c,) = of(xl(cached)[1], "chart")
    assert [p["y"] for p in c["payload"]["series"][0]["points"]] == [5.0, 7.0]  # 依 idx 排
    empty = patch(data, xl__charts__chart1_dot_xml=lambda x: x.replace(b"$B$2:$B$4", b"$H$2:$H$4"))
    assert "chart_no_values" in codes(xl(empty)[0])


def png_bytes(size=(40, 30), color=(200, 30, 30, 255)):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGBA", size, color).save(buf, "PNG")
    return buf.getvalue()


def test_picture_inside_a_table_carries_the_cell_and_header():
    """spec：圖片錨定在表格第 3 列的「外觀」欄時，picture 的 cell 帶這一列與「外觀」。asset 是正規化後的 PNG。"""
    from openpyxl.drawing.image import Image as XLImage
    from PIL import Image

    def build(wb):
        ws = wb.create_sheet("檢查")
        for row in [["批號", "外觀", "判定"], ["L1", None, "OK"], ["L2", None, "NG"], ["L3", None, "OK"]]:
            ws.append(row)
        ws.add_image(XLImage(io.BytesIO(png_bytes(color=(0, 0, 0, 0)))), "B3")
    result, recs, blobs = xl(book(build))
    (pic,) = of(recs, "picture")
    assert loc(pic)["range"] == "B3" and pic["payload"]["media_type"] == "image/png"
    assert pic["payload"]["cell"] == {"row": 2, "col": 1, "col_header": "外觀", "row_header": "L2"}
    im = Image.open(io.BytesIO(blobs[pic["payload"]["asset"]]))
    assert im.mode == "RGB" and im.size == (40, 30) and "image_flattened" in codes(result)  # kmp.images 的正規化
    assert not violations(recs, blobs.__getitem__)


def test_emf_and_broken_pictures_are_skipped_with_a_code():
    from openpyxl.drawing.image import Image as XLImage

    def build(wb):
        wb.active.add_image(XLImage(io.BytesIO(png_bytes())), "A1")
        wb.active["C3"] = "x"
    data = book(build)
    media = next(n for n in zipfile.ZipFile(io.BytesIO(data)).namelist() if n.startswith("xl/media/"))
    broken = patch(data, **{media.replace("/", "__").replace(".", "_dot_"): b"\x89PNG\r\n\x1a\nbroken"})
    result, recs, _ = xl(broken)
    assert not of(recs, "picture") and "unsupported_image" in codes(result)


COMMENTED = "作者甲:\n請確認第 3 列"


def test_comments_drop_the_author_prefix_and_can_be_excluded():
    """spec：內文「作者甲:\\n請確認」、作者清單有「作者甲」時輸出「請確認」。內文中提到的人名不去掉。不輸出作者。"""
    def build(wb):
        ws = wb.active
        ws["A1"], ws["A2"], ws["B2"] = "批號", "L1", 0.9
        ws["A2"].comment = Comment(COMMENTED, "作者甲")
        ws["B2"].comment = Comment("請找作者甲確認", "作者乙")
        ws["C5"].comment = Comment("[Threaded comment]\n\nYour version of Excel allows you to read this threaded comment; however, "
                                   "any edits to it will get removed if the file is opened in a newer version of Excel. Learn more: "
                                   "https://go.microsoft.com/fwlink/?linkid=870924\n\nComment:\n    討論中的數字", "tc={00000000-0000}")
    result, recs, _ = xl(book(build))
    notes = of(recs, "text")
    got = [(n["payload"]["text"], loc(n)["anchor"]) for n in notes if n["payload"]["role"] == "comment"]
    assert got == [("請確認第 3 列", "sheet:Sheet cell:A2"), ("請找作者甲確認", "sheet:Sheet cell:B2"), ("討論中的數字", "sheet:Sheet cell:C5")]
    assert all(n["payload"]["visibility"] == "retained" and n["payload"]["retained_as"] == "comment" for n in notes if n["payload"]["role"] == "comment")
    assert "作者乙" not in str(recs)
    result, recs, _ = xl(book(build), comments="exclude")
    assert not [n for n in of(recs, "text") if n["payload"]["role"] == "comment"] and "comments_excluded" in codes(result)


def hidden_book() -> bytes:
    """25 列的清單：第 4 列隱藏，第 10 列被篩選隱藏，C 欄（良率）隱藏，D 欄是備註。"""
    def build(wb):
        ws = wb.active
        for r in range(2, 27):
            ws.cell(r, 4, "正常")
        ws["D1"] = "備註"
        ws.row_dimensions[4].hidden = True
        ws.row_dimensions[10].hidden = True
        ws.column_dimensions["C"].hidden = True
        ws.auto_filter.ref = "A1:D26"
    return book(build, 清單=lots())


def test_hidden_rows_cols_and_filtered_rows_are_skipped_by_default():
    """6.3：預設不輸出隱藏的列與欄（含篩選），check 帶數量與位置，其他列的列號不變，rdb 沒有隱藏列。"""
    result, recs, blobs = xl(hidden_book())
    (t,) = of(recs, "table")
    assert sheets.cells(t["payload"])[0] == ["批號", "日期", "備註"] and loc(t)["range"] == "A1:D26"
    assert not [c for c in t["payload"]["cells"] if c["row"] in (3, 9)] and "L0002" not in t["payload"]["text"]
    assert "第 4、10 列" in check(result, "hidden_rows_skipped").detail and "2 列在篩選的範圍內" in check(result, "hidden_rows_skipped").detail
    assert "C 欄" in check(result, "hidden_cols_skipped").detail and "清單" not in check(result, "hidden_rows_skipped").detail
    rows = [r["payload"]["values"] for r in compose_xlsx(hidden_book()) if r["type"] == "core/row@0"]
    assert len(rows) == 23 and 4 not in [v["row"] for v in rows] and [v["row"] for v in rows][:3] == [2, 3, 5]
    assert not [v for v in rows if "row_hidden" in v] and not violations(recs, blobs.__getitem__)


def test_hidden_rows_and_cols_with_include():
    """6.3：hidden: include 時 cell 帶 hidden: true，可讀文字有「（隱藏）」，表格帶 hidden_rows，rdb 有 row_hidden。"""
    result, recs, _ = xl(hidden_book(), hidden="include")
    (t,) = of(recs, "table")
    p = t["payload"]
    assert p["hidden_rows"] == [3, 9] and at_cell(t, 3, 0)["hidden"] and at_cell(t, 5, 2)["hidden"] and "hidden" not in at_cell(t, 5, 0)
    assert "批號: L0002（隱藏）" in p["text"] and "良率: 90.4%（隱藏）" not in p["text"] and "（隱藏）" in p["text"].splitlines()[4]
    assert "hidden_rows_skipped" not in codes(result)
    rows = {r["payload"]["values"]["row"]: r["payload"] for r in compose_xlsx(hidden_book(), hidden="include") if r["type"] == "core/row@0"}
    assert len(rows) == 25 and rows[4]["values"]["row_hidden"] is True and rows[5]["values"]["row_hidden"] is False
    assert rows[4]["labels"]["row_hidden"] == "隱藏的列"


def compose_xlsx(data, name="a.xlsx", **cfg) -> list[dict]:
    """xlsx → densify_basic → compose_sheets，回傳 compose 的 records。"""
    manifest, module, defaults = plugin("extract_sheet")
    src = {"id": "src", "type": "core/source@1", "version": {"rev": 1}, "payload": {"filename": name}}
    nodes = records(module.run(make_ctx({"src": data}), [src], [], defaults | cfg), manifest, [src])
    manifest, module, _ = plugin("densify_basic")
    units = records(module.run(make_ctx({}), feed(manifest, nodes), [], {}), manifest, nodes)
    manifest, module, defaults = plugin("compose_sheets")
    return records(module.run(make_ctx({}), feed(manifest, units), [], defaults), manifest, units)


def test_table_object_is_a_list_with_its_header_rows():
    from openpyxl.worksheet.table import Table

    def build(wb):
        wb.active.add_table(Table(displayName="批次表", ref="A1:C6"))
    result, recs, _ = xl(book(build, 批次=lots(5)))
    (t,) = of(recs, "table")
    assert t["payload"]["layout"] == "list" and t["payload"]["header_rows"] == 1 and "Table 物件" in check(result, "table_layout").detail


def test_rdb_types_come_from_the_cells():
    """清單進 rdb：型別來自 cell 的實際型別。日期存 ISO 8601，百分比存原始的數，文字型的數字與前導零仍是文字。"""
    rows = [["批號", "日期", "良率", "代碼", "合格"]] + [[f"{i:05d}", dt.datetime(2026, 1, 1 + i % 28), 0.9 + i / 1000, str(100 + i), i % 2 == 0]
                                                  for i in range(25)]

    def build(wb):
        for r in range(2, 27):
            wb.active.cell(r, 2).number_format, wb.active.cell(r, 3).number_format = "yyyy/m/d", "0.0%"
    recs = compose_xlsx(book(build, 量測=rows))
    first = next(r["payload"] for r in recs if r["type"] == "core/row@0")
    labels = {v: k for k, v in first["labels"].items()}
    v = first["values"]
    assert (v[labels["批號"]], v[labels["日期"]], v[labels["良率"]], v[labels["代碼"]], v[labels["合格"]]) == ("00000", "2026-01-01", 0.9, "100", True)
    from kmp_platform import formats
    assert formats._check_rows([{"rid": r["id"], "payload": r["payload"]} for r in recs if r["type"] == "core/row@0"]) == []
    card = next(r["payload"]["text"] for r in recs if r["type"] == "core/file@0")
    assert "2026/1/1（2026-01-01）" in card and "90.0%" in card  # 表卡寫顯示的寫法


def test_sheet_names_give_unique_stable_table_names():
    """sheet 名稱有中文、空白、特殊字元、很長、只差大小寫：表名唯一、符合 IDENT、重跑不變。每列指回正確的 sheet 與列。"""
    from kmp.types import IDENT
    names = ["Data", "data", "量測 結果 (2026)", "x" * 31, "a'b & c", "清單"]
    data = book(**{n: lots() for n in names})  # openpyxl 寫檔時把 data 改成 data1（Excel 不允許只差大小寫）：改回來，當成不可信的輸入
    data = patch(data, xl__workbook_dot_xml=lambda x: x.replace(b'name="data1"', b'name="data"'))
    recs = compose_xlsx(data)
    tables_ = {r["payload"]["table"] for r in recs if r["type"] == "core/row@0"}
    assert len(tables_) == len(names) and all(re.fullmatch(IDENT, t) for t in tables_)
    assert tables_ == {r["payload"]["table"] for r in compose_xlsx(data) if r["type"] == "core/row@0"}
    row = next(r for r in recs if r["type"] == "core/row@0" and r["payload"]["values"]["page"] == 5 and r["payload"]["values"]["row"] == 7)
    assert row["lineage"]["support"][0]["within"] == {"range": "A7:C7", "anchor": "sheet:a'b & c row:7"}
    _, recs, _ = xl(data)
    assert [r["payload"]["title"] for r in of(recs, "container")] == names


def test_empty_sheet_and_chart_sheet():
    from openpyxl.chart import LineChart, Reference

    def build(wb):
        ws = wb.create_sheet("資料")
        for row in [["月", "量"], ["1月", 3], ["2月", 5]]:
            ws.append(row)
        wb.create_sheet("空白")
        cs = wb.create_chartsheet("趨勢")
        ch = LineChart()
        ch.add_data(Reference(ws, min_col=2, min_row=1, max_row=3), titles_from_data=True)
        ch.set_categories(Reference(ws, min_col=1, min_row=2, max_row=3))
        cs.add_chart(ch)
    wb_data = book(build)
    result, recs, _ = xl(wb_data)
    assert [c.detail for c in result.checks if c.code == "empty_sheet"] == ["第 1 個 sheet 沒有內容", "第 3 個 sheet 沒有內容"]
    (c,) = of(recs, "chart", 4)
    assert c["payload"]["kind"] == "line" and c["payload"]["series"][0]["points"][1] == {"category": "2月", "y": 5}


# ---- 6.2 開檔前的 cell 數與不可信的輸入 ----

@pytest.fixture
def no_openpyxl(monkeypatch):
    """openpyxl 開檔就失敗：證明拒收發生在開檔之前。"""
    from openpyxl.reader.excel import ExcelReader

    def boom(self):
        raise AssertionError("openpyxl 被呼叫了")
    monkeypatch.setattr(ExcelReader, "read", boom)


def dimension(ref: str | None, cells: int = 1) -> bytes:
    """只改 <dimension ref> 的合成 xlsx：ref 是 None 時刪掉 <dimension>。cells 是實際的 cell 數（A 欄）。"""
    data = book(保密頁=[[i] for i in range(cells)])
    tag = b"" if ref is None else f'<dimension ref="{ref}"/>'.encode()
    return patch(data, xl__worksheets__sheet1_dot_xml=lambda x: re.sub(rb'<dimension ref="[^"]*"/>', tag, x))


def test_declared_six_million_cells_are_rejected_before_opening(no_openpyxl):
    """6.2 與 spec：<dimension> 宣告 600 萬個 cell，拒收 too_many_cells，訊息有實際值與上限值。openpyxl 沒有開檔。"""
    e = rejected(dimension("A1:F1000000"), "a.xlsx")
    assert e.code == "too_many_cells" and "6,000,000" in str(e) and "1,000,000" in str(e)


@pytest.mark.parametrize("ref", ["A1", None, "not-a-ref"])
def test_a_lying_or_missing_dimension_is_counted(no_openpyxl, ref):
    """<dimension> 比實際小、缺少或寫錯：以實際的 <c> 數計算。"""
    e = rejected(dimension(ref, cells=10), "a.xlsx", max_cells=5)
    assert e.code == "too_many_cells" and "10" in str(e)


def test_formatted_whole_rows_and_columns_do_not_count_but_styled_cells_do():
    """整列、整欄的格式不產生 <c>，不算 cell。逐格設定格式的空白 cell 有 <c s=…>，openpyxl 會載入，所以算 cell（偏保守）。"""
    from openpyxl.styles import Font, PatternFill

    def whole(wb):
        wb.active.column_dimensions["C"].font = Font(bold=True)
        wb.active.row_dimensions[30].fill = PatternFill("solid", fgColor="FFFF00")
    result, recs, _ = xl(book(whole, 清單=lots()), max_cells=26 * 3)
    assert len(of(recs, "table")) == 1

    def styled(wb):
        for r in range(1, 41):
            wb.active.cell(r, 10).fill = PatternFill("solid", fgColor="FFFF00")
    assert rejected(book(styled, 清單=lots()), "a.xlsx", max_cells=26 * 3).code == "too_many_cells"


BILLION = b'<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">]>'
XXE = b'<!DOCTYPE x [<!ENTITY xxe SYSTEM "file:///etc/hosts">]>'


@pytest.mark.parametrize("part, prefix", [("xl/worksheets/sheet1.xml", BILLION), ("xl/workbook.xml", XXE),
                                          ("[Content_Types].xml", b"<!DOCTYPE Types>"), ("xl/_rels/workbook.xml.rels", XXE)])
def test_dtd_in_any_part_is_rejected_before_opening(no_openpyxl, part, prefix):
    data = book(清單=lots(3))
    data = patch(data, **{part.replace("/", "__").replace(".", "_dot_"): lambda x: prefix + x if not x.startswith(b"<?xml") else
                          x.replace(b"?>", b"?>" + prefix, 1)})
    assert rejected(data, "a.xlsx").code == "xml_dtd"


@pytest.mark.parametrize("data, code", [
    (b"", "empty_file"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 64 + "EncryptionInfo".encode("utf-16-le"), "encrypted"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 512, "format_mismatch"),   # 改名的 xls
    ("機台,良率\nEX-07,95.2\n".encode(), "format_mismatch"),                  # 改名的 csv
    (b"PK\x03\x04 truncated", "corrupt_file"),
])
def test_wrong_or_locked_files_are_rejected(no_openpyxl, data, code):
    assert rejected(data, "a.xlsx").code == code


def test_zip_bomb_strict_and_non_workbook_zips_are_rejected(no_openpyxl):
    """spec：part 的壓縮比超過上限時 zip_limits，openpyxl 沒有被呼叫。Strict OOXML 拒收 strict_ooxml。不是 workbook 的 zip 拒收 format_mismatch。"""
    bomb = patch(book(清單=lots(3)), xl__worksheets__sheet2_dot_xml=b" " * (2 * 1024 * 1024))
    assert rejected(bomb, "a.xlsx").code == "zip_limits"
    strict = patch(book(清單=lots(3)), xl__workbook_dot_xml=lambda x: x.replace(MAIN.encode(), b"http://purl.oclc.org/ooxml/spreadsheetml/main"))
    assert rejected(strict, "a.xlsx").code == "strict_ooxml"
    docx = patch(book(清單=lots(3)), xl__workbook_dot_xml=None)
    assert rejected(docx, "a.xlsx").code == "format_mismatch"


def test_rejections_do_not_carry_file_content():
    e = rejected(dimension("A1:F1000000"), "a.xlsx")
    assert "保密頁" not in str(e)


MACRO = "application/vnd.ms-excel.macrosheet+xml"


def macro_book() -> bytes:
    """xlsm：vbaProject.bin 與一個 XLM macro sheet（第 2 個 sheet）。"""
    data = book(前=[["a", 1], ["b", 2]], 後=[["c"]])
    rel = ('<Relationship Id="rIdM" Type="http://schemas.microsoft.com/office/2006/relationships/xlMacrosheet" '
           'Target="macrosheets/sheet1.xml"/>').encode()
    xlm = (f'<xm:macrosheet xmlns="{MAIN}" xmlns:xm="http://schemas.microsoft.com/office/excel/2006/main"><sheetData><row r="1">'
           '<c r="A1" t="str"><f>HALT()</f><v>MACRO-SECRET</v></c></row></sheetData></xm:macrosheet>').encode()
    return patch(data, xl__vbaProject_dot_bin=b"\xd0\xcf\x11\xe0 fake vba",
                 xl__macrosheets__sheet1_dot_xml=xlm,
                 xl___rels__workbook_dot_xml_dot_rels=lambda x: x.replace(b"</Relationships>", rel + b"</Relationships>"),
                 xl__workbook_dot_xml=lambda x: re.sub(rb'(<sheet [^>]*name="\xe5\x89\x8d"[^>]*/>)',
                                                       rb'\1<sheet xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                                                       rb'name="XLM" sheetId="9" r:id="rIdM"/>', x))


def test_xlsm_macro_is_not_read_and_keeps_its_page_number():
    """spec：含 vbaProject.bin 與 XLM macro sheet 的 xlsm：沒有 macro 被執行或輸出，有 has_macro 與 macro_sheet_skipped。"""
    result, recs, _ = xl(macro_book(), "a.xlsm")
    assert {"has_macro", "macro_sheet_skipped"} <= codes(result) and "第 2 個" in check(result, "macro_sheet_skipped").detail
    assert [loc(r)["page"] for r in of(recs, "container")] == [1, 3] and "MACRO-SECRET" not in str(recs) and "HALT" not in str(recs)


def test_embedded_objects_and_external_links_are_counted_not_followed():
    rel = ('<Relationship Id="rIdX" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/externalLink" '
           'Target="externalLinks/externalLink1.xml"/>').encode()
    link = f'<externalLink xmlns="{MAIN}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><externalBook r:id="rId1"/></externalLink>'
    link_rels = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" '
                 'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/externalLinkPath" '
                 'Target="file:///C:/secret/other.xlsx" TargetMode="External"/></Relationships>')
    data = patch(book(清單=lots(3)), xl__embeddings__oleObject1_dot_bin=b"\xd0\xcf\x11\xe0 fake ole", xl__embeddings__Book2_dot_xlsx=b"PK",
                 xl__externalLinks__externalLink1_dot_xml=link.encode(), xl__externalLinks___rels__externalLink1_dot_xml_dot_rels=link_rels.encode(),
                 xl___rels__workbook_dot_xml_dot_rels=lambda x: x.replace(b"</Relationships>", rel + b"</Relationships>"))
    result, recs, _ = xl(data)
    assert "2 個內嵌的物件" in check(result, "unsupported_embedded").detail and "1 個外部連結" in check(result, "external_link").detail
    assert "secret" not in str(recs)


def test_pivot_tables_are_read_from_the_cells_on_screen():
    """pivot table：讀畫面上的 cell，info pivot_cache_not_read。pivot 的定義與快取由 openpyxl 讀入，這裡只輸出 cell。"""
    pivot = (f'<pivotTableDefinition xmlns="{MAIN}" name="P1" cacheId="1" dataCaption="值" applyNumberFormats="0" applyBorderFormats="0" '
             'applyFontFormats="0" applyPatternFormats="0" applyAlignmentFormats="0" applyWidthHeightFormats="1">'
             '<location ref="A1:B3" firstHeaderRow="1" firstDataRow="1" firstDataCol="1"/><pivotFields count="0"/></pivotTableDefinition>')
    cache = (f'<pivotCacheDefinition xmlns="{MAIN}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
             'recordCount="0"><cacheSource type="worksheet"><worksheetSource ref="A1:B3" sheet="清單"/></cacheSource>'
             '<cacheFields count="0"/></pivotCacheDefinition>')
    R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    data = patch(book(清單=[["區域", "合計"], ["北", 3], ["南", 4]]),
                 xl__pivotTables__pivotTable1_dot_xml=pivot.encode(), xl__pivotCache__pivotCacheDefinition1_dot_xml=cache.encode(),
                 xl__worksheets___rels__sheet1_dot_xml_dot_rels=(
                     '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                     f'<Relationship Id="rId1" Type="{R}/pivotTable" Target="../pivotTables/pivotTable1.xml"/></Relationships>').encode(),
                 xl___rels__workbook_dot_xml_dot_rels=lambda x: x.replace(b"</Relationships>",
                                                                         f'<Relationship Id="rIdP" Type="{R}/pivotCacheDefinition" '
                                                                         'Target="pivotCache/pivotCacheDefinition1.xml"/></Relationships>'.encode()),
                 xl__workbook_dot_xml=lambda x: x.replace(b"<calcPr", f'<pivotCaches><pivotCache xmlns:r="{R}" cacheId="1" r:id="rIdP"/>'
                                                          '</pivotCaches><calcPr'.encode()))
    result, recs, _ = xl(data)
    assert "pivot_cache_not_read" in codes(result) and "南" in of(recs, "table")[0]["payload"]["text"]


# ---- 6.5 顯示字串：研究 E1 的 workbook 與 LibreOffice 的參照 ----

EXCEL = {"d-mmm-yy": "5-Jan-26", "h:mm AM/PM": "1:07 PM"}  # 這兩個照 Excel 的寫法（同 tests/test_numfmt.py）
LOCALE = {"[$-zh-TW]e/m/d", '[$-404]e"年"m"月"d"日"', "mm-dd-yy"}  # 依地區而變：寫 ISO 8601（design 7.2）


@pytest.mark.parametrize("epoch1904", [False, True])
def test_number_formats_match_the_reference_workbook(tmp_path, epoch1904):
    """6.5：e1_make_formats.py 產生的 workbook，每個 cell 的 text 和 fmt1900.csv（fmt1904.csv）相同。
    日期與 ISO 8601 不同時 text 後面加「（ISO 8601）」（design 7.2），比對時去掉這個括號。
    d-mmm-yy 與 h:mm AM/PM 照 Excel 的寫法，三個依地區而變的格式寫 ISO 8601（同 tests/test_numfmt.py）。"""
    lab = runpy.run_path(str(LAB / "e1_make_formats.py"))
    path = tmp_path / "fmt.xlsx"
    lab["build"](str(path), epoch1904)
    ref = list(csv.reader((LAB / "lo" / ("fmt1904.csv" if epoch1904 else "fmt1900.csv")).open(encoding="utf-8")))
    result, recs, _ = xl(path.read_bytes())
    (t,) = of(recs, "table")
    grid_ = tables_layout(t)
    same, rows = 0, []
    for r, (fmt, expected) in enumerate(ref):
        cell = grid_[r][1]
        shown = cell["text"].split("（")[0] if cell.get("date") else cell["text"]
        expected = "2026-01-05" if fmt in LOCALE else EXCEL.get(fmt, expected).replace("\u2007", " ")  # LibreOffice 以 figure space 補 ?
        same += shown == expected
        rows.append((fmt, expected, cell["text"]))
    print(f"\n相符 {same} / {len(ref)}（{'1904' if epoch1904 else '1900'}）")
    for row in rows:
        print("| `%s` | `%s` | `%s` |" % row)
    assert same == len(ref) == len(lab["CASES"]) == 41


def tables_layout(t) -> list[list[dict]]:
    """表格的 cell 依列欄排成二維陣列（含表頭列）。"""
    from kmp import tables as tb
    grid_ = tb.layout(t["payload"]["cells"])
    return [[grid_.get((r, c), {"text": ""}) for c in range(t["payload"]["cols"])] for r in range(t["payload"]["rows"])]


# ---- 完整的例子：一張清單、一張報表、一個 chart、一張圖片、一個註解、一個隱藏的 sheet、一個文字方塊 ----

SHAPE = ('<xdr:twoCellAnchor xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
         'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><xdr:from><xdr:col>6</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>1</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>'
         '<xdr:to><xdr:col>9</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>4</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>'
         '<xdr:sp><xdr:nvSpPr><xdr:cNvPr id="90" name="說明"/><xdr:cNvSpPr txBox="1"/></xdr:nvSpPr><xdr:spPr/>'
         '<xdr:txBody><a:bodyPr/><a:p><a:r><a:t>良率低於 90% 時通知製程工程師</a:t></a:r></a:p></xdr:txBody></xdr:sp><xdr:clientData/></xdr:twoCellAnchor>')


def example_book() -> bytes:
    from openpyxl.chart import BarChart, Reference
    from openpyxl.drawing.image import Image as XLImage

    def build(wb):
        ws = wb["清單"]
        for r in range(2, 27):
            ws.cell(r, 2).number_format, ws.cell(r, 3).number_format = "yyyy/m/d", "0.0%"
        ws["A3"].comment = Comment("作者甲:\n這一批重測過", "作者甲")
        rep = wb["月報"]
        ch = BarChart()
        ch.title = "營收"
        ch.add_data(Reference(rep, min_col=2, min_row=1, max_row=3), titles_from_data=True)
        ch.set_categories(Reference(rep, min_col=1, min_row=2, max_row=3))
        rep.add_chart(ch, "E2")
        rep.add_image(XLImage(io.BytesIO(png_bytes((60, 40), (20, 120, 200, 255)))), "A8")
        wb["備查"].sheet_state = "hidden"
    data = book(build, 清單=lots(), 月報=[["區域", "營收"], ["北", 120], ["南", 80], ["合計", 200]], 備查=[["機密", 1]])
    drawing = next(n for n in zipfile.ZipFile(io.BytesIO(data)).namelist() if n.startswith("xl/drawings/drawing") and n.endswith(".xml"))
    return patch(data, **{drawing.replace("/", "__").replace(".", "_dot_"): lambda x: x.replace(b"</wsDr>", SHAPE.encode() + b"</wsDr>")})


def test_complete_example_nodes_and_checks():
    result, recs, blobs = xl(example_book())
    print()
    for r in recs:
        p, l = r["payload"], loc(r)
        what = p.get("title") or p.get("text", "")
        print(f"{l['page']} {l['order']:>2} {kind(r):<9} {l.get('anchor', ''):<22} {l.get('range', ''):<7} {p.get('visibility')}"
              f"{'/' + p['retained_as'] if 'retained_as' in p else ''} {p.get('layout', '')} {what.splitlines()[0][:40] if what else ''}")
    for c in result.checks:
        print(f"{c.level:<7} {c.code:<22} {c.detail}")
    assert [(loc(r)["page"], kind(r)) for r in recs] == [
        (1, "container"), (1, "text"), (1, "table"), (1, "text"),
        (2, "container"), (2, "text"), (2, "table"), (2, "chart"), (2, "text"), (2, "picture")]
    assert [t["payload"]["layout"] for t in of(recs, "table")] == ["list", "report"]
    assert of(recs, "text", 2)[1]["payload"]["text"] == "良率低於 90% 時通知製程工程師"
    assert {"table_layout", "hidden_sheet_skipped"} <= codes(result) and "機密" not in str(recs) and "作者甲" not in str(recs)
    assert not violations(recs, blobs.__getitem__)


def test_xlsx_limits_reject_truncate_and_warn():
    """清單超過 list_max_rows、表超過 max_cols：預設拒收，truncate 時只讀前面並在頁上、warning、表格寫明。報表超過 report_max_rows 時 large_report。"""
    data = book(清單=lots(30))
    assert rejected(data, "a.xlsx", list_max_rows=10).code == "too_many_rows"
    assert rejected(data, "a.xlsx", max_cols=2).code == "too_many_cols"
    result, recs, _ = xl(data, list_max_rows=10, on_limit="truncate")
    (t,) = of(recs, "table")
    assert t["payload"]["total_rows"] == 30 and t["payload"]["rows"] == 11 and loc(t)["range"] == "A1:C11"
    assert "〔已截斷：本 sheet 有 30 列，只讀前 10 列〕" in [r["payload"]["text"] for r in of(recs, "text")]
    assert "sheet_truncated" in codes(result)
    rows = [r["payload"]["values"]["row"] for r in compose_xlsx(data, list_max_rows=10, on_limit="truncate") if r["type"] == "core/row@0"]
    assert rows == list(range(2, 12))
    result, _, _ = xl(book(月報=[["區域", "營收"]] + [[f"R{i}", i] for i in range(8)] + [["合計", 28]]), report_max_rows=5)
    assert check(result, "large_report").level == "warning"


def test_layout_overrides_by_file_and_sheet_name():
    data = book(明細=lots(5), 其他=lots(5))
    result, recs, _ = xl(data, "季報.xlsx", layout_overrides=[{"file": "季報*", "sheet": "明細", "layout": "list"}])
    assert [t["payload"]["layout"] for t in of(recs, "table")] == ["list", "report"]
    assert "layout_overrides" in [c.detail for c in result.checks if c.code == "table_layout"][0]


def test_merged_cell_across_two_blocks_joins_them():
    """合併的 cell 跨越兩個區塊的邊界時，兩塊連成一張表（合併的範圍算有內容）。"""
    def build(wb):
        ws = wb.active
        ws["A1"], ws["B1"], ws["A2"], ws["B2"] = "甲", "乙", 1, 2
        ws["D1"], ws["D2"] = "丙", 3
        ws["B4"] = "跨越"
        ws.merge_cells("B3:D3")
        ws["B3"] = "合併"
    _, recs, _ = xl(book(build))
    assert [loc(t)["range"] for t in of(recs, "table")] == ["A1:D4"]


@pytest.mark.parametrize("edit, code", [
    ({"xl__richData__rdrichvalue_dot_xml": b"<x/>"}, "unsupported_cell_image"),
    ({"xl__diagrams__data1_dot_xml": b"<x/>"}, "unsupported_smartart"),
    ({"xl__worksheets__sheet1_dot_xml": lambda x: x.replace(b"</worksheet>", b'<picture xmlns:r="http://schemas.openxmlformats.org/'
                                                             b'officeDocument/2006/relationships" r:id="rIdBg"/></worksheet>')},
     "unsupported_background"),
    ({"xl__worksheets__sheet1_dot_xml": lambda x: x.replace(b"</worksheet>", b'<extLst><ext uri="{05C60535-1F16-4fd2-B633-F4F36F0B64E0}">'
                                                             b'<x14:sparklineGroups xmlns:x14="http://schemas.microsoft.com/office/'
                                                             b'spreadsheetml/2009/9/main"><x14:sparklineGroup/></x14:sparklineGroups>'
                                                             b'</ext></extLst></worksheet>')}, "unsupported_sparkline"),
])
def test_unread_objects_leave_a_fixed_code(edit, code):
    result, recs, _ = xl(patch(book(清單=lots(3)), **edit))
    assert of(recs, "table") and code in codes(result)


def test_chartex_and_hidden_objects_in_the_drawing():
    from openpyxl.drawing.image import Image as XLImage
    cx = ('<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"><mc:Choice Requires="cx1">'
          '<xdr:graphicFrame xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"><xdr:nvGraphicFramePr>'
          '<xdr:cNvPr id="7" name="瀑布圖"/></xdr:nvGraphicFramePr><a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
          '<a:graphicData><cx:chart xmlns:cx="http://schemas.microsoft.com/office/drawing/2014/chartex" r:id="rId9" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/></a:graphicData></a:graphic></xdr:graphicFrame>'
          '</mc:Choice><mc:Fallback><xdr:sp xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"><xdr:txBody>'
          '<a:p xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:r><a:t>This chart isn\'t available</a:t></a:r></a:p>'
          '</xdr:txBody></xdr:sp></mc:Fallback></mc:AlternateContent>')

    def build(wb):
        wb.active.add_image(XLImage(io.BytesIO(png_bytes())), "E1")
    data = book(build, 清單=lots(3))
    drawing = lambda x: x.replace(b"</oneCellAnchor>", cx.encode() + b"</oneCellAnchor>", 1).replace(b'name="Image 1"', b'name="Image 1" hidden="1"')
    result, recs, _ = xl(patch(data, xl__drawings__drawing1_dot_xml=drawing))
    assert "unsupported_chartex" in codes(result) and "isn't available" not in str(recs)
    assert not of(recs, "picture") and "hidden_objects_skipped" in codes(result)
    assert len(of(xl(patch(data, xl__drawings__drawing1_dot_xml=drawing), hidden="include")[1], "picture")) == 1


# ---- xls（第 8 階段，design 4.8）----

import shutil


def test_xls_by_content(monkeypatch):
    """副檔名是 xls：檔頭是 zip 時照 xlsx 讀，不轉檔。HTML 或 csv 文字拒收 format_mismatch。
    有 FILEPASS 的 xls 在轉檔前拒收 encrypted（legacy_password）。沒有 LibreOffice 時拒收 converter_missing。"""
    from .test_safety import biff
    monkeypatch.setenv("KMP_NO_TOOLS", "1")
    result, recs, _ = xl(book(S=[["機台", "良率"], ["EX-07", 0.95]]), "a.xls")
    assert grid(table(recs))[1] == [["EX-07", "0.95"]] and "converted_from_legacy" not in codes(result)
    for data, code, detail in [(b"<html><table><tr><td>EX-07</td></tr></table></html>", "format_mismatch", None),
                               (to_csv(ROWS).encode(), "format_mismatch", None),
                               (biff(0x002F), "encrypted", "legacy_password"),
                               (biff(0x00E1), "converter_missing", None)]:
        e = rejected(data, "a.xls")
        assert (e.code, e.detail) == (code, detail) and "EX-07" not in str(e)


def legacy_book() -> bytes:
    """openpyxl 產生的 workbook 以 LibreOffice 轉成 xls：一般的值、number format、合併、隱藏的 sheet、formula 與 volatile 函式。"""
    from kmp import office

    def build(wb):
        ws = wb["量測"]
        ws["C1"], ws["C2"], ws["C3"] = "兩倍", "=B2*2", "=B3*2"
        ws["B2"].number_format = ws["B3"].number_format = "0.0%"
        ws["E1"], ws["E2"], ws["E3"] = "時間", "=NOW()", "=RAND()"
        wb["備查"].sheet_state = "veryHidden"
    return office.convert(book(build, 量測=[["機台", "良率"], ["EX-07", 0.952], ["EX-08", 0.871]], 備查=[["x"]]), "xlsx", "xls")


@pytest.mark.skipif(not office.find(), reason="需要 LibreOffice")
def test_xls_is_converted_and_read_like_xlsx():
    """xls 轉成 xlsx 後照 4.6 處理，info converted_from_legacy。LibreOffice 載入 xls 時重算 formula：留 warning legacy_recalculated，
    volatile 函式（NOW、RAND）的值是轉檔時算的，不是原檔的快取值，text 留空。"""
    result, recs, blobs = xl(legacy_book(), "a.xls")
    assert {"converted_from_legacy", "legacy_recalculated", "hidden_sheet_skipped"} <= codes(result)
    assert [(loc(r)["page"], r["payload"]["title"]) for r in of(recs, "container")] == [(1, "量測")]
    assert "第 2 個" in check(result, "hidden_sheet_skipped").detail  # veryHidden 轉檔後可能變成 hidden，預設仍略過
    t, times = of(recs, "table")  # 中間隔一欄空白：左右兩張表
    assert at_cell(t, 1, 1)["text"] == "95.2%" and at_cell(t, 1, 2)["formula"] == "=B2*2" and at_cell(t, 1, 2)["value"] == pytest.approx(1.904)
    volatile = [c for c in times["payload"]["cells"] if c.get("formula") in ("=NOW()", "=RAND()")]
    assert len(volatile) == 2 and all((c["text"], c["value"]) == ("", None) for c in volatile)
    assert "2 個" in check(result, "legacy_recalculated").detail
    assert all(s["id"] == "src" for r in recs for s in r["lineage"]["support"])
    assert not violations(recs, blobs.__getitem__)


# ---- EMF、WMF 圖片（第 8 階段，design 4.6）----

def with_vector(blob: bytes, ext: str) -> bytes:
    """一張錨定在 B2 的圖片，內容換成 EMF 或 WMF。"""
    from openpyxl.drawing.image import Image as XLImage

    def build(wb):
        wb.active.add_image(XLImage(io.BytesIO(png_bytes())), "B2")
        wb.active["A1"] = "示意圖"
    data = book(build)
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    media = next(n for n in names if n.startswith("xl/media/"))
    rels = next(n for n in names if n.startswith("xl/drawings/_rels/"))
    key = lambda n: n.replace("/", "__").replace(".", "_dot_")
    new = media.rsplit(".", 1)[0] + "." + ext
    return patch(data, **{key(media): None, key(new): blob,
                          key(rels): lambda old: old.replace(media.rsplit("/", 1)[1].encode(), new.rsplit("/", 1)[1].encode()),
                          key("[Content_Types].xml"): lambda old: old.replace(b"</Types>", f'<Default Extension="{ext}" ContentType="image/x-{ext}"/></Types>'.encode())})


RED_SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="120" height="80"><rect width="120" height="80" fill="#ff0000"/></svg>'


def test_vector_picture_without_libreoffice_is_skipped(monkeypatch):
    """LibreOffice 不可用時略過＋unsupported_image（design 4.6）。"""
    monkeypatch.setenv("KMP_NO_TOOLS", "1")
    import struct
    header = struct.pack("<II4i4i4sIIIHHIIIIIII", 1, 88, 0, 0, 99, 99, 0, 0, 2645, 2645, b" EMF", 0x10000, 108, 2, 1, 0, 0, 0, 0,
                         1024, 768, 320, 240)  # EMR_HEADER（MS-EMF 2.3.4.2），之後是 EMR_EOF
    emf = header + struct.pack("<IIIII", 14, 20, 0, 16, 20)
    result, recs, _ = xl(with_vector(emf, "emf"))
    assert not of(recs, "picture") and "LibreOffice" in check(result, "unsupported_image").detail


@pytest.mark.skipif(not office.find(), reason="需要 LibreOffice")
@pytest.mark.parametrize("ext", ["emf", "wmf"])
def test_vector_picture_is_converted_to_png(ext):
    """EMF、WMF 以 kmp.office 轉成 PNG。測試的 EMF、WMF 由 LibreOffice 從一張紅色的 SVG 轉出。"""
    from PIL import Image
    from kmp import office
    blob = office.convert(RED_SVG, "svg", ext)
    result, recs, blobs = xl(with_vector(blob, ext))
    (pic,) = of(recs, "picture")
    im = Image.open(io.BytesIO(blobs[pic["payload"]["asset"]])).convert("RGB")
    assert pic["payload"]["media_type"] == "image/png" and im.getpixel((im.width // 2, im.height // 2)) == (255, 0, 0)
    assert "unsupported_image" not in codes(result) and loc(pic)["range"].startswith("B2")
