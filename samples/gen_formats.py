"""產生 general pipeline 的八組合成資料（design 11.2，tasks 8.7）。內容全為虛構。不呼叫 model，不需要 LibreOffice。

用法：
    uv run python samples/gen_formats.py            # 第 1 到 6 組與第 8 組 → samples/formats/（放進 repo）
    uv run python samples/gen_formats.py --large    # 另產生第 3 組的大表與第 7 組 → samples/formats/large/（不放進 repo）
    uv run python samples/gen_formats.py --validation  # 獨立驗證用的四組 → samples/formats/large/validation/（不放進 repo）
    uv run python samples/gen_formats.py --out 目錄  # 寫到別的目錄

每組一個目錄，目錄內的 expected.json 是已知答案。固定亂數種子（SEED），重跑得到逐位元組相同的檔：
- xlsx、pptx 是 zip：重新打包時每個成員的時間固定成 2026-01-01，docProps/core.xml 的建立與修改時間也固定。
- PDF 由這個程式直接寫出（只用標準函式庫），沒有建立時間與檔案識別碼以外的變動欄位，兩者都固定。
- PNG、JPEG 由 Pillow 產生。不同版本的 Pillow 或 libjpeg 可能產生不同的位元組，內容相同。

組別：
1. g1-number-formats：同一個值用不同的 number format 呈現，含研究 E1 的 41 個格式。答案是每個 cell 的顯示字串。
2. g2-charts：Pillow 畫的長條圖（有、沒有資料標籤）與同一組值的 xlsx chart（有快取值）。答案是每根長條的值。
3. g3-topics：8 個虛構主題，每個主題分散在 md、txt、pptx、xlsx 四種格式，每個主題 4 筆事實。--large 另加 3,000 列的清單與報表。
4. g4-conflicts：簡報與報表之間種下的 conflict（同一批、不同批），以及同內容不同格式的配對（不應判成 conflict）。
5. g5-versions：舊版與新版只差一個數字（md 與 xlsx 各一組）。
6. g6-failures：損壞、加密、不支援的副檔名、零位元組、超過上限、內容與副檔名不符。答案是處理報告的狀態與代碼。
7. large/g7-scale（--large）：800 個主題、每個主題 5 筆事實，分在 80 份 md。
   validation（--validation）：領域（餐飲門市與倉儲，v6 是動物照護與鳥類調查）、種子、句型都和第 1 到 8 組不同。調整 Prompt 與參數時不看它，只在定案後跑（stage 9）。
8. g8-numcheck：數字核對的對抗組，來自 tests/test_numcheck.py 的案例（含已知的限制）。
"""
import argparse
import datetime as dt
import io
import json
import random
import re
import sys
import zipfile
from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.util import Inches, Pt

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
OUT = Path(__file__).parent / "formats"
SEED = 20261224
FIXED = (2026, 1, 1, 0, 0, 0)
STAMP = "2026-01-01T00:00:00Z"


# ---- 共用 ----

def fixed_zip(data: bytes) -> bytes:
    """重新打包 zip：成員的順序不變，時間與屬性固定，core.xml 的時間固定。"""
    src, out = zipfile.ZipFile(io.BytesIO(data)), io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for info in src.infolist():
            body = src.read(info.filename)
            if info.filename == "docProps/core.xml":
                body = re.sub(rb"(<dcterms:(?:created|modified)[^>]*>)[^<]*", rb"\g<1>" + STAMP.encode(), body)
            item = zipfile.ZipInfo(info.filename, FIXED)
            item.compress_type, item.external_attr = zipfile.ZIP_DEFLATED, 0o600 << 16
            z.writestr(item, body)
    return out.getvalue()


def save_xlsx(wb: Workbook, edit=None) -> bytes:
    """edit(zip 的成員名稱, 內容) -> 新的內容：存檔後改 XML（例 chart 的快取值）。"""
    wb.properties.creator = "gen_formats"
    buf = io.BytesIO()
    wb.save(buf)
    data = buf.getvalue()
    if edit:
        src, out = zipfile.ZipFile(io.BytesIO(data)), io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for info in src.infolist():
                z.writestr(info, edit(info.filename, src.read(info.filename)))
        data = out.getvalue()
    return fixed_zip(data)


def save_pptx(slides: list[tuple[str, list[str]]]) -> bytes:
    """slides：[(標題, [內文的每一行])]。"""
    prs = Presentation()
    prs.core_properties.author = prs.core_properties.last_modified_by = "gen_formats"
    prs.core_properties.revision = 1
    for title, lines in slides:
        slide = prs.slides.add_slide(prs.slide_layouts[5])
        slide.shapes.title.text = title
        frame = slide.shapes.add_textbox(Inches(0.7), Inches(1.8), Inches(8.6), Inches(4.5)).text_frame
        frame.word_wrap = True
        for i, line in enumerate(lines):
            p = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
            p.text = line
            p.font.size = Pt(20)
    buf = io.BytesIO()
    prs.save(buf)
    return fixed_zip(buf.getvalue())


def pdf_bytes(pages: list[list[str]], encrypt: bytes = b"", trailer: bytes = b"") -> bytes:
    """只有 ASCII 文字的 PDF（Helvetica，不內嵌字型）。encrypt、trailer：加密時額外的物件與 trailer 欄位。"""
    esc = lambda s: s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for lines in pages:
        text = "BT /F1 16 Tf 22 TL 60 740 Td " + " ".join(f"({esc(line)}) Tj T*" for line in lines) + " ET"
        objs.append(b"<< /Length %d >>\nstream\n" % len(text) + text.encode("ascii") + b"\nendstream")
        objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (len(objs)))
        kids.append(len(objs))
    objs[1] = b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids) + b"] /Count %d >>" % len(kids)
    if encrypt:
        objs.append(encrypt)
    buf, offsets = io.BytesIO(), []
    buf.write(b"%PDF-1.4\n")
    for n, obj in enumerate(objs, 1):
        offsets.append(buf.tell())
        buf.write(b"%d 0 obj\n" % n + obj + b"\nendobj\n")
    xref = buf.tell()
    buf.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets))
    buf.write(b"trailer\n<< /Size %d /Root 1 0 R " % (len(objs) + 1) + trailer + b">>\nstartxref\n%d\n%%%%EOF\n" % xref)
    return buf.getvalue()


def bar_png(values: dict[str, float], labels: bool, fmt: str = "PNG") -> bytes:
    """長條圖。labels：長條上方寫數值。沒有標籤時畫格線與刻度，讀值要估讀。"""
    w, h, left, bottom, top = 720, 440, 70, 380, 40
    im = Image.new("RGB", (w, h), "white")
    draw = ImageDraw.Draw(im)
    font = ImageFont.load_default(size=16)
    scale = (bottom - top) / 100
    for tick in range(0, 101, 20):
        y = bottom - tick * scale
        draw.line([(left, y), (w - 20, y)], fill="#dddddd" if tick else "black")
        draw.text((left - 40, y - 9), str(tick), fill="black", font=font)
    draw.line([(left, top), (left, bottom)], fill="black")
    slot = (w - 20 - left) / len(values)
    for i, (name, value) in enumerate(values.items()):
        x0 = left + i * slot + slot * 0.2
        draw.rectangle([x0, bottom - value * scale, x0 + slot * 0.6, bottom], fill="#3b6ea8")
        draw.text((x0, bottom + 8), name, fill="black", font=font)
        if labels:
            draw.text((x0 + 8, bottom - value * scale - 22), f"{value:g}", fill="black", font=font)
    draw.text((left, 8), "Yield by tool (%)", fill="black", font=font)
    buf = io.BytesIO()
    im.save(buf, fmt, **({"quality": 90} if fmt == "JPEG" else {}))
    return buf.getvalue()


def write(root: Path, files: dict[str, bytes | str], expected: dict) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (root / name).write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
    (root / "expected.json").write_text(json.dumps(expected, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


# ---- 第 1 組：number format ----

def group1(root: Path) -> None:
    from tests.test_numfmt import CASES, LOCALE
    same = [(1234.5678, "#,##0", "1,235"), (1234.5678, "#,##0.00", "1,234.57"), (1234.5678, "#,##0.000", "1,234.568"),
            (1234.5678, "0.00E+00", "1.23E+03"), (1234.5678, "00000", "01235"), (1234.5678, "0.0%", "123456.8%"),
            (1234.5678, "General", "1234.5678"), (0.0437, "0.0%", "4.4%"), (0.0437, "0.00%", "4.37%"), (0.0437, "0.000", "0.044"),
            (7, "000", "007"), (7, "0.0", "7.0"), (dt.datetime(2026, 1, 5), "yyyy-mm-dd", "2026-01-05"),
            (dt.datetime(2026, 1, 5), "yyyy/m/d", "2026/1/5")]
    rows = [(v, f, e, True) for v, f, e in CASES] + [(v, f, "2026-01-05", False) for v, f in LOCALE]  # 依地區而變的 3 個不計分
    wb = Workbook()
    expected = []
    for ws, title, data in ((wb.active, "E1", rows), (wb.create_sheet(), "同一值", [(v, f, e, True) for v, f, e in same])):
        ws.title = title
        ws.append(["number format", "值"])
        for r, (value, fmt, text, scored) in enumerate(data, 2):
            ws.cell(r, 1, fmt)
            ws.cell(r, 2, value).number_format = fmt
            expected.append({"sheet": title, "cell": f"B{r}", "format": fmt, "text": text, "scored": scored})
    write(root, {"number-formats.xlsx": save_xlsx(wb)},
          {"group": 1, "file": "number-formats.xlsx", "note": "text 是 Excel 的顯示字串。extract_sheet 在日期的顯示字串後加（ISO 日期）。scored 為 false 的 3 個格式依地區而變，不計分（tests/test_numfmt.py 的 LOCALE）",
           "cells": expected})


# ---- 第 2 組：chart ----

VALUES = {"EX-01": 93.5, "EX-02": 88.2, "EX-03": 91.0, "EX-04": 76.4, "EX-05": 85.9}


def chart_caches(name: str, body: bytes) -> bytes:
    """openpyxl 的 chart 只有參照，沒有快取值。補上 strCache 與 numCache（design 11.2：有快取值）。"""
    if not name.startswith("xl/charts/chart"):
        return body
    pts = lambda vals: f'<ptCount val="{len(vals)}"/>' + "".join(f'<pt idx="{i}"><v>{v}</v></pt>' for i, v in enumerate(vals))
    text = body.decode("utf-8")
    text = re.sub(r"<tx><strRef><f>([^<]*)</f></strRef></tx>", lambda m: f"<tx><strRef><f>{m[1]}</f><strCache>{pts(['良率'])}</strCache></strRef></tx>", text)
    text = re.sub(r"<cat><numRef><f>([^<]*)</f></numRef></cat>", lambda m: f"<cat><strRef><f>{m[1]}</f><strCache>{pts(list(VALUES))}</strCache></strRef></cat>", text)
    text = re.sub(r"<val><numRef><f>([^<]*)</f></numRef></val>",
                  lambda m: f"<val><numRef><f>{m[1]}</f><numCache><formatCode>General</formatCode>{pts([f'{v:g}' for v in VALUES.values()])}</numCache></numRef></val>",
                  text)
    return text.encode("utf-8")


def group2(root: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "良率"
    ws.append(["機台", "良率"])
    for k, v in VALUES.items():
        ws.append([k, v])
    chart = BarChart()
    chart.title = "各機台良率"
    chart.add_data(Reference(ws, min_col=2, min_row=1, max_row=len(VALUES) + 1), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=1, min_row=2, max_row=len(VALUES) + 1))
    ws.add_chart(chart, "D2")
    write(root, {"chart-labels.png": bar_png(VALUES, True), "chart-nolabels.png": bar_png(VALUES, False), "chart.xlsx": save_xlsx(wb, chart_caches)},
          {"group": 2, "values": VALUES, "unit": "%",
           "files": {"chart-labels.png": {"labels": True}, "chart-nolabels.png": {"labels": False, "note": "沒有資料標籤：值要從刻度估讀"},
                     "chart.xlsx": {"sheet": "良率", "chart_cache": True}}})


# ---- 第 3 組：主題 ----

TOPICS = [("清洗機 WC-1", "純水用量", "公升/批", 30, 90), ("蝕刻機 ET-2", "腔體壓力", "mTorr", 10, 60), ("曝光機 LX-3", "對準誤差", "nm", 1, 9),
          ("研磨機 CM-4", "研磨墊壽命", "小時", 200, 900), ("鍍膜機 PV-5", "膜厚均勻度", "%", 1, 5), ("擴散爐 DF-6", "升溫時間", "分鐘", 20, 80),
          ("量測機 MT-7", "校正週期", "天", 7, 60), ("搬運車 AG-8", "每日充電次數", "次", 2, 12)]
ASPECTS = ["上週平均", "本週平均", "管制上限", "目標值"]


def topic_facts(rng: random.Random) -> list[dict]:
    out = []
    for tool, quantity, unit, lo, hi in TOPICS:
        facts = []
        for aspect in ASPECTS:
            value = round(rng.uniform(lo, hi), 1)
            facts.append({"text": f"{tool} 的{quantity}{aspect}為 {value:g} {unit}", "value": value, "unit": unit})
        out.append({"topic": f"{tool} 的{quantity}", "tool": tool, "facts": facts})
    return out


def group3(root: Path, rng: random.Random, large: Path | None) -> None:
    topics = topic_facts(rng)
    md = "# 設備週報（虛構）\n\n" + "".join(f"## {t['topic']}\n\n{t['facts'][0]['text']}。\n\n" for t in topics)
    txt = "設備週報補充（虛構）\n\n" + "".join(f"{t['facts'][1]['text']}。\n" for t in topics)
    deck = save_pptx([(t["topic"], [t["facts"][2]["text"]]) for t in topics])
    wb = Workbook()
    ws = wb.active
    ws.title = "管制"
    ws.append(["設備", "項目", "數值", "單位"])
    for t in topics:
        f = t["facts"][3]
        ws.append([t["tool"], f"{t['topic'].split(' 的')[1]}目標值", f["value"], f["unit"]])
    where = {0: ("topics.md", "標題「{topic}」"), 1: ("topics.txt", "第 {i} 行"), 2: ("topics.pptx", "第 {n} 張投影片"), 3: ("topics.xlsx", "sheet「管制」第 {r} 列")}
    for n, t in enumerate(topics, 1):
        for k, f in enumerate(t["facts"]):
            file, at = where[k]
            f |= {"file": file, "where": at.format(topic=t["topic"], i=n + 2, n=n, r=n + 1)}
    write(root, {"topics.md": md, "topics.txt": txt, "topics.pptx": deck, "topics.xlsx": save_xlsx(wb)},
          {"group": 3, "topics": topics, "note": "每個主題 4 筆事實，分在 md、txt、pptx、xlsx。--large 另產生 3,000 列的清單與報表（large/g3-big-tables）"})
    if large:
        big_tables(large / "g3-big-tables", random.Random(SEED + 3))  # 自己的亂數：--large 不改變第 4 組


def big_tables(root: Path, rng: random.Random) -> None:
    """3,000 列的清單（csv 與 xlsx）與報表（兩層表頭、每 100 列一個小計）。"""
    rows = [[f"LT-{24000 + i}", f"EX-{rng.randint(1, 12):02d}", round(rng.uniform(80, 99), 2), f"2026-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"]
            for i in range(3000)]
    csv_text = "批號,機台,良率,日期\n" + "".join(",".join(map(str, r)) + "\n" for r in rows)
    wb = Workbook()
    ws = wb.active
    ws.title = "清單"
    ws.append(["批號", "機台", "良率", "日期"])
    for r in rows:
        ws.append(r)
    report = Workbook()
    rs = report.active
    rs.title = "報表"
    rs.append(["區段", "良率", None, "備註"])
    rs.append([None, "平均", "最低", None])
    rs.merge_cells("A1:A2")
    rs.merge_cells("B1:C1")
    rs.merge_cells("D1:D2")
    for i in range(0, 3000, 100):
        chunk = [r[2] for r in rows[i:i + 100]]
        for r in rows[i:i + 99]:
            rs.append([r[0], r[2], r[2], ""])
        rs.append([f"小計 {i // 100 + 1}", round(sum(chunk) / len(chunk), 2), min(chunk), "小計列"])
    write(root, {"big-list.csv": csv_text, "big-list.xlsx": save_xlsx(wb), "big-report.xlsx": save_xlsx(report)},
          {"group": 3, "rows": 3000, "files": {"big-list.csv": "list", "big-list.xlsx": "list",
                                               "big-report.xlsx": "report：兩層表頭，每 100 列一個小計列（共 30 個），超過 report_max_rows 留 large_report"}})


# ---- 第 4 組：conflict 與同內容不同格式 ----

def group4(root: Path, rng: random.Random) -> None:
    # 同一批：主題小，四筆 conflict 的兩邊一定在同一批
    same_batch = [("ET-11", "腔體壓力", "mTorr", 35.0, 38.5), ("ET-12", "腔體壓力", "mTorr", 42.0, 24.0)]
    # 不同批：主題的事實超過 core.synthesize.topics 的 batch_chars（12,000 字）。兩邊分在長報告的第一頁與最後一頁附近
    cross_batch = [("ET-91", "射頻功率", "W", 1200.0, 1350.0), ("ET-92", "射頻功率", "W", 980.0, 890.0)]
    slides = [(f"{tool} {quantity}", [f"{tool} 的{quantity}為 {a:g} {unit}"]) for tool, quantity, unit, a, _ in same_batch + cross_batch]
    wb = Workbook()
    ws = wb.active
    ws.title = "月報"
    ws.append(["機台", "項目", "數值", "單位", "備註"])
    for tool, quantity, unit, _, b in same_batch + cross_batch:
        ws.append([tool, quantity, b, unit, "月報值"])
    # 清單的資料列和簡報一致：conflict 不放在簡報與清單之間（design 5.2）
    listing = "機台,項目,數值,單位\n" + "".join(f"{tool},{quantity},{a:g},{unit}\n" for tool, quantity, unit, a, _ in same_batch + cross_batch)
    # 不同批：一份長的維護報告，同一主題有約 300 筆不衝突的事實
    lines = ["# ET-9 系列射頻功率維護報告（虛構）", ""]
    for i in range(300):
        tool = f"ET-9{rng.randint(3, 9)}"
        lines.append(f"- 第 {i + 1} 次巡檢：{tool} 的射頻功率讀值 {rng.randint(900, 1400)} W，反射功率 {rng.randint(5, 40)} W，匹配器位置 {rng.randint(10, 90)}%。")
    long_md = "\n".join(lines) + "\n"
    # 同內容不同格式：不應被判成 conflict
    same_text = [["Tool ST-31 yield 94.2%", "Tool ST-32 yield 90.7%"], ["Lot LT-5501 passed final test", "Lot LT-5502 passed final test"]]
    same_pptx = save_pptx([(page[0], page[1:]) for page in same_text])
    same_wb = Workbook()
    sw = same_wb.active
    sw.title = "Sheet1"
    table = [["機台", "良率"], ["ST-31", 94.2], ["ST-32", 90.7]]
    for r in table:
        sw.append(r)
    same_csv = "".join(",".join(f"{v:g}" if isinstance(v, float) else v for v in r) + "\n" for r in table)
    chart = {"ST-31": 94.2, "ST-32": 90.7, "ST-33": 88.0}
    write(root, {"conflicts.pptx": save_pptx(slides), "conflicts-report.xlsx": save_xlsx(wb), "conflicts-list.csv": listing,
                 "et9-maintenance.md": long_md, "same.pptx": same_pptx, "same.pdf": pdf_bytes(same_text), "same.xlsx": save_xlsx(same_wb),
                 "same.csv": same_csv, "same-chart.png": bar_png(chart, True), "same-chart.jpg": bar_png(chart, True, "JPEG")},
          {"group": 4,
           "conflicts": [{"tool": tool, "quantity": quantity, "unit": unit, "batch": batch,
                          "values": [{"file": "conflicts.pptx", "where": f"第 {n} 張投影片", "value": a},
                                     {"file": "conflicts-report.xlsx", "where": f"sheet「月報」第 {n + 1} 列", "value": b}]}
                         for n, (batch, (tool, quantity, unit, a, b)) in
                         enumerate([("same", c) for c in same_batch] + [("cross", c) for c in cross_batch], 1)],
           "cross_batch_condition": "et9-maintenance.md 讓「ET-9 系列的射頻功率」主題超過 batch_chars（12,000 字），兩邊的事實可能分在不同批。實際分批由 Cluster 與 Synthesize 決定",
           "not_conflicts": [{"a": "conflicts.pptx", "b": "conflicts-list.csv", "why": "清單的資料列和簡報一致"},
                             {"a": "same.pptx", "b": "same.pdf", "why": "同內容（PDF 是同樣文字的匯出）"},
                             {"a": "same.xlsx", "b": "same.csv", "why": "同一張表"},
                             {"a": "same-chart.png", "b": "same-chart.jpg", "why": "同一張圖"}]})


# ---- 第 5 組：版本 ----

def group5(root: Path) -> None:
    body = lambda v: f"# 蝕刻機 ET-5 週報（虛構）\n\n本週 ET-5 的蝕刻速率為 {v} nm/min。\n\n腔體清潔週期維持 72 小時。\n"
    books = []
    for v in (412, 418):
        wb = Workbook()
        ws = wb.active
        ws.title = "週報"
        ws.append(["機台", "蝕刻速率", "單位"])
        ws.append(["ET-5", v, "nm/min"])
        ws.append(["ET-6", 405, "nm/min"])
        books.append(save_xlsx(wb))
    write(root, {"report-v1.md": body(412), "report-v2.md": body(418), "sheet-v1.xlsx": books[0], "sheet-v2.xlsx": books[1]},
          {"group": 5, "changed": [{"old": "report-v1.md", "new": "report-v2.md", "where": "第 3 行", "from": 412, "to": 418},
                                   {"old": "sheet-v1.xlsx", "new": "sheet-v2.xlsx", "where": "sheet「週報」B2", "from": 412, "to": 418}],
           "unchanged": ["腔體清潔週期 72 小時", "ET-6 的蝕刻速率 405 nm/min"]})


# ---- 第 6 組：失敗 ----

def group6(root: Path) -> None:
    from tests.test_extract_pdf import encrypted_pdf  # RC4 40-bit，研究 2.24 的做法
    from tests.test_safety import LAUGHS, current_user, utf16
    good = save_pptx([("Broken deck", ["This file is cut in half"])])
    wb = Workbook()
    wb.active.append(["a", "b"])
    good_xlsx = save_xlsx(wb)
    cfb = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    files = {
        "corrupt.pptx": good[: len(good) // 2],
        "corrupt.xlsx": good_xlsx[: len(good_xlsx) // 2],
        "encrypted-user.pdf": encrypted_pdf("user", "owner"),
        "encrypted-owner.pdf": encrypted_pdf("", "owner"),
        "encrypted.xlsx": cfb + b"\0" * 504 + "EncryptionInfo".encode("utf-16-le") + b"\0" * 64,
        "encrypted.ppt": current_user(0xF3D1C4DF),
        "empty.txt": b"",
        "notes.docx": b"PK\x03\x04 synthetic, not a real docx",
        "wide.csv": ",".join(f"欄{i}" for i in range(300)) + "\n" + ",".join(str(i) for i in range(300)) + "\n",
        "laughs.svg": utf16(LAUGHS),
        "fake.ppt": "<html><body>這不是簡報</body></html>",
    }
    expected = {
        "corrupt.pptx": ("failed", "corrupt_file", None), "corrupt.xlsx": ("failed", "corrupt_file", None),
        "encrypted-user.pdf": ("failed", "encrypted", "pdf_password"), "encrypted-owner.pdf": ("complete", "pdf_permissions_only", None),
        "encrypted.xlsx": ("failed", "encrypted", "ooxml_password"), "encrypted.ppt": ("failed", "encrypted", "legacy_password"),
        "empty.txt": ("failed", "empty_file", None), "notes.docx": ("rejected_format", "unsupported_format", None),
        "wide.csv": ("failed", "too_many_cols", None), "laughs.svg": ("failed", "xml_dtd", None), "fake.ppt": ("failed", "format_mismatch", None)}
    write(root, files, {"group": 6, "files": {k: {"status": s, "code": c, "detail": d} for k, (s, c, d) in expected.items()},
                        "note": "沒有 plugin 認領的副檔名（source_unclaimed）不會經過 run.py：build 只上傳已裝的 Extract plugin 宣告的副檔名。"
                                "這個情況由 tests/test_platform.py 的處理報告測試涵蓋"})


# ---- 第 7 組：規模 ----

def group7(root: Path, rng: random.Random) -> None:
    files, topics = {}, []
    for f in range(80):
        lines = [f"# 設備紀錄第 {f + 1} 冊（虛構）", ""]
        for k in range(10):
            n = f * 10 + k + 1
            name = f"機台 SC-{n:03d}"
            facts = [f"{name} 的{q}為 {rng.randint(10, 999)} {u}" for q, u in (("產能", "片/日"), ("稼動率", "%"), ("待機時間", "分鐘"),
                                                                              ("保養間隔", "小時"), ("耗電", "kWh/日"))]
            topics.append({"topic": name, "file": f"book-{f + 1:02d}.md", "facts": facts})
            lines += [f"## {name}", ""] + [f"- {x}。" for x in facts] + [""]
        files[f"book-{f + 1:02d}.md"] = "\n".join(lines)
    write(root, files, {"group": 7, "topics": len(topics), "facts_per_topic": 5, "items": topics})


# ---- 第 8 組：數字核對 ----

def group8(root: Path) -> None:
    from tests.test_numcheck import BLOCK, PASS
    unwrap = lambda case: (case.values, any(m.name == "xfail" for m in case.marks)) if hasattr(case, "values") else (case, False)
    cases = []
    for verdict, items in (("unsupported", BLOCK), ("supported", PASS)):
        for case in items:
            (claim, source, why), known = unwrap(case)
            cases.append({"claim": claim, "source": source, "expected": verdict, "why": why, "known_limit": known})
    write(root, {}, {"group": 8, "note": "expected 是正確的判斷。known_limit 為 true 的案例是第一層程式核對已知判斷錯的（design 13），"
                                         "給 tasks 9.8 量測第二層核對", "cases": cases})


# ---- 獨立驗證：不同領域、不同種子 ----

SHOPS = [("板橋門市", "日來客數", "人", 180, 900), ("中壢門市", "食材報廢率", "%", 1, 9), ("新竹門市", "平均出餐時間", "分鐘", 3, 18), ("鹿港門市", "外送占比", "%", 10, 70),
         ("冷凍庫 RF-21", "庫內溫度", "°C", 2, 9), ("冷凍庫 RF-37", "耗電量", "kWh", 40, 300), ("貨車 TK-508", "每趟里程", "公里", 20, 180),
         ("貨車 TK-613", "油耗", "公升", 5, 40), ("咖啡機 CF-2", "單日杯數", "杯", 60, 400), ("洗碗機 DW-9", "用水量", "公升", 80, 500)]


def validation(root: Path, rng: random.Random) -> None:
    # 主題：10 個對象（4 個沒有代號），每個 5 筆，分在 md、txt、pptx、xlsx、pdf 以外的四種格式。句型和第 3 組不同
    topics = []
    for name, quantity, unit, lo, hi in SHOPS:
        v = [round(rng.uniform(lo, hi), 1) for _ in range(5)]
        texts = [f"{name}三月的{quantity}是 {v[0]:g} {unit}", f"根據四月盤點，{name}的{quantity}達到 {v[1]:g} {unit}", f"總部要求{name}把{quantity}控制在 {v[2]:g} {unit} 以內",
                 f"{name}：{quantity}五月預估 {v[3]:g} {unit}", f"{name}去年同期的{quantity}為 {v[4]:g} {unit}"]
        files = ["store-review.md", "field-notes.txt", "ops-meeting.pptx", "forecast.xlsx", "store-review.md"]
        topics.append({"topic": f"{name}的{quantity}", "tool": name, "quantity": quantity, "unit": unit,
                       "facts": [{"text": t, "value": x, "unit": unit, "file": f} for t, x, f in zip(texts, v, files)]})
    order = topics[:]
    rng.shuffle(order)
    md = "# 門市與倉儲檢討（虛構）\n\n## 三月\n\n" + "\n\n".join(t["facts"][0]["text"] + "。" for t in topics) + "\n\n## 去年同期\n\n" + "\n\n".join(
        t["facts"][4]["text"] + "。" for t in order) + "\n"
    txt = "現場紀錄（虛構）\n\n" + "\n".join(t["facts"][1]["text"] + "。" for t in order) + "\n"
    deck = save_pptx([(f"營運要求（{i // 4 + 1}）", [t["facts"][2]["text"] for t in topics[i:i + 4]]) for i in range(0, len(topics), 4)])
    wb = Workbook()
    ws = wb.active
    ws.title = "五月預估"
    ws.append(["對象", "指標", "預估值", "單位"])
    for t in order:
        ws.append([t["tool"], t["quantity"], t["facts"][3]["value"], t["unit"]])
    write(root / "v3-topics", {"store-review.md": md, "field-notes.txt": txt, "ops-meeting.pptx": deck, "forecast.xlsx": save_xlsx(wb)}, {"group": 3, "topics": topics})

    # conflict：同一件事兩份文件寫不同的值。long.md 讓貨車的主題分成多批。decoys：同一個對象、不同月份的值，不是 conflict
    same = [("門市 A-7", "週營業額", "萬元", 31.5, 38.2), ("門市 A-9", "座位數", "席", 48, 64), ("烤箱 OV-3", "預熱時間", "分鐘", 12, 21)]
    cross = [("貨車 TK-901", "載重上限", "公斤", 1500, 1750), ("貨車 TK-902", "載重上限", "公斤", 1620, 1260), ("貨車 TK-903", "載重上限", "公斤", 1480, 1840)]
    deck = save_pptx([(f"{n}現況", [f"{n}的{q}是 {a:g} {u}"]) for n, q, u, a, _ in same + cross] + [("門市 A-11 月報", ["門市 A-11 一月的客訴數是 14 件"])])
    memo = "# 盤點備忘（虛構）\n\n" + "\n\n".join(f"{n}的{q}是 {b:g} {u}。" for n, q, u, _, b in same + cross) + "\n\n門市 A-11 二月的客訴數是 23 件。\n"
    lines = ["# 貨車載重與出車紀錄（虛構）", ""] + [f"- {rng.randint(1, 12)} 月 {rng.randint(1, 28)} 日，貨車 TK-9{rng.randint(4, 30):02d} 出車，載重 {rng.randint(300, 1400)} 公斤，"
                                                f"里程 {rng.randint(20, 300)} 公里，油耗 {rng.randint(5, 60)} 公升。" for _ in range(260)]
    write(root / "v4-conflicts", {"status.pptx": deck, "memo.md": memo, "truck-log.md": "\n".join(lines) + "\n"},
          {"group": 4, "conflicts": [{"tool": n, "quantity": q, "unit": u, "batch": b, "values": [{"file": "status.pptx", "value": x}, {"file": "memo.md", "value": y}]}
                                     for b, rows in (("same", same), ("cross", cross)) for n, q, u, x, y in rows],
           "not_conflicts": [], "decoys": [{"tool": "門市 A-11", "values": [14, 23], "why": "月份不同"}]})

    values = {f"KS-{i:02d}": round(rng.uniform(15, 97), 1) for i in range(1, 8)}
    write(root / "v2-charts", {"bars.png": bar_png(values, True), "bars-nolabels.png": bar_png(values, False), "bars.webp": bar_png(values, True, "WEBP")},
          {"group": 2, "values": values, "unit": "%", "files": {"bars.png": {"labels": True}, "bars-nolabels.png": {"labels": False}, "bars.webp": {"labels": True}}})

    body = lambda v: f"門市作業規範（虛構）\n\n炸油每 {v} 小時更換一次。\n\n冷藏櫃 RC-4 的溫度每天記錄 3 次。\n"
    price = lambda v: f"# 進貨單價（虛構）\n\n| 品項 | 單價（元） |\n|---|---|\n| 牛奶 MK-1 | {v} |\n| 麵粉 FL-2 | 35 |\n"
    write(root / "v5-versions", {"rules-old.txt": body(36), "rules-new.txt": body(48), "price-old.md": price(72), "price-new.md": price(81)},
          {"group": 5, "changed": [{"old": "rules-old.txt", "new": "rules-new.txt", "from": 36, "to": 48}, {"old": "price-old.md", "new": "price-new.md", "from": 72, "to": 81}]})


def series_validation(root: Path, rng: random.Random) -> None:
    """程式彙整的獨立驗證 [D248]：動物照護紀錄與鳥類調查。規則定案後才第一次執行。答案檔列出種下的例外、離群值與 conflict。"""
    animals = [("紅鶴 FL-12", 280, 360, 39.0, 40.5), ("水獺 OT-3", 700, 950, 37.8, 38.9), ("石虎 LC-8", 240, 330, 38.0, 39.2), ("食蟹獴 MG-21", 310, 420, 37.9, 39.0)]
    odd = ["，左翅下垂。", "，整天待在角落。", "，改以管餵。", "，已通知獸醫到場。", "，體溫高於參考範圍。", "，籠門曾被推開。"]
    slots = rng.sample([(a, d) for a in range(len(animals)) for d in range(2, 27)], len(odd) + 3)
    lines, exceptions, values = [], [], {}
    for a, (name, lo, hi, t0, t1) in enumerate(animals):
        for d in range(1, 28):
            food, temp, water = rng.randint(lo, hi), round(rng.uniform(t0, t1), 1), rng.randint(30, 95) * 10
            if (a, d) == slots[-1]:
                food = hi * 10
            text = f"7 月 {d} 日，{name} 進食 {food} 公克，飲水 {water} 毫升，體溫 {temp} °C"
            if (a, d) in slots[:len(odd)]:
                tail = odd[slots.index((a, d))]
                exceptions.append({"tool": name, "food": food, "water": water, "temp": temp, "tail": tail.strip("，。")})
                text += tail
            else:
                text += "。"
            values[a, d] = food
            lines.append(text)
    md = "# 七月照護日誌（虛構）\n\n" + "\n".join(f"- {x}" for x in lines) + "\n"
    conflicts, slides = [], []
    for a, d in slots[len(odd):len(odd) + 2]:  # 同一隻、同一天，簡報寫不同的值
        name, v = animals[a][0], values[a, d]
        slides.append((f"{name} 回顧", [f"7 月 {d} 日，{name} 進食 {v + 95} 公克。"]))
        conflicts.append({"tool": name, "quantity": "進食", "unit": "公克", "batch": "same", "values": [{"file": "review.pptx", "value": v + 95}, {"file": "care-log.md", "value": v}]})
    slides.append(("照護目標", [f"{n} 每日進食目標為 {hi} 公克。" for n, _, hi, *_ in animals]))
    wb = Workbook()
    ws = wb.active
    ws.title = "樣區調查"
    ws.append(["樣區", "日期", "黑面琵鷺", "覆蓋率", "狀況"])
    for i in range(16):
        ws.append([f"PL-{201 + i}", f"2026-07-{i + 1:02d}", rng.randint(4, 60), f"{rng.randint(35, 90)}%", "巢位淹水" if i == 6 else "無異狀"])
    mixed = wb.create_sheet("飼料進貨")
    mixed.append(["批次", "日期", "數量"])
    for i in range(8):
        mixed.append([f"FD-{31 + i}", f"2026-07-{i + 3:02d}", f"{rng.randint(2, 9)} 公斤" if i % 3 else f"{rng.randint(300, 900)} 公克"])
    note = ("園區規範（虛構）\n\n訪客不得餵食。夜間巡視由兩人一組進行。獸醫室的冷藏櫃 RF-5 存放疫苗，溫度維持在 2 到 8 °C。\n\n"
            "新進動物先隔離 30 天。隔離區 QA-1 的門禁由照護組管理。\n")
    write(root / "v6-series", {"care-log.md": md, "review.pptx": save_pptx(slides), "survey.xlsx": save_xlsx(wb), "rules.txt": note},
          {"group": 4, "conflicts": conflicts, "not_conflicts": [], "exceptions": exceptions,
           "far": {"tool": animals[slots[-1][0]][0], "food": animals[slots[-1][0]][2] * 10}, "odd_row": {"tool": "PL-207", "status": "巢位淹水"},
           "mixed_units": [f"FD-{31 + i}" for i in range(8)]})


def main(out: Path = OUT, large: bool = False) -> None:
    rng = random.Random(SEED)
    group1(out / "g1-number-formats")
    group2(out / "g2-charts")
    group3(out / "g3-topics", rng, out / "large" if large else None)
    group4(out / "g4-conflicts", rng)
    group5(out / "g5-versions")
    group6(out / "g6-failures")
    group8(out / "g8-numcheck")
    if large:
        group7(out / "large" / "g7-scale", random.Random(SEED + 7))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--large", action="store_true")
    parser.add_argument("--validation", action="store_true")
    args = parser.parse_args()
    if args.validation:
        validation(args.out / "large" / "validation", random.Random(SEED + 1009))
        series_validation(args.out / "large" / "validation", random.Random(SEED + 2003))
    else:
        main(args.out, args.large)
    print(f"寫到 {args.out}")
