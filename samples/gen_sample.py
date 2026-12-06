"""產生 skeleton 測試用的 pptx 範例。內容全為虛構。

用法：python3 gen_sample.py  →  sample-01.pptx、sample-01.expected.json
要調整內容：改 DATA；要調整版面特性：改各 slide_* 函式。
"""
import io
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

OUT = Path(__file__).parent
CJK_FONT = "/System/Library/Fonts/STHeiti Medium.ttc"  # 截圖與圖表用；換機器時改這裡
plt.rcParams["font.family"] = "Heiti TC"

RED, DARK, GREY, BLUE, LIGHT = (RGBColor(0xC0, 0x1F, 0x1F), RGBColor(0x22, 0x2B, 0x38),
                                RGBColor(0x66, 0x70, 0x85), RGBColor(0x1F, 0x5F, 0xA8), RGBColor(0xE8, 0xEE, 0xF5))

# ---- 虛構資料：要改內容改這裡 ----
DATA = {
    "title": "蝕刻機台 EX-07 腔體壓力異常分析",
    "org": "範例科技　製程整合部",
    "date": "2026-11-20",
    "weeks": ["W38", "W39", "W40", "W41", "W42", "W43", "W44", "W45"],
    "defects": [42, 45, 51, 58, 23, 19, 17, 16],
    "lots": [  # 批號, 日期, 缺陷數, 良率, 處置
        ("LT-24091", "10/02", 51, "91.2%", "放行"),
        ("LT-24107", "10/09", 58, "88.5%", "重工"),
        ("LT-24122", "10/16", 23, "95.8%", "放行"),
        ("LT-24138", "10/23", 19, "96.4%", "放行"),
        ("LT-24150", "10/30", 17, "96.9%", "放行"),
    ],
    "alarm": {"code": "ALM-2031", "text": "腔體壓力偏高", "time": "14:32", "value": 92, "limit": 85},
    "yield": {"tools": ["EX-05", "EX-06", "EX-07"], "before": [96.1, 95.8, 88.5], "after": [96.3, 96.0, 96.9]},
    "actions": [("O-ring 更換週期由 6 個月縮短為 4 個月", "設備課", "12/05"),
                ("壓力上限警報由 85 調整為 80 mTorr", "製程課", "12/12"),
                ("EX-05、EX-06 比照檢查", "設備課", "12/19")],
}
FACTS = []  # 驗收測試用：每一頁應該被擷取到的事實


def fact(slide, text, kind):
    """kind：text / table / chart / image-only / shape / notes，表示該事實存在於哪種載體。"""
    FACTS.append({"slide": slide, "fact": text, "kind": kind})


def box(slide, x, y, w, h, text="", size=18, bold=False, color=DARK, align=PP_ALIGN.LEFT):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    for i, line in enumerate(text.split("\n")):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        r = p.add_run()
        r.text = line
        r.font.size, r.font.bold, r.font.color.rgb = Pt(size), bold, color
    return tb


def shape(slide, kind, x, y, w, h, text="", fill=LIGHT, line=BLUE, size=14, font=DARK):
    s = slide.shapes.add_shape(kind, Inches(x), Inches(y), Inches(w), Inches(h))
    if fill is None:
        s.fill.background()
    else:
        s.fill.solid()
        s.fill.fore_color.rgb = fill
    s.line.color.rgb = line
    s.line.width = Pt(1.5)
    if text:
        s.text_frame.text = text
        for p in s.text_frame.paragraphs:
            p.alignment = PP_ALIGN.CENTER
            for r in p.runs:
                r.font.size, r.font.color.rgb = Pt(size), font
    return s


def highlight(slide, x, y, w, h):
    """紅框：投影片上常見的手動標註。"""
    s = shape(slide, MSO_SHAPE.RECTANGLE, x, y, w, h, fill=None, line=RED)
    s.line.width = Pt(3)
    return s


def arrow(slide, x1, y1, x2, y2, color=RED):
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2))
    c.line.color.rgb = color
    c.line.width = Pt(2.5)
    ln = c.line._get_or_add_ln()  # python-pptx 沒有箭頭 API，直接寫 XML
    ln.append(ln.makeelement("{http://schemas.openxmlformats.org/drawingml/2006/main}tailEnd", {"type": "triangle"}))
    return c


def title(slide, text):
    box(slide, 0.6, 0.35, 12, 0.8, text, size=30, bold=True)
    ln = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(0.6), Inches(1.15), Inches(12.7), Inches(1.15))
    ln.line.color.rgb = BLUE


def fake_screenshot():
    """模擬監控系統的畫面截圖：其中的文字只存在於像素裡。"""
    a = DATA["alarm"]
    W, H = 1400, 760
    im = Image.new("RGB", (W, H), "#F4F5F7")
    d = ImageDraw.Draw(im)
    f = lambda n: ImageFont.truetype(CJK_FONT, n)
    d.rectangle([0, 0, W, 46], fill="#2B3A4F")
    d.text((16, 10), "設備監控系統 ─ EX-07 ─ 腔體 B", font=f(22), fill="white")
    d.rectangle([0, 46, 220, H], fill="#E3E6EB")
    for i, t in enumerate(["總覽", "即時趨勢", "警報紀錄", "配方", "保養紀錄"]):
        if i == 1:
            d.rectangle([0, 70 + i * 52, 220, 118 + i * 52], fill="#C9D4E5")
        d.text((24, 82 + i * 52), t, font=f(20), fill="#222B38")
    # 趨勢圖
    x0, y0, x1, y1 = 260, 90, 1360, 430
    d.rectangle([x0, y0, x1, y1], fill="white", outline="#B8BEC8")
    d.text((x0 + 12, y0 + 8), "腔體壓力 (mTorr)", font=f(20), fill="#222B38")
    vals = [62, 63, 61, 64, 66, 70, 78, a["value"], 88, 71, 64, 62]
    times = ["13:50", "", "14:02", "", "14:14", "", "14:26", a["time"], "14:38", "", "14:50", ""]
    ys = lambda v: y1 - 40 - (v - 50) * 5.2
    xs = lambda i: x0 + 70 + i * 88
    ly = ys(a["limit"])
    for xx in range(x0 + 60, x1 - 20, 24):
        d.line([xx, ly, xx + 12, ly], fill="#C01F1F", width=2)
    d.text((x1 - 190, ly - 28), f"上限 {a['limit']} mTorr", font=f(18), fill="#C01F1F")
    pts = [(xs(i), ys(v)) for i, v in enumerate(vals)]
    d.line(pts, fill="#1F5FA8", width=4)
    for (px, py), v, t in zip(pts, vals, times):
        d.ellipse([px - 5, py - 5, px + 5, py + 5], fill="#1F5FA8")
        if t:
            d.text((px - 24, y1 - 30), t, font=f(16), fill="#667085")
    px, py = pts[7]
    d.text((px - 14, py - 30), str(a["value"]), font=f(20), fill="#C01F1F")
    # 警報表
    ty = 460
    d.rectangle([x0, ty, x1, H - 30], fill="white", outline="#B8BEC8")
    d.rectangle([x0, ty, x1, ty + 40], fill="#DCE3EE")
    cols = [(x0 + 16, "時間"), (x0 + 160, "代碼"), (x0 + 340, "說明"), (x0 + 700, "量測值"), (x0 + 900, "狀態")]
    for cx, t in cols:
        d.text((cx, ty + 8), t, font=f(20), fill="#222B38")
    rows = [(a["time"], a["code"], a["text"], f"{a['value']} mTorr", "未確認"),
            ("14:35", "ALM-2032", "節流閥開度異常", "78 %", "未確認"),
            ("13:10", "INF-0412", "配方載入完成", "—", "已確認")]
    for r, row in enumerate(rows):
        yy = ty + 52 + r * 46
        if r == 0:
            d.rectangle([x0 + 2, yy - 6, x1 - 2, yy + 36], fill="#FBE9E9")
        for (cx, _), t in zip(cols, row):
            d.text((cx, yy), t, font=f(20), fill="#C01F1F" if r == 0 else "#222B38")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    buf.seek(0)
    return buf, W / H


def yield_chart_png():
    """以圖片形式貼上的圖表：數值只存在於像素裡。"""
    y = DATA["yield"]
    fig, ax = plt.subplots(figsize=(7, 4.2), dpi=160)
    xs = range(len(y["tools"]))
    b1 = ax.bar([i - 0.2 for i in xs], y["before"], 0.4, label="更換前", color="#9AA7B8")
    b2 = ax.bar([i + 0.2 for i in xs], y["after"], 0.4, label="更換後", color="#1F5FA8")
    ax.bar_label(b1, fmt="%.1f")
    ax.bar_label(b2, fmt="%.1f")
    ax.set_xticks(list(xs), y["tools"])
    ax.set_ylim(84, 99)
    ax.set_ylabel("良率 (%)")
    ax.set_title("各機台良率比較")
    ax.legend(loc="lower left")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf


def build():
    D = DATA
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    blank = prs.slide_layouts[6]
    new = lambda: prs.slides.add_slide(blank)

    # 1 封面
    s = new()
    shape(s, MSO_SHAPE.RECTANGLE, 0, 0, 13.333, 7.5, fill=DARK, line=DARK)
    box(s, 0.9, 2.3, 11.5, 1.2, D["title"], size=40, bold=True, color=RGBColor(255, 255, 255))
    box(s, 0.9, 3.7, 11.5, 0.6, f"{D['org']}　{D['date']}", size=20, color=RGBColor(0xC9, 0xD4, 0xE5))
    box(s, 0.9, 6.5, 11.5, 0.5, "虛構範例資料，僅供系統測試", size=14, color=RGBColor(0xC9, 0xD4, 0xE5))
    fact(1, f"報告標題：{D['title']}；日期 {D['date']}", "text")

    # 2 摘要：條列＋紅框＋箭頭標註
    s = new()
    title(s, "摘要")
    bullets = ["W38 至 W41 缺陷數由 42 升至 58，連續四週上升",
               "10/09 14:32 腔體壓力達 92 mTorr，超過上限 85 mTorr",
               "根因：腔體 B 的 O-ring 磨損造成微漏",
               "W42 更換 O-ring 後，缺陷數降至 23，良率回到 95.8%",
               "建議縮短 O-ring 更換週期"]
    for i, t in enumerate(bullets):  # 每條一個文字方塊，紅框才對得準
        box(s, 0.8, 1.6 + i * 0.8, 8.6, 0.6, "• " + t, size=20)
    highlight(s, 0.7, 1.6 + 2 * 0.8 - 0.05, 6.6, 0.62)
    arrow(s, 10.0, 2.6, 7.4, 3.45)
    box(s, 9.6, 1.9, 3.2, 0.7, "根因", size=24, bold=True, color=RED)
    fact(2, "根因是腔體 B 的 O-ring 磨損造成微漏", "text")
    fact(2, "紅框與箭頭標出「根因」這一條", "shape")
    fact(2, "W42 更換 O-ring 後缺陷數降至 23，良率 95.8%", "text")

    # 3 原生圖表＋標註
    s = new()
    title(s, "每週缺陷數趨勢")
    cd = CategoryChartData()
    cd.categories = D["weeks"]
    cd.add_series("缺陷數", D["defects"])
    gf = s.shapes.add_chart(XL_CHART_TYPE.LINE_MARKERS, Inches(0.8), Inches(1.5), Inches(8.6), Inches(5.3), cd)
    gf.chart.has_legend = False
    gf.chart.plots[0].has_data_labels = True
    arrow(s, 10.3, 3.0, 5.95, 4.9)  # 指向 W42 的資料點；位置依圖表版面估計
    box(s, 9.7, 2.0, 3.3, 1.0, "W42 更換 O-ring\n缺陷數 58 → 23", size=18, bold=True, color=RED)
    fact(3, "每週缺陷數 W38–W45：42、45、51、58、23、19、17、16", "chart")
    fact(3, "標註：W42 更換 O-ring，缺陷數由 58 降至 23", "shape")
    s.notes_slide.notes_text_frame.text = "W41 的 58 是近一年最高值。W42 的資料只含更換後的三天。"
    fact(3, "備忘稿：W41 的 58 是近一年最高值；W42 只含更換後三天的資料", "notes")

    # 4 表格＋紅框標出一列
    s = new()
    title(s, "受影響批號")
    head = ("批號", "日期", "缺陷數", "良率", "處置")
    rows = [head] + D["lots"]
    t = s.shapes.add_table(len(rows), 5, Inches(0.8), Inches(1.6), Inches(9.0), Inches(3.6)).table
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            cell = t.cell(r, c)
            cell.text = str(v)
            cell.text_frame.paragraphs[0].runs[0].font.size = Pt(18)
    highlight(s, 0.75, 2.78, 9.1, 0.62)
    box(s, 10.1, 2.7, 3.0, 1.2, "唯一重工的批號\n發生在警報當天", size=18, bold=True, color=RED)
    fact(4, "批號 LT-24107（10/09）缺陷數 58、良率 88.5%、處置為重工", "table")
    fact(4, "紅框標出 LT-24107 這一列；它是唯一重工的批號", "shape")

    # 5 流程圖：圖形＋連接線
    s = new()
    title(s, "異常處理流程")
    n1 = shape(s, MSO_SHAPE.ROUNDED_RECTANGLE, 0.7, 3.0, 1.9, 0.9, "壓力警報")
    n2 = shape(s, MSO_SHAPE.RECTANGLE, 3.1, 3.0, 1.9, 0.9, "停機檢漏")
    n3 = shape(s, MSO_SHAPE.DIAMOND, 5.5, 2.6, 2.3, 1.7, "漏率\n超標？")
    n4 = shape(s, MSO_SHAPE.RECTANGLE, 8.5, 1.6, 2.1, 0.9, "更換 O-ring")
    n5 = shape(s, MSO_SHAPE.RECTANGLE, 8.5, 4.4, 2.1, 0.9, "檢查節流閥")
    n6 = shape(s, MSO_SHAPE.ROUNDED_RECTANGLE, 11.1, 3.0, 1.8, 0.9, "試跑驗證")
    for a_, b_, i, j in [(n1, n2, 3, 1), (n2, n3, 3, 1), (n3, n4, 0, 1), (n3, n5, 2, 1), (n4, n6, 3, 0), (n5, n6, 3, 2)]:
        c = s.shapes.add_connector(MSO_CONNECTOR.ELBOW, 0, 0, 0, 0)
        c.begin_connect(a_, i)
        c.end_connect(b_, j)
        c.line.color.rgb, c.line.width = DARK, Pt(1.75)
        ln = c.line._get_or_add_ln()
        ln.append(ln.makeelement("{http://schemas.openxmlformats.org/drawingml/2006/main}tailEnd", {"type": "triangle"}))
    box(s, 7.3, 1.9, 0.8, 0.4, "是", size=16, bold=True)
    box(s, 7.3, 4.7, 0.8, 0.4, "否", size=16, bold=True)
    box(s, 0.7, 5.9, 12, 0.5, "漏率標準：10 分鐘內壓升不超過 5 mTorr", size=16, color=GREY)
    fact(5, "流程：壓力警報 → 停機檢漏 → 漏率超標？是則更換 O-ring，否則檢查節流閥 → 試跑驗證", "shape")
    fact(5, "漏率標準：10 分鐘內壓升不超過 5 mTorr", "text")

    # 6 截圖＋紅框＋箭頭
    s = new()
    title(s, "監控系統畫面")
    png, ratio = fake_screenshot()
    h = 5.4
    s.shapes.add_picture(png, Inches(0.6), Inches(1.4), height=Inches(h))
    w = h * ratio
    highlight(s, 0.6 + w * 0.64, 1.4 + h * 0.14, w * 0.13, h * 0.2)
    arrow(s, 11.3, 2.2, 0.6 + w * 0.78, 1.4 + h * 0.22)
    box(s, 10.7, 1.4, 2.5, 0.8, "超過上限", size=20, bold=True, color=RED)
    a = D["alarm"]
    fact(6, f"截圖內：{a['time']} 警報 {a['code']}「{a['text']}」，量測值 {a['value']} mTorr，上限 {a['limit']} mTorr", "image-only")
    fact(6, "截圖內：14:35 另有警報 ALM-2032「節流閥開度異常」78 %", "image-only")
    fact(6, "截圖內：畫面為 EX-07 腔體 B 的即時趨勢", "image-only")

    # 7 圖形組合：更換前後的示意圖＋底線
    s = new()
    title(s, "O-ring 更換前後示意")
    for x, label, ring, note in [(1.0, "更換前", RED, "磨損，間隙約 0.3 mm"), (7.4, "更換後", BLUE, "密合，無間隙")]:
        box(s, x, 1.5, 4.8, 0.5, label, size=22, bold=True)
        shape(s, MSO_SHAPE.RECTANGLE, x, 2.2, 4.8, 0.7, "腔體上蓋", fill=RGBColor(0xC9, 0xD4, 0xE5))
        shape(s, MSO_SHAPE.OVAL, x + 0.4, 3.0, 0.55, 0.4, fill=ring, line=ring)
        shape(s, MSO_SHAPE.OVAL, x + 3.85, 3.0, 0.55, 0.4, fill=ring, line=ring)
        shape(s, MSO_SHAPE.RECTANGLE, x, 3.5, 4.8, 1.6, "腔體 B", fill=RGBColor(0xE8, 0xEE, 0xF5))
        box(s, x, 5.3, 4.8, 0.5, note, size=18, color=ring, align=PP_ALIGN.CENTER)
    shape(s, MSO_SHAPE.RIGHT_ARROW, 6.0, 3.3, 1.2, 0.8, fill=GREY, line=GREY)
    box(s, 1.0, 6.2, 11, 0.5, "使用時數：更換前的 O-ring 已使用 5.5 個月", size=18)
    ul = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(5.05), Inches(6.68), Inches(6.35), Inches(6.68))
    ul.line.color.rgb, ul.line.width = RED, Pt(3)
    fact(7, "示意圖：更換前 O-ring 磨損，間隙約 0.3 mm；更換後密合", "shape")
    fact(7, "更換前的 O-ring 已使用 5.5 個月（以紅色底線強調）", "text")

    # 8 以圖片貼上的圖表＋文字結論
    s = new()
    title(s, "各機台良率比較")
    s.shapes.add_picture(yield_chart_png(), Inches(0.6), Inches(1.5), height=Inches(5.3))
    box(s, 9.4, 2.0, 3.6, 3.5, "EX-07 更換後良率回到與其他機台相同的水準\n\nEX-05、EX-06 沒有明顯變化", size=18)
    y = D["yield"]
    fact(8, f"圖片內：EX-07 良率由 {y['before'][2]}% 升至 {y['after'][2]}%", "image-only")
    fact(8, f"圖片內：EX-05 {y['before'][0]}% → {y['after'][0]}%；EX-06 {y['before'][1]}% → {y['after'][1]}%", "image-only")

    # 9 後續行動
    s = new()
    title(s, "後續行動")
    rows = [("項目", "負責單位", "期限")] + D["actions"]
    t = s.shapes.add_table(len(rows), 3, Inches(0.8), Inches(1.7), Inches(11.5), Inches(2.8)).table
    t.columns[0].width, t.columns[1].width, t.columns[2].width = Inches(7.5), Inches(2.2), Inches(1.8)
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            t.cell(r, c).text = v
            t.cell(r, c).text_frame.paragraphs[0].runs[0].font.size = Pt(18)
    fact(9, "O-ring 更換週期由 6 個月縮短為 4 個月，設備課負責，期限 12/05", "table")
    fact(9, "壓力上限警報由 85 調整為 80 mTorr，製程課負責，期限 12/12", "table")

    prs.save(OUT / "sample-01.pptx")
    (OUT / "sample-01.expected.json").write_text(
        json.dumps({"file": "sample-01.pptx", "slides": len(prs.slides), "facts": FACTS}, ensure_ascii=False, indent=2),
        encoding="utf-8")


if __name__ == "__main__":
    build()
    # 自我檢查：檔案可重新讀入，且各種載體都出現了
    p = Presentation(OUT / "sample-01.pptx")
    kinds = {sh.shape_type for sl in p.slides for sh in sl.shapes}
    assert len(p.slides) == 9
    assert any(sh.has_chart for sl in p.slides for sh in sl.shapes)
    assert any(sh.has_table for sl in p.slides for sh in sl.shapes)
    assert sum(sh.shape_type == 13 for sl in p.slides for sh in sl.shapes) == 2  # 13 = PICTURE
    assert p.slides[2].has_notes_slide
    assert {f["kind"] for f in FACTS} == {"text", "table", "chart", "image-only", "shape", "notes"}
    print(f"ok: {len(p.slides)} slides, {len(FACTS)} facts")
