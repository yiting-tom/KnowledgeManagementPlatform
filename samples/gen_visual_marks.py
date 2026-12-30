"""產生標記與顏色的考題 [D290]：marks2.pptx（有標記）與 decor2.pptx（只有裝飾），各附一份答案。內容全為虛構。

用法：uv run python samples/gen_visual_marks.py  →  samples/visual-marks/{marks2,decor2}.pptx 與 .truth.json
答案由這支程式決定，不看任何 plugin 或 model 的輸出。考題在改 plugin 之前寫好。終點是 core.densify.facts 的事實。答案的項目：
  see      {"id", "slide", "class", "all": [都要有的字], "any": [[至少一個], …]}：同一頁有一筆事實符合就算抓到
  pairs    {"id", "slide", "class", "pairs": {對象: [它的值的寫法]}}：每個對象各算一項。配到別人的值算錯的歸屬
  unmarked {頁: [沒有被標記的字]}：事實說它被標記就是錯
  uncolored {頁: [顏色]}：這一頁的這種顏色只是裝飾。事實寫出它就是錯
  plain    {頁: true}：這一頁沒有標記。事實出現標記的說法就是錯
  colorless {頁: true}：這一頁的顏色只是裝飾。事實寫出顏色就是錯
  text     {頁: [原本就讀得到的字]}：各版本都不得變少
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_THEME_COLOR
from pptx.enum.shapes import MSO_SHAPE as S
from pptx.oxml import parse_xml
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

from samples.gen_sample03 import NS, line, png, tick

OUT = Path(__file__).parent / "visual-marks"
RED, YEL, GRN, ORG, BLU, PUR, GRY, INK = (RGBColor.from_string(c) for c in ("C00000", "FFD500", "00B050", "F07000", "2E75B6", "7030A0", "8C8C8C", "303030"))
MARK = ["圈", "框", "底線", "箭頭", "標記", "強調", "標示", "指向", "標出"]
NEXT = ["→", "後", "接", "進入", "再", "送到", "前往", "流向", "至", "交給"]


class Deck:
    def __init__(self, name, width=13.333, title=(0.7, 0.35)):
        self.name, self.prs, self.width, self.at = name, Presentation(), width, title
        self.prs.slide_width, self.prs.slide_height = Inches(width), Inches(7.5)
        self.truth = {"see": [], "pairs": [], "unmarked": {}, "uncolored": {}, "plain": {}, "colorless": {}, "text": {}}

    def slide(self, title, text=()):
        self.s = self.prs.slides.add_slide(self.prs.slide_layouts[5])
        t = self.s.shapes.title
        t.left, t.top, t.width, t.height = Inches(self.at[0]), Inches(self.at[1]), Inches(self.width - 1.4), Inches(0.8)
        t.text = title
        t.text_frame.paragraphs[0].runs[0].font.size = Pt(26)
        self.n = str(len(self.prs.slides))
        self.truth["text"][self.n] = list(text)
        return self.s

    def put(self, text, x, y, w=4.0, h=0.45, size=16, fill=None, kind=None, color=None):
        sh = self.s.shapes.add_shape(kind, *map(Inches, (x, y, w, h))) if kind else self.s.shapes.add_textbox(*map(Inches, (x, y, w, h)))
        sh.text_frame.text = text
        for r in sh.text_frame.paragraphs[0].runs:
            r.font.size = Pt(size)
            if color or kind:
                r.font.color.rgb = color or (INK if fill in (None, YEL) else RGBColor(255, 255, 255))
        if kind:
            sh.fill.solid() if fill is not None else sh.fill.background()
            if fill is not None:
                sh.fill.fore_color.rgb = fill
            sh.line.color.rgb = GRY
        return sh

    def shape(self, kind, x, y, w, h, fill=None, edge=None, alpha=None, width=2.25):
        sh = self.s.shapes.add_shape(kind, *map(Inches, (x, y, w, h)))
        if fill is None:
            sh.fill.background()
        else:
            sh.fill.solid()
            if isinstance(fill, RGBColor):
                sh.fill.fore_color.rgb = fill
            else:
                sh.fill.fore_color.theme_color = fill
            if alpha:
                sh._element.spPr.find(qn("a:solidFill")).find(qn("a:srgbClr")).append(parse_xml(f'<a:alpha {NS} val="{alpha}"/>'))
        if edge is None:
            sh.line.fill.background()
        else:
            sh.line.color.rgb, sh.line.width = edge, Pt(width)
        return sh

    def table(self, rows, x, y, w, rh=0.5, size=14):
        t = self.s.shapes.add_table(len(rows), len(rows[0]), *map(Inches, (x, y, w, rh * len(rows)))).table
        for r, row in enumerate(rows):
            t.rows[r].height = Inches(rh)
            for c, v in enumerate(row):
                t.cell(r, c).text = v
                for run in t.cell(r, c).text_frame.paragraphs[0].runs:
                    run.font.size = Pt(size)
        return t

    def see(self, id_, cls, all_, *any_):
        self.truth["see"].append({"id": id_, "slide": int(self.n), "class": cls, "all": all_, "any": [list(a) for a in any_]})

    def pairs(self, id_, cls, pairs):
        self.truth["pairs"].append({"id": id_, "slide": int(self.n), "class": cls, "pairs": pairs})

    def save(self):
        OUT.mkdir(exist_ok=True)
        self.prs.save(OUT / f"{self.name}.pptx")
        (OUT / f"{self.name}.truth.json").write_text(json.dumps(self.truth, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def marks2():
    d = Deck("marks2")
    word = {RED: ["紅"], YEL: ["黃"], GRN: ["綠"], ORG: ["橙", "橘"]}

    # 1：文字上的標記。英文與數字，靠右的版面
    s = d.slide("冷藏車交班紀錄", ["溫度上限 7 度", "回程 18:30", "油量剩 40%"])
    d.put("車廂溫度上限 7 度，超過要回報", 6.2, 1.6, 6, size=18)
    d.shape(S.RECTANGLE, 6.2 + .1 + 4 * .25 - .04, 1.62, 2 * .25 + .62, .44, edge=BLU)
    d.put("回程 18:30 抵達碼頭，司機換班", 6.2, 2.9, 6, size=18)
    line(s, 6.2 + .1 + .6, 3.34, 6.2 + .1 + 1.3, 3.34, RED)
    d.put("油量剩 40%，明早補滿", 6.2, 4.2, 6, size=18)
    d.shape(S.OVAL, 1.0, 5.4, 3.9, .8, edge=RED)
    d.put("簽收單要留底", 1.7, 5.57, 2.4)
    d.see("frame-text", "框選（文字）", ["上限 7"], MARK)
    d.see("underline-text", "底線（文字）", ["18:30"], MARK)
    d.see("circle-box", "圈選（整段）", ["簽收單要留底"], MARK)
    d.truth["unmarked"][d.n] = ["40%"]

    # 2：方格橫排，另有表格裡的方格
    s = d.slide("露營裝備點收", ["帳篷", "睡袋", "爐具", "營燈"])
    for i, (t, hit) in enumerate((("帳篷", 0), ("睡袋", 1), ("爐具", 1), ("營燈", 0))):
        d.shape(S.RECTANGLE, .9 + 2.6 * i, 1.75, .28, .28, edge=INK, width=1.25)
        d.put(t, 1.25 + 2.6 * i, 1.66, 1.6)
        if hit:
            tick(s, .92 + 2.6 * i, 1.72)
    d.table([["品項", "是否受潮"], ["地墊", "□有□無"], ["天幕", "□有□無"]], .9, 3.2, 5, rh=.6, size=16)
    for x, y in ((3.4 + .1 + .22 + .22, 3.8), (3.4 + .1, 4.4)):  # 地墊勾「無」，天幕勾「有」
        d.put("✓", x - .1, y - .02, .45, size=18, color=RED)
    d.pairs("boxes", "方格勾選", {"帳篷": ["未勾", "沒有勾", "未完成"], "睡袋": ["已勾", "打勾", "勾選了", "已完成"], "爐具": ["已勾", "打勾", "勾選了", "已完成"], "營燈": ["未勾", "沒有勾", "未完成"]})
    d.see("cell-box-1", "方格勾選", ["地墊"], ["已勾選「無」", "勾選了「無」", "勾選為「無」", "為無", "為「無」", "沒有受潮", "未受潮", "無受潮", "勾選無", "是「無」"])
    d.see("cell-box-2", "方格勾選", ["天幕"], ["已勾選「有」", "勾選了「有」", "勾選為「有」", "為有", "為「有」", "有受潮", "已受潮", "勾選有", "是「有」"])

    # 3：圖例在上方橫排，燈號是表格第二欄的方塊
    d.slide("泳池水質檢查", ["兒童池", "練習池", "7.4", "7.9"])
    now = {"兒童池": GRN, "練習池": ORG, "跳水池": GRN, "暖身池": RED}
    for i, (c, t) in enumerate(((GRN, "可以開放"), (ORG, "加藥中"), (RED, "暫時關閉"))):
        d.shape(S.RECTANGLE, 6.0 + 2.2 * i, 1.42, .22, .22, c)
        d.put(t, 6.28 + 2.2 * i, 1.3, 1.7, size=14)
    d.table([["池別", "狀態", "酸鹼值"]] + [[k, "", v] for k, v in zip(now, ("7.4", "7.9", "7.3", "8.2"))], 2.0, 2.2, 9, rh=.7)
    for i, c in enumerate(now.values()):
        d.shape(S.RECTANGLE, 6.3, 3.1 + .7 * i, .3, .3, c)
    said = {GRN: ["綠", "可以開放"], ORG: ["橙", "橘", "加藥中"], RED: ["紅", "暫時關閉"]}
    d.pairs("legend-top", "燈號（有圖例）", {k: said[c] for k, c in now.items()})

    # 4：沒有圖例，圓點在文字的右邊。左邊的小方塊同色，只是項目符號
    d.slide("志工排班回覆", ["週六早班", "已回覆 6 人"])
    for i, (t, c, more) in enumerate((("週六早班", GRN, "已回覆 6 人"), ("週六晚班", RED, "已回覆 1 人"), ("週日早班", YEL, "已回覆 3 人"), ("週日晚班", GRN, "已回覆 5 人"))):
        d.shape(S.RECTANGLE, 1.0, 2.0 + .85 * i, .12, .12, BLU)
        d.put(t, 1.25, 1.83 + .85 * i, 1.25)
        d.shape(S.OVAL, 2.6, 1.92 + .85 * i, .26, .26, c)
        d.put(more, 6.5, 1.83 + .85 * i, 3)
    d.truth["uncolored"][d.n] = ["藍"]
    d.pairs("dot-right", "燈號（沒有圖例，在右邊）", {"週六早班": ["綠"], "週六晚班": ["紅"], "週日早班": ["黃"], "週日晚班": ["綠"]})

    # 5：沒有圖例，方形，在表格裡
    d.slide("教室借用設備", ["投影機", "擴音器", "二樓"])
    gear = {"投影機": RED, "擴音器": GRN, "白板": GRN, "冷氣機": YEL}
    d.table([["設備", "位置", "目前情形"]] + [[k, p, ""] for k, p in zip(gear, ("二樓", "三樓", "二樓", "五樓"))], .8, 1.7, 7.5, rh=.62)
    for i, c in enumerate(gear.values()):
        d.shape(S.RECTANGLE, 6.9, 1.7 + .62 * (i + 1) + .17, .28, .28, c)
    d.pairs("table-square", "燈號（沒有圖例，表格裡的方形）", {k: word[c] for k, c in gear.items()})

    # 6：沒有圖例，三角形在文字左邊，兩欄
    d.slide("社區修繕進度", ["電梯保養", "屋頂防水", "預算 12 萬元"])
    jobs = (("電梯保養", GRN), ("屋頂防水", RED), ("車道照明", YEL), ("水塔清洗", GRN), ("大門感應", RED), ("花圃整理", GRN))
    for i, (t, c) in enumerate(jobs):
        x, y = 1.2 + 5.5 * (i % 2), 1.9 + 1.0 * (i // 2)
        d.shape(S.ISOSCELES_TRIANGLE, x, y, .3, .27, c)
        d.put(t, x + .4, y - .1, 2.5)
    d.put("預算 12 萬元，由管理費支付", 1.2, 5.6, 6)
    d.pairs("triangle-left", "燈號（沒有圖例，三角形）", {t: word[c] for t, c in jobs})

    # 7：圖例在下方，燈號在文字左邊的清單，圖例用方形、清單用圓形
    d.slide("圖書盤點", ["文學類", "科學類", "盤點到 3 月底"])
    kinds = {"文學類": YEL, "科學類": GRN, "童書類": RED, "期刊類": YEL}
    for i, (t, c) in enumerate(kinds.items()):
        d.shape(S.OVAL, 3.0, 1.75 + .7 * i, .24, .24, c)
        d.put(t, 3.35, 1.63 + .7 * i, 2.5)
    d.put("盤點到 3 月底", 8.2, 2.4, 3)
    for i, (c, t) in enumerate(((GRN, "全部找到"), (YEL, "少於 10 本"), (RED, "還沒開始"))):
        d.shape(S.ROUNDED_RECTANGLE, 2.4 + 3.0 * i, 6.55, .3, .2, c)
        d.put(t, 2.75 + 3.0 * i, 6.42, 2, size=12)
    said = {GRN: ["綠", "全部找到"], YEL: ["黃", "少於 10 本"], RED: ["紅", "還沒開始"]}
    d.pairs("legend-bottom", "燈號（有圖例）", {k: said[c] for k, c in kinds.items()})

    # 8：由上往下的流程，有一個分支，箭頭沒有接上
    s = d.slide("退貨處理", ["收件", "開箱驗貨", "退款", "寄回原主"])
    at = {"收件": (2, 1.5), "開箱驗貨": (2, 3.0), "登錄入庫": (2, 4.5), "退款": (2, 6.0), "寄回原主": (7, 3.0)}
    for t, (x, y) in at.items():
        d.put(t, x, y, 2.4, .7, kind=S.RECTANGLE)
    line(s, 3.2, 2.26, 3.2, 2.94, GRY, arrow=True)
    d.shape(S.DOWN_ARROW, 3.0, 3.78, .4, .64, ORG)
    line(s, 3.2, 5.26, 3.2, 5.94, GRY, arrow=True)
    d.shape(S.RIGHT_ARROW, 4.55, 3.15, 2.3, .4, ORG)
    for a, b in (("收件", "開箱驗貨"), ("開箱驗貨", "登錄入庫"), ("登錄入庫", "退款"), ("開箱驗貨", "寄回原主")):
        d.see(f"flow-{a}-{b}", "流程（箭頭沒接上）", [a, b], NEXT)

    # 9：三張圖，圖說在上方。另有一段文字用箭頭指向其中一張
    s = d.slide("三種摺法", ["四角摺", "捲筒摺", "口袋摺"])
    for i, (t, code, c) in enumerate((("四角摺", "FOLD-SQ", "#E8E0F0"), ("捲筒摺", "FOLD-RL", "#E0F0E4"), ("口袋摺", "FOLD-PK", "#F5E6DC"))):
        d.put(t, 1.7 + 4.1 * i, 1.45, 1.8)
        s.shapes.add_picture(png(code, "", color=c), *map(Inches, (.7 + 4.1 * i, 1.95, 3.6, 1.35)))
    d.put("最省空間", 5.9, 5.0, 1.8)
    line(s, 6.6, 4.95, 6.6, 3.0, RED, arrow=True)
    d.pairs("caption-top", "圖說歸屬", {"四角摺": ["FOLD-SQ"], "捲筒摺": ["FOLD-RL"], "口袋摺": ["FOLD-PK"]})
    d.see("callout", "箭頭指向圖片", ["最省空間"], ["FOLD-RL", "捲筒摺"])

    # 10：儲存格底色有圖例，箭頭指向一格
    s = d.slide("各區發電量", ["北區", "南區", "310", "455"])
    t = d.table([["區域", "一月", "二月", "三月"], ["北區", "310", "298", "322"], ["中區", "401", "250", "388"], ["南區", "455", "467", "471"], ["東區", "120", "133", "141"]], 3.8, 2.2, 8.4, rh=.65)
    for r, c, col in ((2, 2, YEL), (3, 3, GRN)):
        t.cell(r, c).fill.solid()
        t.cell(r, c).fill.fore_color.rgb = col
    d.put("黃底：設備停機，數字偏低", 3.8, 1.35, 4)
    d.put("綠底：創新高", 8.6, 1.35, 3)
    line(s, 2.7, 5.2, 4.9, 5.12, RED, arrow=True)
    d.put("新設的機組", 1.0, 5.0, 1.7)
    d.see("fill-1", "底色（有圖例）", ["中區", "250"], ["停機", "偏低", "黃"])
    d.see("fill-2", "底色（有圖例）", ["南區", "471"], ["新高", "綠"])
    d.see("arrow-cell", "箭頭指向表格", ["東區"], ["箭頭", "指向", "標記", "指出", "新設"])

    # 11：文字顏色有圖例，色塊蓋在一段字上
    d.slide("社大選課", ["木工班", "攝影班", "報名費 600 元"])
    for i, (t, c) in enumerate((("木工班", None), ("攝影班", GRN), ("日語班", None), ("園藝班", GRN))):
        d.put(t, 1.0, 1.6 + .6 * i, 2, color=c or INK)
    d.put("綠字的班還有名額", 1.0, 4.3, 4)
    d.put("報名費 600 元，月底截止", 7.0, 1.6, 5, size=18)
    d.shape(S.RECTANGLE, 7.1 + 3 * .25, 1.64, .74, .4, YEL, alpha=45000)
    d.see("text-color-1", "文字顏色加圖例", ["攝影班"], ["名額"])
    d.see("text-color-2", "文字顏色加圖例", ["園藝班"], ["名額"])
    d.see("highlight", "色塊（文字）", ["600"], MARK + ["色塊", "螢光"])

    # 12：圖形的底色。上排有圖例，下排在下一頁沒有圖例
    d.slide("展覽佈置步驟", ["量場地", "釘展板", "掛作品", "調燈光"])
    for i, t in enumerate(("量場地", "釘展板", "掛作品", "調燈光")):
        d.put(t, .9 + 3.05 * i, 3.0, 2.2, .9, kind=S.ROUNDED_RECTANGLE, fill=ORG if t == "掛作品" else None)
    d.put("橘色是今天要做的", .9, 5.0, 4)
    d.see("box-legend", "圖形的底色（有圖例）", ["掛作品"], ["今天"])
    d.slide("會議室使用", ["松廳", "竹廳", "梅廳"])
    rooms = (("松廳", None), ("竹廳", RED), ("梅廳", None), ("蘭廳", None), ("菊廳", RED), ("荷廳", None))
    for i, (t, c) in enumerate(rooms):
        d.put(t, 1.5 + 3.6 * (i % 3), 2.0 + 1.8 * (i // 3), 2.6, 1.1, kind=S.RECTANGLE, fill=c)
    d.see("box-plain-1", "圖形的底色（沒有圖例）", ["竹廳"], ["紅"])
    d.see("box-plain-2", "圖形的底色（沒有圖例）", ["菊廳"], ["紅"])

    # 14：圖片的一部分被框起來
    s = d.slide("插座位置", ["延長線接有框的那個插座"])
    s.shapes.add_picture(png("PLUG-LEFT", "PLUG-RIGHT", size=(1200, 400), color="#EEF2E2"), *map(Inches, (2, 1.7, 9, 3)))
    d.shape(S.RECTANGLE, 2.15, 2.75, 3.1, .95, edge=RED)
    d.put("延長線接有框的那個插座", 2, 5.3, 5)
    d.see("frame-picture", "框選（圖片的一部分）", ["PLUG-LEFT"], [m for m in MARK if m != "框"] + ["框起", "框選", "被框", "延長線"])

    # 15：燈號用佈景主題色，沒有圖例
    d.slide("攤位整備", ["飲料攤", "小吃攤", "遊戲攤"])
    booths = (("飲料攤", MSO_THEME_COLOR.ACCENT_3, ["綠"]), ("小吃攤", MSO_THEME_COLOR.ACCENT_2, ["紅"]), ("遊戲攤", MSO_THEME_COLOR.ACCENT_3, ["綠"]))
    for i, (t, c, _) in enumerate(booths):
        d.shape(S.OVAL, 7.0, 2.1 + 1.1 * i, .32, .32, c)
        d.put(t, 7.5, 2.03 + 1.1 * i, 2.5, size=18)
    d.pairs("theme-dot", "燈號（沒有圖例，主題色）", {t: v for t, _, v in booths})
    d.save()


def decor2():
    """裝飾很多的簡報，4:3。顏色輪流用、同色的項目符號、色條、編號圓，都沒有意思。"""
    d = Deck("decor2", width=10, title=(0.9, 0.6))
    pine, mint = RGBColor.from_string("1E5945"), RGBColor.from_string("CFE8DC")

    def page(title, text, colorless=True):
        s = d.slide(title, text)
        d.truth["plain"][d.n] = True
        if colorless:
            d.truth["colorless"][d.n] = True
        d.shape(S.RECTANGLE, 0, 0, 10, .3, pine)                      # 上方色條
        d.shape(S.RECTANGLE, 0, 7.25, 10, .25, mint)                  # 下方色條
        d.shape(S.PARALLELOGRAM, .35, .75, .4, .5, ORG)               # 標題左邊的斜塊
        return s
    page("讀書會簡介", ["每月第二個週四", "一次讀一本"])
    for i, (t, c) in enumerate((("每月第二個週四晚上", BLU), ("一次讀一本", GRN), ("輪流導讀", ORG), ("結束後一起吃點心", PUR))):  # 項目符號的顏色輪流用
        d.shape(S.OVAL, 1.0, 2.0 + .9 * i, .2, .2, c)
        d.put(t, 1.35, 1.87 + .9 * i, 5)
    page("四季活動", ["賞櫻", "游泳", "登山", "溫泉"])
    for i, (t, c) in enumerate((("春天賞櫻", GRN), ("夏天游泳", RED), ("秋天登山", ORG), ("冬天泡溫泉", BLU))):  # 每張卡片不同色
        d.put(t, .8 + 4.3 * (i % 2), 1.9 + 2.3 * (i // 2), 3.9, 1.7, size=20, kind=S.ROUNDED_RECTANGLE, fill=c)
    page("加入的步驟", ["填表", "繳年費 300 元"])
    for i, (t, c) in enumerate((("填表", RED), ("繳年費 300 元", YEL), ("領借書袋", BLU))):  # 編號圓
        d.put(str(i + 1), 1.0, 1.9 + 1.4 * i, .7, .7, size=18, kind=S.OVAL, fill=c)
        d.put(t, 2.0, 2.0 + 1.4 * i, 5, size=18)
    page("歷年人數", ["2022", "35", "48"])
    t = d.table([["年度", "人數", "聚會次數"], ["2021", "22", "9"], ["2022", "35", "11"], ["2023", "48", "12"], ["2024", "51", "12"]], 1, 1.9, 8, rh=.6)
    for r in (2, 4):
        for c in range(3):
            t.cell(r, c).fill.solid()
            t.cell(r, c).fill.fore_color.rgb = mint
    for i in range(4):  # 表格每一列左邊的小方塊，全部同色
        d.shape(S.RECTANGLE, .75, 1.9 + .6 * (i + 1) + .23, .14, .14, pine)
    page("分工", ["場地", "點心", "紀錄"])
    for i, (t, who, c) in enumerate((("場地", "由阿明負責", RED), ("點心", "由小芳負責", BLU), ("紀錄", "由老張負責", GRN))):  # 每段左邊的直條
        d.shape(S.RECTANGLE, 1.0, 1.9 + 1.5 * i, .1, 1.0, c)
        d.put(t, 1.3, 1.9 + 1.5 * i, 2, size=18)
        d.put(who, 1.3, 2.4 + 1.5 * i, 4, size=14)
    s = page("上次的合照", ["共 27 人到場"], colorless=False)            # 圖片的描述可能提到顏色，這一頁不查顏色
    d.shape(S.ROUNDED_RECTANGLE, 1.4, 1.75, 7.2, 2.95, edge=mint, width=6)
    s.shapes.add_picture(png("BOOK-CLUB", "", color="#E6E6E6"), *map(Inches, (1.6, 1.9, 6.8, 2.55)))
    d.put("共 27 人到場", 1.6, 4.9, 4)
    page("時間表", ["19:00", "開場", "散會"])
    line(d.s, 1.35, 2.0, 1.35, 6.2, GRY)
    for i, (t, w) in enumerate((("19:00", "開場"), ("19:20", "導讀"), ("20:10", "討論"), ("21:00", "散會"))):  # 時間軸的圓點，兩色輪流
        d.shape(S.OVAL, 1.22, 2.0 + 1.1 * i, .26, .26, pine if i % 2 else ORG)
        d.put(t, 1.8, 1.92 + 1.1 * i, 1.2)
        d.put(w, 3.2, 1.92 + 1.1 * i, 3)
    page("謝謝大家", ["下次見面是 5 月 9 日"])
    d.put("下次見面是 5 月 9 日", 1.2, 2.6, 7.6, 1.3, size=24, kind=S.RECTANGLE, fill=pine)   # 橫幅
    d.put("有問題請洽櫃台", 1.2, 4.4, 5)
    for i, c in enumerate((RED, YEL, GRN, BLU)):  # 一排彩色的點，旁邊沒有文字
        d.shape(S.DIAMOND, 4.2 + .4 * i, 6.3, .22, .22, c)
    d.save()


if __name__ == "__main__":
    marks2()
    decor2()
