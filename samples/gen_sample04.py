"""產生範本內容的樣本：母片與版面配置上每頁重複的內容 [D154]。內容全為虛構。

用法：python3 gen_sample04.py  →  sample-04.pptx、sample-04.expected.json
- 母片：標誌圖片（LOGO-41）、機密標示（CONF-42）、文件編號（DOCNO-43）、背景圖（BG-44）。
- 版面配置 A（Title Only）：裝飾色帶（沒有文字的矩形）、裝飾圖片（DECO-45）。版面配置 B（Title and Content）：部門標示文字（DEPT-46）。
- 投影片上的頁尾（FOOTER-47）、日期、頁碼版位：有的頁有填、有的沒有。
- 第 4 頁有自己的背景圖（SLIDEBG-48）；第 5 頁用白色矩形蓋住母片的標誌；第 6 頁設「隱藏背景圖形」（不顯示母片與版面配置的圖形）。
expected.json 的 template 列出每筆範本內容應出現在哪幾頁（只記一筆，support 指向這些頁）。
"""
import copy
import io
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.oxml import parse_xml
from pptx.oxml.ns import qn
from pptx.util import Inches

OUT = Path(__file__).parent
NS = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
TITLE_ONLY, TITLE_CONTENT = 5, 1  # 預設範本的版面配置
DATE = "2026-12-08"


def png(text: str, size=(400, 160), color="#DDE6F0") -> io.BytesIO:
    im = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(im)
    draw.rectangle([2, 2, size[0] - 3, size[1] - 3], outline="#333333", width=3)
    draw.text((20, size[1] // 2 - 20), text, fill="black", font=ImageFont.load_default(size=36))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    buf.seek(0)
    return buf


def sp(shape_id, name, x, y, cx, cy, body="", fill=None, tx=True) -> str:
    fill_xml = f'<a:solidFill><a:srgbClr val="{fill}"/></a:solidFill>' if fill else ""
    text = f'<p:txBody><a:bodyPr/><a:p><a:r><a:rPr lang="zh-TW" sz="1200"/><a:t>{body}</a:t></a:r></a:p></p:txBody>' if body else ""
    box = ' txBox="1"' if tx else ""
    return (f'<p:sp {NS}><p:nvSpPr><p:cNvPr id="{shape_id}" name="{name}"/><p:cNvSpPr{box}/><p:nvPr/></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="{Inches(x)}" y="{Inches(y)}"/><a:ext cx="{Inches(cx)}" cy="{Inches(cy)}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>{fill_xml}</p:spPr>{text}</p:sp>')


def pic(holder, shape_id, name, image, x, y, cx, cy) -> str:
    """母片與版面配置不能用 python-pptx 加圖形：直接寫進 spTree。"""
    _, rid = holder.part.get_or_add_image_part(image)
    return (f'<p:pic {NS}><p:nvPicPr><p:cNvPr id="{shape_id}" name="{name}"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr>'
            f'<p:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
            f'<p:spPr><a:xfrm><a:off x="{Inches(x)}" y="{Inches(y)}"/><a:ext cx="{Inches(cx)}" cy="{Inches(cy)}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>')


def background(holder, image):
    _, rid = holder.part.get_or_add_image_part(image)
    holder._element.cSld.insert(0, parse_xml(f'<p:bg {NS}><p:bgPr><a:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch>'
                                             f'</a:blipFill><a:effectLst/></p:bgPr></p:bg>'))


def field(slide, kind: str, text: str, shape_id: int):
    """把版面配置上的頁尾、日期、頁碼版位複製到投影片並填入內容（PowerPoint「頁首及頁尾」的做法）。"""
    src = next(s for s in slide.slide_layout.placeholders if s._element.find(f".//{qn('p:ph')}").get("type") == kind)
    el = copy.deepcopy(src._element)
    el._nvXxPr.cNvPr.set("id", str(shape_id))
    body = el.find(qn("p:txBody"))
    for p in body.findall(qn("a:p")):
        body.remove(p)
    run = (f'<a:fld {NS} id="{{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}}" type="slidenum"><a:rPr lang="en-US"/><a:t>{text}</a:t></a:fld>'
           if kind == "sldNum" else f'<a:r {NS}><a:rPr lang="zh-TW"/><a:t>{text}</a:t></a:r>')
    body.append(parse_xml(f'<a:p {NS}>{run}</a:p>'))
    slide.shapes._spTree.append(el)


def build() -> dict:
    prs = Presentation()
    master = prs.slide_master
    tree = master.shapes._spTree
    tree.append(parse_xml(pic(master, 9001, "Logo", png("LOGO-41", (300, 120), "#FFFFFF"), 8.6, 0.0, 0.7, 0.28)))
    tree.append(parse_xml(sp(9002, "Confidential", 5.4, 0.1, 3.0, 0.4, "機密等級：內部使用 CONF-42")))
    tree.append(parse_xml(sp(9003, "DocNo", 0.3, 7.05, 3.0, 0.4, "文件編號 KM-SYN-0043 DOCNO-43")))
    background(master, png("BG-44", (1000, 750), "#F4F4EA"))

    layout_a, layout_b = prs.slide_layouts[TITLE_ONLY], prs.slide_layouts[TITLE_CONTENT]
    layout_a.shapes._spTree.append(parse_xml(sp(9101, "Band", 0, 1.45, 10, 0.06, fill="1F4E79", tx=False)))  # 裝飾色帶
    layout_a.shapes._spTree.append(parse_xml(pic(layout_a, 9102, "Deco", png("DECO-45", (300, 120), "#E8F0E0"), 8.5, 6.4, 1.2, 0.48)))
    layout_b.shapes._spTree.append(parse_xml(sp(9201, "Dept", 6.4, 6.6, 3.4, 0.4, "部門：製程整合 DEPT-46")))

    # 每頁：（版面配置, 標題, 頁尾, 日期, 頁碼）
    pages = [(layout_a, "範本第一頁 SLIDE-01", True, True, True),
             (layout_a, "範本第二頁 SLIDE-02", True, False, True),
             (layout_b, "範本第三頁 SLIDE-03", False, False, False),
             (layout_b, "自有背景 SLIDE-04", True, False, False),
             (layout_a, "蓋住標誌 SLIDE-05", True, False, True),
             (layout_a, "隱藏背景圖形 SLIDE-06", False, False, True)]
    for n, (layout, title, footer, date, number) in enumerate(pages, 1):
        s = prs.slides.add_slide(layout)
        s.shapes.title.text = title
        if layout is layout_b:
            s.placeholders[1].text = f"內文 BODY-{n:02d}"
        else:
            s.shapes.add_textbox(Inches(1), Inches(3), Inches(6), Inches(0.6)).text_frame.text = f"內文 BODY-{n:02d}"
        for kind, on, text, sid in (("ftr", footer, "KMP 合成樣本 FOOTER-47", 801), ("dt", date, DATE, 802), ("sldNum", number, str(n), 803)):
            if on:
                field(s, kind, text, sid)
    background(prs.slides[3], png("SLIDEBG-48", (1000, 750), "#EAF4F4"))
    cover = prs.slides[4].shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(8.55), Inches(0), Inches(0.8), Inches(0.3))  # 蓋住母片的標誌
    cover.fill.solid()
    cover.fill.fore_color.rgb = RGBColor(255, 255, 255)
    cover.line.fill.background()
    prs.slides[5]._element.set("showMasterSp", "0")
    prs.save(OUT / "sample-04.pptx")

    # 範本內容的答案：每筆只記一次，pages 是它出現的頁
    template = [
        {"type": "picture", "template": "master", "name": "Logo", "pages": [1, 2, 3, 4]},
        {"type": "text", "template": "master", "text": "機密等級：內部使用 CONF-42", "role": "header", "pages": [1, 2, 3, 4, 5]},
        {"type": "text", "template": "master", "text": "文件編號 KM-SYN-0043 DOCNO-43", "role": "footer", "pages": [1, 2, 3, 4, 5]},
        # 範本圖片存範本上的樣子，不塗各頁疊在上面的內容：同一張背景只記一筆
        {"type": "picture", "template": "master", "name": "background", "pages": [1, 2, 3, 5, 6]},
        {"type": "picture", "template": "layout", "name": "Deco", "pages": [1, 2, 5]},
        {"type": "text", "template": "layout", "text": "部門：製程整合 DEPT-46", "role": "footer", "pages": [3, 4]},
        {"type": "text", "template": "placeholder", "text": "KMP 合成樣本 FOOTER-47", "role": "footer", "pages": [1, 2, 4, 5]},
        {"type": "text", "template": "placeholder", "text": DATE, "role": "footer", "pages": [1]},
        *({"type": "text", "template": "placeholder", "text": str(n), "role": "footer", "pages": [n]} for n in (1, 2, 5, 6)),
    ]
    return {"file": "sample-04.pptx", "slides": len(pages), "template": template,
            "not_template": [{"type": "picture", "name": "background", "pages": [4]}],  # 第 4 頁自己的背景圖
            "absent": ["Band"],  # 沒有文字的裝飾圖形不產出（範本上的框線、色塊）
            "checks": [["info", "excluded_occluded", 5]]}


if __name__ == "__main__":
    expected = build()
    (OUT / "sample-04.expected.json").write_text(json.dumps(expected, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("sample-04.pptx、sample-04.expected.json")
