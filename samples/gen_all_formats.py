"""產生 json 以外的 16 種副檔名各一份正常的檔（json 見 gen_aas.py）。內容全為虛構。不呼叫 model。

用法：uv run python samples/gen_all_formats.py  →  samples/all-formats/

每份檔寫一台不同的機台，各有 4 筆事實（SPECS）。expected.json 記每筆事實在哪一份檔的哪裡，格式和 g3-topics 相同。
要改內容：改 SPECS。

需要 LibreOffice（ppt、xls、pdf）與 macOS 的黑體字型（影像，換機器時改 CJK_FONT）。

重新產生的結果：
- pptx、xlsx、xlsm、csv、txt、md、svg：位元組相同。
- png、jpg、jpeg、webp、tif、tiff：同一版 Pillow 與字型下位元組相同。
- ppt、xls、pdf：同一版 LibreOffice 與字型下位元組相同。換版本時內容相同，位元組可能不同。
  LibreOffice 在 PDF 寫入轉檔時間、識別碼與檢查碼。pdf 函式把這些值固定。

xlsm 的 VBA 專案由 vba_project 直接寫出（MS-CFB、MS-OVBA）。它只有一個內容是註解的模組，沒有任何程序。
"""
import io
import os
import re
import struct
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.util import Inches, Pt

import gen_pdf01
from gen_formats import bar_png, fixed_zip, save_pptx, save_xlsx, write
from kmp import office

OUT = Path(__file__).parent / "all-formats"
CJK_FONT = "/System/Library/Fonts/STHeiti Medium.ttc"  # 和 gen_sample.py 相同。不 import 它：它要 matplotlib，專案的環境沒有
F = lambda size: ImageFont.truetype(CJK_FONT, size)
HEAD = ["項目", "數值", "單位", "說明"]

# 檔名：(標題, 機台, 位置的寫法, [(項目, 數值, 單位, 說明)])。位置的 {row} 是試算表的列，{page} 是每頁兩筆時的頁
SPECS = {
    "ppt-stepper-training.ppt": ("曝光機教育訓練", "曝光機 LX-22", "第 2 張投影片的表格", [
        ("對準誤差上限", 4.5, "nm", "超過時停機"), ("燈源壽命", 1800, "小時", "到期前一週備料"),
        ("曝光能量", 32.5, "mJ", "每班確認一次"), ("訓練時數", 16, "小時", "結訓後考核")]),
    "pptx-etcher-weekly.pptx": ("蝕刻機週會簡報", "蝕刻機 ET-21", "第 2 張投影片的表格", [
        ("腔體壓力", 38.5, "mTorr", "在管制內"), ("蝕刻速率", 415, "nm/min", "比上週高 6"),
        ("稼動率", 91.2, "%", "目標 90"), ("停機次數", 3, "次", "兩次為警報")]),
    "pdf-coater-maintenance.pdf": ("鍍膜機保養報告", "鍍膜機 PV-23", "第 1 頁的表格", [
        ("靶材剩餘厚度", 6.4, "mm", "低於 3 時更換"), ("膜厚均勻度", 1.8, "%", "在規格內"),
        ("真空漏率", 7.2, "mTorr/min", "超過上限 5"), ("保養工時", 5.5, "小時", "兩人作業")]),
    "xls-furnace-temperature.xls": ("擴散爐溫度紀錄", "擴散爐 DF-25", "sheet「溫度」第 {row} 列", [
        ("上段溫度", 902, "°C", "設定值 900"), ("中段溫度", 899, "°C", "設定值 900"),
        ("下段溫度", 896, "°C", "設定值 900"), ("升溫時間", 47, "分鐘", "上限 60")]),
    "xlsx-polisher-pad-life.xlsx": ("研磨機耗材壽命", "研磨機 CM-24", "sheet「耗材」第 {row} 列", [
        ("研磨墊已用時數", 412, "小時", "上限 600"), ("修整盤已用時數", 155, "小時", "上限 300"),
        ("研磨液流量", 210, "ml/min", "正常"), ("移除率", 268, "nm/min", "正常")]),
    "xlsm-cleaner-water-usage.xlsm": ("清洗機用水量", "清洗機 WC-26", "sheet「用水量」第 {row} 列", [
        ("純水用量", 58.6, "公升/批", "比上月少 4"), ("回收水比例", 72, "%", "目標 70"),
        ("藥液溫度", 65, "°C", "正常"), ("每日清洗批數", 34, "批", "兩班合計")]),
    "csv-tester-results.csv": ("測試機結果清單", "測試機 TS-27", "第 {row} 列", [
        ("測試片數", 1250, "片", "本週累計"), ("良率", 94.7, "%", "目標 93"),
        ("重測率", 2.3, "%", "上限 3"), ("平均測試時間", 48, "秒", "每片")]),
    "txt-shift-handover.txt": ("搬運車交接紀錄", "搬運車 AG-28", "第 {line} 行", [
        ("每日充電次數", 5, "次", "中午加充一次"), ("電池健康度", 87, "%", "低於 80 時更換"),
        ("行駛里程", 23.4, "公里", "日班"), ("誤停次數", 2, "次", "都在轉角")]),
    "md-metrology-guide.md": ("量測機操作規範", "量測機 MT-29", "表格第 {line} 筆", [
        ("校正週期", 14, "天", "由設備課執行"), ("標準片厚度", 100.3, "nm", "每次校正使用"),
        ("重複性", 0.12, "nm", "量測 10 次"), ("暖機時間", 25, "分鐘", "開機後")]),
    "png-yield-bar-chart.png": ("各機台良率長條圖", "KT-31 至 KT-34", "長條上方的數字", [
        ("KT-31", 92.4, "%", ""), ("KT-32", 87.1, "%", ""), ("KT-33", 91.5, "%", ""), ("KT-34", 78.9, "%", "")]),
    "jpg-pump-nameplate.jpg": ("真空幫浦銘牌", "真空幫浦 VP-32", "銘牌第 {line} 項", [
        ("額定功率", 3.7, "kW", ""), ("額定電壓", 380, "V", ""), ("抽氣速率", 640, "m³/h", ""), ("重量", 215, "kg", "")]),
    "jpeg-chiller-alarm-panel.jpeg": ("冰水機警報面板", "冰水機 CH-33", "第 {line} 格", [
        ("出水溫度", 12.8, "°C", "警報：高於 10"), ("回水溫度", 17.5, "°C", "正常"),
        ("水壓", 4.2, "bar", "正常"), ("流量", 96, "L/min", "正常")]),
    "webp-spare-parts-table.webp": ("機械手臂備品庫存", "機械手臂 RB-34", "表格第 {line} 筆", [
        ("皮帶庫存", 12, "條", "足夠"), ("軸承庫存", 3, "個", "低於安全量 5"),
        ("真空吸盤庫存", 40, "個", "足夠"), ("備品交期", 21, "天", "向原廠訂購")]),
    "tif-wafer-inspection.tif": ("晶圓檢查單", "檢查機 IS-35", "表格第 {line} 筆", [
        ("缺陷總數", 27, "個", "上限 40"), ("刮痕數", 4, "個", "集中在邊緣"),
        ("微粒數", 19, "個", "平均分布"), ("檢查時間", 6.5, "分鐘", "每片")]),
    "tiff-patrol-two-pages.tiff": ("廠務巡檢表", "空壓機 AC-36", "第 {page} 頁的表格", [
        ("出口壓力", 7.1, "bar", "正常"), ("油溫", 82, "°C", "上限 95"),
        ("運轉時數", 5230, "小時", "滿 6000 保養"), ("露點溫度", -42, "°C", "正常")]),
    "svg-exhaust-flow.svg": ("廢氣處理流程圖", "洗滌塔 SB-37", "流程圖第 {line} 個方塊", [
        ("進氣風量", 850, "CMM", ""), ("洗滌液酸鹼值", 8.6, "pH", ""), ("去除效率", 97.3, "%", ""), ("排氣濃度", 0.8, "ppm", "")]),
}

sentence = lambda tool, fact: (f"{fact[0]} 的良率" if fact[0].startswith("KT-") else f"{tool} 的{fact[0]}") + f"為 {fact[1]:g} {fact[2]}"
rows_of = lambda facts: [HEAD] + [[item, f"{value:g}", unit, note] for item, value, unit, note in facts]


# ---- 簡報、PDF、試算表、文字 ----

def pptx(title, tool, facts) -> bytes:
    """第 1 張是標題與內文，第 2 張是表格。"""
    prs = Presentation(io.BytesIO(save_pptx([
        (f"{title}（虛構）", [f"本份簡報說明{tool} 的現況。", f"重點一：{facts[0][0]}與{facts[1][0]}。", f"重點二：{facts[2][0]}與{facts[3][0]}。", "數值列在下一張的表格。"]),
        (f"{tool} 的數據", [])])))
    rows = rows_of(facts)
    grid = prs.slides[1].shapes.add_table(len(rows), 4, Inches(0.7), Inches(1.9), Inches(8.6), Inches(3)).table
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            grid.cell(r, c).text = text
            grid.cell(r, c).text_frame.paragraphs[0].font.size = Pt(18)
    for layout in [x for x in prs.slide_layouts if not x.used_by_slides]:  # 沒用到的版面配置：拿掉後 ppt 小很多
        prs.slide_layouts.remove(layout)
    box = prs.slides[1].shapes[1]  # save_pptx 的內文框沒有內容，拿掉
    box._element.getparent().remove(box._element)
    buf = io.BytesIO()
    prs.save(buf)
    return fixed_zip(buf.getvalue())


def pdf(title, tool, facts) -> bytes:
    """版面與字型沿用 gen_pdf01：flat ODT 由 LibreOffice 轉成 PDF。第 3 筆的說明是紅底（gen_pdf01.RED）。"""
    para = lambda style, text: f'<text:p text:style-name="{style}">{escape(text)}</text:p>'
    body = (para("Title", f"{title}（虛構）") + para("H1", "1. 摘要") + para("P", f"本報告記錄{tool} 的季保養結果。")
            + para("P", "真空漏率超過上限，已安排更換門封條。其他項目都在規格內。") + para("H1", "2. 量測結果")
            + gen_pdf01.table_xml(rows_of(facts), 1, True) + para("Small", "紅底的格表示超過上限。"))
    styles = gen_pdf01.STYLES.replace(escape(gen_pdf01.HEADER), "虛構內容，供測試使用")
    doc = (f'<?xml version="1.0" encoding="UTF-8"?><office:document {gen_pdf01.NS} office:version="1.3" office:mimetype="application/vnd.oasis.opendocument.text">'
           f"{styles}<office:body><office:text>{body}</office:text></office:body></office:document>")
    os.environ["SOURCE_DATE_EPOCH"] = "1767225600"  # LibreOffice 以它當內嵌字型的時間（2026-01-01）
    data = office.convert(doc.encode("utf-8"), "fodt", "pdf")
    data = re.sub(rb"(/CreationDate\(D:)\d{14}[^)]{7}", rb"\g<1>20260101000000+00'00'", data)  # 長度不變，檔內的位移不必重算
    data = re.sub(rb"20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d", b"2026-01-01T00:00:00", data)  # XMP 的日期
    return re.sub(rb"/ID \[[^\]]*\]|/DocChecksum /\w+", lambda m: re.sub(rb"[0-9A-F]{32}", b"0" * 32, m.group()), data)


def book(tool, facts, sheet, vba=False) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    ws.append(["機台", *HEAD])
    for fact in facts:
        ws.append([tool, *fact])
    for cell in ws[1]:
        cell.font, cell.fill = Font(bold=True), PatternFill("solid", fgColor="DDE6F0")
    for col, width in zip("ABCDE", (18, 20, 10, 12, 20)):
        ws.column_dimensions[col].width = width
    if vba:  # openpyxl 從 vba_archive 複製 vbaProject.bin，並寫入 xlsm 的 content type 與關聯
        wb.code_name, ws.sheet_properties.codeName = "ThisWorkbook", "Sheet1"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
            z.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>')
            z.writestr("xl/vbaProject.bin", vba_project())
        wb.vba_archive = zipfile.ZipFile(buf)
    return save_xlsx(wb)


def txt(title, tool, facts) -> str:
    return f"{title}（虛構）\n\n" + "".join(f"{sentence(tool, f)}。{f[3]}。\n" for f in facts)


def md(title, tool, facts) -> str:
    rows = rows_of(facts)
    line = lambda cells: "| " + " | ".join(cells) + " |\n"
    return (f"# {title}（虛構）\n\n## 適用範圍\n\n本規範適用於{tool}。\n\n## 步驟\n\n1. 開機並等待暖機完成。\n2. 放上標準片並執行校正。\n3. 記錄結果。\n\n"
            f"## {tool} 的參數\n\n" + line(rows[0]) + line(["---"] * 4) + "".join(map(line, rows[1:])))


# ---- 影像 ----

def save(ims, fmt, **kw) -> bytes:
    buf = io.BytesIO()
    ims[0].save(buf, fmt, **kw, **({"save_all": True, "append_images": ims[1:]} if ims[1:] else {}))
    return buf.getvalue()


def canvas(w, h, bg="#FFFFFF"):
    im = Image.new("RGB", (w, h), bg)
    return im, ImageDraw.Draw(im)


def table_page(title, tool, facts, foot):
    """標題、表格與一行註腳。"""
    im, d = canvas(900, 420)
    d.text((40, 30), f"{title}（虛構）", font=F(32), fill="#222B38")
    d.text((40, 82), tool, font=F(24), fill="#1F5FA8")
    for r, row in enumerate(rows_of(facts)):
        for (x0, x1), text in zip(((40, 290), (290, 420), (420, 550), (550, 860)), row):
            d.rectangle([x0, 130 + r * 46, x1, 176 + r * 46], fill="#DDE6F0" if r == 0 else None, outline="#8A929C")
            d.text((x0 + 16, 141 + r * 46), text, font=F(22), fill="#222B38")
    d.text((40, 380), foot, font=F(18), fill="#667085")
    return im


def nameplate(title, tool, facts):
    im, d = canvas(900, 560, "#8A929C")
    d.rounded_rectangle([40, 40, 860, 520], 24, fill="#E9ECEF", outline="#3A414B", width=5)
    for x, y in ((75, 75), (825, 75), (75, 485), (825, 485)):  # 四角的螺絲
        d.ellipse([x - 12, y - 12, x + 12, y + 12], fill="#9AA2AC", outline="#3A414B", width=2)
    d.text((450, 100), f"{title}（虛構）", font=F(32), fill="#222B38", anchor="mm")
    d.text((450, 160), tool, font=F(40), fill="#222B38", anchor="mm")
    for i, (item, value, unit, _) in enumerate(facts):
        y = 215 + i * 66
        d.line([110, y, 790, y], fill="#3A414B", width=2)
        d.text((130, y + 14), item, font=F(32), fill="#222B38")
        d.text((770, y + 14), f"{value:g} {unit}", font=F(32), fill="#222B38", anchor="ra")
    return im


def panel(title, tool, facts):
    im, d = canvas(900, 560, "#1E2A38")
    d.text((40, 28), f"{title}（虛構）　{tool}", font=F(30), fill="white")
    for i, (item, value, unit, note) in enumerate(facts):
        x, y, alarm = 40 + i % 2 * 420, 95 + i // 2 * 220, note.startswith("警報")
        d.rounded_rectangle([x, y, x + 400, y + 200], 14, fill="#B3261E" if alarm else "#2F4157")
        d.text((x + 24, y + 18), item, font=F(28), fill="white")
        d.text((x + 24, y + 64), f"{value:g} {unit}", font=F(56), fill="white")
        d.text((x + 24, y + 150), note, font=F(26), fill="white")
    return im


def svg(title, tool, facts) -> str:
    """四個方塊由左到右以箭頭相連。"""
    out = []
    for i, (item, value, unit, _) in enumerate(facts):
        x = 30 + i * 225
        out.append(f'<rect x="{x}" y="120" width="175" height="110" rx="10" fill="#E8EEF5" stroke="#1F5FA8" stroke-width="2"/>'
                   f'<text x="{x + 87.5}" y="162" font-size="20" text-anchor="middle">{escape(item)}</text>'
                   f'<text x="{x + 87.5}" y="202" font-size="26" font-weight="bold" text-anchor="middle">{value:g} {escape(unit)}</text>')
        if i:
            out.append(f'<path d="M{x - 48} 175 H{x - 16}" stroke="#222B38" stroke-width="3"/><path d="M{x - 18} 167 L{x - 4} 175 L{x - 18} 183 Z" fill="#222B38"/>')
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="910" height="320" viewBox="0 0 910 320" '
            'font-family="\'Heiti TC\', \'PingFang TC\', \'Microsoft JhengHei\', \'Noto Sans CJK TC\', sans-serif" fill="#222B38">\n'
            f'<rect width="910" height="320" fill="#FFFFFF"/>\n<text x="30" y="50" font-size="28">{escape(title)}（虛構）</text>\n'
            f'<text x="30" y="88" font-size="20">{escape(tool)}</text>\n' + "\n".join(out) + "\n</svg>\n")


# ---- xlsm 的 VBA 專案 ----

def cfb(streams: dict[str, bytes]) -> bytes:
    """最小的 CFB（第 3 版，512 位元組的 sector）。名稱以 VBA/ 開頭的 stream 放在 VBA 這個 storage。每個 stream 小於 4,096 位元組，都放在 mini stream。"""
    free, end, none = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFF
    pad = lambda b, n, fill=b"\0": b + fill * (-len(b) % n)
    names = ["Root Entry", "VBA", *streams]
    mini, minifat, start = b"", [], {}
    for name, data in streams.items():
        assert 0 < len(data) < 4096, name
        n, start[name] = -(-len(data) // 64), len(minifat)
        minifat += [*range(len(minifat) + 1, len(minifat) + n), end]
        mini += pad(data, 64)
    links = {}  # 目錄項的編號 -> [左, 右, 子]

    def tree(ids):
        """同一層的項目排成平衡的二元樹。順序是先比長度，再比大寫的名稱。"""
        if not ids:
            return none
        mid = len(ids) // 2
        left, right = tree(ids[:mid]), tree(ids[mid + 1:])
        links.setdefault(ids[mid], [none, none, none])[:2] = left, right
        return ids[mid]
    base = lambda i: names[i].split("/")[-1]
    level = lambda inside: sorted((i for i in range(1, len(names)) if names[i].startswith("VBA/") == inside), key=lambda i: (len(base(i)), base(i).upper()))
    links[0] = [none, none, tree(level(False))]
    links[1][2] = tree(level(True))
    n_dir, n_minifat, n_mini = -(-len(names) // 4), -(-len(minifat) // 128), -(-len(mini) // 512)
    directory = b""
    for i, name in enumerate(names):
        raw = base(i).encode("utf-16-le") + b"\0\0"
        first, size = (1 + n_dir + n_minifat, len(mini)) if i == 0 else (0, 0) if i == 1 else (start[name], len(streams[name]))
        directory += struct.pack("<64sHBB3I16sI8s8sIQ", raw, len(raw), 5 if i == 0 else 1 if i == 1 else 2, 1, *links[i], b"", 0, b"", b"", first, size)
    empty = struct.pack("<64sHBB3I16sI8s8sIQ", b"", 0, 0, 0, none, none, none, b"", 0, b"", b"", 0, 0)
    fat = [0xFFFFFFFD]  # sector 0 是 FAT，之後依序是目錄、mini FAT、mini stream
    for n in (n_dir, n_minifat, n_mini):
        fat += [*range(len(fat) + 1, len(fat) + n), end]
    assert len(fat) <= 128
    ints = lambda values: pad(struct.pack(f"<{len(values)}I", *values), 512, b"\xff")
    header = struct.pack("<8s16s5H6s9I", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", b"", 0x3E, 3, 0xFFFE, 9, 6, b"", 0, 1, 1, 0, 4096, 1 + n_dir, n_minifat, end, 0)
    return header + struct.pack("<109I", 0, *[free] * 108) + ints(fat) + directory + empty * (n_dir * 4 - len(names)) + ints(minifat) + pad(mini, 512)


def vba_project() -> bytes:
    """VBA 專案（MS-OVBA）：活頁簿與工作表的空白模組，加上一個只有註解的 Module1。"""
    def compressed(data: bytes) -> bytes:
        """MS-OVBA 2.4.1 的格式。全部用原文的 token，不壓縮。"""
        body = b"".join(b"\0" + data[i:i + 8] for i in range(0, len(data), 8))
        assert len(body) <= 4096
        return b"\x01" + struct.pack("<H", 0xB000 | len(body) - 1) + body

    guid = "{5A1B2C3D-0000-4000-8000-000000000026}"

    def protected(data: bytes, seed: int = 0x10) -> str:
        """MS-OVBA 2.4.3.2 的編碼：專案的保護狀態（沒有保護、沒有密碼、看得到）。"""
        key = sum(guid.encode()) & 0xFF
        out, plain = [seed, seed ^ 2, seed ^ key], key
        for b in bytes((seed & 6) // 2) + struct.pack("<I", len(data)) + data:
            out.append(b ^ (out[-2] + plain & 0xFF))
            plain = b
        return bytes(out).hex().upper()

    doc = lambda name, base: (f'Attribute VB_Name = "{name}"\r\nAttribute VB_Base = "0{{{base}-0000-0000-C000-000000000046}}"\r\n'
                              "Attribute VB_GlobalNameSpace = False\r\nAttribute VB_Creatable = False\r\nAttribute VB_PredeclaredId = True\r\n"
                              "Attribute VB_Exposed = True\r\nAttribute VB_TemplateDerived = False\r\nAttribute VB_Customizable = True\r\n")
    modules = {"ThisWorkbook": doc("ThisWorkbook", "00020819"), "Sheet1": doc("Sheet1", "00020820"),
               "Module1": 'Attribute VB_Name = "Module1"\r\n\' Synthetic sample. This module has no procedures.\r\n'}
    rec = lambda kind, data=b"": struct.pack("<HI", kind, len(data)) + data
    both = lambda kind, wide, text: rec(kind, text.encode()) + rec(wide, text.encode("utf-16-le"))
    u32 = lambda n: struct.pack("<I", n)
    directory = (rec(0x01, u32(1)) + rec(0x02, u32(0x409)) + rec(0x14, u32(0x409)) + rec(0x03, struct.pack("<H", 1252)) + rec(0x04, b"VBAProject")
                 + both(0x05, 0x40, "") + rec(0x06) + rec(0x3D) + rec(0x07, u32(0)) + rec(0x08, u32(0)) + struct.pack("<HIIH", 0x09, 4, 1, 0) + both(0x0C, 0x3C, "")
                 + rec(0x0F, struct.pack("<H", len(modules))) + rec(0x13, b"\xff\xff"))
    for name in modules:
        directory += (both(0x19, 0x47, name) + both(0x1A, 0x32, name) + both(0x1C, 0x48, "") + rec(0x31, u32(0)) + rec(0x1E, u32(0)) + rec(0x2C, b"\xff\xff")
                      + rec(0x21 if name == "Module1" else 0x22) + rec(0x2B))
    directory += rec(0x10)
    project = (f'ID="{guid}"\r\nDocument=ThisWorkbook/&H00000000\r\nDocument=Sheet1/&H00000000\r\nModule=Module1\r\nName="VBAProject"\r\nHelpContextID="0"\r\n'
               f'VersionCompatible32="393222000"\r\nCMG="{protected(bytes(4))}"\r\nDPB="{protected(bytes(1))}"\r\nGC="{protected(bytes([255]))}"\r\n\r\n'
               "[Host Extender Info]\r\n&H00000001={3832D640-CF90-11CF-8E43-00A0C911005A};VBE;&H00000000\r\n\r\n"
               "[Workspace]\r\nThisWorkbook=0, 0, 0, 0, C\r\nSheet1=0, 0, 0, 0, C\r\nModule1=0, 0, 0, 0, C\r\n")
    return cfb({"VBA/dir": compressed(directory), "VBA/_VBA_PROJECT": b"\xcc\x61\xff\xff\0\0\0",
                **{f"VBA/{name}": compressed(code.encode()) for name, code in modules.items()}, "PROJECT": project.encode()})


# ---- 產生 ----

def build(name: str) -> bytes | str:
    title, tool, _, facts = SPECS[name]
    match name.rsplit(".", 1)[1]:
        case "ppt": return office.convert(pptx(title, tool, facts), "pptx", "ppt")
        case "pptx": return pptx(title, tool, facts)
        case "pdf": return pdf(title, tool, facts)
        case "xls": return office.convert(book(tool, facts, "溫度"), "xlsx", "xls")
        case "xlsx": return book(tool, facts, "耗材")
        case "xlsm": return book(tool, facts, "用水量", vba=True)
        case "csv": return "".join(",".join(r) + "\n" for r in [["機台", *HEAD]] + [[tool, *r] for r in rows_of(facts)[1:]])
        case "txt": return txt(title, tool, facts)
        case "md": return md(title, tool, facts)
        case "png": return bar_png({item: value for item, value, *_ in facts}, True)
        case "jpg": return save([nameplate(title, tool, facts)], "JPEG", quality=90)
        case "jpeg": return save([panel(title, tool, facts)], "JPEG", quality=90)
        case "webp": return save([table_page(title, tool, facts, "安全庫存由倉管每月確認")], "WEBP", quality=90)
        case "tif": return save([table_page(title, tool, facts, "檢查方式：明場與暗場各一次")], "TIFF", compression="tiff_lzw")
        case "tiff": return save([table_page(title, tool, facts[i:i + 2], f"第 {i // 2 + 1} 頁，共 2 頁") for i in (0, 2)], "TIFF", compression="tiff_lzw")
        case "svg": return svg(title, tool, facts)


def main(out: Path = OUT) -> None:
    topics = []
    for name, (title, tool, where, facts) in SPECS.items():
        line = 3 if name.endswith(".txt") else 1  # txt 的事實從第 3 行開始
        topics.append({"topic": title, "tool": tool, "facts": [
            {"text": sentence(tool, f), "value": f[1], "unit": f[2], "file": name, "where": where.format(row=i + 2, page=i // 2 + 1, line=i + line)}
            for i, f in enumerate(facts)]})
    write(out, {name: build(name) for name in SPECS},
          {"group": "all-formats", "topics": topics, "note": "每種副檔名一份檔，每份 4 筆事實。png、jpg、jpeg、webp、tif、tiff 的文字要經過 OCR 才讀得到"})


if __name__ == "__main__":
    main()
    print(f"寫到 {OUT}")
