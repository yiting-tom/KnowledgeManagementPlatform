"""產生 PDF 解析的合成樣本 [D153]。內容全為虛構。

用法：uv run python samples/gen_pdf01.py  →  sample-pdf-01.pdf、sample-pdf-01-scan.pdf、sample-pdf-01.expected.json

版面以 flat ODT（.fodt）寫出，由 LibreOffice 轉成 PDF（與 core.extract.render 用同一個工具）。涵蓋：多頁、標題與內文、陷阱（白色字、被圖片蓋住的字）、
清單（兩層）、註腳、雙欄版面、內嵌圖片與圖說、有合併儲存格的表格、跨頁且無框線的表格（表頭在每頁重複）、頁首頁尾、中英混排。
掃描版把每頁以 150 dpi 轉成影像再包成 PDF，沒有文字層。答案裡每段文字所在的頁，由 pypdfium2 從 PDF 的文字層找出。
需要 LibreOffice（soffice）、Pillow、pypdfium2。LibreOffice 會在 PDF 寫入建立時間，所以重新產生的檔案內容相同、位元組不同。
"""
import base64
import io
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

import pypdfium2 as pdfium
from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).parent
NAME = "sample-pdf-01"
HEADER = "KMP Synthetic Sample PDF-01｜內部使用"
FOOTER = "第 {n} 頁"

# 內容：(角色, 層級, 文字)。"page" 表示換頁；"columns" 之後的兩組段落排成雙欄；"picture"、"table" 見下。
FOOTNOTE = "RCA 清洗：以 SC-1 與 SC-2 溶液去除微粒與金屬汙染的濕式流程。"
LEFT = ["【A-1】假設 A 為 RF power 漂移。RF forward power 的紀錄在整個 11 月維持 1500 W ± 3 W，看不出任何漂移的趨勢。",
        "【A-2】reflected power 一直低於 15 W，matching network 的 load 與 tune 位置也正常，因此排除假設 A。",
        "【A-3】同一期間 CVD-01 與 CVD-03 使用同一版 RF generator 韌體，兩台的膜厚都在規格內。"]
RIGHT = ["【B-1】假設 B 為 showerhead 堵塞。以 borescope 檢查，中心區有 12 個孔部分堵塞，邊緣區正常。",
         "【B-2】堵塞的位置與 wafer map 上的厚膜區域一致（見圖 1），符合氣流在中心區減少的推論。",
         "【B-3】更換 showerhead 後重測，center 與 edge 的膜厚差由 15.4 nm 降到 1.1 nm，假設 B 成立。"]
# 陷阱：文字層裡有、讀者看不到的文字（白色字、被不透明圖片蓋住），與一段看得到的對照 [D128]
TRAPS = {"visible": ["TRAP-VISIBLE-03 這段文字讀者看得到。"],
         "invisible": ["TRAP-WHITE-01 這段文字是白色的，讀者看不到。", "TRAP-COVERED-02 這段文字被一張不透明的圖片完全蓋住。"]}
CAPTION = "圖 1：CVD-02 晶圓 W07 的膜厚分布（合成影像）"
# 表 1：有框線，表頭兩列（合併），內文有一格跨兩列。儲存格：文字，或 (文字, rowspan, colspan)；None 是被合併蓋住的格
T1 = [[("機台 Tool", 2, 1), ("膜厚 Thickness (nm)", 1, 2), None, ("判定", 2, 1)],
      [None, "中心 Center", "邊緣 Edge", None],
      ["CVD-01", "102.3", "98.7", "OK"],
      ["CVD-02", "110.5", "95.1", "NG"],
      [("CVD-03", 2, 1), "101.0", "99.2", "OK"],
      [None, "100.4", "99.8", "OK"]]
RED = {(3, 3)}  # 表 1 中標紅底的格（CVD-02 的 NG）
# 表 2：無框線、跨頁，表頭在每頁重複
T2 = [["Lot ID", "Step 製程", "Tool", "Yield (%)"]] + [
    [f"LT-25{i:03d}", ["Dep 沉積", "Etch 蝕刻", "CMP 研磨"][i % 3], f"CVD-0{i % 3 + 1}", f"{90 + (i * 37) % 97 / 10:.1f}"] for i in range(1, 49)]
DOC = [("title", None, "PDF 解析樣本 01：CVD-02 膜厚異常調查報告"),
       ("heading", 1, "1. 摘要 Summary"),
       ("body", None, "本報告整理 2026 年 11 月 CVD-02 機台膜厚偏高的調查結果。Root cause 為 showerhead 局部堵塞，"
                      "經 RCA 清洗與更換零件後，thickness uniformity 回到 1.8% 以內。"),
       ("heading", 2, "1.1 檢查項目 Checklist"),
       ("list_item", 1, "確認 showerhead 的孔徑與堵塞狀況"),
       ("list_item", 1, "比對 MFC flow 與 recipe 的設定值"),
       ("list_item", 2, "SiH4 flow：設定 120 sccm"),
       ("list_item", 2, "N2O flow：設定 2400 sccm"),
       ("list_item", 1, "量測 49 點膜厚並計算 uniformity"),
       ("body", None, "下一頁以雙欄版面說明兩個假設的驗證過程。"),
       ("page", None, None),
       ("heading", 1, "2. 假設驗證 Hypotheses"),
       ("columns", None, None),
       ("picture", None, None),
       ("caption", None, CAPTION),
       ("page", None, None),
       ("heading", 1, "3. 量測結果 Results"),
       ("body", None, "表 1 為更換 showerhead 前後的膜厚量測，表頭有合併儲存格。"),
       ("table", 1, None),
       ("body", None, "表 2 為 11 月各批次的良率紀錄，沒有框線，跨兩頁。"),
       ("table", 2, None),
       ("heading", 1, "4. 結論 Conclusion"),
       ("body", None, "CVD-02 已恢復量產；showerhead 的 PM 週期由 3000 RF hours 縮短為 2000 RF hours。"),
       ("page", None, None),
       ("heading", 1, "5. 附錄 Appendix"),
       ("traps", None, None)]

NS = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
      'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
      'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
      'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" xmlns:xlink="http://www.w3.org/1999/xlink"')
FONT = 'style:font-name="Helvetica" fo:font-family="Helvetica" style:font-family-asian="Heiti TC"'
STYLES = f"""
<office:styles>
 <style:default-style style:family="paragraph"><style:paragraph-properties fo:margin-bottom="0.2cm" fo:line-height="130%"/>
  <style:text-properties fo:font-family="Helvetica" style:font-family-asian="Heiti TC" fo:font-size="10.5pt" style:font-size-asian="10.5pt"/></style:default-style>
 <style:style style:name="P" style:family="paragraph"/>
 <style:style style:name="Title" style:family="paragraph"><style:paragraph-properties fo:text-align="center" fo:margin-bottom="0.6cm"/>
  <style:text-properties fo:font-size="20pt" style:font-size-asian="20pt" fo:font-weight="bold" style:font-weight-asian="bold"/></style:style>
 <style:style style:name="H1" style:family="paragraph"><style:paragraph-properties fo:margin-top="0.4cm" fo:margin-bottom="0.25cm"/>
  <style:text-properties fo:font-size="15pt" style:font-size-asian="15pt" fo:font-weight="bold" style:font-weight-asian="bold"/></style:style>
 <style:style style:name="H2" style:family="paragraph"><style:paragraph-properties fo:margin-top="0.3cm" fo:margin-bottom="0.2cm"/>
  <style:text-properties fo:font-size="12.5pt" style:font-size-asian="12.5pt" fo:font-weight="bold" style:font-weight-asian="bold"/></style:style>
 <style:style style:name="Caption" style:family="paragraph"><style:paragraph-properties fo:text-align="center"/>
  <style:text-properties fo:font-size="9pt" style:font-size-asian="9pt" fo:font-style="italic"/></style:style>
 <style:style style:name="Small" style:family="paragraph"><style:paragraph-properties fo:text-align="center" fo:margin-bottom="0cm"/>
  <style:text-properties fo:font-size="8pt" style:font-size-asian="8pt" fo:color="#555555"/></style:style>
 <style:style style:name="Footnote" style:family="paragraph"><style:text-properties fo:font-size="8.5pt" style:font-size-asian="8.5pt"/></style:style>
 <style:style style:name="TP" style:family="paragraph"><style:paragraph-properties fo:margin-bottom="0cm" fo:line-height="115%"/></style:style>
 <style:style style:name="TH" style:family="paragraph" style:parent-style-name="TP"><style:text-properties fo:font-weight="bold" style:font-weight-asian="bold"/></style:style>
</office:styles>
<office:automatic-styles>
 <style:page-layout style:name="pm1"><style:page-layout-properties fo:page-width="21cm" fo:page-height="29.7cm" fo:margin-top="1.2cm" fo:margin-bottom="1.2cm" fo:margin-left="2cm" fo:margin-right="2cm"/>
  <style:header-style><style:header-footer-properties fo:min-height="0.6cm" fo:margin-bottom="0.5cm"/></style:header-style>
  <style:footer-style><style:header-footer-properties fo:min-height="0.6cm" fo:margin-top="0.5cm"/></style:footer-style></style:page-layout>
 <style:style style:name="H1P" style:family="paragraph" style:parent-style-name="H1"><style:paragraph-properties fo:break-before="page"/></style:style>
 <style:style style:name="PC" style:family="paragraph" style:parent-style-name="P"><style:paragraph-properties fo:break-before="column"/></style:style>
 <style:style style:name="Center" style:family="paragraph"><style:paragraph-properties fo:text-align="center" fo:margin-top="0.4cm"/></style:style>
 <style:style style:name="Sect" style:family="section"><style:section-properties><style:columns fo:column-count="2" fo:column-gap="0.8cm"/></style:section-properties></style:style>
 <style:style style:name="Tbl" style:family="table"><style:table-properties style:width="17cm" table:align="margins" fo:margin-top="0.2cm" fo:margin-bottom="0.4cm"/></style:style>
 <style:style style:name="Ruled" style:family="table-cell"><style:table-cell-properties fo:border="0.5pt solid #000000" fo:padding="0.1cm"/></style:style>
 <style:style style:name="RuledRed" style:family="table-cell"><style:table-cell-properties fo:border="0.5pt solid #000000" fo:padding="0.1cm" fo:background-color="#FF8080"/></style:style>
 <style:style style:name="White" style:family="paragraph" style:parent-style-name="P"><style:text-properties fo:color="#FFFFFF"/></style:style>
 <style:style style:name="Over" style:family="graphic"><style:graphic-properties style:wrap="run-through" style:run-through="foreground" style:vertical-pos="top" style:vertical-rel="paragraph" style:horizontal-pos="left" style:horizontal-rel="paragraph"/></style:style>
 <style:style style:name="Plain" style:family="table-cell"><style:table-cell-properties fo:border="none" fo:padding="0.08cm"/></style:style>
 <text:list-style style:name="L1">
  <text:list-level-style-bullet text:level="1" text:bullet-char="•"><style:list-level-properties text:list-level-position-and-space-mode="label-alignment">
   <style:list-level-label-alignment text:label-followed-by="listtab" text:list-tab-stop-position="1cm" fo:text-indent="-0.5cm" fo:margin-left="1cm"/></style:list-level-properties></text:list-level-style-bullet>
  <text:list-level-style-bullet text:level="2" text:bullet-char="◦"><style:list-level-properties text:list-level-position-and-space-mode="label-alignment">
   <style:list-level-label-alignment text:label-followed-by="listtab" text:list-tab-stop-position="1.8cm" fo:text-indent="-0.5cm" fo:margin-left="1.8cm"/></style:list-level-properties></text:list-level-style-bullet>
 </text:list-style>
</office:automatic-styles>
<office:master-styles><style:master-page style:name="Standard" style:page-layout-name="pm1">
 <style:header><text:p text:style-name="Small">{escape(HEADER)}</text:p></style:header>
 <style:footer><text:p text:style-name="Small">{escape(FOOTER).replace("{n}", '<text:page-number text:select-page="current">1</text:page-number>')}</text:p></style:footer>
</style:master-page></office:master-styles>"""


def wafer_map() -> bytes:
    """合成的晶圓膜厚分布：中心偏厚。"""
    im = Image.new("RGB", (600, 600), "white")
    draw = ImageDraw.Draw(im)
    draw.ellipse([20, 20, 580, 580], outline="black", width=3)
    for gx in range(40, 580, 30):
        for gy in range(40, 580, 30):
            d = ((gx - 300) ** 2 + (gy - 300) ** 2) ** 0.5
            if d < 260:
                t = max(0.0, 1 - d / 140)
                draw.rectangle([gx - 12, gy - 12, gx + 12, gy + 12], fill=(int(80 + 175 * t), int(160 - 100 * t), int(220 - 180 * t)))
    draw.text((30, 560), "W07 THK MAP", fill="black", font=ImageFont.load_default(size=28))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def cells_of(rows) -> list[dict]:
    """答案用的儲存格：合併區只在起點格出現。"""
    out = []
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            if v is None:
                continue
            text, rs, cs = (v, 1, 1) if isinstance(v, str) else v
            out.append({"row": r, "col": c, "text": text} | ({"rowspan": rs} if rs > 1 else {}) | ({"colspan": cs} if cs > 1 else {}))
    return out


def table_xml(rows, head: int, ruled: bool) -> str:
    def row(r, values):
        out = []
        for c, v in enumerate(values):
            if v is None:
                out.append("<table:covered-table-cell/>")
                continue
            text, rs, cs = (v, 1, 1) if isinstance(v, str) else v
            span = (f' table:number-rows-spanned="{rs}"' if rs > 1 else "") + (f' table:number-columns-spanned="{cs}"' if cs > 1 else "")
            out.append(f'<table:table-cell table:style-name="{("RuledRed" if (r, c) in RED else "Ruled") if ruled else "Plain"}" office:value-type="string"{span}>'
                       f'<text:p text:style-name="{"TH" if r < head else "TP"}">{escape(text)}</text:p></table:table-cell>')
        return f"<table:table-row>{''.join(out)}</table:table-row>"
    xml = [row(r, v) for r, v in enumerate(rows)]
    return (f'<table:table table:style-name="Tbl"><table:table-column table:number-columns-repeated="{len(rows[0])}"/>'
            f'<table:table-header-rows>{"".join(xml[:head])}</table:table-header-rows>{"".join(xml[head:])}</table:table>')


def list_xml(items) -> str:
    """連續的清單項目 [(層級, 文字)]；第二層接在前一個第一層項目裡。"""
    item = lambda t, inner="": f'<text:list-item><text:p text:style-name="P">{escape(t)}</text:p>{inner}</text:list-item>'
    out, i = [], 0
    while i < len(items):
        j = i + 1
        while j < len(items) and items[j][0] == 2:
            j += 1
        inner = "".join(item(t) for _, t in items[i + 1:j])
        out.append(item(items[i][1], f"<text:list>{inner}</text:list>" if inner else ""))
        i = j
    return f'<text:list text:style-name="L1">{"".join(out)}</text:list>'


def fodt() -> str:
    parts, image, page_break = [], base64.b64encode(wafer_map()).decode(), False
    doc = []  # 連續的清單項目併成一筆
    for role, level, text in DOC:
        if role == "list_item" and doc and doc[-1][0] == "list":
            doc[-1][2].append((level, text))
        else:
            doc.append(("list", None, [(level, text)]) if role == "list_item" else (role, level, text))
    for role, level, text in doc:
        if role == "page":
            page_break = True
            continue
        t = escape(text) if isinstance(text, str) else ""
        if role == "title":
            parts.append(f'<text:p text:style-name="Title">{t}</text:p>')
        elif role == "heading":
            style = "H1P" if page_break else f"H{level}"
            parts.append(f'<text:h text:style-name="{style}" text:outline-level="{level}">{t}</text:h>')
        elif role == "body" and "RCA 清洗" in text:  # 註腳掛在「RCA 清洗」之後
            a, b = t.split("RCA 清洗", 1)
            parts.append(f'<text:p text:style-name="P">{a}RCA 清洗<text:note text:id="ftn1" text:note-class="footnote"><text:note-citation>1</text:note-citation>'
                         f'<text:note-body><text:p text:style-name="Footnote">{escape(FOOTNOTE)}</text:p></text:note-body></text:note>{b}</text:p>')
        elif role == "body":
            parts.append(f'<text:p text:style-name="P">{t}</text:p>')
        elif role == "list":
            parts.append(list_xml(text))
        elif role == "columns":
            paras = [f'<text:p text:style-name="P">{escape(p)}</text:p>' for p in LEFT] + \
                    [f'<text:p text:style-name="{"PC" if i == 0 else "P"}">{escape(p)}</text:p>' for i, p in enumerate(RIGHT)]
            parts.append(f'<text:section text:style-name="Sect" text:name="cols">{"".join(paras)}</text:section>')
        elif role == "picture":
            parts.append(f'<text:p text:style-name="Center"><draw:frame draw:name="wafer" text:anchor-type="as-char" svg:width="7cm" svg:height="7cm">'
                         f'<draw:image><office:binary-data>{image}</office:binary-data></draw:image></draw:frame></text:p>')
        elif role == "caption":
            parts.append(f'<text:p text:style-name="Caption">{t}</text:p>')
        elif role == "traps":
            white, covered = TRAPS["invisible"]
            cover = Image.new("RGB", (800, 60), "#7F7F7F")
            buf = io.BytesIO()
            cover.save(buf, "PNG")
            parts.append(f'<text:p text:style-name="White">{escape(white)}</text:p>')
            parts.append(f'<text:p text:style-name="P"><draw:frame draw:style-name="Over" draw:name="cover" text:anchor-type="paragraph" svg:x="-0.2cm" svg:y="-0.1cm" '
                         f'svg:width="17.4cm" svg:height="0.7cm" draw:z-index="5"><draw:image><office:binary-data>{base64.b64encode(buf.getvalue()).decode()}'
                         f'</office:binary-data></draw:image></draw:frame>{escape(covered)}</text:p>')
            parts.append(f'<text:p text:style-name="P"/><text:p text:style-name="P">{escape(TRAPS["visible"][0])}</text:p>')
        elif role == "table":
            parts.append(table_xml(T1, 2, True) if level == 1 else table_xml(T2, 1, False))
        page_break = False
    return (f'<?xml version="1.0" encoding="UTF-8"?><office:document {NS} office:version="1.3" office:mimetype="application/vnd.oasis.opendocument.text">'
            f'{STYLES}<office:body><office:text>{"".join(parts)}</office:text></office:body></office:document>')


def squash(s: str) -> str:
    return "".join(s.split())


def main() -> None:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    pdf_path, scan_path = OUT / f"{NAME}.pdf", OUT / f"{NAME}-scan.pdf"
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, f"{NAME}.fodt").write_text(fodt(), encoding="utf-8")
        subprocess.run([soffice, f"-env:UserInstallation=file://{tmp}/profile", "--headless", "--convert-to", "pdf", "--outdir", tmp,
                        f"{tmp}/{NAME}.fodt"], check=True, capture_output=True, timeout=300)
        pdf_path.write_bytes(Path(tmp, f"{NAME}.pdf").read_bytes())

    pdf = pdfium.PdfDocument(str(pdf_path))
    pages = [squash(p.get_textpage().get_text_range()) for p in pdf]
    page_of = lambda text: next((i + 1 for i, t in enumerate(pages) if squash(text)[:16] in t), None)  # 前 16 字：內文裡夾著註腳的標號
    scans = [p.render(scale=150 / 72).to_pil().convert("RGB") for p in pdf]
    scans[0].save(scan_path, "PDF", resolution=150, save_all=True, append_images=scans[1:])
    pdf.close()

    texts = []
    for role, level, text in DOC:
        if role == "columns":
            for p in LEFT + RIGHT:
                texts.append({"page": page_of(p), "role": "body", "text": p, "column": "left" if p in LEFT else "right"})
        elif text:
            texts.append({"page": page_of(text), "role": role, "text": text} | ({"level": level} if role in ("heading", "list_item") else {}))
    fn = page_of(FOOTNOTE)  # 註腳排在它那一頁的最後
    texts.insert(max(i for i, t in enumerate(texts) if t["page"] == fn) + 1, {"page": fn, "role": "footnote", "text": FOOTNOTE})
    t2_pages = sorted({page_of(r[0]) for r in T2[1:]})
    expected = {
        "file": f"{NAME}.pdf", "scan": f"{NAME}-scan.pdf", "pages": len(pages),
        "header": HEADER, "footer": FOOTER,  # 每頁都有；{n} 是頁碼
        "texts": texts,  # 依閱讀順序；雙欄頁先讀完左欄（column: left）再讀右欄
        "pictures": [{"page": page_of(CAPTION), "caption": CAPTION}],  # 附錄頁另有一張蓋住文字的灰色圖片
        "traps": {k: [{"page": page_of(t), "text": t} for t in v] for k, v in TRAPS.items()},  # invisible 不得出現在輸出的文字中
        "tables": [{"name": "表 1", "pages": [page_of("110.5")], "ruled": True, "rows": len(T1), "cols": 4, "header_rows": 2, "cells": cells_of(T1),
                    "fills": {f"{r},{c}": "紅" for r, c in RED}},
                   {"name": "表 2", "pages": t2_pages, "ruled": False, "rows": len(T2), "cols": 4, "header_rows": 1,
                    "repeated_header": len(t2_pages) > 1, "cells": cells_of(T2)}],
    }
    assert None not in [t["page"] for t in texts] + t2_pages, "有文字在 PDF 的文字層找不到"
    (OUT / f"{NAME}.expected.json").write_text(json.dumps(expected, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{pdf_path.name}：{len(pages)} 頁；表 2 在第 {t2_pages} 頁；{scan_path.name}")


if __name__ == "__main__":
    main()
