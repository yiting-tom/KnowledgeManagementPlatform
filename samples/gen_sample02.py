"""sample-02：貼近真實投影片的範例。內容全為虛構。

特性：一頁多種元素、字小而擠、以貼圖為主（各種來源的截圖）、中英夾雜與大量縮寫、
以圖形組成的示意圖（群組）、大面積半透明底色區塊、流程圖截圖、
有特殊框線與底色的圖表、模擬的實拍影像（SEM / TEM / 空拍；程式合成，不是真實照片）。
用法：python3 gen_sample02.py  →  sample-02.pptx、sample-02.expected.json
"""
import io
import json
import random
from pathlib import Path

import matplotlib
import numpy as np
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.dml.color import RGBColor
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

from gen_sample import BLUE, CJK_FONT, DARK, GREY, LIGHT, RED, arrow, box, highlight, shape

OUT = Path(__file__).parent
plt.rcParams["font.family"] = "Heiti TC"
random.seed(7)
FACTS = []


def fact(slide, text, kind, carrier=""):
    """kind：text / table / chart / shape / image-only；carrier：圖片的來源種類。"""
    FACTS.append({"slide": slide, "fact": text, "kind": kind, **({"carrier": carrier} if carrier else {})})


# ---------- 圖片產生的共用工具 ----------
def F(n):
    return ImageFont.truetype(CJK_FONT, n)


def canvas(w, h, bg="white"):
    im = Image.new("RGB", (w, h), bg)
    return im, ImageDraw.Draw(im)


def mpl(fig, ax=None, points=None):
    """回傳 (圖片, 錨點)：錨點是資料座標換算成的像素位置，給投影片上的標註用。"""
    fig.canvas.draw()
    h = fig.bbox.height
    anchors = {}
    for k, (x, y) in (points or {}).items():
        px, py = ax.transData.transform((x, y))
        anchors[k] = (px - 14, h - py - 14, px + 14, h - py + 14)
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return Image.open(buf), anchors


def put(slide, im, x, y, w):
    """貼圖，回傳把像素矩形換成投影片英吋的函式。"""
    buf = io.BytesIO()
    im.save(buf, "PNG")
    buf.seek(0)
    pic = slide.shapes.add_picture(buf, Inches(x), Inches(y), width=Inches(w))
    k = w / im.width
    to_in = lambda r: (x + r[0] * k, y + r[1] * k, (r[2] - r[0]) * k, (r[3] - r[1]) * k)
    to_in.pic = pic  # 給需要加框線的呼叫端用
    return to_in, im.height * k


def mark(slide, to_in, rect, pad=0.04):
    x, y, w, h = to_in(rect)
    highlight(slide, x - pad, y - pad, w + 2 * pad, h + 2 * pad).line.width = Pt(2)
    return x, y, w, h


def note(slide, x, y, w, text, size=11):
    return box(slide, x, y, w, 0.4, text, size=size, bold=True, color=RED)


def zone(slide, x, y, w, h, color, label="", alpha=22):
    """大面積半透明底色區塊，疊在既有內容上。python-pptx 沒有透明度 API，直接寫 XML。"""
    sh = shape(slide, MSO_SHAPE.RECTANGLE, x, y, w, h, fill=color, line=color)
    clr = sh._element.spPr.find(qn("a:solidFill")).find(qn("a:srgbClr"))
    clr.append(clr.makeelement(qn("a:alpha"), {"val": str(alpha * 1000)}))
    sh.line.fill.background()
    if label:
        box(slide, x + 0.05, y + h - 0.32, w, 0.3, label, size=10, bold=True, color=color)
    return sh


# ---------- 各種來源的截圖 ----------
def img_ocap():
    """流程圖截圖：從 PDF 文件檢視器擷取的 OCAP 流程。"""
    im, d = canvas(900, 700, "#FFFFFF")
    d.rectangle([0, 0, 900, 34], fill="#3C3F41")
    d.text((12, 7), "OCAP-ET-017_RevB.pdf        2 / 5        110%", font=F(15), fill="#DDD")
    d.text((30, 46), "OCAP-ET-017 Rev.B — Chamber Pressure OOC (Poly Etch)", font=F(17), fill="#111")
    d.line([30, 72, 870, 72], fill="#999")

    def node(cx, cy, text, kind="box", w=210, h=52):
        r = (cx - w // 2, cy - h // 2, cx + w // 2, cy + h // 2)
        if kind == "oval":
            d.rounded_rectangle(r, 26, fill="#E2F0D9", outline="#333", width=2)
        elif kind == "dia":
            d.polygon([(cx, r[1] - 14), (r[2] + 10, cy), (cx, r[3] + 14), (r[0] - 10, cy)], fill="#FFF2CC", outline="#333")
        else:
            d.rectangle(r, fill="#DEEAF6", outline="#333", width=2)
        for i, ln in enumerate(text.split("\n")):
            tw = d.textlength(ln, font=F(14))
            d.text((cx - tw / 2, cy - 9 * len(text.split("\n")) + i * 18), ln, font=F(14), fill="#111")
        return r

    def link(p, q, label="", bend=None):
        pts = [p] + ([bend] if bend else []) + [q]
        d.line(pts, fill="#333", width=2)
        (x0, y0), (x1, y1) = pts[-2], pts[-1]
        if abs(y1 - y0) >= abs(x1 - x0):
            s_ = 1 if y1 > y0 else -1
            d.polygon([(x1, y1), (x1 - 6, y1 - 10 * s_), (x1 + 6, y1 - 10 * s_)], fill="#333")
        else:
            s_ = 1 if x1 > x0 else -1
            d.polygon([(x1, y1), (x1 - 10 * s_, y1 - 6), (x1 - 10 * s_, y1 + 6)], fill="#333")
        if label:
            d.text((p[0] + 8, p[1] + 4), label, font=F(14), fill="#B00020")

    node(300, 110, "CH_PRESS OOC alarm (FDC)", "oval", w=260)
    node(300, 190, "MES auto hold lot\nnotify EQ on-call")
    d1 = node(300, 290, "Leak rate\n> 5 mTorr/10min ?", "dia", w=190, h=44)
    node(300, 400, "He leak check → locate\nreplace seal (PM)")
    node(300, 490, "Seasoning 5 wfrs\nparticle / ER qual")
    d2 = node(300, 590, "Qual pass ?", "dia", w=170, h=36)
    node(660, 290, "Check TV / CDG\ncalibration, gas MFC")
    node(660, 400, "Escalate to PIE\nopen 8D if > 2 hr")
    node(660, 590, "Release to production\nlot disposition by PIE", "oval", w=250)
    link((300, 136), (300, 164)); link((300, 216), (300, 254))
    link((300, 326), (300, 374), "Yes"); link((300, 426), (300, 464)); link((300, 516), (300, 558))
    link((405, 290), (555, 290), "No"); link((660, 316), (660, 374))
    link((395, 590), (535, 590), "Yes")
    link((205, 590), (120, 400), "", bend=(120, 590)); link((120, 400), (195, 400)); d.text((70, 560), "No", font=F(14), fill="#B00020")
    d.text((30, 660), "Response time：hold ≤ 2 min；EQ on-site ≤ 15 min；PIE disposition ≤ 4 hr", font=F(14), fill="#111")
    return im, {"d1": (d1[0] - 14, d1[1] - 18, d1[2] + 14, d1[3] + 18), "yes": (170, 345, 430, 625)}



def img_web():
    im, d = canvas(1100, 620, "#FFFFFF")
    d.rectangle([0, 0, 1100, 72], fill="#DEE1E6")
    d.rounded_rectangle([12, 8, 250, 38], 8, fill="#FFFFFF")
    d.text((24, 13), "FDC Dashboard – EX-07", font=F(15), fill="#333")
    d.rounded_rectangle([90, 42, 1080, 66], 12, fill="#FFFFFF")
    d.text((104, 45), "https://fdc.example.local/tool/EX-07/chamber/B?param=CH_PRESS&range=2h", font=F(14), fill="#555")
    d.rectangle([0, 72, 1100, 122], fill="#1F3A5F")
    d.text((20, 84), "FDC Dashboard", font=F(22), fill="white")
    d.text((760, 90), "Fab: EX1   User: pie_etch   Logout", font=F(14), fill="#C9D4E5")
    d.text((20, 136), "Tool: EX-07  |  Chamber: B  |  Recipe: PLY-ET-03  |  Range: 2026-10-09 13:00–15:00", font=F(16), fill="#222")
    cols = [(20, "Time"), (150, "Lot / Wafer"), (360, "SVID"), (560, "Value"), (700, "USL"), (820, "Status"), (950, "ALM")]
    d.rectangle([12, 170, 1088, 204], fill="#E8EEF5")
    for x, t in cols:
        d.text((x, 177), t, font=F(16), fill="#222")
    rows = [("14:20", "LT-24107 / #05", "CH_PRESS", "78 mTorr", "85", "OK", ""),
            ("14:26", "LT-24107 / #06", "CH_PRESS", "84 mTorr", "85", "OK", ""),
            ("14:32", "LT-24107 / #07", "CH_PRESS", "92 mTorr", "85", "OOC", "ALM-2031"),
            ("14:35", "LT-24107 / #07", "TV_POS", "78 %", "70", "OOC", "ALM-2032"),
            ("14:38", "LT-24107 / #07", "CH_PRESS", "88 mTorr", "85", "OOC", "ALM-2031"),
            ("14:44", "— (idle)", "CH_PRESS", "71 mTorr", "85", "OK", ""),
            ("14:50", "— (idle)", "CH_PRESS", "64 mTorr", "85", "OK", "")]
    anchors = {}
    for i, r in enumerate(rows):
        y = 214 + i * 38
        ooc = r[5] == "OOC"
        if ooc:
            d.rectangle([12, y - 4, 1088, y + 30], fill="#FDECEC")
        for (x, _), t in zip(cols, r):
            d.text((x, y), t, font=F(16), fill="#B00020" if ooc else "#222")
        d.line([12, y + 32, 1088, y + 32], fill="#E0E0E0")
        if i == 2:
            anchors["ooc"] = (12, y - 4, 1088, y + 30)
    d.text((20, 500), "Summary: 3 OOC events / 1 lot affected / hold by MES rule R-117", font=F(16), fill="#222")
    d.text((20, 540), "Export CSV   |   Open in SPC   |   Create 8D", font=F(15), fill="#1F5FA8")
    return im, anchors


def img_email():
    im, d = canvas(900, 620, "#FFFFFF")
    d.rectangle([0, 0, 900, 40], fill="#0F4C81")
    d.text((14, 8), "Mail  –  Inbox", font=F(18), fill="white")
    y = 54
    for k, v in [("From:", "EQ On-call <eq-oncall@example.local>"), ("To:", "PIE Etch Team"), ("Cc:", "MFG Shift Lead; YE"),
                 ("Date:", "2026/10/09 (Fri) 14:41"), ("Subject:", "[EX-07] CH-B pressure OOC, lot LT-24107 on hold")]:
        d.text((16, y), k, font=F(16), fill="#667085")
        d.text((110, y), v, font=F(16), fill="#111")
        y += 28
    d.line([12, y + 4, 888, y + 4], fill="#CCC")
    body = ["Hi all,", "",
            "EX-07 CH-B 於 14:32 發生 pressure OOC (92 mTorr, USL 85)，FDC 已 trigger ALM-2031。",
            "目前 lot LT-24107 已 hold，wafer #07 在 chamber 內跑完 ME step。",
            "初步判斷為 chamber leak：",
            "  leak rate check = 8.2 mTorr / 10 min（spec ≤ 5）",
            "  He leak check 於 lid 側有 response",
            "預計今晚 PM 更換 lid O-ring，ETA 22:00 release to production。",
            "請 PIE 評估 LT-24107 是否需要 rework，YE 協助 KLA scan #05–#07。", "",
            "Thanks,", "EQ On-call (ext. 0000)"]
    y += 18
    anchors = {}
    for ln in body:
        if "leak rate check" in ln:
            anchors["leak"] = (30, y - 3, 560, y + 24)
        d.text((16, y), ln, font=F(16), fill="#111")
        y += 30
    return im, anchors


def img_paper():
    im, d = canvas(900, 640, "#FFFFFF")
    d.text((60, 30), "Effect of Elastomer Seal Degradation on", font=F(24), fill="#111")
    d.text((60, 62), "Plasma Etch Chamber Leak Rate", font=F(24), fill="#111")
    d.text((60, 102), "A. Author, B. Author  —  Example University", font=F(15), fill="#444")
    d.text((60, 126), "Journal of Example Vacuum Science, vol. 12, pp. 101–108, 2021", font=F(14), fill="#666")
    left = ["Abstract—Fluoroelastomer O-rings exposed to", "fluorine-based plasma lose compression set over",
            "service time. We report leak rate measured on", "12 chambers over 9 months. Leak rate stays below",
            "2 mTorr/10 min for the first 4 months and rises", "sharply afterwards. A replacement interval of",
            "4 months is recommended for lid seals.", "", "I. INTRODUCTION", "Chamber integrity is critical to etch",
            "uniformity and particle performance [1]–[3].", "Seal wear is a known but under-monitored",
            "contributor to pressure excursions …"]
    for i, t in enumerate(left):
        d.text((60, 170 + i * 26), t, font=F(15), fill="#222")
    fx0, fy0, fx1, fy1 = 500, 180, 850, 420
    d.rectangle([fx0, fy0, fx1, fy1], outline="#333")
    pts = [(0, 1.0), (1, 1.1), (2, 1.3), (3, 1.6), (4, 2.0), (5, 4.6), (6, 7.4), (7, 9.5)]
    xy = [(fx0 + 30 + m * 42, fy1 - 25 - v * 20) for m, v in pts]
    d.line(xy, fill="#1F5FA8", width=3)
    for p in xy:
        d.ellipse([p[0] - 4, p[1] - 4, p[0] + 4, p[1] + 4], fill="#1F5FA8")
    sy = fy1 - 25 - 5 * 20
    d.line([fx0 + 10, sy, fx1 - 10, sy], fill="#B00020")
    d.text((fx0 + 14, sy - 20), "5 mTorr/10 min", font=F(12), fill="#B00020")
    d.text((fx0 + 110, fy1 - 20), "service time (months)", font=F(12), fill="#333")
    cap = (500, 432, 860, 500)
    d.text((500, 434), "Fig. 3. Leak rate vs. seal service time.", font=F(14), fill="#111")
    d.text((500, 456), "Leak rate exceeds 5 mTorr/10 min after", font=F(14), fill="#111")
    d.text((500, 478), "about 5 months.", font=F(14), fill="#111")
    d.text((60, 606), "(fictional reference, generated for system testing)", font=F(12), fill="#999")
    return im, {"caption": cap}


def img_prev_slide():
    im, d = canvas(800, 450, "#FFFFFF")
    d.rectangle([0, 0, 800, 450], outline="#888", width=2)
    d.rectangle([0, 0, 800, 60], fill="#2B3A4F")
    d.text((20, 14), "EX-05 PM Review (2026 Q2)", font=F(26), fill="white")
    lines = ["• Lid O-ring lifetime: 6 months (vendor spec)", "• MTBC: 310 RF hr（target ≥ 300）",
             "• Q2 no leak issue found", "• Wet clean cycle time 9.5 hr → 8.0 hr"]
    for i, t in enumerate(lines):
        d.text((30, 90 + i * 42), t, font=F(20), fill="#222")
    for i, v in enumerate([280, 295, 310]):
        x = 520 + i * 80
        d.rectangle([x, 400 - v * 0.5, x + 50, 400], fill="#1F5FA8")
        d.text((x + 6, 400 - v * 0.5 - 22), str(v), font=F(15), fill="#222")
        d.text((x + 10, 405), f"Q{i}".replace("Q0", "Q4").replace("Q1", "Q1").replace("Q2", "Q2"), font=F(14), fill="#555")
    d.text((520, 196), "MTBC (RF hr)", font=F(15), fill="#222")
    d.text((740, 424), "p.12", font=F(14), fill="#888")
    return im, {"life": (24, 86, 500, 122)}


def img_wafer_map():
    fig, ax = plt.subplots(figsize=(4.2, 4.2), dpi=150)
    ax.add_patch(plt.Circle((0, 0), 1, fill=False, lw=1.5))
    for i in range(-10, 11):
        ax.plot([i / 10, i / 10], [-1, 1], color="#DDD", lw=0.4)
        ax.plot([-1, 1], [i / 10, i / 10], color="#DDD", lw=0.4)
    import math
    for n, color, lab in [(41, "#C01F1F", "Particle (41)"), (9, "#1F5FA8", "Scratch (9)"), (8, "#E08A00", "Residue (8)")]:
        xs, ys = [], []
        for _ in range(n):
            a = math.radians(random.uniform(185, 265)) if color == "#C01F1F" else random.uniform(0, 6.28)
            r = random.uniform(0.78, 0.97) if color == "#C01F1F" else random.uniform(0, 0.9)
            xs.append(r * math.cos(a)); ys.append(r * math.sin(a))
        ax.scatter(xs, ys, s=10, color=color, label=lab)
    ax.plot([-0.12, 0.12], [-1.0, -1.0], color="k", lw=3)
    ax.set_xlim(-1.1, 1.1); ax.set_ylim(-1.15, 1.1); ax.set_aspect("equal"); ax.axis("off")
    ax.set_title("LT-24107 #07  Defect Map (total 58)", fontsize=10)
    ax.legend(loc="upper right", fontsize=7, frameon=True)
    im, _ = mpl(fig, ax)
    return im, {"cluster": (95, 330, 300, 560)}


def img_pareto():
    fig, ax = plt.subplots(figsize=(4.4, 3.0), dpi=150)
    names, vals = ["Particle", "Scratch", "Residue"], [41, 9, 8]
    b = ax.bar(names, vals, color=["#C01F1F", "#1F5FA8", "#E08A00"])
    ax.bar_label(b)
    ax2 = ax.twinx()
    ax2.plot(names, [70.7, 86.2, 100], "k-o", ms=3)
    ax2.set_ylim(0, 110); ax2.set_ylabel("cum. %", fontsize=8)
    ax.set_title("Defect Pareto by type (#07, KLA scan)", fontsize=9)
    ax.set_ylabel("count", fontsize=8)
    fig.tight_layout()
    return mpl(fig, ax)[0]


def img_sem():
    im = Image.effect_noise((420, 320), 38).convert("RGB")
    d = ImageDraw.Draw(im)
    d.ellipse([170, 110, 250, 180], fill="#E8E8E8")
    d.ellipse([190, 125, 235, 165], fill="#FAFAFA")
    im = im.filter(ImageFilter.GaussianBlur(1.2))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 286, 420, 320], fill="black")
    d.text((8, 292), "SEM 20.0kX  5.0kV  WD 4.1mm", font=F(14), fill="white")
    d.line([320, 304, 400, 304], fill="white", width=3)
    d.text((330, 284), "500 nm", font=F(13), fill="white")
    d.text((8, 8), "EDX: C, F, O (fluoro-elastomer)", font=F(14), fill="#FFE600")
    return im


def img_spc():
    fig, ax = plt.subplots(figsize=(5.9, 3.3), dpi=150)
    vals = [63, 66, 62, 65, 67, 64, 66, 68, 70, 71, 74, 78, 92, 66, 64, 63, 65, 62, 64, 63]
    ax.plot(range(1, 21), vals, "-o", color="#1F5FA8", ms=3, lw=1)
    for y, lab, c in [(85, "UCL 85", "#C01F1F"), (65, "CL 65", "#2A9D5C"), (45, "LCL 45", "#C01F1F")]:
        ax.axhline(y, color=c, ls="--", lw=0.8)
        ax.text(20.3, y, lab, fontsize=7, va="center", color=c)
    ax.plot(13, 92, "o", color="#C01F1F", ms=6)
    ax.set_title("SPC: CH_PRESS mean / lot  (EX-07 CH-B, PLY-ET-03)", fontsize=9)
    ax.set_xlabel("lot seq.", fontsize=8); ax.set_ylabel("mTorr", fontsize=8)
    ax.tick_params(labelsize=7); ax.set_xlim(0, 22.5)
    fig.tight_layout()
    return mpl(fig, ax, {"ooc": (13, 92), "trend": (10.5, 73)})


def img_scatter():
    fig, ax = plt.subplots(figsize=(4.3, 3.2), dpi=150)
    x = [1.2, 1.5, 1.8, 2.1, 5.5, 6.1, 7.0, 8.2]
    y = [16, 17, 19, 23, 42, 45, 51, 58]
    ax.scatter(x, y, color="#1F5FA8", s=18)
    ax.plot([1, 8.5], [14.5, 59.5], color="#C01F1F", lw=1)
    ax.axvline(5, color="#888", ls=":", lw=0.8)
    ax.text(5.1, 18, "spec 5", fontsize=7, color="#555")
    ax.text(1.3, 52, "R² = 0.99\nn = 8 lots", fontsize=8)
    ax.set_xlabel("leak rate (mTorr/10 min)", fontsize=8); ax.set_ylabel("defect count / wafer", fontsize=8)
    ax.set_title("Leak rate vs. defect count", fontsize=9); ax.tick_params(labelsize=7)
    fig.tight_layout()
    return mpl(fig, ax)[0]


def img_excel(title, head, rows, hi_row=None, widths=None):
    """模擬從試算表貼過來的表格截圖。"""
    widths = widths or [120] * len(head)
    W, rh = 46 + sum(widths), 30
    im, d = canvas(W, rh * (len(rows) + 3) + 6, "#FFFFFF")
    d.text((6, 4), title, font=F(15), fill="#1D6F42")
    y, x = rh, 46
    d.rectangle([0, y, W, y + rh], fill="#EDEDED")
    for i, w in enumerate(widths):
        d.text((x + w / 2 - 5, y + 5), "ABCDEFGH"[i], font=F(14), fill="#555")
        x += w
    anchors = {}
    for r, row in enumerate([head] + rows):
        y = rh * (r + 2)
        d.rectangle([0, y, 46, y + rh], fill="#EDEDED")
        d.text((16, y + 5), str(r + 1), font=F(14), fill="#555")
        x = 46
        if r == 0:
            d.rectangle([46, y, W, y + rh], fill="#D9EAD3")
        if hi_row is not None and r == hi_row + 1:
            d.rectangle([46, y, W, y + rh], fill="#FFF2CC")
            anchors["row"] = (46, y, W, y + rh)
        for v, w in zip(row, widths):
            d.rectangle([x, y, x + w, y + rh], outline="#BBB")
            d.text((x + 8, y + 5), str(v), font=F(15), fill="#111")
            x += w
    return im, anchors


def img_process_flow():
    im, d = canvas(1250, 150, "#FFFFFF")
    steps = ["PR Coat", "Expose", "Develop", "ADI", "Poly Etch\n(EX-07)", "PR Strip", "Wet Clean", "AEI / KLA"]
    anchors = {}
    for i, s in enumerate(steps):
        x = 14 + i * 155
        hot = "EX-07" in s
        d.rounded_rectangle([x, 40, x + 125, 110], 8, fill="#FCE4D6" if hot else "#E8EEF5", outline="#C55A11" if hot else "#1F5FA8", width=2)
        for j, ln in enumerate(s.split("\n")):
            d.text((x + 12, 52 + j * 24 + (12 if "\n" not in s else 0)), ln, font=F(17), fill="#111")
        if i < len(steps) - 1:
            d.line([x + 127, 75, x + 152, 75], fill="#333", width=2)
            d.polygon([(x + 152, 75), (x + 144, 70), (x + 144, 80)], fill="#333")
        if hot:
            anchors["etch"] = (x, 40, x + 125, 110)
    d.text((14, 8), "Poly gate module – process flow (excerpt)", font=F(16), fill="#333")
    d.text((14, 122), "Q-time: Develop → Poly Etch ≤ 8 hr；Poly Etch → PR Strip ≤ 4 hr", font=F(15), fill="#B00020")
    return im, anchors


def img_chamber():
    im, d = canvas(1010, 560, "#FFFFFF")
    d.text((14, 8), "EX-07 CH-B schematic (not to scale)", font=F(16), fill="#333")
    d.rectangle([250, 110, 650, 150], fill="#BFC8D6", outline="#333", width=2)      # lid
    d.rectangle([250, 162, 650, 400], fill="#EEF2F7", outline="#333", width=2)      # body
    for x in (262, 618):
        d.ellipse([x, 148, x + 20, 164], fill="#C01F1F")                               # O-ring
    d.rectangle([340, 330, 560, 360], fill="#8FA3BF", outline="#333")                 # ESC
    d.rectangle([350, 322, 550, 330], fill="#333")                                    # wafer
    d.rectangle([430, 60, 470, 110], fill="#DDD", outline="#333")                     # gas inlet
    d.rectangle([420, 400, 480, 450], fill="#DDD", outline="#333")                    # exhaust
    d.polygon([(420, 450), (480, 450), (450, 480)], fill="#F4B183", outline="#333")   # TV
    d.rectangle([400, 482, 500, 540], fill="#C9D4E5", outline="#333")                 # TMP
    d.rectangle([90, 320, 210, 372], fill="#FFF2CC", outline="#333")                  # RF
    d.line([210, 346, 340, 346], fill="#333", width=2)
    for a in range(380, 530, 30):
        d.line([a, 190, a, 300], fill="#B58BD6", width=1)
    labels = [((650, 130), (720, 110), "Lid"), ((638, 156), (720, 160), "Lid O-ring ← leak point"),
              ((470, 80), (720, 60), "Gas inlet (Cl2 / HBr / O2)"), ((560, 345), (720, 330), "ESC"),
              ((550, 326), (720, 290), "Wafer"), ((480, 465), (720, 450), "TV (throttle valve)"),
              ((500, 510), (720, 510), "TMP")]
    for (x0, y0), (x1, y1), t in labels:
        d.line([x0, y0, x1 - 6, y1 + 10], fill="#666")
        d.text((x1, y1), t, font=F(16), fill="#B00020" if "leak" in t else "#111")
    d.text((98, 334), "RF 13.56 MHz", font=F(15), fill="#111")
    d.text((372, 230), "plasma", font=F(15), fill="#7A4FB0")
    return im, {"oring": (606, 140, 650, 172)}


def img_drawing():
    im, d = canvas(900, 560, "#FFFFFF")
    d.rectangle([8, 8, 892, 552], outline="#111", width=2)
    d.text((24, 18), "DETAIL A – LID SEAL GROOVE (SCALE 10:1)", font=F(16), fill="#111")
    d.rectangle([150, 150, 750, 230], fill="#D9D9D9", outline="#111", width=2)        # lid
    d.rectangle([150, 250, 750, 400], fill="#EFEFEF", outline="#111", width=2)        # body
    d.rectangle([380, 250, 520, 330], fill="#FFFFFF", outline="#111", width=2)        # groove
    d.ellipse([395, 236, 505, 326], outline="#C01F1F", width=3)                       # O-ring
    d.line([380, 430, 520, 430], fill="#111"); d.line([380, 420, 380, 440], fill="#111"); d.line([520, 420, 520, 440], fill="#111")
    d.text((405, 436), "W 3.60 ±0.05", font=F(16), fill="#111")
    d.line([560, 250, 560, 330], fill="#111"); d.line([550, 250, 570, 250], fill="#111"); d.line([550, 330, 570, 330], fill="#111")
    d.text((578, 280), "D 2.40 ±0.03", font=F(16), fill="#111")
    d.line([450, 236, 330, 110], fill="#C01F1F")
    d.text((120, 84), "O-ring Ø3.53 (AS568-240, FKM)", font=F(16), fill="#C01F1F")
    comp = (120, 462, 560, 512)
    d.text((124, 466), "compression: 18 % (new) → 9 % (after 5.5 mo)", font=F(16), fill="#111")
    d.text((124, 488), "min. required: 12 %", font=F(16), fill="#111")
    d.rectangle([600, 470, 892, 552], outline="#111", width=2)
    d.text((610, 478), "DWG No. EX-CH-B-017", font=F(15), fill="#111")
    d.text((610, 502), "Rev. C    Unit: mm", font=F(15), fill="#111")
    d.text((610, 526), "Example Corp. (fictional)", font=F(13), fill="#666")
    return im, {"comp": comp}


# ---------- 模擬的實拍影像（程式合成，不是真實照片） ----------
def _gray(a, bar):
    im = Image.fromarray(np.clip(a, 0, 255).astype("uint8")).convert("RGB").filter(ImageFilter.GaussianBlur(0.8))
    d = ImageDraw.Draw(im)
    w, h = im.size
    d.rectangle([0, h - 34, w, h], fill="black")
    d.text((8, h - 28), bar, font=F(14), fill="white")
    return im, d


def img_sem_xsec():
    rng = np.random.default_rng(3)
    h, w = 450, 600
    a = np.full((h, w), 35.0)
    x = np.arange(w)
    a[330:, :] = 105                                             # substrate
    for x0 in range(40, w, 70):                                  # line / space，側壁較亮
        a[150:330, x0:x0 + 34] = 150
        a[150:330, x0:x0 + 4] = 215
        a[150:330, x0 + 30:x0 + 34] = 215
        a[146:152, x0:x0 + 34] = 225
    yy, xx = np.mgrid[0:h, 0:w]
    a += 120 * np.exp(-(((xx - 232) / 16) ** 2 + ((yy - 318) / 10) ** 2))   # trench 底部的 residue
    a += rng.normal(0, 14, (h, w)) + 6 * np.sin(yy / 3.0)
    im, d = _gray(a, "SEM 100kX  2.0kV  X-section   LT-24107 #07 edge")
    d.line([w - 130, h - 17, w - 30, h - 17], fill="white", width=3)
    d.text((w - 112, h - 60), "200 nm", font=F(14), fill="white")
    d.line([110, 120, 144, 120], fill="#FFE600", width=2)
    d.text((98, 96), "CD 48 nm", font=F(15), fill="#FFE600")
    d.text((262, 296), "residue", font=F(15), fill="#FFE600")
    return im, {"residue": (205, 296, 260, 338)}


def img_tem():
    rng = np.random.default_rng(5)
    h, w = 450, 600
    yy, xx = np.mgrid[0:h, 0:w]
    a = np.full((h, w), 150.0) + rng.normal(0, 22, (h, w))       # 上方保護層：非晶
    poly = np.zeros((h, w))
    for i, th in enumerate([0.3, 1.1, 2.0, 0.7]):                # poly-Si：不同方向的晶格條紋
        m = (xx >= i * 150) & (xx < (i + 1) * 150)
        poly[m] = (95 + 30 * np.sin((xx * np.cos(th) + yy * np.sin(th)) * 1.15))[m]
    band = (yy > 110) & (yy < 250 + 6 * np.sin(xx / 23.0))
    a[band] = poly[band]
    ox = (yy >= 250 + 6 * np.sin(xx / 23.0)) & (yy < 266 + 6 * np.sin(xx / 23.0))
    a[ox] = 205 + rng.normal(0, 10, (h, w))[ox]                  # gate oxide：亮、非晶
    sub = yy >= 266 + 6 * np.sin(xx / 23.0)
    a[sub] = (80 + 22 * np.sin(xx * 1.3) + 22 * np.sin(yy * 1.3))[sub]      # Si substrate：規則晶格
    a += rng.normal(0, 8, (h, w))
    im, d = _gray(a, "TEM 400kX  200kV   BF")
    d.line([w - 110, h - 17, w - 30, h - 17], fill="white", width=3)
    d.text((w - 96, h - 60), "5 nm", font=F(14), fill="white")
    for y, t in [(60, "Pt cap"), (170, "Poly-Si"), (236, "SiO2 2.1 nm"), (330, "Si sub.")]:
        d.text((14, y), t, font=F(16), fill="#FFE600")
    return im, {"ox": (120, 240, 590, 276)}


def img_aerial():
    rng = np.random.default_rng(9)
    h, w = 500, 800
    base = np.zeros((h, w, 3)) + np.array([118, 128, 104]) + rng.normal(0, 9, (h, w, 1))
    im = Image.fromarray(np.clip(base, 0, 255).astype("uint8"))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 215, w, 255], fill="#55585C"); d.rectangle([520, 0, 560, h], fill="#55585C")          # 道路
    for xx in range(10, w, 40):
        d.line([xx, 235, xx + 18, 235], fill="#D8D8D8", width=2)
    for x0, y0, x1, y1, c in [(40, 30, 470, 190, "#C9CED3"), (40, 285, 330, 470, "#B9C1C9"), (600, 40, 770, 190, "#D6D2C4")]:
        d.rectangle([x0 + 8, y0 + 8, x1 + 8, y1 + 8], fill="#3E4347")                                       # 陰影
        d.rectangle([x0, y0, x1, y1], fill=c, outline="#8A9097")
        for k in range(x0 + 20, x1 - 10, 46):
            d.rectangle([k, y0 + 14, k + 26, y0 + 30], fill="#9AA3AD")                                      # 屋頂設備
    d.rectangle([590, 280, 780, 470], fill="#A8A89C", outline="#77776E")                                    # gas yard 地坪
    tanks = [(630, 320), (700, 320), (630, 400), (700, 400)]
    for cx, cy in tanks:
        d.ellipse([cx - 22, cy - 16, cx + 34, cy + 40], fill="#4A4D50")
        d.ellipse([cx - 28, cy - 28, cx + 28, cy + 28], fill="#F2F2F2", outline="#B5B5B5")
    for k in range(18):                                                                                     # 停車場
        x0 = 360 + (k % 6) * 24; y0 = 300 + (k // 6) * 52
        d.rectangle([x0, y0, x0 + 14, y0 + 30], fill=["#C0392B", "#ECECEC", "#2C3E50", "#7F8C8D"][k % 4])
    for _ in range(40):                                                                                     # 樹
        cx, cy = rng.integers(0, w), rng.choice([rng.integers(196, 212), rng.integers(258, 276), rng.integers(476, 498)])
        d.ellipse([cx - 9, cy - 9, cx + 9, cy + 9], fill="#3F6B3A")
    im = im.filter(ImageFilter.GaussianBlur(1.1))
    noise = rng.normal(0, 5, (h, w, 3))
    im = Image.fromarray(np.clip(np.asarray(im) + noise, 0, 255).astype("uint8"))
    d = ImageDraw.Draw(im)
    d.text((10, h - 24), "DJI_0042.JPG   2026/10/10 09:14   ALT 80 m", font=F(14), fill="white")
    return im, {"yard": (588, 278, 782, 472)}


def img_dark_plot():
    fig, ax = plt.subplots(figsize=(2.65, 2.25), dpi=150, facecolor="#1E1E2E")
    ax.set_facecolor("#2A2A40")
    t = np.arange(0, 60)
    v = 52 + 3 * np.sin(t / 5) + np.where((t > 28) & (t < 44), 26 * np.exp(-((t - 35) / 6.0) ** 2), 0)
    ax.plot(t, v, color="#00E5FF", lw=1.5)
    ax.axhline(70, color="#FF5370", ls="--", lw=1)
    ax.axvspan(30, 41, color="#FF5370", alpha=0.25)
    ax.text(1, 71.5, "USL 70", color="#FF5370", fontsize=7)
    ax.set_title("TV_POS (%)  14:00–15:00", color="white", fontsize=8)
    ax.tick_params(colors="#BBBBCC", labelsize=6)
    for sp in ax.spines.values():
        sp.set_color("#00E5FF"); sp.set_linewidth(2)
    ax.grid(color="#44445A", lw=0.4)
    fig.tight_layout()
    return mpl(fig, ax)[0]


def cell_style(cell, fill=None, border=None, width=2.25):
    """儲存格底色與框線。框線 python-pptx 沒有 API，直接寫 XML；lnX 必須排在填色之前。"""
    tcPr = cell._tc.get_or_add_tcPr()
    if border is not None:
        for tag in ("a:lnB", "a:lnT", "a:lnR", "a:lnL"):
            ln = tcPr.makeelement(qn(tag), {"w": str(int(width * 12700)), "cap": "flat", "cmpd": "sng"})
            sf = ln.makeelement(qn("a:solidFill"), {})
            sf.append(sf.makeelement(qn("a:srgbClr"), {"val": str(border)}))
            ln.append(sf)
            tcPr.insert(0, ln)
    if fill is not None:
        cell.fill.solid()
        cell.fill.fore_color.rgb = fill


# ---------- 投影片 ----------
def frame(prs, n, title_text):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    shape(s, MSO_SHAPE.RECTANGLE, 0, 0, 13.333, 0.9, fill=DARK, line=DARK)
    box(s, 0.35, 0.18, 10.5, 0.55, title_text, size=22, bold=True, color=RGBColor(255, 255, 255))
    box(s, 10.6, 0.28, 2.6, 0.4, f"PIE Etch Weekly | W45 | p.{n}", size=10, color=RGBColor(0xC9, 0xD4, 0xE5))
    box(s, 0.35, 7.12, 9, 0.3, "虛構範例資料，僅供系統測試 / Fictional data for system testing", size=8, color=GREY)
    return s


def table(s, rows, x, y, w, h, size=10, widths=None):
    t = s.shapes.add_table(len(rows), len(rows[0]), Inches(x), Inches(y), Inches(w), Inches(h)).table
    for i, cw in enumerate(widths or []):
        t.columns[i].width = Inches(cw)
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            cell = t.cell(r, c)
            cell.text = str(v)
            cell.margin_top = cell.margin_bottom = Inches(0.02)
            for p in cell.text_frame.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(size)
    return t


def build():
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)

    # 1 Summary：條列＋SPC 貼圖＋原生表格＋狀態標籤
    s = frame(prs, 1, "EX-07 CH-B Pressure OOC — RCA & CA Summary")
    box(s, 0.35, 1.05, 6.4, 3.7,
        "• 10/09 14:32 EX-07 CH-B 發生 CH_PRESS OOC（92 mTorr，UCL 85），FDC trigger ALM-2031\n"
        "• Impact：1 lot（LT-24107, 25 wfrs）hold；#05–#07 KLA scan，#07 defect count 58 → rework\n"
        "• RC：lid O-ring（FKM）使用 5.5 個月後 compression 由 18% 降至 9%（min. 12%），造成 chamber leak\n"
        "• Leak rate 8.2 mTorr/10 min（spec ≤ 5）；He leak check 於 lid 側有 response\n"
        "• CA：10/09 PM 更換 O-ring；PM 後 leak rate 1.2，W42 起 defect count 回到 baseline（≤ 25）\n"
        "• PA：O-ring 更換週期 6 → 4 個月；FDC CH_PRESS UCL 85 → 80；fan-out 到 EX-05 / EX-06\n"
        "• Yield：LT-24107 CP yield 88.5%（baseline 96%）；W42 之後 lots ≥ 95.8%", size=12)
    im, an = img_spc()
    to_in, h = put(s, im, 7.0, 1.05, 6.0)
    x, y, w, hh = mark(s, to_in, an["ooc"])
    note(s, 11.0, 2.05, 2.0, "OOC：92 mTorr\n（LT-24107）")
    arrow(s, 11.3, 2.05, x + w, y + hh)
    x2, y2, _, _ = to_in(an["trend"])
    note(s, 7.6, 3.5, 2.6, "前 4 lots 已有 drift")
    arrow(s, 8.6, 3.5, x2 + 0.1, y2 + 0.3)
    table(s, [("Tool / CH", "Recipe", "Lot", "Owner", "8D No."),
              ("EX-07 / B", "PLY-ET-03", "LT-24107", "PIE Etch", "8D-2026-0412")], 0.35, 4.95, 6.4, 0.7, size=11)
    shape(s, MSO_SHAPE.ROUNDED_RECTANGLE, 0.35, 5.9, 2.2, 0.5, "Status：Closed (W45)", fill=RGBColor(0xD9, 0xEA, 0xD3), line=RGBColor(0x2A, 0x9D, 0x5C), size=12)
    box(s, 2.75, 5.92, 4.0, 0.9, "Abbr.：RCA = root cause analysis；CA / PA = corrective / preventive action；OOC = out of control", size=9, color=GREY)
    box(s, 7.0, 1.05 + h + 0.1, 6.0, 1.6,
        "• SPC rule：1 point > UCL → MES auto hold（rule R-117）\n"
        "• OOC 前 4 lots 連續上升（70 → 71 → 74 → 78），WECO rule 未啟用，未 alarm\n"
        "• 建議加開 trend rule（6 points in a row increasing）", size=11)
    fact(1, "10/09 14:32 EX-07 CH-B 的 CH_PRESS 達 92 mTorr（UCL 85），觸發 ALM-2031", "text")
    fact(1, "根因：lid O-ring 使用 5.5 個月後 compression 由 18% 降至 9%（最低需求 12%）", "text")
    fact(1, "預防措施：O-ring 更換週期 6 → 4 個月；FDC CH_PRESS UCL 85 → 80", "text")
    fact(1, "SPC 圖：UCL 85、CL 65、LCL 45；第 13 個 lot 為 OOC 點 92", "image-only", "plot")
    fact(1, "標註：OOC 前 4 個 lot 已有 drift", "shape")
    fact(1, "Tool/CH EX-07/B、Recipe PLY-ET-03、Lot LT-24107、8D No. 8D-2026-0412", "table")

    # 2 Timeline & Evidence：信件截圖＋網頁截圖＋原生表格＋標註
    s = frame(prs, 2, "Timeline & Evidence（10/09）")
    im, an = img_email()
    to_in, h1 = put(s, im, 0.35, 1.05, 6.1)
    x, y, w, hh = mark(s, to_in, an["leak"])
    note(s, 4.3, y + 0.42, 2.2, "leak rate 超 spec 64%")
    im, an = img_web()
    to_in, h2 = put(s, im, 6.65, 1.05, 6.35)
    x, y, w, hh = mark(s, to_in, an["ooc"])
    note(s, 10.6, y + 1.75, 2.4, "① first OOC 14:32")
    arrow(s, 11.4, y + 1.75, 11.4, y + hh + 0.04)
    table(s, [("Time", "Event", "By"), ("14:32", "CH_PRESS OOC, ALM-2031", "FDC"), ("14:33", "Lot LT-24107 auto hold (R-117)", "MES"),
              ("14:41", "Mail to PIE / MFG / YE", "EQ"), ("15:10", "Leak rate check 8.2 mTorr/10 min", "EQ"),
              ("19:30–21:40", "PM：更換 lid O-ring，seasoning 5 wfrs", "EQ"), ("22:05", "Release to production", "MFG")],
          6.65, 1.05 + h2 + 0.15, 6.35, 2.0, size=10, widths=[1.2, 4.2, 0.95])
    box(s, 0.35, 1.05 + h1 + 0.1, 6.1, 1.4,
        "• 從 first OOC 到 hold 約 1 min；到 mail 通知 9 min\n"
        "• #07 在 OOC 期間跑完 ME step → 需 KLA scan 判定\n"
        "• Tool down time：14:33–22:05，共 7.5 hr", size=11)
    zone(s, 0.25, 0.98, 6.3, 6.0, RGBColor(0x1F, 0x5F, 0xA8), "EQ report（人工通報）")
    zone(s, 6.58, 0.98, 6.5, 6.0, RGBColor(0xE0, 0x8A, 0x00), "System log（自動紀錄）")
    fact(2, "半透明底色區塊把頁面分成兩區：左為 EQ report（人工通報），右為 System log（自動紀錄）", "shape")
    fact(2, "信件：EQ On-call 於 2026/10/09 14:41 寄出，主旨為 EX-07 CH-B pressure OOC、lot LT-24107 on hold", "image-only", "email")
    fact(2, "信件：leak rate check 為 8.2 mTorr/10 min（spec ≤ 5）；預計 22:00 release", "image-only", "email")
    fact(2, "網頁：FDC Dashboard 顯示 14:32 LT-24107 #07 CH_PRESS 92 mTorr（USL 85）OOC，ALM-2031", "image-only", "web")
    fact(2, "網頁：14:35 TV_POS 78%（USL 70）OOC，ALM-2032；共 3 次 OOC，MES rule R-117 hold", "image-only", "web")
    fact(2, "時間表：19:30–21:40 PM 更換 lid O-ring 並 seasoning 5 片；22:05 release", "table")
    fact(2, "Tool down time 14:33–22:05，共 7.5 hr", "text")

    # 3 Defect Analysis：wafer map＋pareto＋SEM＋原生表格＋條列
    s = frame(prs, 3, "Defect Analysis — LT-24107 #07（KLA + SEM review）")
    im, an = img_wafer_map()
    to_in, h1 = put(s, im, 0.35, 1.0, 4.1)
    mark(s, to_in, an["cluster"])
    note(s, 0.45, 1.0 + h1 - 0.05, 4.0, "Particle 集中在 7–9 點鐘方向 edge")
    _, h2 = put(s, img_pareto(), 4.6, 1.0, 4.5)
    to_in, h3 = put(s, img_sem(), 9.3, 1.0, 3.7)
    shape(s, MSO_SHAPE.OVAL, 10.65, 1.85, 1.0, 0.85, fill=None, line=RED)
    note(s, 9.3, 1.0 + h3 + 0.02, 3.7, "Particle ~0.4 µm；EDX：C / F / O → FKM")
    table(s, [("Wafer", "Total", "Particle", "Scratch", "Residue", "Disposition"), ("#05", 21, 12, 5, 4, "Pass"),
              ("#06", 27, 18, 5, 4, "Pass (waive)"), ("#07", 58, 41, 9, 8, "Rework")], 4.6, 1.0 + h2 + 0.15, 4.5, 1.35, size=10, widths=[0.6, 0.6, 0.7, 0.7, 0.7, 1.2])
    box(s, 0.35, 5.75, 12.6, 1.3,
        "• #07 particle 41 ea 佔 70.7%，集中在 wafer edge（lid O-ring 正下方的區域）；#05、#06 在 OOC 前完成，defect 接近 baseline\n"
        "• SEM / EDX：particle 成分為 C、F、O，與 FKM O-ring 一致，排除 chamber wall polymer peeling（應含 Si / Cl）\n"
        "• Scratch、Residue 數量與 baseline 相同，判定與本次 event 無關", size=11)
    fact(3, "Wafer map：LT-24107 #07 共 58 顆 defect，particle 41、scratch 9、residue 8，particle 集中在 edge", "image-only", "defect map")
    fact(3, "Pareto：particle 41 顆，佔 70.7%", "image-only", "chart")
    fact(3, "SEM 20kX：particle 約 0.4 µm；EDX 成分為 C、F、O（fluoro-elastomer）", "image-only", "SEM")
    fact(3, "表格：#05 共 21 顆 Pass；#06 共 27 顆 Pass (waive)；#07 共 58 顆 Rework", "table")
    fact(3, "排除 chamber wall polymer peeling，因為那應含 Si / Cl", "text")

    # 4 Root Cause：機台示意圖＋設計圖＋5-why 圖形
    s = frame(prs, 4, "Root Cause — Lid O-ring Wear-out")
    im, an = img_chamber()
    to_in, h1 = put(s, im, 0.35, 1.0, 6.2)
    mark(s, to_in, an["oring"])
    im, an = img_drawing()
    to_in, h2 = put(s, im, 6.75, 1.0, 6.25)
    mark(s, to_in, an["comp"])
    whys = ["Why 1\nCH_PRESS OOC", "Why 2\nChamber leak\n8.2 mTorr/10min", "Why 3\nLid O-ring\ncompression 9%", "Why 4\n使用 5.5 個月\nplasma 侵蝕", "Why 5\nPM cycle 6 個月\n沿用 vendor spec"]
    for i, t in enumerate(whys):
        shape(s, MSO_SHAPE.RECTANGLE, 0.35 + i * 2.6, 5.1, 2.2, 1.0, t, size=10,
              fill=RGBColor(0xFC, 0xE4, 0xD6) if i == 4 else LIGHT, line=RED if i == 4 else BLUE)
        if i < 4:
            shape(s, MSO_SHAPE.RIGHT_ARROW, 2.6 + i * 2.6, 5.45, 0.3, 0.3, fill=GREY, line=GREY)
    box(s, 0.35, 6.25, 12.6, 0.8,
        "• Vendor spec 6 個月是以 O2 clean 為主的 process 訂定；PLY-ET-03 使用 Cl2 / HBr，RF hr 相同下 seal 劣化較快\n"
        "• EX-05 / EX-06 的 O-ring 已使用 3 / 4.5 個月，leak rate 1.4 / 2.9 mTorr/10 min（尚在 spec 內）", size=11)
    fact(4, "機台示意圖：leak point 在 lid O-ring；氣體為 Cl2 / HBr / O2；RF 13.56 MHz", "image-only", "tool diagram")
    fact(4, "設計圖：groove W 3.60 ±0.05、D 2.40 ±0.03 mm；O-ring Ø3.53（AS568-240, FKM）；DWG No. EX-CH-B-017 Rev. C", "image-only", "design drawing")
    fact(4, "設計圖：compression 新品 18%，使用 5.5 個月後 9%，最低需求 12%", "image-only", "design drawing")
    fact(4, "5-why：最終原因是 PM cycle 6 個月沿用 vendor spec", "shape")
    fact(4, "EX-05 / EX-06 的 O-ring 已用 3 / 4.5 個月，leak rate 1.4 / 2.9 mTorr/10 min", "text")

    # 5 Process & Data Flow：製程流程貼圖＋原生 data flow＋試算表貼圖
    s = frame(prs, 5, "Process Flow & FDC Data Flow")
    im, an = img_process_flow()
    to_in, h1 = put(s, im, 0.35, 1.0, 12.6)
    mark(s, to_in, an["etch"])
    nodes = [("Tool sensor\n(CH_PRESS, TV_POS)", 0.35), ("EAP", 2.95), ("FDC\n(1 Hz raw)", 4.75), ("SPC\n(mean / lot)", 6.85), ("MES\n(hold rule R-117)", 8.95), ("Mail / SMS\nalert", 11.25)]
    prev = None
    for t, x in nodes:
        n = shape(s, MSO_SHAPE.ROUNDED_RECTANGLE, x, 3.0, 1.75, 0.8, t, size=10)
        if prev is not None:
            c = s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, 0, 0, 0, 0)
            c.begin_connect(prev, 3); c.end_connect(n, 1)
            c.line.color.rgb, c.line.width = DARK, Pt(1.5)
            ln = c.line._get_or_add_ln()
            ln.append(ln.makeelement("{http://schemas.openxmlformats.org/drawingml/2006/main}tailEnd", {"type": "triangle"}))
        prev = n
    box(s, 0.35, 2.62, 6, 0.3, "FDC data flow（現況）", size=11, bold=True)
    box(s, 4.75, 3.85, 4.0, 0.5, "SPC 只看 lot mean → 單片 excursion 會被平均掉", size=10, bold=True, color=RED)
    highlight(s, 6.75, 2.92, 1.95, 0.96).line.width = Pt(2)
    im, an = img_excel("recipe_PLY-ET-03_v7.xlsx", ["Step", "Press (mTorr)", "TCP RF (W)", "Bias RF (W)", "Cl2 / HBr / O2 (sccm)", "Time (s)"],
                       [["BT", 20, 400, 80, "50 / 0 / 0", 10], ["ME", 65, 800, 120, "80 / 120 / 4", "EPD"], ["OE", 80, 600, 60, "0 / 150 / 6", 40]],
                       hi_row=1, widths=[70, 130, 120, 120, 210, 90])
    to_in, h3 = put(s, im, 0.35, 4.6, 7.2)
    mark(s, to_in, an["row"])
    box(s, 7.8, 4.6, 5.2, 2.3,
        "• ME step setpoint 65 mTorr；OOC 當下 actual 92（+42%）\n"
        "• ME 以 EPD 結束，壓力偏高時 ER 下降，step time 由約 45 s 拉長到 61 s\n"
        "• PA：SPC 增加 wafer-level max chart；FDC UCL 85 → 80\n"
        "• Q-time 未受影響（hold 於 etch 後）", size=11)
    fact(5, "製程流程：PR Coat → Expose → Develop → ADI → Poly Etch (EX-07) → PR Strip → Wet Clean → AEI / KLA", "image-only", "process flow")
    fact(5, "Q-time：Develop → Poly Etch ≤ 8 hr；Poly Etch → PR Strip ≤ 4 hr", "image-only", "process flow")
    fact(5, "Data flow：Tool sensor → EAP → FDC (1 Hz raw) → SPC (mean / lot) → MES (hold rule R-117) → Mail / SMS alert", "shape")
    fact(5, "Recipe 表：ME step 65 mTorr、TCP RF 800 W、Bias RF 120 W、Cl2/HBr/O2 = 80/120/4 sccm、以 EPD 結束", "image-only", "spreadsheet")
    fact(5, "OOC 時 ME step time 由約 45 s 拉長到 61 s", "text")

    # 6 Verification：scatter 貼圖＋原生圖表＋試算表貼圖
    s = frame(prs, 6, "Verification — Leak Rate / Defect / Yield")
    _, h1 = put(s, img_scatter(), 0.35, 1.0, 4.0)
    cd = CategoryChartData()
    cd.categories = ["EX-05", "EX-06", "EX-07"]
    cd.add_series("Before (W41)", (96.1, 95.8, 88.5))
    cd.add_series("After (W42–W45)", (96.3, 96.0, 96.9))
    gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(4.45), Inches(1.0), Inches(3.9), Inches(3.0), cd)
    gf.chart.has_title = True
    gf.chart.chart_title.text_frame.text = "CP yield (%) by tool"
    gf.chart.plots[0].has_data_labels = True
    gf.chart.font.size = Pt(9)
    im, an = img_excel("leak_check_log.xlsx", ["Date", "Tool", "O-ring age (mo)", "Leak rate", "Result"],
                       [["10/09", "EX-07", 5.5, 8.2, "NG"], ["10/09 (post-PM)", "EX-07", 0, 1.2, "OK"], ["10/12", "EX-05", 3.0, 1.4, "OK"],
                        ["10/12", "EX-06", 4.5, 2.9, "OK"], ["11/06", "EX-07", 1.0, 1.3, "OK"]], hi_row=0, widths=[150, 80, 150, 100, 80])
    to_in, h3 = put(s, im, 8.45, 1.0, 4.6)
    mark(s, to_in, an["row"])
    box(s, 0.35, 4.45, 12.6, 2.5,
        "• Leak rate 與 defect count 高度相關（R² = 0.99，n = 8 lots）；leak rate < 5 時 defect count ≤ 25\n"
        "• PM 後 EX-07 CP yield 由 88.5% 回到 96.9%，與 EX-05 / EX-06 同水準\n"
        "• Post-PM qual：particle adder 3 ea（spec ≤ 10）、ER 418 nm/min（target 420 ±10）、unif. 1.9%（spec ≤ 3%）\n"
        "• 11/06 追蹤 leak rate 1.3，無 drift → 判定 CA 有效\n"
        "• EX-06 leak rate 2.9 已達 spec 的 58%，建議提前於 W47 PM 更換", size=11)
    fact(6, "散布圖：leak rate 與 defect count 的 R² = 0.99，n = 8 lots，spec 線在 5", "image-only", "plot")
    fact(6, "原生圖表：CP yield EX-07 由 88.5% 升至 96.9%；EX-05 96.1 → 96.3；EX-06 95.8 → 96.0", "chart")
    fact(6, "試算表：10/09 EX-07 O-ring age 5.5 個月、leak rate 8.2、NG；post-PM 1.2 OK；11/06 為 1.3", "image-only", "spreadsheet")
    fact(6, "Post-PM qual：particle adder 3 ea（spec ≤ 10）、ER 418 nm/min、unif. 1.9%", "text")
    fact(6, "建議 EX-06 提前於 W47 PM 更換", "text")

    # 7 Reference：論文截圖＋舊投影片截圖
    s = frame(prs, 7, "Reference — Literature & Previous Review")
    im, an = img_paper()
    to_in, h1 = put(s, im, 0.35, 1.0, 6.6)
    mark(s, to_in, an["caption"])
    note(s, 4.4, 1.0 + h1 - 0.95, 2.6, "約 5 個月後超過 spec")
    im, an = img_prev_slide()
    to_in, h2 = put(s, im, 7.15, 1.0, 5.85)
    mark(s, to_in, an["life"])
    note(s, 7.15, 1.0 + h2 + 0.02, 5.8, "↑ 2026 Q2 PM review 沿用 vendor spec 6 個月")
    box(s, 7.15, 1.0 + h2 + 0.5, 5.85, 1.9,
        "• 文獻：12 個 chamber、9 個月的量測，前 4 個月 leak rate < 2，之後快速上升，建議 lid seal 4 個月更換\n"
        "• 與本次 EX-07 的 5.5 個月、8.2 mTorr/10 min 一致\n"
        "• Q2 review 的 MTBC 310 RF hr 不受本次變更影響", size=11)
    fact(7, "論文截圖：Fig. 3 顯示 leak rate 約 5 個月後超過 5 mTorr/10 min；建議 lid seal 4 個月更換", "image-only", "paper")
    fact(7, "論文截圖：量測 12 個 chamber、9 個月；前 4 個月 leak rate 低於 2 mTorr/10 min", "image-only", "paper")
    fact(7, "舊投影片截圖：EX-05 PM Review (2026 Q2)，lid O-ring lifetime 6 個月（vendor spec），MTBC 310 RF hr", "image-only", "slide")

    # 8 Mechanism & OCAP：流程圖截圖＋以圖形組成的示意圖（群組）＋半透明區塊
    s = frame(prs, 8, "Leak Mechanism & OCAP Path")
    im, an = img_ocap()
    to_in, h1 = put(s, im, 0.35, 1.0, 5.6)
    mark(s, to_in, an["d1"])
    yx, yy, yw, yh = to_in(an["yes"])
    zone(s, yx, yy, yw, yh, RGBColor(0x2A, 0x9D, 0x5C))
    box(s, 0.38, yy + 0.25, 0.8, 0.6, "本次\n路徑", size=10, bold=True, color=RGBColor(0x2A, 0x9D, 0x5C))
    note(s, 3.9, 1.0 + h1 * 0.13, 2.0, "8.2 > 5 → Yes")
    gx, gy = 6.45, 1.15
    g = type("G", (), {"shapes": s.shapes.add_group_shape().shapes})  # 示意圖的圖形全部放進一個群組
    grey, wall = RGBColor(0xBF, 0xC8, 0xD6), RGBColor(0xD9, 0xD9, 0xD9)
    shape(g, MSO_SHAPE.RECTANGLE, gx + 0.7, gy + 0.55, 4.6, 0.45, "Lid (Al, anodized)", fill=grey, line=DARK, size=10)
    shape(g, MSO_SHAPE.RECTANGLE, gx + 0.7, gy + 1.22, 0.45, 2.3, fill=wall, line=DARK)
    shape(g, MSO_SHAPE.RECTANGLE, gx + 4.85, gy + 1.22, 0.45, 2.3, fill=wall, line=DARK)
    shape(g, MSO_SHAPE.OVAL, gx + 0.74, gy + 1.03, 0.36, 0.14, fill=RED, line=RED)             # 磨損：被壓扁
    shape(g, MSO_SHAPE.OVAL, gx + 4.92, gy + 1.0, 0.3, 0.22, fill=BLUE, line=BLUE)             # 正常
    shape(g, MSO_SHAPE.RIGHT_ARROW, gx + 0.0, gy + 0.98, 0.72, 0.24, fill=RED, line=RED)
    shape(g, MSO_SHAPE.CLOUD, gx + 1.75, gy + 1.45, 2.5, 0.95, "plasma (Cl2 / HBr)", fill=RGBColor(0xE9, 0xDD, 0xF5), line=RGBColor(0x7A, 0x4F, 0xB0), size=10)
    for i in range(6):
        shape(g, MSO_SHAPE.OVAL, gx + 1.22 + (i % 2) * 0.12, gy + 1.4 + i * 0.22, 0.07, 0.07, fill=RED, line=RED)
    shape(g, MSO_SHAPE.RECTANGLE, gx + 1.3, gy + 2.88, 3.4, 0.09, fill=DARK, line=DARK)
    shape(g, MSO_SHAPE.RECTANGLE, gx + 1.5, gy + 2.97, 3.0, 0.42, "ESC", fill=RGBColor(0x8F, 0xA3, 0xBF), line=DARK, size=10)
    shape(g, MSO_SHAPE.DOWN_ARROW, gx + 2.7, gy + 3.42, 0.6, 0.42, fill=GREY, line=GREY)
    box(g, gx + 0.0, gy + 0.42, 2.0, 0.5, "air in-leak\n(N2 / O2 / H2O)", size=9, bold=True, color=RED)
    box(g, gx + 5.4, gy + 0.9, 1.4, 0.5, "new seal\ncomp. 18%", size=9, color=BLUE)
    box(g, gx + 0.0, gy + 1.3, 0.75, 0.5, "worn\n9%", size=9, color=RED)
    box(g, gx + 1.5, gy + 2.5, 2.2, 0.3, "FKM particle → wafer edge", size=9, color=RED)
    box(g, gx + 3.35, gy + 3.5, 1.4, 0.3, "to TV / TMP", size=9, color=GREY)
    box(g, gx + 3.9, gy + 2.6, 1.0, 0.3, "wafer", size=9)
    zone(s, gx - 0.08, gy + 0.3, 1.75, 3.65, RED, "① Leak path")
    zone(s, gx + 1.1, gy + 2.4, 1.6, 1.45, RGBColor(0xE0, 0x8A, 0x00), "② Impact zone")
    box(s, 6.45, 5.2, 6.6, 1.8,
        "• ① Lid seal compression 不足 → air in-leak，CH_PRESS 上升、TV 開度加大補償（TV_POS 78%）\n"
        "• ② O-ring 表面被 plasma 侵蝕後剝落，FKM particle 落在最近的 wafer edge（7–9 點鐘方向）\n"
        "• In-leak 的 O2 / H2O 同時使 ER 下降，EPD time 拉長\n"
        "• 本次依 OCAP-ET-017 Rev.B 走 Yes path；PIE disposition 於 2.5 hr 內完成（spec ≤ 4 hr）", size=11)
    box(s, 0.35, 1.0 + h1 + 0.1, 5.6, 0.9,
        "• OCAP response time：hold ≤ 2 min、EQ on-site ≤ 15 min、PIE disposition ≤ 4 hr\n"
        "• 本次 hold 1 min、EQ on-site 12 min，皆符合", size=11)
    fact(8, "流程圖截圖：OCAP-ET-017 Rev.B；leak rate > 5 mTorr/10min 走 Yes：He leak check → replace seal (PM) → seasoning 5 wfrs → qual", "image-only", "flowchart")
    fact(8, "流程圖截圖：No 分支為 Check TV / CDG calibration、gas MFC → Escalate to PIE，超過 2 hr 開 8D", "image-only", "flowchart")
    fact(8, "流程圖截圖：response time 為 hold ≤ 2 min、EQ on-site ≤ 15 min、PIE disposition ≤ 4 hr", "image-only", "flowchart")
    fact(8, "半透明綠色區塊標出本次走的路徑（Yes path）", "shape")
    fact(8, "示意圖（圖形群組）：左側 O-ring 磨損（compression 9%），air in-leak（N2 / O2 / H2O），FKM particle 落在 wafer edge；右側為新 seal 18%", "shape")
    fact(8, "半透明區塊標出 ① Leak path 與 ② Impact zone", "shape")
    fact(8, "本次 hold 1 min、EQ on-site 12 min、PIE disposition 2.5 hr，皆符合 OCAP", "text")

    # 9 PFA & Fan-out：模擬實拍影像（SEM / TEM / 空拍）＋有底色與框線的圖表
    s = frame(prs, 9, "PFA（SEM / TEM）, Site Check & Fan-out Monitoring")
    yellow, green, amber = RGBColor(0xFF, 0xC0, 0x00), RGBColor(0xC6, 0xEF, 0xCE), RGBColor(0xFF, 0xEB, 0x9C)
    im, an = img_sem_xsec()
    to_in, h1 = put(s, im, 0.35, 1.0, 3.0)
    to_in.pic.line.color.rgb, to_in.pic.line.width = yellow, Pt(3)
    x, y, w, hh = to_in(an["residue"])
    shape(s, MSO_SHAPE.OVAL, x - 0.05, y - 0.05, w + 0.1, hh + 0.1, fill=None, line=RED)
    box(s, 0.35, 1.0 + h1 + 0.03, 3.0, 0.5, "X-SEM：trench bottom 有 residue，CD 48 nm（target 50 ±3）", size=9)
    im, an = img_tem()
    to_in, _ = put(s, im, 3.5, 1.0, 3.0)
    to_in.pic.line.color.rgb, to_in.pic.line.width = yellow, Pt(3)
    mark(s, to_in, an["ox"], pad=0.02)
    box(s, 3.5, 1.0 + h1 + 0.03, 3.0, 0.5, "TEM：gate oxide 2.1 nm，無 pitting → poly etch 未 punch-through", size=9)
    im, an = img_aerial()
    to_in, h3 = put(s, im, 6.65, 1.0, 3.6)
    to_in.pic.line.color.rgb, to_in.pic.line.width = DARK, Pt(1)
    x, y, w, hh = to_in(an["yard"])
    shape(s, MSO_SHAPE.OVAL, x - 0.05, y - 0.05, w + 0.1, hh + 0.1, fill=None, line=RED).line.width = Pt(2.5)
    note(s, 6.75, 1.05, 2.4, "Bulk gas yard（N2 × 4）", size=10)
    box(s, 6.65, 1.0 + h3 + 0.03, 3.6, 0.5, "空拍巡檢（10/10）：bulk gas yard 無施工、無 tank 切換 → 排除 gas supply 因素", size=9)
    _, h4 = put(s, img_dark_plot(), 10.4, 1.0, 2.6)
    box(s, 10.4, 1.0 + h4 + 0.03, 2.6, 0.5, "FDC viewer 截圖：TV_POS 於 14:30–14:41 超過 USL", size=9)
    # 有底色的表格：merged header、依數值上色、粗框線
    weeks = ["W41", "W42", "W43", "W44", "W45"]
    data = [("EX-05", 1.3, 1.4, 1.4, 1.5, 1.5), ("EX-06", 2.6, 2.9, 3.1, 3.3, 3.4), ("EX-07", 8.2, 1.2, 1.2, 1.3, 1.3), ("EX-08", 1.0, 1.0, 1.1, 1.1, 1.1)]
    t = table(s, [("Tool", "Leak rate (mTorr/10 min)", "", "", "", "")] + [("", *weeks)] + data, 0.35, 3.95, 6.6, 2.1, size=10)
    t.cell(0, 1).merge(t.cell(0, 5)); t.cell(0, 0).merge(t.cell(1, 0))
    for c in range(6):
        cell_style(t.cell(0, c), fill=DARK); cell_style(t.cell(1, c), fill=RGBColor(0x44, 0x54, 0x6A))
        for r_ in (0, 1):
            for p_ in t.cell(r_, c).text_frame.paragraphs:
                for run in p_.runs:
                    run.font.color.rgb = RGBColor(255, 255, 255)
    for r_, row in enumerate(data):
        cell_style(t.cell(r_ + 2, 0), fill=LIGHT)
        for c, v in enumerate(row[1:]):
            cell_style(t.cell(r_ + 2, c + 1), fill=RGBColor(0xFF, 0xC7, 0xCE) if v > 5 else amber if v >= 2.5 else green,
                       border=RED if v > 5 else None)
    box(s, 0.35, 6.1, 6.6, 0.4, "■ > 5（NG）　■ 2.5–5（watch）　■ < 2.5（OK）　EX-06 連續 5 週上升", size=9, color=GREY)
    # 有底色與框線的面板，上面放原生圖表
    shape(s, MSO_SHAPE.ROUNDED_RECTANGLE, 7.15, 3.9, 5.9, 2.65, fill=RGBColor(0xFF, 0xF8, 0xE1), line=yellow).line.width = Pt(2.5)
    cd = CategoryChartData()
    cd.categories = weeks
    for name, *vals in data[:3]:
        cd.add_series(name, vals)
    gf = s.shapes.add_chart(XL_CHART_TYPE.LINE_MARKERS, Inches(7.25), Inches(3.98), Inches(5.7), Inches(2.5), cd)
    gf.chart.has_title = True
    gf.chart.chart_title.text_frame.text = "Leak rate trend by tool"
    gf.chart.font.size = Pt(9)
    box(s, 0.35, 6.55, 12.6, 0.55,
        "• PFA 確認 gate oxide 完整，#07 rework 可行；EX-06 leak rate 3.4 持續上升，W47 PM 更換不再延後；EX-08（O-ring age 1 個月）作為 reference", size=11)
    fact(9, "SEM 剖面影像：trench bottom 有 residue；CD 48 nm；100kX，比例尺 200 nm", "image-only", "SEM")
    fact(9, "TEM 影像：層次為 Pt cap / Poly-Si / SiO2 2.1 nm / Si sub.；400kX，比例尺 5 nm", "image-only", "TEM")
    fact(9, "空拍影像：DJI_0042.JPG，2026/10/10 09:14，高度 80 m；紅圈標出 bulk gas yard 的四個 N2 tank", "image-only", "aerial photo")
    fact(9, "深色底的圖：TV_POS 在 14:30–14:41 超過 USL 70", "image-only", "plot")
    fact(9, "上色表格：EX-07 W41 的 8.2 為紅色（NG）並有紅色粗框；EX-06 由 2.6 升到 3.4 為黃色（watch）；EX-05、EX-08 為綠色", "table")
    fact(9, "表格的顏色圖例：> 5 為 NG、2.5–5 為 watch、< 2.5 為 OK", "text")
    fact(9, "原生圖表（放在有底色與框線的面板上）：EX-05、EX-06、EX-07 W41–W45 的 leak rate 趨勢", "chart")
    fact(9, "TEM 確認 gate oxide 完整，#07 rework 可行", "text")

    # 10 Action Items：原生表格＋甘特圖形＋縮寫表
    s = frame(prs, 10, "Action Items & Schedule")
    table(s, [("#", "Action", "Type", "Owner", "Due", "Status"),
              (1, "EX-07 CH-B lid O-ring 更換", "CA", "EQ", "10/09", "Done"),
              (2, "O-ring PM cycle 6 → 4 個月（PM checklist rev. D）", "PA", "EQ", "12/05", "Done"),
              (3, "FDC CH_PRESS UCL 85 → 80 mTorr（PLY-ET-03）", "PA", "PIE", "12/12", "On-going"),
              (4, "SPC 增加 wafer-level max chart 與 trend rule", "PA", "PIE / IT", "12/19", "On-going"),
              (5, "Fan-out：EX-05 / EX-06 leak check，EX-06 於 W47 更換", "PA", "EQ", "11/21", "Done"),
              (6, "LT-24107 #07 rework 後 CP 追蹤", "Follow-up", "YE", "12/26", "Open")],
          0.35, 1.05, 8.3, 2.9, size=10, widths=[0.35, 4.5, 0.85, 0.8, 0.7, 1.1])
    box(s, 8.9, 1.0, 4.1, 0.3, "Schedule（W45–W52）", size=11, bold=True)
    for i, w in enumerate(range(45, 53)):
        box(s, 8.9 + i * 0.51, 1.3, 0.5, 0.3, f"W{w}", size=8, color=GREY)
    for r, (a, b, c) in enumerate([(0, 0.4, GREY), (0, 4.2, GREY), (0, 5.2, BLUE), (1, 6.2, BLUE), (0, 2.4, GREY), (2, 7.6, RED)]):
        shape(s, MSO_SHAPE.RECTANGLE, 8.9 + a * 0.51, 1.68 + r * 0.38, (b - a) * 0.51, 0.24, fill=c, line=c)
        box(s, 8.55, 1.6 + r * 0.38, 0.4, 0.3, f"#{r + 1}", size=8, color=GREY)
    box(s, 0.35, 4.2, 8.3, 1.3,
        "• #3、#4 需 PIE / IT 協調 SPC chart 設定，預計 W50 完成 UAT\n"
        "• #6 LT-24107 rework 後 CP 預計 W52 出，若 yield < 93% 需開 MRB\n"
        "• 本案 8D-2026-0412 於 W45 結案，PA 追蹤至 2027 Q1", size=11)
    shape(s, MSO_SHAPE.RECTANGLE, 0.35, 5.7, 12.65, 1.3, fill=RGBColor(0xF4, 0xF5, 0xF7), line=GREY)
    box(s, 0.45, 5.72, 12.4, 1.3,
        "Abbreviation\n"
        "FDC fault detection & classification ｜ SPC statistical process control ｜ MES manufacturing execution system ｜ EAP equipment automation program ｜ PM preventive maintenance\n"
        "TV throttle valve ｜ TMP turbo molecular pump ｜ ESC electrostatic chuck ｜ EPD end-point detection ｜ ME / OE / BT main etch / over etch / break-through ｜ ER etch rate\n"
        "CP chip probing ｜ MTBC mean time between cleans ｜ MRB material review board ｜ UAT user acceptance test ｜ YE yield enhancement ｜ PIE process integration engineering", size=9, color=DARK)
    fact(10, "Action 2：O-ring PM cycle 6 → 4 個月（PM checklist rev. D），EQ，12/05，Done", "table")
    fact(10, "Action 3：FDC CH_PRESS UCL 85 → 80 mTorr，PIE，12/12，On-going", "table")
    fact(10, "Action 6：LT-24107 #07 rework 後 CP 追蹤，YE，12/26，Open；yield < 93% 需開 MRB", "table")
    fact(10, "甘特圖：#6 排在 W47–W52", "shape")
    fact(10, "縮寫表：FDC、SPC、MES、EAP、PM、TV、TMP、ESC、EPD、CP、MTBC、MRB 等的全名", "text")

    prs.save(OUT / "sample-02.pptx")
    (OUT / "sample-02.expected.json").write_text(
        json.dumps({"file": "sample-02.pptx", "slides": len(prs.slides), "facts": FACTS}, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    build()
    p = Presentation(OUT / "sample-02.pptx")
    pics = sum(sh.shape_type == 13 for sl in p.slides for sh in sl.shapes)
    assert len(p.slides) == 10 and pics == 19, (len(p.slides), pics)
    assert sum(sh.has_table for sl in p.slides for sh in sl.shapes) == 5
    assert sum(sh.has_chart for sl in p.slides for sh in sl.shapes) == 2
    carriers = {f.get("carrier") for f in FACTS} - {None}
    assert len(carriers) >= 15, carriers
    assert sum(sh.shape_type == 6 for sl in p.slides for sh in sl.shapes) == 1  # 6 = GROUP
    assert open(OUT / "sample-02.pptx", "rb").read()[:2] == b"PK"
    import zipfile
    xml = "".join(zipfile.ZipFile(OUT / "sample-02.pptx").read(n).decode() for n in zipfile.ZipFile(OUT / "sample-02.pptx").namelist() if n.startswith("ppt/slides/slide"))
    assert xml.count("<a:alpha") == 5, xml.count("<a:alpha")  # 半透明區塊
    print(f"ok: {len(p.slides)} slides, {pics} pictures, {len(FACTS)} facts, carriers={sorted(carriers)}")
