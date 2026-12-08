"""產生 pptx 的陷阱樣本：檔案的原生結構與讀者看到的畫面不一致的各種情況 [D128]。內容全為虛構。

用法：python3 gen_sample03.py  →  sample-03.pptx、sample-03.expected.json
每個陷阱一個代號（例如 OFFCANVAS-02），寫在文字或圖片上；expected.json 列出它必須出現或不得出現在 Extract 的輸出中。
圖片上的字要靠 OCR 才讀得到，所以分成 text（原生文字）與 ocr（圖片上的字）兩組。
"""
import io
import json
import struct
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.chart.data import XyChartData
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_THEME_COLOR
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE, PROG_ID
from pptx.opc.packuri import PackURI
from pptx.oxml import parse_xml
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

OUT = Path(__file__).parent
NS = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
WHITE, RED, GREEN, YELLOW = RGBColor(255, 255, 255), RGBColor(255, 0, 0), RGBColor(0, 176, 80), RGBColor(255, 255, 0)


def png(left: str, right: str = "", size=(800, 300), color="#DDE6F0") -> io.BytesIO:
    """一張圖，左半與右半各寫一個代號。"""
    im = Image.new("RGB", size, color)
    draw, font = ImageDraw.Draw(im), ImageFont.load_default(size=44)
    draw.rectangle([4, 4, size[0] - 5, size[1] - 5], outline="#333333", width=3)
    draw.text((30, size[1] // 2 - 22), left, fill="black", font=font)
    draw.text((size[0] // 2 + 30, size[1] // 2 - 22), right, fill="black", font=font)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    buf.seek(0)
    return buf


def emf() -> bytes:
    """最小的 EMF：兩個矩形。從試算表貼上的內容常是這種向量格式。"""
    records = [struct.pack("<2I4i", 43, 24, *box) for box in ((20, 20, 380, 180), (60, 60, 200, 140))]  # EMR_RECTANGLE
    records.append(struct.pack("<5I", 14, 20, 0, 16, 20))  # EMR_EOF
    size = 88 + sum(map(len, records))
    header = struct.pack("<2I4i4i4I2H3I2i2i", 1, 88, 0, 0, 400, 200, 0, 0, 10583, 5292, 0x464D4520, 0x10000, size, len(records) + 1,
                         1, 0, 0, 0, 0, 1920, 1080, 508, 286)
    return header + b"".join(records)


def box(slide, text, x, y, w=4.0, h=0.6):
    shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    shape.text_frame.text = text
    return shape


def rect(slide, x, y, w, h, color=WHITE, kind=MSO_SHAPE.RECTANGLE):
    shape = slide.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
    shape.fill.solid()
    shape.fill.fore_color.rgb = color
    shape.line.fill.background()
    return shape


def outline(shape, color=RED, width=2.5):
    """只有外框、沒有填滿：圈、框這類標記。"""
    shape.fill.background()
    shape.line.color.rgb = color
    shape.line.width = Pt(width)
    return shape


def line(slide, x0, y0, x1, y1, color=RED, arrow=False):
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x0), Inches(y0), Inches(x1), Inches(y1))
    c.line.color.rgb, c.line.width = color, Pt(2.5)
    if arrow:
        c.line._get_or_add_ln().append(parse_xml(f'<a:tailEnd {NS} type="triangle"/>'))
    return c


def tick(slide, x, y, size=0.3):
    """手繪的勾：任意多邊形。"""
    fb = slide.shapes.build_freeform(Inches(x), Inches(y + size * 0.5))
    fb.add_line_segments([(Inches(x + size * 0.35), Inches(y + size)), (Inches(x + size), Inches(y))], close=False)
    return outline(fb.convert_to_shape(), width=3)


def tick_png() -> io.BytesIO:
    """小貼圖的勾：透明背景。"""
    im = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
    ImageDraw.Draw(im).line([(10, 50), (38, 82), (88, 12)], fill=(255, 0, 0, 255), width=12)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    buf.seek(0)
    return buf


def table_png(rows, red=None) -> io.BytesIO:
    """表格的截圖：有格線，red 是要塗成紅底的 (列, 欄)。"""
    cw, ch = 220, 60
    im = Image.new("RGB", (cw * len(rows[0]) + 1, ch * len(rows) + 1), "white")
    draw, font = ImageDraw.Draw(im), ImageFont.load_default(size=26)
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            fill = "#D9D9D9" if r == 0 else "#FF0000" if (r, c) == red else "white"
            draw.rectangle([c * cw, r * ch, (c + 1) * cw, (r + 1) * ch], fill=fill, outline="black", width=2)
            draw.text((c * cw + 14, r * ch + 14), value, fill="black", font=font)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    buf.seek(0)
    return buf


def workbook() -> io.BytesIO:
    """嵌入的活頁簿：有公式、合併的表頭、一格紅底。顯示的範圍寫在 oleSize。"""
    from openpyxl import Workbook
    from openpyxl.styles import PatternFill
    wb = Workbook()
    ws = wb.active
    for row in (["機台 XLSX-37", "膜厚", None], [None, "中心", "邊緣"], ["CVD-01", 45.2, 44.1], ["CVD-02", 46.8, 45.9], ["平均", "=AVERAGE(B3:B4)", "=AVERAGE(C3:C4)"]):
        ws.append(row)
    ws.merge_cells("A1:A2")
    ws.merge_cells("B1:C1")
    ws["B4"].fill = PatternFill("solid", fgColor="FFFF0000")
    ws["F9"] = "顯示範圍以外 XLSXOUT-38"
    buf = io.BytesIO()
    wb.save(buf)
    # openpyxl 不寫公式的計算結果與 oleSize：補上，和 Excel 存出來的檔案一致
    import re
    import zipfile
    src, out = zipfile.ZipFile(buf), io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "xl/workbook.xml":
                data = data.replace(b"<sheets>", b'<oleSize ref="A1:C5"/><sheets>') if b"<bookViews" not in data else re.sub(
                    rb"(</bookViews>)", rb'\1<oleSize ref="A1:C5"/>', data)
            if item.filename == "xl/worksheets/sheet1.xml":
                data = data.replace(b"<f>AVERAGE(B3:B4)</f><v></v>", b"<f>AVERAGE(B3:B4)</f><v>46</v>").replace(
                    b"<f>AVERAGE(C3:C4)</f><v></v>", b"<f>AVERAGE(C3:C4)</f><v>45</v>")
            dst.writestr(item, data)
    out.seek(0)
    return out


def new_slide(prs, title):
    slide = prs.slides.add_slide(prs.slide_layouts[5])  # Title Only
    slide.shapes.title.text = title
    return slide


def template_text(holder, shape_id, text, x, y):
    """母片與版面配置不能用 python-pptx 加圖形：直接寫進 spTree。"""
    holder.shapes._spTree.append(parse_xml(
        f'<p:sp {NS}><p:nvSpPr><p:cNvPr id="{shape_id}" name="Template {shape_id}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
        f'<p:spPr><a:xfrm><a:off x="{Inches(x)}" y="{Inches(y)}"/><a:ext cx="{Inches(3)}" cy="{Inches(0.4)}"/></a:xfrm>'
        f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
        f'<p:txBody><a:bodyPr/><a:p><a:r><a:rPr lang="zh-TW" sz="1200"/><a:t>{text}</a:t></a:r></a:p></p:txBody></p:sp>'))


def blip_fill(slide, image) -> str:
    _, rid = slide.part.get_or_add_image_part(image)
    return f'<a:blipFill {NS}><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></a:blipFill>'


def build() -> dict:
    prs = Presentation()
    template_text(prs.slide_master, 9001, "機密 MASTER-19", 6.8, 0.1)
    template_text(prs.slide_master, 9002, "KMP 合成樣本頁尾 FOOTER-20", 0.3, 7.0)
    traps = []

    def trap(slide, name, *, text=(), no_text=(), ocr=(), no_ocr=(), checks=()):
        traps.append({"slide": slide, "trap": name, "text": list(text), "no_text": list(no_text), "ocr": list(ocr),
                      "no_ocr": list(no_ocr), "checks": list(checks)})

    # ---- 1：畫布與遮蓋 ----
    s = new_slide(prs, "畫布與遮蓋")
    box(s, "一般的文字 VISIBLE-01", 0.5, 1.6)
    box(s, "整個在畫布外 OFFCANVAS-02", -6, 2.0)
    hidden = box(s, "在選取窗格被隱藏 HIDDENSHAPE-03", 0.5, 2.3)
    hidden._element._nvXxPr.cNvPr.set("hidden", "1")
    box(s, "一半在畫布外 PARTIAL-04", 8.5, 2.3, w=4)
    box(s, "被白色方塊完全蓋住 COVERED-05", 0.5, 3.2, w=4, h=0.6)
    rect(s, 0.4, 3.1, 4.4, 0.9)
    box(s, "被方塊蓋住一部分 HALFCOVER-06", 0.5, 4.4, w=5, h=0.6)
    rect(s, 4.0, 4.3, 2.0, 0.9)
    box(s, "被橢圓蓋到 OVAL-21", 0.5, 5.6, w=5, h=0.6)
    rect(s, 4.0, 5.5, 2.0, 0.9, kind=MSO_SHAPE.OVAL)
    trap(1, "一般的文字", text=["VISIBLE-01"])
    trap(1, "整個在畫布外", no_text=["OFFCANVAS-02"], checks=[["info", "excluded_off_canvas"]])
    trap(1, "隱藏的圖形", no_text=["HIDDENSHAPE-03"], checks=[["info", "excluded_hidden"]])
    trap(1, "部分在畫布外：保留", text=["PARTIAL-04"])
    trap(1, "被不透明的矩形完全蓋住", no_text=["COVERED-05"], checks=[["info", "excluded_occluded"]])
    trap(1, "被部分蓋住、被非矩形蓋到：保留並送審", text=["HALFCOVER-06", "OVAL-21"], checks=[["warning", "partly_occluded"]])
    trap(1, "母片上的文字每頁都看得到", text=["MASTER-19", "FOOTER-20"])

    # ---- 2：隱藏的投影片 ----
    s = new_slide(prs, "隱藏的投影片")
    s._element.set("show", "0")
    box(s, "這一頁不會放映 HIDDENSLIDE-07", 0.5, 2.0)
    trap(2, "隱藏的投影片：擷取並標記", text=["HIDDENSLIDE-07"])

    # ---- 3：圖片的外觀 ----
    s = new_slide(prs, "圖片的外觀")
    pic = s.shapes.add_picture(png("LEFT08", "RIGHT09"), Inches(0.3), Inches(1.5), Inches(2), Inches(1.5))
    pic.crop_left = 0.5  # 左半被裁掉；框是 2×1.5，剩下的右半是 400×300
    pic = s.shapes.add_picture(png("ROTATE22"), Inches(3.5), Inches(1.2), Inches(3.2), Inches(1.2))
    pic.rotation = 90
    pic = s.shapes.add_picture(png("FLIP23"), Inches(6.2), Inches(1.5), Inches(3.2), Inches(1.2))
    pic._element.spPr.find(qn("a:xfrm")).set("flipH", "1")
    s.shapes.add_picture(png("INSIDE10", "OUTSIDE11"), Inches(6.0), Inches(3.2), Inches(8), Inches(3))  # 右半在畫布外
    s.shapes.add_picture(png("SHOWN12", "MASKED13"), Inches(0.3), Inches(3.4), Inches(4), Inches(1.5))
    rect(s, 2.3, 3.4, 2.0, 1.5)  # 白色方塊蓋住右半
    s.shapes.add_picture(png("BURIED14"), Inches(0.3), Inches(5.3), Inches(3.2), Inches(1.2))
    alt = s.shapes.add_picture(png("ONTOP24", color="#F0E0D0"), Inches(0.2), Inches(5.2), Inches(3.4), Inches(1.4))  # 圖疊圖
    alt._element._nvXxPr.cNvPr.set("descr", "替代文字 ALT-18")
    trap(3, "裁切：被裁掉的區域不進系統", ocr=["RIGHT09"], no_ocr=["LEFT08"])
    trap(3, "旋轉：影像已轉正為讀者看到的方向", ocr=[])
    trap(3, "部分在畫布外：影像同樣裁切", ocr=["INSIDE10"], no_ocr=["OUTSIDE11"])
    trap(3, "被矩形蓋住一部分：塗掉", ocr=["SHOWN12"], no_ocr=["MASKED13"])
    trap(3, "被另一張圖完全蓋住", ocr=["ONTOP24"], no_ocr=["BURIED14"], checks=[["info", "excluded_occluded"]])
    trap(3, "替代文字", text=["ALT-18"])

    # ---- 4：文字 ----
    s = prs.slides.add_slide(prs.slide_layouts[1])  # Title and Content
    s.shapes.title.text = "文字的角色與格式"
    body = s.placeholders[1].text_frame
    body.text = "第一層 LEVEL1-25"
    para = body.add_paragraph()
    para.text, para.level = "第二層 LEVEL2-26", 1

    def runs(shape, *parts):
        para = shape.text_frame.paragraphs[0]
        para.text = ""
        for text, fmt in parts:
            run = para.add_run()
            run.text = text
            for key, value in fmt.items():
                if key == "color":
                    run.font.color.rgb = value
                elif key == "link":
                    run.hyperlink.address = value
                elif key in ("baseline", "strike"):
                    run._r.get_or_add_rPr().set(key, value)
                else:
                    setattr(run.font, key, value)
    two = box(s, "", 0.5, 4.2, w=6)
    two.text_frame.paragraphs[0].add_run().text = "Leak rate"
    two.text_frame.paragraphs[0].add_line_break()
    two.text_frame.paragraphs[0].add_run().text = "8.2 mTorr BREAK-27"
    runs(box(s, "", 0.5, 5.0, w=9), ("底壓 10", {}), ("-6", {"baseline": "30000"}), (" Torr，氣體 CF", {}), ("4", {"baseline": "-25000"}),
         ("，流量 ", {}), ("45 sccm", {"strike": "sngStrike"}), (" 50 sccm，結果 ", {}), ("NG", {"color": RED, "bold": True}),
         ("，詳見 ", {}), ("規格書", {"link": "https://example.invalid/spec"}))
    runs(box(s, "", 0.5, 5.8, w=6), ("整段都是粗體 ALLBOLD-28", {"bold": True}))
    trap(4, "段落內換行保留", text=["Leak rate\n8.2 mTorr BREAK-27"], no_text=["Leak rate8.2"])
    trap(4, "兩層清單", text=["LEVEL1-25", "LEVEL2-26"])
    trap(4, "上下標、刪除線、局部強調、超連結", text=["底壓 10-6 Torr，氣體 CF4，流量 45 sccm 50 sccm，結果 NG，詳見 規格書"])

    # ---- 5：表格與圖表 ----
    s = new_slide(prs, "表格與圖表")
    table = s.shapes.add_table(4, 3, Inches(0.5), Inches(1.5), Inches(5), Inches(2)).table
    rows = [["機台", "量測結果 MERGED-29", ""], ["ETCH-01", "45.2 nm", "NG"], ["ETCH-02", "44.8 nm", "OK"], ["ETCH-03", "45.0 nm", "Watch"]]
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            table.cell(r, c).text = value
    table.cell(0, 1).merge(table.cell(0, 2))
    for r, color in ((1, RED), (2, GREEN), (3, YELLOW)):
        table.cell(r, 2).fill.solid()
        table.cell(r, 2).fill.fore_color.rgb = color
    data = XyChartData()
    series = data.add_series("SCATTER-30")
    for x, y in ((1, 2), (3, 4)):
        series.add_data_point(x, y)
    chart = s.shapes.add_chart(XL_CHART_TYPE.XY_SCATTER, Inches(5.8), Inches(1.5), Inches(4), Inches(3), data).chart
    chart.category_axis.has_title, chart.value_axis.has_title = True, True
    chart.category_axis.axis_title.text_frame.text = "Pressure XAXIS-31"
    chart.value_axis.axis_title.text_frame.text = "Etch rate YAXIS-32"
    trap(5, "合併的表頭、以底色表示狀態", text=["機台: ETCH-01 | 量測結果 MERGED-29: 45.2 nm | 量測結果 MERGED-29: NG（紅底）",
                                               "量測結果 MERGED-29: OK（綠底）", "量測結果 MERGED-29: Watch（黃底）"])
    trap(5, "散佈圖的 x、y 與座標軸標題", text=["SCATTER-30: (1, 2), (3, 4)", "XAXIS-31", "YAXIS-32"])

    # ---- 6：範本以外看得到的、與讀不到的 ----
    s = new_slide(prs, "背景、填滿與其他")
    s._element.cSld.insert(0, parse_xml(f'<p:bg {NS}><p:bgPr>{blip_fill(s, png("", "BACKGROUND15", size=(1000, 750), color="#F4F4EA"))}'
                                        f'<a:effectLst/></p:bgPr></p:bg>'))
    filled = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.5), Inches(1.6), Inches(4), Inches(1.5))
    sp = filled._element.spPr
    sp.insert(list(sp).index(sp.find(qn("a:prstGeom"))) + 1, parse_xml(blip_fill(s, png("FILLPIC16"))))
    vector = s.shapes.add_picture(png("x"), Inches(0.5), Inches(3.6), Inches(3), Inches(1.5))
    part = s.part.related_part(vector._element.blip_rId)  # python-pptx 不能直接加 emf：把這張圖的 part 換成 emf
    part.partname, part._content_type, part._blob = PackURI("/ppt/media/image99.emf"), "image/x-emf", emf()
    s.notes_slide.notes_text_frame.text = "講者備忘：這一頁先講背景 NOTES-17"
    s.shapes._spTree.append(parse_xml(  # SmartArt 的外殼（沒有內容）：本版不擷取，但必須留下紀錄
        f'<p:graphicFrame {NS}><p:nvGraphicFramePr><p:cNvPr id="9100" name="Diagram 1"/><p:cNvGraphicFramePr/><p:nvPr/></p:nvGraphicFramePr>'
        f'<p:xfrm><a:off x="{Inches(5.5)}" y="{Inches(3.6)}"/><a:ext cx="{Inches(3)}" cy="{Inches(1.5)}"/></p:xfrm>'
        f'<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/diagram"/></a:graphic></p:graphicFrame>'))
    trap(6, "背景圖", ocr=["BACKGROUND15"])
    trap(6, "以圖片填滿的圖形", ocr=["FILLPIC16"])
    trap(6, "EMF 圖片轉成可讀的格式", ocr=[])
    trap(6, "備忘稿：擷取並標記", text=["NOTES-17"])
    trap(6, "SmartArt：不擷取但留下紀錄", checks=[["warning", "unsupported_smartart"]])

    # ---- 7：疊在其他元素上的標記 [D140] ----
    # 中文字是全形，寬度等於字級（18 pt = 0.25 吋），文字方塊的內距 0.1 吋：標記的位置由此算出。
    def cjk(slide, text, x, y, w=4.5):
        shape = box(slide, text, x, y, w=w, h=0.5)
        for run in shape.text_frame.paragraphs[0].runs:
            run.font.size = Pt(18)
        return shape

    s = new_slide(prs, "標記")
    cjk(s, "量測的結果是偏高需要重測", 0.5, 1.5)
    outline(s.shapes.add_shape(MSO_SHAPE.OVAL, Inches(2.0), Inches(1.5), Inches(0.7), Inches(0.5)))       # 圈住「偏高」
    cjk(s, "本週的重點是良率回升", 0.5, 2.2)
    line(s, 2.1, 2.68, 3.1, 2.68)                                                                           # 底線在「良率回升」下
    cjk(s, "處理的方式有清洗與更換", 0.5, 2.9)
    outline(s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(2.08), Inches(2.92), Inches(0.54), Inches(0.46)))  # 框住「清洗」
    cjk(s, "風險的等級為高度注意", 0.5, 3.6)
    patch = rect(s, 2.08, 3.64, 1.04, 0.42, YELLOW)                                                         # 半透明色塊蓋在「高度注意」
    patch._element.spPr.find(qn("a:solidFill")).find(qn("a:srgbClr")).append(parse_xml(f'<a:alpha {NS} val="40000"/>'))
    table = s.shapes.add_table(3, 2, Inches(0.5), Inches(4.6), Inches(4), Inches(1.5)).table
    for r, row in enumerate([["站點", "結果"], ["MARK-A", "MARKCELL-39"], ["MARK-B", "MARKCELL-40"]]):
        for c, value in enumerate(row):
            table.cell(r, c).text = value
    line(s, 6.2, 5.0, 4.3, 5.85, arrow=True)                                                                # 箭頭指向第 2 列第 1 欄
    s.shapes.add_picture(png("PICLEFT41", "PICRIGHT42"), Inches(5.6), Inches(1.5), Inches(4), Inches(1.5))
    s.shapes.add_picture(tick_png(), Inches(8.4), Inches(1.6), Inches(0.5), Inches(0.5))                    # 小貼圖的勾在圖片右半
    trap(7, "標記的對象仍是原文", text=["量測的結果是偏高需要重測", "MARKCELL-40"])
    marks = [{"slide": 7, "mark": "circle", "target_text": "偏高"}, {"slide": 7, "mark": "underline", "target_text": "良率回升"},
             {"slide": 7, "mark": "frame", "target_text": "清洗"}, {"slide": 7, "mark": "highlight", "target_text": "高度注意"},
             {"slide": 7, "mark": "arrow", "cell": [2, 1]}, {"slide": 7, "mark": "check", "target": "picture"}]

    # ---- 8：方格勾選 ----
    s = new_slide(prs, "方格勾選")
    cjk(s, "判定為□合格□退回□保留", 0.5, 1.5)
    tick(s, 1.36, 1.52)                                                                                     # 手繪的勾在第一個方格
    for i, name in enumerate(["通過", "重工", "報廢"]):
        outline(s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.6 + 2 * i), Inches(2.75), Inches(0.3), Inches(0.3)), RGBColor(0, 0, 0), 1.5)
        cjk(s, name, 0.95 + 2 * i, 2.65, w=1.0)
    s.shapes.add_picture(tick_png(), Inches(2.58), Inches(2.7), Inches(0.36), Inches(0.36))                 # 小貼圖的勾在第二個方格
    table = s.shapes.add_table(3, 2, Inches(0.5), Inches(3.8), Inches(6), Inches(1.5)).table
    for r, row in enumerate([["項目", "確認"], ["外觀 CELLBOX-43", "□是□否"], ["尺寸 CELLBOX-44", "□是□否"]]):
        for c, value in enumerate(row):
            table.cell(r, c).text = value
    mark = box(s, "✓", 4.0, 4.7, w=0.5, h=0.5)                                                              # 文字方塊的勾在第 2 列的「否」
    mark.text_frame.paragraphs[0].runs[0].font.color.rgb = RED
    mark.text_frame.paragraphs[0].runs[0].font.size = Pt(20)
    trap(8, "方格與選項仍是原文", text=["判定為□合格□退回□保留", "CELLBOX-43"])
    marks += [{"slide": 8, "checked": ["合格"], "unchecked": ["退回", "保留"]}, {"slide": 8, "checked": ["重工"], "unchecked": ["通過", "報廢"]},
              {"slide": 8, "cell": [2, 1], "checked": ["否"], "unchecked": ["是"]}]

    # ---- 9：表格的來源 ----
    s = new_slide(prs, "表格的來源")
    s.shapes.add_ole_object(workbook(), PROG_ID.XLSX, Inches(0.5), Inches(1.5), Inches(4), Inches(2))
    shot = [["Lot IMGTBL-45", "Defect", "Result"], ["A1001", "12", "OK"], ["A1002", "87", "NG"], ["A1003", "9", "OK"]]
    s.shapes.add_picture(table_png(shot, red=(2, 2)), Inches(5), Inches(1.5), Inches(4.4), Inches(1.6))
    trap(9, "嵌入的活頁簿：程式直接讀出", text=["XLSX-37", "膜厚 / 中心: 45.2", "膜厚 / 中心: 46 ", "=AVERAGE(B3:B4)", "膜厚 / 中心: 46.8（紅底）"],
         no_text=["XLSXOUT-38"])
    trap(9, "表格的截圖", ocr=["IMGTBL-45"])
    tables = [{"slide": 9, "origin": "native", "rows": 5, "cols": 3, "header_rows": 2},
              {"slide": 9, "origin": "ocr", "rows": 4, "cols": 3, "fills": {"2,2": "紅"}}]

    # ---- 10：套用樣式的表格 ----
    s = new_slide(prs, "表格的樣式")
    table = s.shapes.add_table(6, 3, Inches(0.5), Inches(1.5), Inches(6), Inches(3)).table  # 預設的樣式：表頭上色、隔列變色
    for r in range(6):
        for c in range(3):
            table.cell(r, c).text = ["批號 STYLE-46", "站點", "狀態"][c] if r == 0 else f"S{r}{c}"
    table.cell(2, 2).fill.solid()
    table.cell(2, 2).fill.fore_color.rgb = RED
    table.cell(4, 1).fill.solid()
    table.cell(4, 1).fill.fore_color.theme_color = MSO_THEME_COLOR.ACCENT_3  # 佈景主題色（綠）：檔案裡沒有色碼，要看畫面
    trap(10, "只有另外填色的格帶有底色", text=["S22（紅底）"], no_text=["S11（"])
    tables.append({"slide": 10, "origin": "native", "rows": 6, "cols": 3, "fills": {"2,2": "紅", "4,1": "綠"}})

    # ---- 11：大表格、有空白格 ----
    s = new_slide(prs, "大表格")
    table = s.shapes.add_table(31, 10, Inches(0.2), Inches(1.2), Inches(9.6), Inches(6.2)).table
    for r in range(31):
        for c in range(10):
            cell = table.cell(r, c)
            cell.text = f"欄{c}" if r == 0 else f"L{r:02d}" if c == 0 else "" if (r + c) % 3 == 0 else f"{r}.{c}"
            for para in cell.text_frame.paragraphs:
                for run in para.runs:
                    run.font.size = Pt(7)
            cell.margin_top = cell.margin_bottom = 0
    table.cell(17, 4).fill.solid()
    table.cell(17, 4).fill.fore_color.theme_color = MSO_THEME_COLOR.ACCENT_2  # 佈景主題色（紅）
    trap(11, "大表格：空白格保留", text=["欄0: L17"])
    tables.append({"slide": 11, "origin": "native", "rows": 31, "cols": 10, "cells": 310, "blank": sum((r + c) % 3 == 0 for r in range(1, 31) for c in range(1, 10)),
                   "fills": {"17,4": "紅"}})

    # ---- 12：標示的意義 [D145] ----
    s = new_slide(prs, "膜厚管制")
    table = s.shapes.add_table(5, 4, Inches(0.5), Inches(1.4), Inches(6), Inches(2.5)).table
    values = [["批號 HILITE-47", "W1", "W2", "W3"], ["L1", "48.2", "51.3", "49.0"], ["L2", "47.5", "48.8", "49.9"],
              ["L3", "52.1", "50.6", "49.2"], ["L4", "46.9", "47.7", "48.4"]]
    over = [(1, 2), (3, 1), (3, 2)]  # 超過 UCL 50 的格：紅底，圖例在表格下方
    for r, row in enumerate(values):
        for c, value in enumerate(row):
            table.cell(r, c).text = value
            if r and (c == 0 or (r, c) in over):  # 第一欄整欄淺藍：純裝飾的配色
                table.cell(r, c).fill.solid()
                table.cell(r, c).fill.fore_color.rgb = RED if c else RGBColor(0xBD, 0xD7, 0xEE)
    box(s, "紅色：超出 UCL 50 nm", 0.5, 4.0, w=6, h=0.4)
    box(s, "待確認的站點 HILITE-48", 7.0, 1.4, w=3, h=0.4)
    sites = box(s, "", 7.0, 1.9, w=3, h=0.8)
    para = sites.text_frame.paragraphs[0]
    for text, marked in (("CD 量測：", False), ("S1", False), ("、", False), ("S2", True), ("、", False), ("S3", False), ("、", False), ("S4", True)):
        run = para.add_run()
        run.text = text
        if marked:  # 螢光標示；頁面上沒有說明，意義只能由上方的標題推得
            run._r.get_or_add_rPr().append(parse_xml(f'<a:highlight {NS}><a:srgbClr val="FFFF00"/></a:highlight>'))
    trap(12, "標示與圖例仍是原文", text=["紅色：超出 UCL 50 nm", "CD 量測：S1、S2、S3、S4"])
    tables.append({"slide": 12, "origin": "native", "rows": 5, "cols": 4,
                   "fills": {f"{r},{c}": "紅" if c else "藍" for r in range(1, 5) for c in range(4) if c == 0 or (r, c) in over}})
    # 標示的裁決（core.extract.highlight）的答案：basis 為 none 表示不應產出（裝飾或看不出來）；meaning 列出意義應含的字之一
    highlights = [
        {"slide": 12, "target": "table", "signal": "紅色底色", "cells": [list(x) for x in over], "basis": "legend",
         "evidence": "紅色：超出 UCL 50 nm", "meaning": ["UCL", "管制", "超出"]},
        {"slide": 12, "target": "text", "signal": "黃色螢光標示", "target_text": ["S2", "S4"], "basis": "context", "meaning": ["確認"]},
        {"slide": 12, "target": "table", "signal": "藍色底色", "basis": "none"}]

    prs.core_properties.created = prs.core_properties.modified = datetime(2026, 12, 6)
    prs.save(OUT / "sample-03.pptx")
    expected = {"file": "sample-03.pptx", "slides": len(prs.slides),
                "retained": {"hidden_container": [2], "notes": [6]},  # 哪些頁有作者保留、但不在畫面上的內容
                "pictures": {"3": 6, "6": 3},  # 每頁應產出的圖片數（被完全蓋住的不算）
                # 以下需要頁面影像或視覺 model，只在實際系統上核對（tests/conformance/run_sample03.py）
                "marks": marks,     # 每筆要有一筆 kind 為 mark 的關係與它相符
                "tables": tables,   # 每筆要有一張表格與它相符；fills 是應帶底色的格（"列,欄": 顏色），其餘的格不得帶底色
                "highlights": highlights,  # 標示的裁決，逐筆核對見 tests/conformance/highlights.py
                "traps": traps}
    (OUT / "sample-03.expected.json").write_text(json.dumps(expected, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return expected


if __name__ == "__main__":
    e = build()
    print(f"ok: {e['slides']} slides, {len(e['traps'])} traps")
