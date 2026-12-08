"""表格截圖的合成樣本：表格周圍有表格以外的內容（導覽列、工具列、篩選列、標題、註腳、側欄、第二張表）[D149]。內容全為虛構。

用來量測表格辨識（OCR 服務的 /table）框出的範圍有沒有吃進表格外的內容。每張圖的答案寫在同名的 .json：
  {"file", "note", "size": [w, h], "tables": [{"bbox": [x0, y0, x1, y1]（0–1）, "rows": [[第 0 列是表頭, ...], ...]}]}
用法：python3 gen_table_shots.py  →  table-shots/*.png、*.json
"""
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from gen_sample import CJK_FONT

OUT = Path(__file__).parent / "table-shots"


def F(n):
    return ImageFont.truetype(CJK_FONT, n)


def table(d, x, y, rows, *, size=15, pad=14, row_h=34, grid="full", line="#BFBFBF", ink="#222222",
          head_fill=None, head_ink=None, zebra=None, bg=None, min_w=0):
    """在 (x, y) 畫一張表，欄寬依內容。grid：full（全框線）／hlines（只有列之間的橫線）／booktabs（表頭上下與表尾的粗線）／none。
    回傳表格的範圍（像素）。"""
    f = F(size)
    widths = [max(int(f.getlength(r[c])) for r in rows) + 2 * pad for c in range(len(rows[0]))]
    widths[-1] += max(0, min_w - sum(widths))
    xs = [x + sum(widths[:c]) for c in range(len(widths) + 1)]
    x1, y1 = xs[-1], y + row_h * len(rows)
    if bg:
        d.rectangle([x, y, x1, y1], fill=bg)
    for i, r in enumerate(rows):
        top = y + i * row_h
        fill = head_fill if i == 0 else (zebra if zebra and i % 2 == 0 else None)
        if fill:
            d.rectangle([x, top, x1, top + row_h], fill=fill)
        for c, text in enumerate(r):
            d.text((xs[c] + pad, top + (row_h - size) // 2 - 1), text, font=f, fill=head_ink if i == 0 and head_ink else ink)
        if grid == "full" or (grid == "hlines" and i > 0):
            d.line([x, top, x1, top], fill=line)
    if grid == "full":
        d.line([x, y1, x1, y1], fill=line)
        for v in xs:
            d.line([v, y, v, y1], fill=line)
    if grid == "hlines":
        d.line([x, y1, x1, y1], fill=line)
    if grid == "booktabs":
        for v, w in ((y, 2), (y + row_h, 1), (y1, 2)):
            d.line([x, v, x1, v], fill=line, width=w)
    return [x, y, x1, y1]


def canvas(w, h, bg="#FFFFFF"):
    im = Image.new("RGB", (w, h), bg)
    return im, ImageDraw.Draw(im)


def browser(d, w, url, title):
    """瀏覽器的分頁列與網址列。"""
    d.rectangle([0, 0, w, 70], fill="#DEE1E6")
    d.rounded_rectangle([12, 8, 260, 36], 8, fill="#FFFFFF")
    d.text((24, 13), title, font=F(14), fill="#333")
    d.rounded_rectangle([80, 42, w - 20, 64], 11, fill="#FFFFFF")
    d.text((96, 45), url, font=F(13), fill="#555")


def web_nav():
    """網頁：瀏覽器外框、深色導覽列、一行篩選條件，表只有列之間的細橫線，下方有連結列。（sample-02 第 2 頁的同類）"""
    im, d = canvas(1100, 600)
    browser(d, 1100, "https://mes.example.local/lot/hold?area=ETCH&shift=N", "MES Lot Hold – ETCH")
    d.rectangle([0, 70, 1100, 118], fill="#22405E")
    d.text((20, 82), "MES Lot Hold", font=F(21), fill="white")
    d.text((780, 88), "Area: ETCH   User: shift_lead   Logout", font=F(13), fill="#C9D4E5")
    d.text((20, 132), "Area: ETCH  |  Shift: N  |  Status: HOLD  |  Updated: 2026-11-03 02:10", font=F(15), fill="#222")
    rows = [["Lot", "Tool", "Step", "Hold code", "Owner", "Since"],
            ["LT-31102", "EX-04", "ME", "H-217", "PIE", "00:42"], ["LT-31107", "EX-04", "OE", "H-217", "PIE", "00:55"],
            ["LT-31120", "EX-09", "BT", "H-305", "EQ", "01:12"], ["LT-31131", "CVD-02", "DEP", "H-118", "YE", "01:40"],
            ["LT-31140", "EX-09", "ME", "H-305", "EQ", "01:58"]]
    t = table(d, 12, 168, rows, grid="hlines", line="#E0E0E0", head_fill="#E8EEF5", pad=22, row_h=38, min_w=1076)
    d.text((20, 420), "Total: 5 lots on hold / oldest 88 min", font=F(15), fill="#222")
    d.text((20, 456), "Export CSV   |   Release   |   Escalate", font=F(14), fill="#1F5FA8")
    return im, [(t, rows)], "瀏覽器外框＋深色導覽列＋篩選條件一行；只有橫線；下方有統計與連結"


def app_toolbar():
    """系統畫面：視窗標題列、工具列按鈕、搜尋框，全框線的表，最下方是狀態列。"""
    im, d = canvas(980, 520, "#F3F3F3")
    d.rectangle([0, 0, 980, 30], fill="#2B579A")
    d.text((12, 6), "Recipe Manager – PLY-ET", font=F(14), fill="white")
    for i, b in enumerate(["New", "Copy", "Compare", "Export", "Approve"]):
        d.rounded_rectangle([12 + i * 92, 40, 96 + i * 92, 68], 4, fill="#FFFFFF", outline="#C8C8C8")
        d.text((26 + i * 92, 45), b, font=F(14), fill="#222")
    d.rectangle([700, 40, 965, 68], fill="#FFFFFF", outline="#C8C8C8")
    d.text((710, 46), "Search recipe...", font=F(13), fill="#999")
    rows = [["Recipe", "Ver", "Chamber", "Status", "Editor", "Date"],
            ["PLY-ET-01", "v3", "A", "Active", "chen", "10/02"], ["PLY-ET-02", "v5", "A/B", "Active", "lin", "10/11"],
            ["PLY-ET-03", "v7", "B", "Review", "wang", "11/01"], ["PLY-ET-04", "v1", "C", "Draft", "chen", "11/02"]]
    t = table(d, 12, 84, rows, bg="#FFFFFF", head_fill="#DDE6F2", pad=20, min_w=956)
    d.rectangle([0, 490, 980, 520], fill="#E1E1E1")
    d.text((12, 496), "4 recipes   |   Connected: RMS-PROD   |   Ready", font=F(13), fill="#444")
    return im, [(t, rows)], "視窗標題列＋工具列按鈕＋搜尋框；全框線；下方狀態列"


def caption_note():
    """文件裡的表：上方是標題，下方是註腳；全框線。"""
    im, d = canvas(820, 420)
    d.text((24, 20), "表 3：各機台 PM 週期與上次 PM 日期", font=F(18), fill="#111")
    rows = [["機台", "PM 週期 (天)", "上次 PM", "下次 PM"],
            ["EX-04", "30", "10/05", "11/04"], ["EX-07", "30", "10/09", "11/08"], ["EX-09", "45", "09/22", "11/06"],
            ["CVD-02", "60", "09/30", "11/29"]]
    t = table(d, 24, 60, rows, head_fill="#F2F2F2", pad=24)
    d.text((24, 250), "註：PM 週期依 2026 年版保養規範；EX-09 因零件延遲改為 45 天。", font=F(14), fill="#555")
    d.text((24, 278), "資料來源：EQ 保養系統，擷取於 2026/11/03。", font=F(14), fill="#555")
    return im, [(t, rows)], "上方標題、下方兩行註腳；全框線"


def borderless():
    """無框線、無底色的表：只靠對齊。上方標題，下方說明。"""
    im, d = canvas(760, 400)
    d.text((20, 18), "W44 Yield by Product", font=F(19), fill="#111")
    d.text((20, 50), "Source: YMS daily report, 2026-11-02", font=F(13), fill="#666")
    rows = [["Product", "Lots", "Yield (%)", "Delta"],
            ["N5-A12", "38", "96.4", "+0.3"], ["N5-B07", "22", "94.1", "-1.2"], ["N7-C33", "41", "97.8", "+0.1"],
            ["N7-D02", "17", "92.6", "-2.4"]]
    t = table(d, 20, 86, rows, grid="none", pad=26, row_h=32)
    d.text((20, 270), "Lots with yield < 93% are reviewed in the Thursday meeting.", font=F(14), fill="#333")
    return im, [(t, rows)], "無框線無底色；上方標題與來源，下方一句說明"


def booktabs():
    """論文式的表：只有表頭上下與表尾的橫線；上方是圖說。"""
    im, d = canvas(800, 380)
    d.text((30, 20), "Table 2. Etch rate by chamber condition (nm/min)", font=F(16), fill="#111")
    rows = [["Condition", "Ch-A", "Ch-B", "Ch-C"],
            ["Baseline", "212", "208", "215"], ["After PM", "219", "214", "221"], ["Seasoned", "216", "211", "218"],
            ["Wet clean", "205", "201", "209"]]
    t = table(d, 30, 56, rows, grid="booktabs", line="#000000", pad=28, row_h=32)
    d.text((30, 230), "Values are the mean of 5 wafers; std < 2 nm/min.", font=F(13), fill="#444")
    return im, [(t, rows)], "只有表頭上下與表尾的橫線；上方圖說、下方說明"


def side_panel():
    """系統畫面：左側是選單，右側上方是頁面標題與頁籤，下面是表，再右邊是資訊卡。"""
    im, d = canvas(1180, 560)
    d.rectangle([0, 0, 200, 560], fill="#2F3542")
    for i, m in enumerate(["Dashboard", "Lots", "Tools", "Alarms", "Reports", "Settings"]):
        d.text((24, 30 + i * 40), m, font=F(15), fill="#FFFFFF" if m == "Alarms" else "#B8C0CC")
    d.text((224, 20), "Alarm History", font=F(22), fill="#111")
    for i, tab in enumerate(["Overview", "Alarms", "Trend", "Notes"]):
        d.text((224 + i * 110, 62), tab, font=F(14), fill="#1F5FA8" if tab == "Alarms" else "#555")
    d.line([224, 88, 880, 88], fill="#DDDDDD")
    rows = [["Time", "Tool", "Alarm", "Level", "Ack"],
            ["08:12", "EX-04", "ALM-1102", "Warn", "Y"], ["08:47", "EX-07", "ALM-2031", "Major", "Y"],
            ["09:05", "EX-07", "ALM-2032", "Major", "N"], ["09:31", "CVD-02", "ALM-0410", "Minor", "Y"],
            ["10:02", "EX-09", "ALM-1550", "Warn", "N"]]
    t = table(d, 224, 104, rows, grid="hlines", line="#E3E3E3", head_fill="#F5F7FA", pad=22, row_h=36, min_w=656)
    d.rounded_rectangle([905, 104, 1160, 330], 8, fill="#F7F9FC", outline="#D9DEE7")
    for i, s in enumerate(["Open alarms", "2", "Major today", "2", "MTTA", "14 min"]):
        d.text((925, 120 + i * 33), s, font=F(15 if i % 2 == 0 else 20), fill="#555" if i % 2 == 0 else "#111")
    return im, [(t, rows)], "左側選單、上方頁面標題與頁籤、右側資訊卡；只有橫線"


def two_tables():
    """一張圖兩張表，各有小標題；上下排。"""
    im, d = canvas(840, 620)
    d.text((20, 16), "A. Particle count (adders > 45 nm)", font=F(16), fill="#111")
    r1 = [["Tool", "Mon", "Tue", "Wed"], ["EX-04", "3", "5", "2"], ["EX-07", "18", "22", "6"], ["EX-09", "4", "3", "4"]]
    t1 = table(d, 20, 48, r1, head_fill="#EAF1E4", pad=26)
    d.text((20, 230), "超過 15 顆時由 EQ 安排 wet clean。", font=F(14), fill="#555")
    d.text((20, 290), "B. Wet clean schedule", font=F(16), fill="#111")
    r2 = [["Tool", "Date", "Owner", "Result"], ["EX-07", "11/05", "EQ-A", "Pass"], ["EX-04", "11/12", "EQ-B", "TBD"]]
    t2 = table(d, 20, 322, r2, head_fill="#E4ECF5", pad=26)
    return im, [(t1, r1), (t2, r2)], "兩張表上下排，各有小標題；第一張下方有一句說明"


def dark_theme():
    """深色主題的系統畫面：深色導覽列、篩選列（下拉選單），隔列變色的表，下方分頁。"""
    im, d = canvas(1060, 560, "#1E1E1E")
    d.rectangle([0, 0, 1060, 50], fill="#111111")
    d.text((20, 13), "SPC Monitor", font=F(19), fill="#E6E6E6")
    d.text((820, 17), "Fab: EX1   user: ye_eng", font=F(13), fill="#9AA0A6")
    for i, (k, v) in enumerate([("Chart", "CD-ME"), ("Tool", "EX-0*"), ("Range", "7 days")]):
        d.rounded_rectangle([20 + i * 200, 66, 200 + i * 200, 94], 4, outline="#5F6368")
        d.text((30 + i * 200, 71), f"{k}: {v}", font=F(14), fill="#E6E6E6")
        d.polygon([(178 + i * 200, 77), (190 + i * 200, 77), (184 + i * 200, 84)], fill="#9AA0A6")  # 下拉箭頭
    rows = [["Date", "Tool", "Mean (nm)", "Sigma", "Cpk", "Rule"],
            ["10/28", "EX-04", "32.1", "0.42", "1.58", "—"], ["10/29", "EX-07", "33.4", "0.71", "0.94", "WE-2"],
            ["10/30", "EX-07", "33.9", "0.66", "0.88", "WE-1"], ["10/31", "EX-09", "31.8", "0.39", "1.71", "—"],
            ["11/01", "EX-04", "32.0", "0.44", "1.52", "—"]]
    t = table(d, 20, 112, rows, grid="none", ink="#E6E6E6", head_fill="#333842", zebra="#2A2A2A", pad=26, row_h=38, min_w=1020)
    d.text((20, 360), "Rows per page: 20      ‹  1  2  3  ›", font=F(14), fill="#9AA0A6")
    return im, [(t, rows)], "深色主題；深色導覽列、篩選下拉；隔列變色無框線；下方分頁"


def filter_chips():
    """網頁：麵包屑、頁面標題、一排篩選標籤與搜尋框，全框線的表，下方分頁與匯出。"""
    im, d = canvas(1000, 540)
    d.text((20, 14), "Home  /  Quality  /  Excursion list", font=F(13), fill="#777")
    d.text((20, 40), "Excursion list", font=F(22), fill="#111")
    for i, c in enumerate(["Area: ETCH ×", "Severity: High ×", "Open only ×"]):
        d.rounded_rectangle([20 + i * 170, 84, 176 + i * 170, 110], 13, fill="#E8F0FE")
        d.text((34 + i * 170, 88), c, font=F(14), fill="#1A4B8F")
    d.rectangle([700, 84, 980, 110], outline="#BBBBBB")
    d.text((710, 89), "Search…", font=F(13), fill="#999")
    rows = [["ID", "Tool", "Issue", "Severity", "Owner", "Due"],
            ["EXC-0912", "EX-07", "CH pressure OOC", "High", "PIE", "11/08"],
            ["EXC-0915", "EX-09", "Particle adders", "High", "EQ", "11/10"],
            ["EXC-0921", "CVD-02", "Thickness drift", "High", "PIE", "11/15"]]
    t = table(d, 20, 128, rows, head_fill="#F1F3F4", pad=18, min_w=960)
    d.text((20, 290), "Showing 1–3 of 3        Export", font=F(14), fill="#555")
    return im, [(t, rows)], "麵包屑、頁面標題、篩選標籤列與搜尋框；全框線；下方分頁"


def plain():
    """對照組：只有表，四周留白。"""
    im, d = canvas(620, 260)
    rows = [["Step", "Gas", "Flow (sccm)", "Time (s)"], ["BT", "CF4", "50", "10"], ["ME", "HBr / Cl2", "120 / 80", "EPD"],
            ["OE", "HBr / O2", "150 / 6", "40"]]
    t = table(d, 30, 40, rows, head_fill="#DDEBF7", pad=24)
    return im, [(t, rows)], "對照組：只有一張全框線的表"


def kpi_cards():
    """儀表板：上方一排 KPI 卡片（數字與標籤，看起來像一列），下方是隔列變色的表。"""
    im, d = canvas(1000, 520, "#F7F8FA")
    for i, (k, v) in enumerate([("WIP", "1,284"), ("Hold", "37"), ("Moves", "8,912"), ("OEE", "81%")]):
        d.rounded_rectangle([20 + i * 240, 20, 240 + i * 240, 100], 8, fill="#FFFFFF", outline="#E1E4E8")
        d.text((36 + i * 240, 32), k, font=F(14), fill="#666")
        d.text((36 + i * 240, 56), v, font=F(26), fill="#111")
    rows = [["Area", "WIP", "Hold", "Moves", "OEE"], ["ETCH", "412", "12", "2,930", "84%"], ["CVD", "298", "9", "2,104", "79%"],
            ["PHOTO", "377", "11", "2,511", "82%"], ["CMP", "197", "5", "1,367", "77%"]]
    t = table(d, 20, 124, rows, grid="none", bg="#FFFFFF", head_fill="#EEF1F5", zebra="#F7F9FB", pad=30, row_h=36, min_w=960)
    return im, [(t, rows)], "上方一排 KPI 卡片；隔列變色無框線"


def two_level(ruled):
    """兩層表頭：第一層的「Pressure」「RF」各橫跨兩欄、「Tool」跨兩列。ruled：全框線；否則是論文式（分組標題下有短橫線）。
    答案裡合併格的文字在它涵蓋的每個位置都重複一次（與 table_images.score 的展開方式相同）。"""
    im, d = canvas(760, 360)
    d.text((24, 18), "Chamber check after PM" if ruled else "Table 4. Chamber check after PM", font=F(17), fill="#111")
    f, x, y, rh = F(15), 24, 56, 34
    widths = [110, 100, 100, 100, 100]
    xs = [x + sum(widths[:c]) for c in range(6)]
    body = [["EX-04", "61", "66", "780", "118"], ["EX-07", "63", "70", "800", "121"], ["EX-09", "60", "64", "790", "117"]]
    ink = "#222222"
    center = lambda text, l, r, top: d.text(((l + r - f.getlength(text)) / 2, top + (rh - 15) // 2 - 1), text, font=f, fill=ink)
    if ruled:
        d.rectangle([x, y, xs[-1], y + 2 * rh], fill="#DDEBF7")
    center("Tool", xs[0], xs[1], y + rh // 2)
    center("Pressure (mTorr)", xs[1], xs[3], y)
    center("RF (W)", xs[3], xs[5], y)
    for c, text in enumerate(["Min", "Max", "TCP", "Bias"], 1):
        center(text, xs[c], xs[c + 1], y + rh)
    for i, r in enumerate(body):
        for c, text in enumerate(r):
            center(text, xs[c], xs[c + 1], y + (i + 2) * rh)
    y1 = y + 5 * rh
    if ruled:
        for v in (y, y + 2 * rh, y + 3 * rh, y + 4 * rh, y1):
            d.line([x, v, xs[-1], v], fill="#808080")
        d.line([xs[1], y + rh, xs[-1], y + rh], fill="#808080")
        for c, v in enumerate(xs):
            d.line([v, y + (rh if c in (2, 4) else 0), v, y1], fill="#808080")
    else:
        for v, w in ((y, 2), (y + 2 * rh, 1), (y1, 2)):
            d.line([x, v, xs[-1], v], fill="#000000", width=w)
        for l, r in ((xs[1], xs[3]), (xs[3], xs[5])):
            d.line([l + 8, y + rh - 4, r - 8, y + rh - 4], fill="#000000")
    d.text((24, y1 + 16), "Spec: pressure 55–75 mTorr; TCP 760–820 W.", font=F(13), fill="#444")
    rows = [["Tool", "Pressure (mTorr)", "Pressure (mTorr)", "RF (W)", "RF (W)"], ["Tool", "Min", "Max", "TCP", "Bias"], *body]
    return im, [([x, y, xs[-1], y1], rows)], ("兩層表頭、全框線、表頭有底色" if ruled else "兩層表頭、論文式（分組標題下有短橫線）") + "；上方標題、下方說明"


def two_level_ruled():
    return two_level(True)


def two_level_lines():
    return two_level(False)


SHOTS = [web_nav, app_toolbar, caption_note, borderless, booktabs, side_panel, two_tables, dark_theme, filter_chips, plain, kpi_cards,
         two_level_ruled, two_level_lines]


def build():
    OUT.mkdir(exist_ok=True)
    for i, make in enumerate(SHOTS, 1):
        im, tables, note = make()
        name = f"{i:02d}-{make.__name__.replace('_', '-')}"
        w, h = im.size
        im.save(OUT / f"{name}.png")
        answer = {"file": f"{name}.png", "note": note, "size": [w, h],
                  "tables": [{"bbox": [round(b[0] / w, 4), round(b[1] / h, 4), round(b[2] / w, 4), round(b[3] / h, 4)], "rows": rows}
                             for b, rows in tables]}
        (OUT / f"{name}.json").write_text(json.dumps(answer, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(SHOTS)} 張 → {OUT}")


if __name__ == "__main__":
    build()
