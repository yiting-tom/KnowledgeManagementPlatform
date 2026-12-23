"""Extract 試算表（design 4.6、4.7、4.8、5.4、6）：csv、xlsx、xlsm、xls。不呼叫 model，不連線，不讀文件屬性。

csv：
- 開檔前以 kmp.safety 檢查大小、其他格式的簽章、編碼。拒收以固定代碼回報，訊息不帶檔案內容。
- 分隔符號從前 64 KB 判斷，候選只有逗號、分號、Tab、|：以每個候選切開，選各列欄數最一致的（同分時照候選的順序）。
  每個候選都只切出 1 欄時用逗號，info csv_dialect_guessed。csv.Sniffer 會被引號內的分號帶偏，所以不用它。
- 引號與欄內換行交給 csv 模組。引號沒有關上時拒收 corrupt_file。關上的引號後面還有字時寬鬆地讀，info csv_quote_lenient。
- 整個檔一頁（kind: sheet），sheet 名稱是「CSV」。每筆 locator 的 label 是「sheet「CSV」」（design 6），anchor 以「sheet:CSV」開頭。
- 列號是 csv 的第幾筆紀錄，與用 Excel 開啟時的列相同。空白列沒有 cell，其他列的列號不變。
- 表頭：預設第一列。開頭的說明列（非空的格不超過常見欄數的三分之一）輸出成文字，表頭從下一列起。
  第一列每個值都是數字或日期、且和下面的資料同型時，判成沒有表頭（header_rows 是 0）。
- 值照原字串，以 =、+、-、@ 開頭的值也一樣。rdb 的型別由 core.compose.sheets 正規化（design 5.3）。
- csv 一律是資料清單（layout: list）。layout_overrides 可以改成報表。每張表留 info table_layout。
- 資料列超過 list_max_rows、欄數超過 max_cols 時，預設拒收。on_limit: truncate 時只讀前面，並在頁上、warning sheet_truncated、
  表說明與表卡寫明（表格的 total_rows 是原有的列數）。

xlsx、xlsm（design 4.6）：
- 開檔前：kmp.safety 檢查大小、加密、檔頭、zip 的上限。再串流讀每個 XML part（不建樹）：有 DTD 就拒收 xml_dtd，
  Strict OOXML 拒收 strict_ooxml，並計算 cell 數。cell 數是每個 sheet 的 <dimension> 宣告的範圍與實際的 <c> 數取大的，
  超過 max_cells 時拒收 too_many_cells。所以 openpyxl 開檔之前就擋下，<dimension> 缺少或說謊時也擋得住。
- 一個 sheet 一頁，頁碼是 sheet 在 workbook 的順序（含隱藏與略過的 sheet）。label 是「sheet「名稱」」，表格的 anchor 是「sheet:名稱」。
- 讀法：openpyxl 一般模式讀一次（快取值、合併、隱藏、Table 物件、註解、凍結窗格），日期留成序號，由 kmp.tables 依 number format 換算。
  formula 以 read_only 模式串流讀，只留有 formula 的 cell。圖片、chart、圖形以 zipfile 加 kmp.safety.parse_xml 讀 drawing。
- 表：Table 物件各成一張表（清單）。其餘以四方向的連通區塊切開，左右不合併。上下只隔一列空白、欄相同、下方第一列不是全文字時併成一張。
  只有一列的區塊輸出成文字。清單或報表由 kmp.sheets.judge 判斷。cell 的 text 是 kmp.tables.show 的顯示寫法，value 是原始的值。
- 隱藏的 sheet、列、欄預設不輸出，只記數量與位置（不記 sheet 名稱）。hidden: include 時輸出並標記。
- 註解輸出內文，不輸出作者，去掉 Excel 加在內文開頭的「作者名稱:」。macro、外部連結、內嵌的物件不讀，只記數量。

xls（design 4.8）：
- 檔頭是舊版 Office（CFB）時以 kmp.office 轉成 xlsx，再照 xlsx 處理，info converted_from_legacy。檔頭是 zip 時直接讀。
  其他內容（HTML、csv 文字）拒收 format_mismatch。有 FILEPASS 的檔在轉檔前拒收 encrypted。
- LibreOffice 載入 xls 時重算全部的 formula（實測 26.2，沒有設定可以關掉），原檔的快取值不會留下。所以留 warning legacy_recalculated。
  用到 volatile 函式（NOW、TODAY、RAND 等）或外部參照的 formula，值是轉檔當下算的，text 留空、value 是 null。
"""
import csv
import datetime
import fnmatch
import io
import posixpath
import re
import warnings
import zipfile
from collections import Counter

from openpyxl import load_workbook
from openpyxl.reader.excel import ExcelReader
from openpyxl.utils import column_index_from_string, range_boundaries

from kmp import images, office, safety, sheets, tables
from kmp.plugin import Check, Draft, StageResult

SHEET = "CSV"           # csv 的 sheet 名稱（design 4.7）
LABEL = f"sheet「{SHEET}」"
SNIFF = 64 * 1024       # 判斷分隔符號時讀的字數
DELIMITERS = ",;\t|"
PREAMBLE_MAX = 10       # 表頭之前最多幾列說明
PEEK = 200              # 算常見欄數時看的列數
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")  # C0 控制字元，保留 Tab、換行（PostgreSQL 的文字不收 NUL）


class _Unclosed(Exception):
    pass


def _rows(text: str, delimiter: str, strict: bool, cap: int):
    """（[(列號, 值)], 非空白列的總數）。只留前 cap 個非空白列，其餘只計數。strict 時引號錯誤丟出 csv.Error。"""
    kept, total = [], 0
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=strict)
    try:
        for n, row in enumerate(reader, 1):
            if any(v.strip() for v in row):
                total += 1
                if len(kept) < cap:
                    kept.append((n, [v.replace("\r\n", "\n").replace("\r", "\n") for v in row]))
    except csv.Error as exc:
        if "unexpected end of data" in str(exc):
            raise _Unclosed(reader.line_num) from None
        raise
    return kept, total


def _delimiter(text: str) -> str | None:
    """各列欄數最一致的分隔符號。每個候選都只切出 1 欄時回傳 None。"""
    sample = text[:SNIFF]
    def score(d):
        rows = [r for r in csv.reader(io.StringIO(sample, newline=""), delimiter=d) if r]
        rows = rows[:-1] if len(text) > SNIFF and len(rows) > 1 else rows  # 讀到一半的最後一列不算
        width, n = Counter(map(len, rows)).most_common(1)[0]
        return width > 1, n / len(rows), width
    scores = {d: score(d) for d in DELIMITERS}
    best = max(DELIMITERS, key=lambda d: (scores[d], -DELIMITERS.index(d)))
    return best if scores[best][0] else None


def _width(row: list[str]) -> int:
    """去掉尾端空格後的欄數。"""
    n = len(row)
    while n and not row[n - 1].strip():
        n -= 1
    return n


def _headerless(first: list[str], below: list[list[str]]) -> bool:
    """第一列每個值都是數字或日期，且每一欄和下面幾列最常見的型別相同（design 4.7）。"""
    kinds = [sheets.kind(v) for v in first]
    if not any(kinds) or any(k not in ("number", "date", None) for k in kinds):
        return False
    for c, k in enumerate(kinds):
        seen = [x for r in below if c < len(r) and (x := sheets.kind(r[c]))]
        if k and seen and Counter(seen).most_common(1)[0][0] != k:
            return False
    return bool(below)


def extract(data: bytes, src: dict, cfg: dict) -> tuple[list[Draft], list[Check]]:
    sid, checks = src["id"], []
    note = lambda level, code, detail: checks.append(Check(level, code, sid, detail))
    safety.check_size(data)
    text, _ = safety.decode_text(data, tuple(cfg["encodings"])) if data.strip() else ("", "")
    if removed := len(CONTROL.findall(text)):
        text = CONTROL.sub("", text)
        note("info", "control_chars_removed", f"移除 {removed} 個控制字元")
    if not text.strip():
        safety.reject("empty_file", "檔案沒有可讀的文字。請確認檔案內容後重新上傳。")
    if not (delimiter := _delimiter(text)):
        delimiter = ","
        note("info", "csv_dialect_guessed", "判斷不出分隔符號（每列都只有 1 欄），用逗號")
    # 只留表頭以前的列與 list_max_rows 列資料。資料列的總數照常計數
    # ponytail: 整份文字先解碼在記憶體（上限 max_bytes）。要更省記憶體時改成依編碼逐段解碼
    csv.field_size_limit(max(csv.field_size_limit(), len(text) + 1))  # 很長的 cell：預設上限 131,072 字
    cap = PREAMBLE_MAX + 2 + cfg["list_max_rows"]
    try:
        try:
            kept, total = _rows(text, delimiter, True, cap)
        except csv.Error:  # 關上的引號後面還有字（"x"y）：寬鬆地讀
            kept, total = _rows(text, delimiter, False, cap)
            note("info", "csv_quote_lenient", "有引號用法不標準的 cell，照 csv 模組的寬鬆規則讀")
    except _Unclosed as exc:
        safety.reject("corrupt_file", f"引號沒有關上（讀到第 {exc.args[0]} 行仍沒有關上）。請確認檔案完整，或重新匯出後上傳。")
    if not kept:  # 只有分隔符號
        safety.reject("empty_file", "檔案沒有可讀的值。請確認檔案內容後重新上傳。")

    # 表頭之前的說明列
    modal = Counter(_width(r) for _, r in kept[:PEEK]).most_common(1)[0][0]
    skip = 0
    while skip < min(PREAMBLE_MAX, len(kept) - 1) and modal >= 2 and \
            sum(bool(v.strip()) for v in kept[skip][1]) <= max(1, modal // 3) and _width(kept[skip][1]) < modal:
        skip += 1
    if skip:
        note("info", "csv_preamble", f"表頭之前有 {skip} 列說明（第 {'、'.join(str(n) for n, _ in kept[:skip])} 列），輸出成文字")
    head = 0 if _headerless(kept[skip][1], [r for _, r in kept[skip + 1:skip + 6]]) else 1
    body = kept[skip + head:]
    count = total - skip - head  # 原檔的資料列數

    # 上限：欄數、列數
    cols = max(_width(r) for _, r in kept[skip:])
    advice = "請分割檔案，或把 {} 調高。"
    if message := safety.over("too_many_cols", cols, cfg["max_cols"], "欄", advice.format("max_cols"), cfg["on_limit"], what="本 sheet"):
        note("warning", "sheet_truncated", message)
        cols = cfg["max_cols"]
    truncated = safety.over("too_many_rows", count, cfg["list_max_rows"], "列", advice.format("list_max_rows"), cfg["on_limit"], what="本 sheet")
    if truncated:
        note("warning", "sheet_truncated", truncated)
        body = body[:cfg["list_max_rows"]]
    ragged = [n for n, r in kept[skip:skip + head + len(body)] if abs(_width(r) - modal) >= 2]
    if ragged:
        note("warning", "csv_ragged", f"{len(ragged)} 列的欄數與其他列差 2 欄以上（第 {'、'.join(map(str, ragged[:5]))} 列"
             + ("等" if len(ragged) > 5 else "") + "），缺的格補空白")
    if not body:
        note("info", "no_data_rows", "只有表頭，沒有資料列")

    # 表格：第 r 列是原檔的第（start + r）列。空白列沒有 cell
    start = kept[skip][0]
    end = body[-1][0] if body else start
    named = [(start, kept[skip][1])] if head else []
    cells = [{"row": n - start, "col": c, "text": v} for n, r in named + body for c, v in enumerate(r[:cols]) if v != ""]
    p = tables.finish(end - start + 1, cols, cells, head)
    heads = [tables.header(tables.layout(cells), head, c) for c in range(cols)]
    p["text"] = "\n".join(" | ".join(f"{heads[c]}: {v}" if heads[c] else v for c, v in enumerate((r + [""] * cols)[:cols])) for _, r in body)
    range_ = f"A{start}:{sheets.letter(cols)}{end}"
    override = next((o["layout"] for o in cfg["layout_overrides"]
                     if fnmatch.fnmatchcase(src["payload"]["filename"], o["file"]) and fnmatch.fnmatchcase(SHEET, o.get("sheet", "*"))), None)
    p["layout"] = override or "list"
    note("info", "table_layout", f"範圍 {range_}：{p['layout']}（" + ("layout_overrides" if override else "csv 一律是資料清單") + "）")
    if truncated:
        p["total_rows"] = count
    if p["layout"] == "report" and len(body) > cfg["report_max_rows"]:
        note("warning", "large_report", f"報表有 {len(body):,} 列，超過 report_max_rows（{cfg['report_max_rows']:,}）。"
             "每列會變成一筆事實。資料清單請不要用 layout_overrides 改成報表")

    at = lambda order, anchor, **x: [{"id": sid, "rev": src["version"]["rev"],
                                      "locator": {"page": 1, "kind": "sheet", "label": LABEL, "order": order, "anchor": anchor} | x}]
    out = [Draft("core/node.container@0", {"origin": "native", "visibility": "visible", "kind": "sheet", "title": SHEET}, at(0, f"sheet:{SHEET}")),
           Draft("core/node.text@0", {"origin": "program", "visibility": "visible", "text": SHEET, "role": "title"}, at(1, f"sheet:{SHEET}"))]
    for n, r in kept[:skip]:
        out.append(Draft("core/node.text@0", {"origin": "native", "visibility": "visible", "text": " ".join(v.strip() for v in r if v.strip()),
                                              "role": "body"}, at(len(out), f"sheet:{SHEET} row:{n}")))
    if truncated:
        out.append(Draft("core/node.text@0", {"origin": "program", "visibility": "visible", "role": "body",
                                              "text": f"〔已截斷：本 sheet 有 {count:,} 列，只讀前 {len(body):,} 列〕"}, at(len(out), f"sheet:{SHEET}")))
    out.append(Draft("core/node.table@0", {"origin": "native", "visibility": "visible"} | p, at(len(out), f"sheet:{SHEET}", range=range_)))
    return out, checks


# ---- xlsx、xlsm（design 4.6）----

NS = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
      "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
      "c": "http://schemas.openxmlformats.org/drawingml/2006/chart",
      "cx": "http://schemas.microsoft.com/office/drawing/2014/chartex",
      "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006"}
STRICT = "http://purl.oclc.org/ooxml/spreadsheetml/main"
SHEET_PARTS = ("xl/worksheets/", "xl/chartsheets/", "xl/macrosheets/", "xl/dialogsheets/")
MACRO_SHEETS = ("macrosheet", "xlMacrosheet", "xlIntlMacrosheet")
VECTOR = (".emf", ".wmf")
NEAR = ((1, 0), (-1, 0), (0, 1), (0, -1))
THREADED = re.compile(r"^\[Threaded comment\].*?\n\s*Comment:\s*\n", re.S)  # threaded comment 給舊版 Excel 的說明文字
SHOWN = 20  # check 的說明最多列出幾個位置
# 轉檔時重算會改變的 formula：volatile 函式與外部參照（[1]Sheet1!A1）。
# ponytail: 只看 formula 本身，不追引用它們的 cell（例 =A1*2，A1 是 =RAND()）。升級：建 cell 的依賴圖
VOLATILE = re.compile(r"\b(NOW|TODAY|RAND|RANDBETWEEN|RANDARRAY|OFFSET|INDIRECT|CELL|INFO)\s*\(|\[\d+\]", re.I)


def q(ns: str, tag: str) -> str:
    return f"{{{NS[ns]}}}{tag}"


def _local(tag: str) -> str:
    return tag.rpartition("}")[2]


def _area(ref: str) -> int:
    try:
        c0, r0, c1, r1 = range_boundaries(ref.split()[0])
        return (c1 - c0 + 1) * (r1 - r0 + 1)
    except Exception:  # 寫錯的 <dimension>：當成沒有，以實際的 <c> 數為準
        return 0


def _where(nums) -> str:
    nums = sorted(nums)
    return "、".join(map(str, nums[:SHOWN])) + ("等" if len(nums) > SHOWN else "")


def _ref(r: int, c: int) -> str:
    return f"{sheets.letter(c)}{r}"


def _range(top: int, left: int, bottom: int, right: int) -> str:
    return _ref(top, left) + ("" if (top, left) == (bottom, right) else ":" + _ref(bottom, right))


class _Serials(ExcelReader):
    """日期留成序號，由 kmp.tables 依 number format 換算。openpyxl 把序號 60 讀成 1900-02-28（和 59 相同），
    把超出範圍的序號讀成 #VALUE!，原始的值就不見了（design 4.6）。"""
    def read_worksheets(self):
        self.wb._date_formats, self.wb._timedelta_formats = set(), set()
        super().read_worksheets()


def _scan(z: zipfile.ZipFile, max_cells: int) -> dict[str, set[str]]:
    """開檔前串流讀每個 XML part（design 4.6）：DTD、Strict OOXML、cell 數。回傳 {sheet 的 part: 出現過的元素名稱}。"""
    found, done = {}, 0
    advice = "請把資料分成數個檔案，或刪除不需要的 sheet 後重新上傳。"
    for info in z.infolist():
        name = info.filename
        if not name.lower().endswith((".xml", ".rels", ".vml")):
            continue
        sheet = name.startswith(SHEET_PARTS) and "/_rels/" not in name
        tags, n = set(), {"area": 0, "cells": 0}

        def start(ns, tag, attrs, name=name, sheet=sheet, tags=tags, n=n):
            if ns == STRICT:
                safety.reject("strict_ooxml", "這是 Strict Open XML 格式的試算表。請以 Excel 另存成一般的「Excel 活頁簿」後重新上傳。")
            if not sheet:
                return
            tags.add(tag)
            if tag == "dimension":
                n["area"] = _area(attrs.get("ref", ""))
                safety.over("too_many_cells", done + n["area"], max_cells, "個 cell", advice)
            elif tag == "c":
                n["cells"] += 1
                if n["cells"] > n["area"] and not n["cells"] % 4096:  # <dimension> 缺少或比實際小
                    safety.over("too_many_cells", done + n["cells"], max_cells, "個 cell", advice, what="本檔至少")
        try:
            with z.open(info) as f:
                safety.scan_xml(f, start)
        except safety.Rejected:
            raise
        except Exception:  # CRC 錯誤、壓縮資料損壞
            safety.reject("corrupt_file", "檔案的內容讀不出來。請確認檔案完整，或重新匯出後上傳。")
        if sheet:
            done += max(n["area"], n["cells"])
            safety.over("too_many_cells", done, max_cells, "個 cell", advice)
            found[name] = tags
    return found


def _comment(text: str, authors: set[str]) -> str:
    """註解的內文：去掉 threaded comment 的說明文字，與 Excel 加在開頭的「作者名稱:」（design 4.6）。內文中的人名不動。"""
    text = THREADED.sub("", text.replace("\r\n", "\n"))
    for a in sorted(authors, key=len, reverse=True):
        for colon in (":", "："):
            if a and text.startswith(a + colon):
                return text[len(a) + 1:].strip()
    return text.strip()


def extract_xlsx(data: bytes, src: dict, cfg: dict, put, recalculated: bool = False) -> tuple[list[Draft], list[Check]]:
    """recalculated：data 是 LibreOffice 由 xls 轉出的，formula 的值是轉檔時重算的（design 4.8）。"""
    sid, checks, out = src["id"], [], []
    note = lambda level, code, detail: checks.append(Check(level, code, sid, detail))
    if not data:
        safety.reject("empty_file", "檔案是空的。請確認檔案內容後重新上傳。")
    safety.check_office(data)
    z = zipfile.ZipFile(io.BytesIO(data))
    names = set(z.namelist())
    if "xl/workbook.xml" not in names:
        safety.reject("format_mismatch", "內容是 Office 的 zip，但不是 Excel 的 workbook（沒有 xl/workbook.xml）。請確認副檔名後重新上傳。")
    # ponytail: max_cells 最大 1,000,000。openpyxl 一般模式一次讀進全部的 cell，實測 100 萬個 cell 最大記憶體約 1.7 GB（500 萬沒有實測，推算約 8 GB）。
    # 升級路徑：改成串流讀取（read_only 模式逐列讀，合併與隱藏另外由 XML 取得），再放寬上限。
    tags = _scan(z, cfg["max_cells"])

    def rels(part: str) -> dict[str, tuple[str, str | None]]:
        """{rId: (關係的種類, part 的路徑)}。外部的目標是 None。"""
        path = posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")
        if path not in names:
            return {}
        out = {}
        for rel in safety.parse_xml(z.read(path)):
            target, kind = rel.get("Target", ""), rel.get("Type", "").rsplit("/", 1)[-1]
            out[rel.get("Id")] = (kind, None if rel.get("TargetMode") == "External" else
                                  target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(posixpath.dirname(part), target)))
        return out

    book = safety.parse_xml(z.read("xl/workbook.xml"))
    links = rels("xl/workbook.xml")
    pr, calc = book.find(q("main", "workbookPr")), book.find(q("main", "calcPr"))
    epoch1904 = pr is not None and pr.get("date1904") in ("1", "true")
    stale = calc is not None and calc.get("fullCalcOnLoad") in ("1", "true")
    entries = [(page, s.get("name", ""), s.get("state", "visible"), *links.get(s.get(q("r", "id")), ("", None)))
               for page, s in enumerate(book.iter(q("main", "sheet")), 1)]
    external = sum(kind == "externalLink" for kind, _ in links.values())
    try:
        with warnings.catch_warnings():  # openpyxl 對不支援的延伸元素發警告，內容另外由 _scan 的元素名稱判斷
            warnings.simplefilter("ignore")
            reader = _Serials(io.BytesIO(data), data_only=True)
            reader.read()
            wb = reader.wb
            ro = load_workbook(io.BytesIO(data), read_only=True)  # formula：串流讀，只留有 formula 的 cell
            formulas = {(ws.title, c.row, c.column): str(getattr(c.value, "text", c.value))
                        for ws in ro.worksheets for row in ws.iter_rows() for c in row if c.data_type == "f"}
            ro.close()
    except safety.Rejected:
        raise
    except Exception:
        safety.reject("corrupt_file", "workbook 讀不出來。請確認檔案完整，或以 Excel 重新存檔後上傳。")

    hide, overrides = cfg["hidden"] == "exclude", [o for o in cfg["layout_overrides"]
                                                     if fnmatch.fnmatchcase(src["payload"].get("filename", ""), o["file"])]
    counts = Counter()  # 整份檔的數量：formula_without_cache、date_out_of_range、number_format_fallback、圖片與 chart 的編號
    hidden_sheets = []

    def chart(part: str, wb_sheets) -> tuple[dict, bool]:
        """chart part → core/node.chart 的 payload 與有沒有值。數值先取快取，沒有快取時讀它參照的 cell。"""
        root = safety.parse_xml(z.read(part))
        ch = root.find(q("c", "chart"))
        texts = lambda el: "".join(t.text or "" for t in el.iter(q("a", "t"))) or "".join(v.text or "" for v in el.iter(q("c", "v")))
        title = texts(t).strip() if ch is not None and (t := ch.find(q("c", "title"))) is not None else ""

        def points(el) -> tuple[list, str]:
            """（[值], number format）。快取的 pt 依 idx 排。沒有快取時讀參照的範圍。"""
            if el is None:
                return [], "General"
            cache = next((x for x in el.iter() if _local(x.tag) in ("numCache", "strCache", "numLit", "strLit")), None)
            fmt = (cache.findtext(q("c", "formatCode")) if cache is not None else None) or "General"
            if cache is not None and (pts := cache.findall(q("c", "pt"))):
                n = int(cache.find(q("c", "ptCount")).get("val", len(pts))) if cache.find(q("c", "ptCount")) is not None else len(pts)
                vals = [None] * max(n, max(int(p.get("idx", 0)) for p in pts) + 1)
                for p in pts:
                    v = p.findtext(q("c", "v"))
                    vals[int(p.get("idx", 0))] = float(v) if _local(cache.tag).startswith("num") and v not in (None, "") else v
                return vals, fmt
            ref = el.findtext(f".//{q('c', 'f')}")
            sheet, _, cells = (ref or "").rpartition("!")
            sheet = sheet.strip("'").replace("''", "'")
            try:
                c0, r0, c1, r1 = range_boundaries(cells.replace("$", ""))
                ws = wb_sheets[sheet]  # 名稱 → openpyxl 的 sheet
                vals = [ws.cell(r, c).value for r in range(r0, r1 + 1) for c in range(c0, c1 + 1)]
                fmt = next((ws.cell(r, c).number_format for r in range(r0, r1 + 1) for c in range(c0, c1 + 1)), "General")
                return vals, fmt
            except Exception:  # 沒有參照、參照命名範圍或其他檔
                return [], "General"
        kind, series, lines = None, [], [title] if title else []
        plot = ch.find(q("c", "plotArea")) if ch is not None else None
        for group in (plot if plot is not None else []):
            if not _local(group.tag).endswith("Chart"):
                continue
            kind = kind or _local(group.tag).removesuffix("Chart").lower()
            for ser in group.findall(q("c", "ser")):
                name = texts(t).strip() if (t := ser.find(q("c", "tx"))) is not None else ""
                name = name or (str(v[0]) if (t is not None and (v := points(t)[0]) and v[0] is not None) else f"數列 {len(series) + 1}")
                if (x := ser.find(q("c", "xVal"))) is not None:
                    xs, xf = points(x)
                    ys, yf = points(ser.find(q("c", "yVal")))
                    pts = [{"x": a, "y": b} for a, b in zip(xs, ys) if isinstance(a, (int, float)) and isinstance(b, (int, float))]
                    shown = ", ".join(f"({tables.show(p['x'], xf)}, {tables.show(p['y'], yf)})" for p in pts)
                else:
                    cats, cf = points(ser.find(q("c", "cat")))
                    vals, vf = points(ser.find(q("c", "val")))
                    cats = [tables.show(c, cf) if c is not None else str(i + 1) for i, c in enumerate(cats)] or [str(i + 1) for i in range(len(vals))]
                    pts = [{"category": c, "y": v} for c, v in zip(cats, vals) if isinstance(v, (int, float)) and not isinstance(v, bool)]
                    shown = ", ".join(f"{p['category']}={tables.show(p['y'], vf)}" for p in pts)
                series.append({"name": name, "points": pts})
                lines.append(f"{name}: {shown}")
        payload = {"text": "\n".join(lines), "series": series} | ({"kind": kind} if kind else {}) | ({"title": title} if title else {})
        return payload, any(s["points"] for s in series)

    # openpyxl 依 workbook.xml 的順序讀有 part 的 sheet。以順序對應，不以名稱：openpyxl 會改掉只差大小寫的重複名稱（Data、data → data1）
    opx = iter(wb._sheets)
    sheet_of = {page: next(opx, None) for page, _, _, _, part in entries if part in names}
    by_name = {name: sheet_of.get(page) for page, name, *_ in entries}
    for page, name, state, kind, part in entries:
        label, hidden = f"sheet「{name}」", state in ("hidden", "veryHidden")
        if kind in MACRO_SHEETS:
            note("info", "macro_sheet_skipped", f"第 {page} 個 sheet 是 macro sheet（XLM），沒有讀也沒有執行")
            continue
        if hidden and hide:
            hidden_sheets.append(page)
            continue
        if kind not in ("worksheet", "chartsheet") or part is None:
            note("warning", "unsupported_sheet", f"第 {page} 個 sheet 的種類（{kind or '不明'}）不支援，沒有讀")
            continue
        base = {"origin": "native"} | ({"visibility": "retained", "retained_as": "hidden_container"} if hidden else {"visibility": "visible"})
        items = []  # (排序鍵, type, payload, anchor, range)：排序鍵是（列, 欄），註解排在最後
        at = lambda order, anchor, range_=None: [{"id": sid, "rev": src["version"]["rev"], "locator": {
            "page": page, "kind": "sheet", "label": label, "order": order, "anchor": anchor} | ({"range": range_} if range_ else {})}]
        out.append(Draft("core/node.container@0", base | {"kind": "sheet", "title": name}, at(0, f"sheet:{name}")))
        out.append(Draft("core/node.text@0", base | {"origin": "program", "text": name, "role": "title"}, at(1, f"sheet:{name}")))
        blocks = []  # 表格：(top, left, bottom, right, 欄的對照, 表內的表頭列數, 表頭文字, 每列第一欄的文字)
        hrows, hcols = set(), set()  # 隱藏的列與欄（chart sheet 沒有）
        srels = rels(part)

        def drawing(target: str) -> None:
            """drawing part 的圖片、chart、圖形（design 4.6、A10）。"""
            droot, drels = safety.parse_xml(z.read(target)), rels(target)

            def objects(el):
                for child in el:
                    t = _local(child.tag)
                    if t == "grpSp":
                        yield from objects(child)
                    elif t == "AlternateContent":  # 新版的物件在 Choice，Fallback 是給舊版的替代品
                        if (choice := child.find(q("mc", "Choice"))) is not None:
                            yield from objects(choice)
                    elif t in ("pic", "sp", "graphicFrame"):
                        yield child
            for anchor in droot:
                frm, to = anchor.find(q("xdr", "from")), anchor.find(q("xdr", "to"))
                pos = lambda el: (int(el.findtext(q("xdr", "row")) or 0) + 1, int(el.findtext(q("xdr", "col")) or 0) + 1)
                (r0, c0), (r1, c1) = (pos(frm), pos(to) if to is not None else pos(frm)) if frm is not None else ((0, 0), (0, 0))
                range_ = _range(r0, c0, r1, c1) if frm is not None else None
                for el in objects(anchor):
                    t, nv = _local(el.tag), next((x for x in el.iter() if _local(x.tag) == "cNvPr"), None)
                    if hide and ((nv is not None and nv.get("hidden") in ("1", "true")) or (r0 in hrows and r1 in hrows) or (c0 in hcols and c1 in hcols)):
                        counts["hidden_objects"] += 1
                        continue
                    key, anchor_ = (r0, c0), f"sheet:{name} {t}:{nv.get('id') if nv is not None else len(items)}"
                    if t == "sp":
                        paras = ["".join(x.text or "" for x in p.iter(q("a", "t"))) for p in el.iter(q("a", "p"))]
                        if text := "\n".join(paras).strip():
                            items.append((key, "core/node.text@0", {"text": text, "role": "body"}, anchor_, range_))
                    elif t == "pic":
                        blip = next(el.iter(q("a", "blip")), None)
                        if blip is None or blip.get(q("r", "embed")) not in drels:
                            counts["external_pictures"] += blip is not None and blip.get(q("r", "link")) is not None
                            continue
                        _, media = drels[blip.get(q("r", "embed"))]
                        where = f"第 {page} 個 sheet 的圖片（{range_ or '沒有錨定的 cell'}）"
                        if media is None or media not in names:
                            continue
                        raw = z.read(media)
                        if media.lower().endswith(VECTOR):  # EMF、WMF 以 LibreOffice 轉成 PNG（design 4.6）
                            try:
                                raw = office.picture(raw, media.rsplit(".", 1)[1].lower(), note=note)
                            except safety.Rejected as exc:
                                note("warning", "unsupported_image", f"{where}是 EMF 或 WMF，以 LibreOffice 轉成 PNG 失敗（{exc.code}），略過")
                                continue
                        try:
                            im = images.open_image(raw, cfg["max_pixels"])
                            safety.over("image_too_large", im.width * im.height, cfg["max_pixels"], "像素", "請縮小影像後重新上傳。", what=where)
                            im.load()
                            png = images.png(images.fit(images.to_rgb(im, lambda level, code, detail: note(level, code, f"{where}：{detail}")),
                                                        cfg["max_side"]))
                        except safety.Rejected as exc:
                            note("warning", "unsupported_image", f"{where}讀不出來，略過（{exc.code}）")
                            continue
                        except Exception:
                            note("warning", "unsupported_image", f"{where}讀不出來，略過（corrupt_file）")
                            continue
                        payload = {"asset": put(png, "image/png"), "media_type": "image/png"} | \
                            {k: v for k, v in (("name", nv.get("name")), ("alt", nv.get("descr"))) if nv is not None and v}
                        mid = ((r0 + r1) // 2, (c0 + c1) // 2)
                        for top, left, bottom, right, idx, head, heads, first in blocks:
                            if top <= mid[0] <= bottom and mid[1] in idx:  # 中心落在表格內：帶列欄與表頭
                                col = idx[mid[1]]
                                payload["cell"] = {"row": mid[0] - top, "col": col} | ({"col_header": heads[col]} if heads[col] else {}) | \
                                    ({"row_header": first[mid[0]]} if first.get(mid[0]) else {})
                        items.append((key, "core/node.picture@0", payload, anchor_, range_))
                    elif t == "graphicFrame":
                        if next(el.iter(q("cx", "chart")), None) is not None:
                            note("warning", "unsupported_chartex", f"第 {page} 個 sheet 有新式 chart（chartex，例如瀑布圖），沒有讀")
                        elif (ref := next(el.iter(q("c", "chart")), None)) is not None and (rel := drels.get(ref.get(q("r", "id")))) and rel[1] in names:
                            payload, values = chart(rel[1], by_name)
                            if not values:
                                note("warning", "chart_no_values", f"第 {page} 個 sheet 的 chart（{range_ or '整頁'}）讀不到數值")
                            items.append((key, "core/node.chart@0", payload, f"sheet:{name} chart:{nv.get('id') if nv is not None else len(items)}", range_))
                        elif any(_local(x.tag) == "relIds" for x in el.iter()):
                            note("warning", "unsupported_smartart", f"第 {page} 個 sheet 有 SmartArt，沒有讀")

        if kind == "chartsheet":
            for rk, target in srels.values():
                if rk == "drawing" and target in names:
                    drawing(target)
        else:
            if (ws := sheet_of[page]) is None:
                note("warning", "unsupported_sheet", f"第 {page} 個 sheet 讀不出來")
                continue
            sheet_tags = tags.get(part, set())
            hrows |= {r for r, d in ws.row_dimensions.items() if d.hidden}

            for key, d in ws.column_dimensions.items():
                if d.hidden:
                    lo = d.min or column_index_from_string(key)
                    hcols |= set(range(lo, (d.max or lo) + 1))
            occ = {rc for rc, cell in ws._cells.items() if cell.value not in (None, "") or (ws.title, *rc) in formulas}  # ponytail: openpyxl 的 _cells 不是公開的介面
            merged = [(m.min_row, m.min_col, m.max_row, m.max_col) for m in ws.merged_cells.ranges]
            spans = {(r0, c0): (r1, c1) for r0, c0, r1, c1 in merged}
            fnote = []

            def cell(r, c):
                """（payload, 判斷用的值）。"""
                cl, f = ws._cells[r, c], formulas.get((ws.title, r, c))
                v, fmt = cl.value, cl.number_format
                volatile = recalculated and f and VOLATILE.search(f)
                if volatile:  # 轉檔當下算的值，不是原檔的快取值
                    counts["legacy_volatile"] += 1
                    v = None
                d, judge_v = {}, v
                if v is None:  # formula 沒有快取值（程式產生的檔）：不當成空白或 0
                    counts["formula_without_cache"] += not volatile
                    text, value = "", None
                elif cl.data_type == "e":  # 錯誤值照原樣
                    text, value = v, None
                elif isinstance(v, str):
                    text, value = tables.show(v, fmt), v
                elif isinstance(v, bool):
                    text, value = tables.show(v, fmt), v
                elif isinstance(v, (datetime.date, datetime.time, datetime.timedelta)):  # t="d" 的 cell：openpyxl 一律轉成日期
                    text, value, d["date"] = tables.display(v, fmt), tables.iso(v), True
                else:
                    text = tables.display(v, fmt, epoch1904=epoch1904, notes=fnote)
                    when, value = tables.serial(v, fmt, epoch1904), v
                    if isinstance(when, datetime.timedelta):
                        value, judge_v = when / datetime.timedelta(hours=1), when
                    elif when is not None and when is not v:
                        value, judge_v, d["date"] = tables.iso(when), when, True
                d |= {"text": text, "value": value} | ({"formula": f} if f else {})
                if cl.hyperlink is not None and (link := cl.hyperlink.target or cl.hyperlink.location) and text:
                    d["spans"] = [{"start": 0, "end": len(text), "marks": ["link"], "link": link}]
                return d, judge_v

            # 表：Table 物件，其餘以四方向的連通區塊切開
            objs = []
            for t in ws.tables.values():
                c0, r0, c1, r1 = range_boundaries(t.ref)
                objs.append([r0, c0, r1, c1, t.headerRowCount if t.headerRowCount is not None else 1])
            in_obj = lambda r, c: any(o[0] <= r <= o[2] and o[1] <= c <= o[3] for o in objs)
            filled = {rc for rc in occ if not in_obj(*rc)}
            for r0, c0, r1, c1 in merged:
                if (r0, c0) in filled:
                    filled |= {(r, c) for r in range(r0, r1 + 1) for c in range(c0, c1 + 1)}
            boxes, seen = [], set()
            for start in sorted(filled):
                if start in seen:
                    continue
                stack, box = [start], [*start, *start]
                seen.add(start)
                while stack:
                    r, c = stack.pop()
                    box = [min(box[0], r), min(box[1], c), max(box[2], r), max(box[3], c)]
                    for dr, dc in NEAR:
                        if (n := (r + dr, c + dc)) in filled and n not in seen:
                            seen.add(n)
                            stack.append(n)
                boxes.append(box)
            # ponytail: 外框重疊的區塊（L 形）兩兩比對合併，O(區塊數²)。區塊很多時改成掃描線
            changed = True
            while changed:
                changed = False
                for i, a in enumerate(boxes):
                    for b in boxes[i + 1:]:
                        if a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]:
                            a[:] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
                            boxes.remove(b)
                            changed = True
                            break
                    if changed:
                        break
            boxes.sort()
            joined = []
            for b in boxes:  # 上下只隔一列空白、欄相同、下方第一列不是全文字：同一張表
                p = joined[-1] if joined else None
                if p and b[0] == p[2] + 2 and (b[1], b[3]) == (p[1], p[3]) and \
                        any(not isinstance(ws._cells[b[0], c].value, str) for c in range(b[1], b[3] + 1) if (b[0], c) in occ):
                    p[2] = b[2]
                else:
                    joined.append(b + [None])
            freeze = ws.freeze_panes and range_boundaries(ws.freeze_panes)[1] - 1  # 凍結的列數
            used = [r for r, _ in occ]
            span = (min(used), max(used)) if used else (0, -1)
            sheet_hrows = sorted(r for r in hrows if span[0] <= r <= span[1])
            ucols = [c for _, c in occ]
            sheet_hcols = sorted(c for c in hcols if min(ucols) <= c <= max(ucols)) if hcols and ucols else []
            if hide and (sheet_hrows or sheet_hcols):
                filt = ws.auto_filter.ref and range_boundaries(ws.auto_filter.ref)
                by_filter = [r for r in sheet_hrows if filt and filt[1] < r <= filt[3]]
                if sheet_hrows:
                    note("info", "hidden_rows_skipped", f"第 {page} 個 sheet 略過 {len(sheet_hrows)} 列隱藏的列（第 {_where(sheet_hrows)} 列"
                         + (f"，其中 {len(by_filter)} 列在篩選的範圍內" if by_filter else "") + "）。其他列的列號不變。設定 hidden: include 可以輸出")
                if sheet_hcols:
                    note("info", "hidden_cols_skipped", f"第 {page} 個 sheet 略過 {len(sheet_hcols)} 欄隱藏的欄（{'、'.join(sheets.letter(c) for c in sheet_hcols[:SHOWN])}"
                         + ("等" if len(sheet_hcols) > SHOWN else "") + " 欄）。設定 hidden: include 可以輸出")

            for top, left, bottom, right, head in sorted(joined + objs):
                rows = [r for r in range(top, bottom + 1) if not (hide and r in hrows)]
                cols = [c for c in range(left, right + 1) if not (hide and c in hcols)]
                if not rows or not cols:
                    continue
                payloads = {(r, c): cell(r, c) for r in rows for c in cols if (r, c) in occ}
                if not payloads:
                    continue
                range_ = _range(top, left, bottom, right)
                if len(rows) == 1 and head is None:  # 只有一列：文字
                    text = " ".join(d["text"] for (_, c), (d, _) in sorted(payloads.items()) if d["text"].strip())
                    if text:
                        items.append(((top, left), "core/node.text@0", {"text": text, "role": "body"}, f"sheet:{name} row:{top}", range_))
                    continue
                grid = [[payloads[r, c][1] if (r, c) in payloads else None for c in cols] for r in rows]
                fgrid = [[formulas.get((ws.title, r, c)) for c in cols] for r in rows]
                hint = head if head is not None else (freeze - top + 1) if freeze and top <= freeze < top + sheets.BAND_MAX and freeze - top + 1 < len(rows) else None
                layout, h, fails = sheets.judge(grid, head=hint, formulas=fgrid)
                if any(r0 >= rows[min(h, len(rows) - 1)] and top <= r0 <= bottom and left <= c0 <= right for r0, c0, _, _ in merged):
                    layout, h, fails = sheets.judge(grid, head=h, merged=True, formulas=fgrid)
                if hint is None and h == 1 and not (len(grid) > 1 and all(sheets.kind(v, raw=True) in ("text", None) for v in grid[0])
                                                     and any(sheets.kind(v) in ("number", "date") for v in grid[1])):
                    note("info", "header_guessed", f"第 {page} 個 sheet 範圍 {range_}：判斷不出表頭，用第一列")
                override = next((o["layout"] for o in overrides if fnmatch.fnmatchcase(name, o.get("sheet", "*"))), None)
                why = "layout_overrides" if override else "Excel 的 Table 物件" if head is not None else "、".join(fails) or "全部條件成立"
                layout = override or ("list" if head is not None else layout)
                note("info", "table_layout", f"第 {page} 個 sheet 範圍 {range_}：{layout}（{why}）")
                body = len(rows) - h
                advice = "請分割檔案，或把 {} 調高。"
                if message := safety.over("too_many_cols", len(cols), cfg["max_cols"], "欄", advice.format("max_cols"), cfg["on_limit"], what="本表"):
                    note("warning", "sheet_truncated", f"第 {page} 個 sheet 範圍 {range_}：{message}")
                    cols = cols[:cfg["max_cols"]]
                cut = layout == "list" and safety.over("too_many_rows", body, cfg["list_max_rows"], "列", advice.format("list_max_rows"),
                                                       cfg["on_limit"], what="本表")
                if cut:
                    note("warning", "sheet_truncated", f"第 {page} 個 sheet 範圍 {range_}：{cut}")
                    rows = rows[:h + cfg["list_max_rows"]]
                    items.append(((top, left), "core/node.text@0", {"text": f"〔已截斷：本 sheet 有 {body:,} 列，只讀前 {cfg['list_max_rows']:,} 列〕",
                                                                     "role": "body", "origin": "program"}, f"sheet:{name}", range_))
                if layout == "report" and body > cfg["report_max_rows"]:
                    note("warning", "large_report", f"第 {page} 個 sheet 範圍 {range_}：報表有 {body:,} 列，超過 report_max_rows"
                         f"（{cfg['report_max_rows']:,}）。每列會變成一筆事實。資料清單請用 layout_overrides 指定成清單")
                bottom, idx = rows[-1], {c: i for i, c in enumerate(cols)}
                cells = []
                for (r, c), (d, _) in sorted(payloads.items()):
                    if r > bottom or c not in idx:
                        continue
                    d = {"row": r - top, "col": idx[c]} | d
                    if (r, c) in spans:
                        r1, c1 = spans[r, c]
                        if (rs := min(r1, bottom) - r + 1) > 1:
                            d["rowspan"] = rs
                        if (cs := sum(1 for x in cols if c <= x <= c1)) > 1:
                            d["colspan"] = cs
                    if not hide and (r in hrows or c in hcols):
                        d["hidden"] = True
                    cells.append(d)
                h_t = rows[h - 1] - top + 1 if h else 0
                p = tables.finish(bottom - top + 1, len(cols), cells, h_t)
                lay = tables.layout(cells)
                heads = [tables.header(lay, h_t, c) for c in range(len(cols))]
                mark = lambda r, c: lay[r, c]["text"] + ("（隱藏）" if lay[r, c].get("hidden") else "") if (r, c) in lay else ""
                p["text"] = "\n".join(" | ".join(f"{heads[c]}: {mark(r, c)}" if heads[c] else mark(r, c) for c in range(len(cols)))
                                      for r in range(h_t, p["rows"]) if any((r, c) in lay for c in range(len(cols))))
                p["layout"] = layout
                if cut:
                    p["total_rows"] = body
                if not hide and (hidden := sorted(r - top for r in hrows if top <= r <= bottom)):
                    p["hidden_rows"] = hidden
                first = {r: lay[r - top, 0]["text"] for r in range(top, bottom + 1) if (r - top, 0) in lay and r - top >= h_t}
                blocks.append((top, left, bottom, right, {c: i for i, c in enumerate(cols)}, h_t, heads, first))
                items.append(((top, left), "core/node.table@0", p, f"sheet:{name}", _range(top, left, bottom, cols[-1])))
            for code in ("date_out_of_range", "number_format_fallback"):
                if n := fnote.count(code):
                    counts[code] += n
            for rk, target in srels.values():
                if rk == "drawing" and target in names:
                    drawing(target)
                elif rk == "pivotTable":
                    counts["pivot"] += 1
            # 註解（note、threaded comment 給舊版的 note）：不輸出作者
            notes_ = [(rc, cl.comment) for rc, cl in sorted(ws._cells.items()) if cl.comment is not None]
            authors = {c.author for _, c in notes_ if c.author}
            skipped = 0
            for (r, c), cm in notes_:
                if hide and (r in hrows or c in hcols):
                    skipped += 1
                elif cfg["comments"] == "include" and (text := _comment(cm.text or "", authors)):
                    items.append(((10 ** 9, len(items)), "core/node.text@0", {"text": text, "role": "comment", "visibility": "retained",
                                                                               "retained_as": "comment"}, f"sheet:{name} cell:{_ref(r, c)}", _ref(r, c)))
            if notes_ and cfg["comments"] == "exclude":
                note("info", "comments_excluded", f"第 {page} 個 sheet 的 {len(notes_)} 個註解沒有輸出（comments: exclude）")
            if skipped:
                note("info", "hidden_comments_skipped", f"第 {page} 個 sheet 有 {skipped} 個註解在隱藏的列或欄，沒有輸出")
            if n := sum(1 for _ in ws.conditional_formatting):
                note("info", "conditional_format_ignored", f"第 {page} 個 sheet 有 {n} 組條件式格式，顏色與圖示沒有讀")
            if "sparklineGroup" in sheet_tags:
                note("info", "unsupported_sparkline", f"第 {page} 個 sheet 有走勢圖（sparkline），沒有讀")
            if "picture" in sheet_tags:
                note("info", "unsupported_background", f"第 {page} 個 sheet 有背景圖，沒有讀")
            if not items:
                note("info", "empty_sheet", f"第 {page} 個 sheet 沒有內容")
        for order, (_, typ, payload, anchor, range_) in enumerate(sorted(items, key=lambda x: x[0]), 2):
            out.append(Draft(typ, base | payload, at(order, anchor, range_)))

    # 整份檔
    if hidden_sheets:
        note("info", "hidden_sheet_skipped", f"略過 {len(hidden_sheets)} 個隱藏的 sheet（第 {_where(hidden_sheets)} 個）。設定 hidden: include 可以輸出")
    if counts["hidden_objects"]:
        note("info", "hidden_objects_skipped", f"略過 {counts['hidden_objects']} 個隱藏的圖片或圖形")
    if counts["formula_without_cache"]:
        note("info", "formula_without_cache", f"{counts['formula_without_cache']} 個 formula 沒有快取值（程式產生的檔常見），text 留空，沒有重算")
    if recalculated and formulas:
        note("warning", "legacy_recalculated", f"LibreOffice 轉檔時重算了 {len(formulas)} 個 formula，值可能和原檔的快取值不同。"
                                               f"其中 {counts['legacy_volatile']} 個用到 volatile 函式或外部參照，text 留空")
    if formulas and (stale or external) and not recalculated:
        note("info", "cache_may_be_stale", "檔案要求開檔時重算，或有外部連結：formula 的快取值可能過期，照用")
    if counts["date_out_of_range"]:
        note("info", "date_out_of_range", f"{counts['date_out_of_range']} 個日期序號不是有效的日期（例如 60，1900 年不存在的 2 月 29 日），寫原始序號")
    if counts["number_format_fallback"]:
        note("info", "number_format_fallback", f"{counts['number_format_fallback']} 個 cell 的 number format 讀不懂，照 General 寫")
    if counts["pivot"]:
        note("info", "pivot_cache_not_read", f"{counts['pivot']} 個 pivot table：讀畫面上的 cell，沒有讀 pivot 的快取資料")
    if external or counts["external_pictures"]:
        note("info", "external_link", f"{external + counts['external_pictures']} 個外部連結，沒有更新也沒有連線")
    if "xl/vbaProject.bin" in names:
        note("info", "has_macro", "檔內有 macro（vbaProject.bin），沒有讀也沒有執行")
    if embedded := sorted(n for n in names if n.startswith("xl/embeddings/")):
        note("warning", "unsupported_embedded", f"{len(embedded)} 個內嵌的物件（OLE、其他檔案）沒有展開")
    if any(n.startswith("xl/richData/") for n in names):
        note("warning", "unsupported_cell_image", "有放在 cell 內的圖片（Place in Cell），沒有讀")
    if any(n.startswith("xl/diagrams/") for n in names) and not any(c.code == "unsupported_smartart" for c in checks):
        note("warning", "unsupported_smartart", "有 SmartArt，沒有讀")
    return out, checks


def run(ctx, inputs, prev, cfg) -> StageResult:
    out, checks = [], []
    for src in (n for n in inputs if n["type"].startswith("core/source")):  # 框架只交給這裡 manifest 的 formats
        data, name = ctx.blob.read(src["id"]), src["payload"].get("filename", "").lower()
        if name.endswith(".xls"):
            if not data:
                safety.reject("empty_file", "檔案是空的。請確認檔案內容後重新上傳。")
            converted = office.legacy(data, "xls", "xlsx", note=lambda level, code, detail: checks.append(Check(level, code, src["id"], detail)))
            drafts, notes = extract_xlsx(converted, src, cfg, ctx.blob.put, recalculated=converted is not data)
        elif name.endswith((".xlsx", ".xlsm")):
            drafts, notes = extract_xlsx(data, src, cfg, ctx.blob.put)
        else:
            drafts, notes = extract(data, src, cfg)
        out += drafts
        checks += notes
    return StageResult(outputs=out, checks=checks)
