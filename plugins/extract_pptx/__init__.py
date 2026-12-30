"""Extract 解析（B3）：只讀 pptx 的原生結構，不呼叫 model [D118, D120]。

以讀者在放映時看到的畫面為準 [D128]：
- 看不到的不產出 node，只留一筆 info：畫布外、標為隱藏、被上層不透明的矩形或圖片完全蓋住。
- 圖片存的是讀者看到的樣子：套用裁切、旋轉、翻轉，超出畫布與被蓋住的部分去掉。
- 看得到但不在投影片圖形清單裡的也要讀：版面配置與母片上的圖形、背景圖、以圖片填滿的圖形。
- 範本內容（母片、版面配置、頁尾／日期／頁碼版位）標 `template`，一份簡報只記一筆，support 列出看得到它的每一頁 [D154]。
- 隱藏的投影片與備忘稿照常擷取，標為 retained [D129]。

輸出共用 type（text、table、chart、picture、container）與階段內部的 pptx/connector、pptx/shape [D130]。
表格有三種來源，都成為 core/node.table [D140]：原生表格與嵌入的活頁簿在這裡讀出；貼圖的表格由圖片描述（extract_figure）轉出。
儲存格的底色以頁面影像為準（有頁面影像時）：樣式與佈景主題帶來的顏色在檔案裡沒有色碼，畫面上才看得到。
位置只寫在 locator（投影片序號、範圍框、閱讀順序、anchor），payload 不含位置 [D135]。
anchor 是圖形在檔案裡的路徑，例如 `shape:17`、`group:5/shape:17`、`layout/shape:4`、`shape:9/cell:1,2`、`background`、`notes`。
儲存格圖片與連接線的讀法移植自原型 KE 的 blocks.py。
開檔前以 kmp.safety 檢查大小、加密、檔頭與 zip 的上限，不通過時以固定代碼拒收（design 4.9）。嵌入的活頁簿也先檢查 zip 的上限。
ppt（design 4.8）：檔頭是舊版 Office（CFB）時以 kmp.office 轉成 pptx 再照 pptx 處理，info converted_from_legacy。
檔頭是 zip 時直接讀。加密的檔在轉檔前拒收。EMF、WMF 圖片以 kmp.office 轉成 PNG。
圖形的顏色由檔案算出，不需要頁面影像 [D290]。標記解讀用它寫出燈號與方塊的底色（例如紅黃綠燈）。
"""
import colorsys
import io
import json
import math
import re
import zipfile
from collections import Counter

from PIL import Image, ImageChops, ImageDraw, ImageOps
from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml import parse_xml
from pptx.oxml.ns import qn

from kmp import office, safety, tables
from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult

IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp", "image/tiff"}
VECTOR_TYPES = {"image/x-emf": "emf", "image/emf": "emf", "image/x-wmf": "wmf", "image/wmf": "wmf"}
TITLES = {PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE, PP_PLACEHOLDER.VERTICAL_TITLE}
FOOTERS = {PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.DATE, PP_PLACEHOLDER.SLIDE_NUMBER}
LISTS = {PP_PLACEHOLDER.BODY, PP_PLACEHOLDER.OBJECT, PP_PLACEHOLDER.VERTICAL_BODY, PP_PLACEHOLDER.VERTICAL_OBJECT}
EDGE = 8  # 頁面影像上相鄰像素的明暗差超過這個值算是邊界
SCHEME = {"bg1": "FFFFFF", "lt1": "FFFFFF", "tx1": "000000", "dk1": "000000"}  # ponytail: 其餘佈景主題色不解析，塗成灰色
COVERED = 0.02  # 被蓋住的面積佔元素的比例低於這個值，當作只是相鄰


# ---- 幾何 ----

def _xfrm(el):
    found = el.xpath("./p:spPr/a:xfrm | ./p:grpSpPr/a:xfrm | ./p:xfrm")
    return found[0] if found else None


def _rot(el) -> float:
    xf = _xfrm(el)
    return int(xf.get("rot", 0)) / 60000 % 360 if xf is not None else 0.0


def _rotated(box, deg):
    """旋轉後的外接範圍框。"""
    if not deg:
        return box
    cx, cy, w, h, a = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, box[2] - box[0], box[3] - box[1], math.radians(deg)
    hw, hh = (abs(w * math.cos(a)) + abs(h * math.sin(a))) / 2, (abs(w * math.sin(a)) + abs(h * math.cos(a))) / 2
    return [cx - hw, cy - hh, cx + hw, cy + hh]


def _meet(a, b):
    box = [max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])]
    return box if box[0] <= box[2] and box[1] <= box[3] else None  # 線條的寬或高是 0，仍算相交


def _area(box) -> float:
    return (box[2] - box[0]) * (box[3] - box[1]) if box else 0.0


def _walk(shapes, prefix="", to_slide=lambda x, y: (x, y), hidden=False, flags=None):
    """走訪所有圖形（含群組內），產生（圖形, 未旋轉的投影片座標 [x0, y0, x1, y1], anchor, 是否隱藏）。

    群組內的座標是群組自己的座標系（chOff、chExt），要逐層換算回投影片。群組被隱藏時成員也隱藏。
    """
    for s in shapes:
        el = s._element
        off = hidden or el._nvXxPr.cNvPr.get("hidden") in ("1", "true")
        if el.tag == qn("p:grpSp"):
            xf, inner = _xfrm(el), to_slide
            if xf is not None and xf.chExt is not None and xf.chExt.cx and xf.chExt.cy:
                ox, oy, cx, cy = xf.off.x, xf.off.y, xf.chOff.x, xf.chOff.y
                sx, sy = xf.ext.cx / xf.chExt.cx, xf.ext.cy / xf.chExt.cy
                inner = lambda x, y, f=to_slide, a=(ox, oy, cx, cy, sx, sy): f(a[0] + (x - a[2]) * a[4], a[1] + (y - a[3]) * a[5])
            if _rot(el) and flags is not None:  # ponytail: 群組的旋轉不換算（少見），成員的位置照未旋轉處理
                flags.add("group_rotated")
            yield from _walk(s.shapes, f"{prefix}group:{s.shape_id}/", inner, off, flags)
        elif s.left is not None and s.width is not None:
            yield s, [*to_slide(s.left, s.top), *to_slide(s.left + s.width, s.top + s.height)], f"{prefix}shape:{s.shape_id}", off
        else:  # 位置繼承不到（少見）：當作整頁
            yield s, None, f"{prefix}shape:{s.shape_id}", off


# ---- 顏色與遮蓋 ----

def _hex(fill) -> str | None:
    """solidFill 的顏色（六碼十六進位）。有透明度時回傳 None。"""
    if fill is None or fill.find(f".//{qn('a:alpha')}") is not None:  # a:highlight 沒有對應的 oxml 類別，不能用 xpath 的前綴
        return None
    if (srgb := fill.find(qn("a:srgbClr"))) is not None:
        return srgb.get("val").upper()
    scheme = fill.find(qn("a:schemeClr"))
    return SCHEME.get(scheme.get("val"), "808080") if scheme is not None else None


def _palette(slide) -> dict:
    """{佈景主題色的名稱: 色碼}，依這一頁的母片。"""
    # ponytail: 不看單頁的 clrMapOvr。母片沒有佈景主題或色彩對應時（少見）不知道主題色
    try:
        master = slide.slide_layout.slide_master
        scheme = parse_xml(master.part.part_related_by(RT.THEME).blob).find(f".//{qn('a:clrScheme')}")
        base = {c.tag.rsplit("}", 1)[-1]: (c[0].get("lastClr") or c[0].get("val")).upper() for c in scheme if len(c)}
        return base | {k: base[v] for k, v in master._element.find(qn("p:clrMap")).attrib.items() if v in base}
    except (KeyError, AttributeError, TypeError):
        return {}


def _paint(el, palette: dict) -> dict:
    """沒有文字的圖形或文字方塊自己的顏色：fill（填滿）、translucent（填滿是半透明的）、turn（旋轉的度數）。
    佈景主題色由檔案算出，畫面影像不參與：圖形常用佈景主題色，沒有它就看不出燈號的顏色 [D290]。"""
    out, solid, style = {}, el.spPr.find(qn("a:solidFill")), el.find(qn("p:style"))
    if solid is None and style is not None and not any(el.spPr.find(qn(f"a:{t}")) is not None for t in ("noFill", "gradFill", "blipFill", "pattFill", "grpFill")):
        ref = style.find(qn("a:fillRef"))
        solid = ref if ref is not None and ref.get("idx") != "0" else None
    srgb, scheme = (solid.find(qn(f"a:{t}")) if solid is not None else None for t in ("srgbClr", "schemeClr"))
    hex_ = srgb.get("val").upper() if srgb is not None else palette.get(scheme.get("val")) if scheme is not None else None
    if hex_:
        rgb = [int(hex_[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        for mod in scheme if scheme is not None else ():  # ponytail: 只看亮度的調整。顏色只取色名，差一點沒有影響
            if (name := mod.tag.rsplit("}", 1)[-1]) in ("lumMod", "lumOff"):
                hue, light, sat = colorsys.rgb_to_hls(*rgb)
                v = int(mod.get("val")) / 100000
                rgb = colorsys.hls_to_rgb(hue, min(max(light * v if name == "lumMod" else light + v, 0), 1), sat)
        out["fill"] = tables.color("".join(f"{round(c * 255):02X}" for c in rgb))
        if solid.find(f".//{qn('a:alpha')}") is not None:
            out["translucent"] = True
    return out | ({"turn": round(_rot(el))} if round(_rot(el)) else {})


def _stand_out(items, palette: dict) -> dict:
    """{anchor: 顏色}：一組相同的方塊（同一種形狀、差不多高、三個以上）裡，底色和大多數不同的那幾個。[D290]
    每個方塊顏色都不同、單獨的橫幅、整組同色都是配色，不記。"""
    boxes = []
    for shape, box, anchor, _, template in items:
        el = shape._element
        if template or el.tag != qn("p:sp") or not shape.has_text_frame or not shape.text_frame.text.strip() or shape.is_placeholder:
            continue
        fill = _paint(el, palette).get("fill")
        if fill is None and el.find(f"{qn('p:nvSpPr')}/{qn('p:cNvSpPr')}").get("txBox") == "1":
            continue  # 沒有底色的文字方塊看不出是方塊
        geom = el.spPr.find(qn("a:prstGeom"))
        boxes.append((anchor, geom.get("prst") if geom is not None else None, box[3] - box[1], fill if fill and fill["name"] not in "黑白灰" else None))
    out = {}
    for anchor, geom, tall, fill in boxes:
        hues = [f["name"] if f else None for _, g, t, f in boxes if g == geom and abs(t - tall) <= tall / 4]
        if fill and len(hues) >= 3 and hues.count(fill["name"]) * 2 < len(hues) and max(Counter(hues).values()) * 2 > len(hues):
            out[anchor] = fill
    return out


def _has_alpha(blob: bytes) -> bool:
    try:
        im = Image.open(io.BytesIO(blob))
        return (im.mode in ("RGBA", "LA") or "transparency" in im.info) and im.convert("RGBA").getchannel("A").getextrema()[0] < 255
    except Exception:
        return True  # 讀不了的影像不當作遮蓋者


def _cover(shape, blob=None) -> tuple[str, str] | None:
    """這個圖形會不會遮住下層：（"rect" 或 "other", 顏色）。只認實心填滿且沒有透明度的圖形，與不透明的圖片。

    ponytail: 只看圖形自己明寫的填滿；由樣式或佈景主題給的填滿不算，寧可少判。之後可改為依實際輪廓判斷。
    """
    el = shape._element
    if el.tag == qn("p:pic"):
        return None if blob is None or _has_alpha(blob) else ("other" if _rot(el) else "rect", "808080")
    if el.tag != qn("p:sp") or (color := _hex(el.spPr.find(qn("a:solidFill")))) is None:
        return None
    geom = el.spPr.find(qn("a:prstGeom"))
    return ("rect" if geom is not None and geom.get("prst") == "rect" and not _rot(el) else "other", color)


# ---- 圖片 ----

def _to_png(blob: bytes, ext: str) -> bytes | None:
    """EMF、WMF 以 LibreOffice（kmp.office）轉成 PNG。轉不了時回傳 None。"""
    try:
        data = office.picture(blob, ext)
        Image.open(io.BytesIO(data)).verify()
        return data
    except Exception:
        return None


def _crop(blip_fill) -> list[float]:
    rect = blip_fill.find(qn("a:srcRect")) if blip_fill is not None else None
    return [max(int(rect.get(k, 0)), 0) / 100000 if rect is not None else 0.0 for k in ("l", "t", "r", "b")]


def _look(blob: bytes, media_type: str, crop, size, rot, flip, box, visible, covers) -> tuple[bytes, str]:
    """讀者看到的樣子：裁切 → 拉伸到頁面上的長寬比 → 翻轉 → 旋轉 → 塗掉被蓋住的區域 → 去掉畫布外的部分。

    box 是旋轉後的範圍框，visible 是它在畫布內的部分，covers 是 [(被蓋住的範圍, 顏色)]。什麼都不需要做時原樣回傳。
    """
    try:
        im = Image.open(io.BytesIO(blob))
        im.load()
    except Exception:
        return blob, media_type
    kept = (1 - crop[0] - crop[2]) * im.width, (1 - crop[1] - crop[3]) * im.height
    if min(*kept, *size) <= 0:
        return blob, media_type
    stretched = abs((kept[0] / kept[1]) / (size[0] / size[1]) - 1) > 0.05
    if not (any(crop) or stretched or rot or any(flip) or covers or visible != box):
        return blob, media_type
    im = im.convert("RGBA").crop((round(crop[0] * im.width), round(crop[1] * im.height),
                                  round((1 - crop[2]) * im.width), round((1 - crop[3]) * im.height)))
    if stretched:
        im = im.resize((im.width, max(1, round(im.width * size[1] / size[0]))))
    im = ImageOps.mirror(im) if flip[0] else im
    im = ImageOps.flip(im) if flip[1] else im
    im = im.rotate(-rot, expand=True) if rot else im  # pptx 的角度是順時針，PIL 是逆時針
    sx, sy = im.width / (box[2] - box[0]), im.height / (box[3] - box[1])
    to_px = lambda b: (round((b[0] - box[0]) * sx), round((b[1] - box[1]) * sy), round((b[2] - box[0]) * sx), round((b[3] - box[1]) * sy))
    draw = ImageDraw.Draw(im)
    for area, color in covers:
        draw.rectangle(to_px(area), fill=f"#{color}")
    im = im.crop(to_px(visible))
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue(), "image/png"


# ---- 文字 ----

def _style(rpr) -> dict:
    """文字區段自己明寫的格式。ponytail: 不解析從版位與佈景主題繼承來的樣式。"""
    if rpr is None:
        return {}
    st = {k: True for k, attr in (("bold", "b"), ("italic", "i")) if rpr.get(attr) in ("1", "true")}
    if rpr.get("u") not in (None, "none"):
        st["underline"] = True
    for key, tag in (("color", "a:solidFill"), ("highlight", "a:highlight")):
        if (hex_ := _hex(rpr.find(qn(tag)))) is not None:
            st[key] = hex_
    return st


def _segments(paragraphs):
    """段落 ->（文字, rPr）。段落之間與段落內的換行都是換行字元。"""
    for i, para in enumerate(paragraphs):
        if i:
            yield "\n", None
        for child in para._p:
            if child.tag in (qn("a:r"), qn("a:fld")):
                yield "".join(t.text or "" for t in child.findall(qn("a:t"))), child.find(qn("a:rPr"))
            elif child.tag == qn("a:br"):
                yield "\n", None


def _dominant(paragraphs) -> dict:
    """所在元素的主要樣式：字數最多的那一種。"""
    count = Counter()
    for text, rpr in _segments(paragraphs):
        if text.strip():
            count[tuple(sorted(_style(rpr).items()))] += len(text)
    return dict(count.most_common(1)[0][0]) if count else {}


def _marks(rpr, part, dominant: dict) -> dict:
    """有意義的格式 [D134]：上下標、刪除線一律記；粗體、斜體、底線、顏色、螢光標示只在與主要樣式不同時記。"""
    if rpr is None:
        return {}
    baseline, st, marks, extra = int(float((rpr.get("baseline") or "0").rstrip("%"))), _style(rpr), [], {}
    marks += ["sup"] if baseline > 0 else ["sub"] if baseline < 0 else []
    marks += ["strike"] if rpr.get("strike") not in (None, "noStrike") else []
    marks += [k for k in ("bold", "italic", "underline") if st.get(k) and not dominant.get(k)]
    for k in ("color", "highlight"):
        if st.get(k) and st[k] != dominant.get(k):
            marks.append(k)
            extra[k] = tables.color(st[k])
    link = rpr.find(qn("a:hlinkClick"))
    if link is not None and (rid := link.get(qn("r:id"))) and rid in part.rels and part.rels[rid].is_external:
        marks.append("link")
        extra["link"] = part.rels[rid].target_ref
    return {"marks": marks, **extra} if marks else {}


def _rich(paragraphs, part, dominant: dict) -> dict:
    """{"text", "spans"}。文字去掉頭尾空白，區段的位置跟著調整；相鄰且標記相同的區段合併。"""
    segments = [(text, _marks(rpr, part, dominant)) for text, rpr in _segments(paragraphs)]
    raw = "".join(t for t, _ in segments)
    text, pos, spans = raw.strip(), -(len(raw) - len(raw.lstrip())), []
    for seg, marks in segments:
        start, end = max(pos, 0), min(pos + len(seg), len(text))
        pos += len(seg)
        if not marks or end <= start:
            continue
        if spans and spans[-1]["end"] == start and {k: v for k, v in spans[-1].items() if k not in ("start", "end")} == marks:
            spans[-1]["end"] = end
        else:
            spans.append({"start": start, "end": end, **marks})
    return {"text": text} | ({"spans": spans} if spans else {})


def _role(shape, para, template: bool, low: bool) -> dict:
    if template:
        return {"role": "footer" if low else "header"}
    kind = shape.placeholder_format.type if shape.is_placeholder else None
    if kind in TITLES:
        return {"role": "title"}
    if kind == PP_PLACEHOLDER.SUBTITLE:
        return {"role": "heading", "level": 1}
    if kind in FOOTERS or kind == PP_PLACEHOLDER.HEADER:
        return {"role": "header" if kind == PP_PLACEHOLDER.HEADER else "footer"}
    ppr = para._p.pPr
    has = lambda *tags: ppr is not None and any(ppr.find(qn(t)) is not None for t in tags)
    if has("a:buChar", "a:buAutoNum", "a:buBlip") or (kind in LISTS and not has("a:buNone")):
        return {"role": "list_item", "level": para.level + 1}
    return {"role": "body"}


def _label(shape) -> str:
    return " ".join(shape.text_frame.text.split()) if shape.has_text_frame and shape.text_frame.text.strip() else shape.name


def _has_arrow(ln, end: str) -> bool:
    el = None if ln is None else ln.find(qn(f"a:{end}"))
    return el is not None and el.get("type", "none") != "none"


# ---- 表格與圖表 ----

def _edges(sizes, lo, hi):
    total, acc, out = sum(sizes) or 1, 0, [lo]
    for v in sizes:
        acc += v
        out.append(lo + (hi - lo) * acc / total)
    return out


def _table(shape, part) -> tuple[int, int, list[dict]]:
    """原生表格的（列數, 欄數, 儲存格）。合併區只在起點格出現。"""
    tbl = shape.table
    rows, cols, cells = len(tbl.rows), len(tbl.columns), []
    for r in range(rows):
        for c in range(cols):
            cell = tbl.cell(r, c)
            if cell.is_spanned:
                continue
            rs, cs = (cell.span_height, cell.span_width) if cell.is_merge_origin else (1, 1)
            paragraphs = cell.text_frame.paragraphs
            d = {"row": r, "col": c} | ({"rowspan": rs} if rs > 1 else {}) | ({"colspan": cs} if cs > 1 else {}) | _rich(paragraphs, part, _dominant(paragraphs))
            tcpr = cell._tc.find(qn("a:tcPr"))
            if tcpr is not None and (hex_ := _hex(tcpr.find(qn("a:solidFill")))) and tcpr.find(f"{qn('a:solidFill')}/{qn('a:srgbClr')}") is not None:
                d["fill"] = tables.color(hex_)  # 檔案裡明寫的色碼
            cells.append(d)
    return rows, cols, cells


def _sheet(blob: bytes) -> tuple[int, int, list[dict]] | None:
    """嵌入的活頁簿：與 _table 相同的結構。不是 xlsx 時回傳 None。

    只讀嵌入時顯示的範圍（活頁簿的 oleSize）；沒有記錄時讀使用中的工作表有內容的範圍。值取顯示的值，公式另存在 formula。
    顯示的值由 kmp.tables.display（show 加日期的 ISO 8601）依 number format 產生，和 core.extract.sheet 同一套規則（general-pipeline-formats design 7.3）。
    """
    try:
        from openpyxl import load_workbook
        from openpyxl.utils import range_boundaries
        safety.check_zip(blob)  # 不通過時和讀不出來一樣：不當成表格
        book = zipfile.ZipFile(io.BytesIO(blob)).read("xl/workbook.xml")
        shown, typed = load_workbook(io.BytesIO(blob), data_only=True).active, load_workbook(io.BytesIO(blob)).active
    except Exception:
        return None
    size = re.search(rb'<oleSize ref="([^"]+)"', book)
    c0, r0, c1, r1 = range_boundaries(size.group(1).decode() if size else shown.dimensions)
    rows, cols, cells, spans, skip = r1 - r0 + 1, c1 - c0 + 1, [], {}, set()
    for m in shown.merged_cells.ranges:
        spans[m.min_row, m.min_col] = (min(m.max_row, r1) - m.min_row + 1, min(m.max_col, c1) - m.min_col + 1)
        skip |= {(r, c) for r in range(m.min_row, m.max_row + 1) for c in range(m.min_col, m.max_col + 1)} - {(m.min_row, m.min_col)}
    for r in range(r0, r1 + 1):
        for c in range(c0, c1 + 1):
            if (r, c) in skip:
                continue
            cell, formula, (rs, cs) = shown.cell(r, c), typed.cell(r, c).value, spans.get((r, c), (1, 1))
            d = {"row": r - r0, "col": c - c0} | ({"rowspan": rs} if rs > 1 else {}) | ({"colspan": cs} if cs > 1 else {}) | {
                "text": tables.display(cell.value, cell.number_format, epoch1904=shown.parent.epoch.year == 1904)}
            if isinstance(formula, str) and formula.startswith("="):
                d["formula"] = formula
            # ponytail: 只認明寫的色碼；Excel 的佈景主題色與條件式格式不解析
            if cell.fill is not None and cell.fill.fill_type == "solid" and isinstance(cell.fill.fgColor.rgb, str):
                d["fill"] = tables.color(cell.fill.fgColor.rgb[-6:].upper())
            cells.append(d)
    return rows, cols, cells


# ---- 表格在頁面影像上的樣子 [D140] ----

def _lines(im, vertical: bool) -> list[float]:
    """影像上貫穿整個寬度（vertical 時為高度）的線的位置，單位是像素。"""
    gray = im.convert("L")
    step = ImageChops.difference(gray, ImageChops.offset(gray, *((1, 0) if vertical else (0, 1)))).point(lambda v: 255 if v > EDGE else 0)
    return tables.lines(step.resize((gray.width, 1) if vertical else (1, gray.height), Image.BOX).tobytes())


def _fit(shot, xs: list[float], ys: list[float]) -> tuple[list[float], list[float]]:
    """以頁面影像修正表格的格線位置（佔頁面的比例）。"""
    w, h = shot.size
    x0, x1, top = round(xs[0] * w), round(xs[-1] * w), max(round(ys[0] * h) - 4, 0)
    if x1 - x0 < 8 or top >= h - 8:
        return xs, ys
    ys = tables.snap([(v + top) / h for v in _lines(shot.crop((x0, top, x1, h)), False)], ys, 1.0)
    left, y0, y1 = max(x0 - 4, 0), round(ys[0] * h), round(ys[-1] * h)
    if y1 - y0 >= 8:
        xs = tables.snap([(v + left) / w for v in _lines(shot.crop((left, y0, min(x1 + 4, w), y1)), True)], xs, 1.0)
    return xs, ys


def _fills(shot, cells: list[dict], xs: list[float], ys: list[float], header_rows: int) -> None:
    """從頁面影像取每一格的主要顏色，只把有意義的寫進儲存格的 fill（規則見 kmp.tables.keep_fills）。檔案裡明寫色碼的格不動。"""
    w, h = shot.size
    seen = {}
    for d in cells:
        r1, c1 = d["row"] + d.get("rowspan", 1), d["col"] + d.get("colspan", 1)
        if d["row"] < header_rows or r1 >= len(ys) or c1 >= len(xs):
            continue
        x0, y0, x1, y1 = xs[d["col"]] * w, ys[d["row"]] * h, xs[c1] * w, ys[r1] * h
        crop = shot.crop((round(x0 + (x1 - x0) * 0.2), round(y0 + (y1 - y0) * 0.2), round(x1 - (x1 - x0) * 0.2), round(y1 - (y1 - y0) * 0.2)))
        if crop.width and crop.height:  # 取眾數：文字的筆畫不會把底色拉偏
            seen[d["row"], d["col"]] = "%02X%02X%02X" % max(crop.getcolors(crop.width * crop.height))[1]
    tables.keep_fills(seen, cells, header_rows)


def _chart(chart) -> dict:
    """種類、標題、座標軸、各數列的資料。散佈圖與泡泡圖的點是 (x, y)，其餘是 類別=數值。"""
    payload, axes = {}, {}
    try:
        payload["kind"] = chart.chart_type.name.lower()
    except Exception:
        pass
    if chart.has_title and chart.chart_title.has_text_frame and (title := chart.chart_title.text_frame.text.strip()):
        payload["title"] = title
    for key, attr in (("category", "category_axis"), ("value", "value_axis")):
        try:  # 圓餅圖等沒有座標軸
            axis = getattr(chart, attr)
            info = {"title": axis.axis_title.text_frame.text.strip()} if axis.has_title else {}
            if key == "value" and (fmt := axis.tick_labels.number_format) and fmt != "General":
                info["number_format"] = fmt
        except Exception:
            continue
        if info:
            axes[key] = info
    series = []
    for plot in chart.plots:
        cats = [str(c) for c in plot.categories]
        for s in plot.series:
            # ponytail: 依出現順序配對，不看 idx；資料點有缺漏時 x 與 y 可能錯位。
            pts = lambda tag: [float(v.text) for v in s._element.xpath(f"./c:{tag}//c:pt/c:v") if v.text]
            if xs := pts("xVal"):
                ys, sizes = pts("yVal"), pts("bubbleSize")
                points = [{"x": x, "y": y} | ({"size": sizes[i]} if i < len(sizes) else {}) for i, (x, y) in enumerate(zip(xs, ys))]
            else:
                points = [{"category": c, "y": v} for c, v in zip(cats, s.values)]
            series.append({"name": s.name, "points": points})
    payload |= ({"axes": axes} if axes else {}) | {"series": series}
    return payload | {"text": tables.chart_text(payload)}


# ---- 主流程 ----

def _layers(slide):
    """讀者在這張投影片上看到的圖形來源，由下層到上層：（anchor 的前綴, 圖形集合）。"""
    layout = slide.slide_layout
    show_layout = slide._element.get("showMasterSp") not in ("0", "false")
    show_master = show_layout and layout._element.get("showMasterSp") not in ("0", "false")
    return ([("master/", layout.slide_master.shapes)] if show_master else []) + ([("layout/", layout.shapes)] if show_layout else []) + [("", slide.shapes)]


def _background(slide):
    """背景圖：（所在的 part, blipFill, 範本的層）。投影片自己有背景時蓋過版面配置與母片的。"""
    for holder, layer in ((slide, None), (slide.slide_layout, "layout"), (slide.slide_layout.slide_master, "master")):
        bg = holder._element.find(f"{qn('p:cSld')}/{qn('p:bg')}")
        if bg is not None:
            fill = bg.find(f"{qn('p:bgPr')}/{qn('a:blipFill')}")
            return (holder.part, fill, layer) if fill is not None and fill.find(qn("a:blip")) is not None else None


def _unsupported(slide) -> set[str]:
    """本版不擷取、但必須讓人知道的內容。"""
    el, found = slide._element, set()
    if el.xpath(".//p:timing//p:cTn[@presetClass]"):
        found.add("unsupported_animation")
    if any(r.reltype.endswith("/comments") for r in slide.part.rels.values()):
        found.add("unsupported_comment")
    if el.xpath(".//*[local-name()='oMath']"):
        found.add("unsupported_equation")
    return found


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out, checks = [], []
    images = [n for n in inputs if n["type"].startswith("core/node.page_image")]  # 頁面轉圖沒有執行時是空的：底色只讀檔案裡明寫的
    for src in (n for n in inputs if n["type"].startswith("core/source")):
        shots = {n["lineage"]["locators"][0]["page"]: n for n in images if n["lineage"]["locators"][0]["source"] == src["id"]}
        # ponytail: 同一份 ppt 被轉三次（這裡一次，core.extract.render 轉 pptx 與 pdf 各一次）。上限是每份多約 10 秒。
        # 升級：轉出的 pptx 存成 asset，由 render 讀取（要改平台的 plugin 之間傳遞資料的方式）。
        data = office.legacy(ctx.blob.read(src["id"]), "ppt", "pptx",
                             note=lambda level, code, detail: checks.append(Check(level, code, src["id"], detail)))
        safety.check_office(data)
        try:
            prs = Presentation(io.BytesIO(data))
        except Exception:  # 函式庫的例外文字不進 check
            safety.reject("corrupt_file", "簡報打不開。請確認檔案完整，或以 PowerPoint 重新存檔後上傳。")
        w, h = prs.slide_width, prs.slide_height
        canvas = [0, 0, w, h]
        once = {}  # (type, payload) -> 範本內容的那一筆
        note = lambda level, code, page, n=0: checks.append(Check(level, code, src["id"], f"第 {page} 張投影片" + (f"：{n} 個" if n else "")))

        for page, slide in enumerate(prs.slides, 1):
            vis = ({"visibility": "retained", "retained_as": "hidden_container"} if slide._element.get("show") in ("0", "false")
                   else {"visibility": "visible"})
            drafts, excluded, flags = [], Counter(), _unsupported(slide)

            def add(type_, box, anchor, _at=None, **payload):
                """_at：locator 另外要帶的位置資訊（表格的格線、線條的兩端）。"""
                core = type_.startswith("core/")
                region = [round(v, 4) for v in (box[0] / w, box[1] / h, box[2] / w, box[3] / h)] if box else None
                locator = {"page": page, "kind": "slide"} | ({"region": region} if region else {}) | {"anchor": anchor} | (_at or {})
                if anchor.startswith(("master/", "layout/")):  # 範本內容標出定義處 [D154]
                    payload["template"] = anchor.split("/")[0]
                payload = {k: v for k, v in payload.items() if v is not None}
                drafts.append(Draft(type_, ({"origin": "native"} if core else {}) | vis | payload,
                                    [{"id": src["id"], "rev": src["version"]["rev"], "locator": locator}]))

            def blob_of(part, fill):
                rid = fill.find(qn("a:blip")).get(qn("r:embed")) if fill is not None and fill.find(qn("a:blip")) is not None else None
                return part.related_part(rid) if rid else None

            # 這張投影片上所有的圖形，由下層到上層
            items = []  # [圖形, 旋轉後的範圍框, anchor, 所在的 part, 是否來自範本]
            for prefix, shapes in _layers(slide):
                for shape, box, anchor, hidden in _walk(shapes, prefix, flags=flags):
                    if prefix and shape.is_placeholder:  # 範本上的版位只是預留位置，不會顯示
                        continue
                    box = _rotated(box or canvas, _rot(shape._element))
                    if hidden:
                        excluded["excluded_hidden"] += 1
                    elif not (seen := _meet(box, canvas)) or (_area(box) and not _area(seen)):  # 只碰到邊也算在外面
                        excluded["excluded_off_canvas"] += 1
                    else:
                        items.append([shape, box, anchor, shape.part, bool(prefix)])

            def image_of(item):
                shape, part = item[0], item[3]
                fill = shape._element.find(qn("p:blipFill")) if shape._element.tag == qn("p:pic") else None
                return blob_of(part, fill)
            covers = []  # (在 items 的位置, 範圍框, "rect" 或 "other", 顏色)
            for z, item in enumerate(items):
                image = image_of(item)
                if cover := _cover(item[0], image.blob if image is not None else None):
                    covers.append((z, _meet(item[1], canvas), *cover))

            def covered(z, box):
                """（完全被蓋住, 被矩形蓋住的 [(範圍, 顏色)], 被非矩形的圖形蓋到的 [範圍]）。"""
                seen, rects, vague = _meet(box, canvas), [], []
                for cz, cbox, kind, color in covers:
                    hit = _meet(seen, cbox) if cz > z else None
                    if not hit or _area(hit) < COVERED * _area(seen):
                        continue
                    if kind == "rect" and hit == seen:
                        return True, [], []
                    rects, vague = rects + ([(hit, color)] if kind == "rect" else []), vague + ([hit] if kind == "other" else [])
                return False, rects, vague

            def picture(part, image, fill, anchor, box, z, *, size=None, rot=0, flip=(False, False), **payload):
                """存讀者看到的樣子。box 是旋轉後的範圍框；size 是未旋轉的寬高。"""
                seen, (_, rects, vague) = _meet(box, canvas), covered(z, box)
                if payload.get("template") or anchor.startswith(("master/", "layout/")):
                    # ponytail: 範本圖片存範本上的樣子，不塗各頁疊在上面的內容，每頁的影像才相同而只記一筆 [D154]；
                    # 被投影片內容蓋住的部分因此會進系統。要嚴格時改為各頁不同的影像各記一筆。
                    rects, vague = [], []
                blob, media_type = image.blob, image.content_type  # 取封裝宣告的格式，不靠解碼影像來猜
                if media_type in VECTOR_TYPES and (png := _to_png(blob, VECTOR_TYPES[media_type])):
                    blob, media_type = png, "image/png"
                if media_type not in IMAGE_TYPES:  # 讀不到，須讓人知道
                    flags.add("unsupported_image")
                else:
                    blob, media_type = _look(blob, media_type, _crop(fill), size or (box[2] - box[0], box[3] - box[1]), rot, flip, box, seen, rects)
                if vague:
                    flags.add("partly_occluded")
                add("core/node.picture@0", seen, anchor, asset=ctx.blob.put(blob, media_type), media_type=media_type, **payload)

            title = slide.shapes.title.text_frame.text.strip() if slide.shapes.title is not None else ""
            add("core/node.container@0", None, "slide", kind="slide", title=title or None, name=slide.slide_layout.name or None,
                width=w, height=h)
            if bg := _background(slide):
                if covered(-1, canvas)[0]:
                    excluded["excluded_occluded"] += 1
                elif (image := blob_of(bg[0], bg[1])) is not None:
                    picture(bg[0], image, bg[1], "background", canvas, -1, name="background", template=bg[2])

            anchors = {item[0].shape_id: item[2] for item in items if not item[4]}
            labels = {item[2]: _label(item[0]) for item in items}
            shot = shots.get(page)
            shot = Image.open(io.BytesIO(ctx.blob.read(shot["payload"]["asset"]))).convert("RGB") if shot else None
            found = {}  # anchor -> (payload, 涵蓋關係, 表頭, 檔案裡的欄線, 檔案裡的列線, 畫面上的格線)
            for shape, box, anchor, part, _ in items:
                if getattr(shape, "has_table", False):
                    rows, cols, cells = _table(shape, part)
                    xs = _edges([c.width for c in shape.table.columns], box[0], box[2])
                    ys = _edges([r.height for r in shape.table.rows], box[1], box[3])
                    seen_xs, seen_ys = [x / w for x in xs], [y / h for y in ys]
                    if shot is not None and not _rot(shape._element):
                        seen_xs, seen_ys = _fit(shot, seen_xs, seen_ys)
                        _fills(shot, cells, seen_xs, seen_ys, tables.header_rows(rows, cells))
                    payload, grid = tables.finish(rows, cols, cells), tables.layout(cells)
                    head = lambda c, g=grid, n=payload["header_rows"]: tables.header(g, n, c)
                    lines = {"grid": {"xs": [round(v, 4) for v in seen_xs], "ys": [round(v, 4) for v in seen_ys]}}
                    found[anchor] = (payload, grid, head, xs, ys, lines)

            def cell_at(box):  # 圖片中心落在哪一格
                cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
                for payload, grid, head, xs, ys, _ in found.values():
                    if xs[0] <= cx < xs[-1] and ys[0] <= cy < ys[-1]:
                        r, c = max(i for i, y in enumerate(ys[:-1]) if y <= cy), max(i for i, x in enumerate(xs[:-1]) if x <= cx)
                        return {"row": r, "col": c, "source": "overlay", "row_header": grid.get((r, 0), {}).get("text", ""), "col_header": head(c)}

            palette = _palette(slide)
            boxed = _stand_out(items, palette)
            for z, (shape, box, anchor, part, template) in enumerate(items):
                el, seen = shape._element, _meet(box, canvas)
                gone, rects, vague = covered(z, box)
                if gone:
                    excluded["excluded_occluded"] += 1
                    continue
                xf = _xfrm(el)
                flip = (xf.get("flipH") in ("1", "true"), xf.get("flipV") in ("1", "true")) if xf is not None else (False, False)
                size = (shape.width, shape.height) if shape.width and shape.height else None  # ponytail: 群組縮放後長寬比不變才準確
                alt = el._nvXxPr.cNvPr.get("descr") or None

                if el.tag == qn("p:cxnSp"):
                    if template:
                        continue
                    ends = [el.find(f"{qn('p:nvCxnSpPr')}/{qn('p:cNvCxnSpPr')}/{qn(f'a:{t}')}") for t in ("stCxn", "endCxn")]
                    a, b = [anchors.get(int(e.get("id"))) if e is not None else None for e in ends]
                    ln = el.spPr.find(qn("a:ln"))
                    head_, tail = _has_arrow(ln, "headEnd"), _has_arrow(ln, "tailEnd")
                    if head_ and not tail:  # 箭頭畫在起點：方向反過來
                        a, b = b, a
                    # 線條的兩端：有箭頭時終點是箭頭所指的一端。ponytail: 不換算旋轉。
                    ends = [box[2] if flip[0] else box[0], box[3] if flip[1] else box[1], box[0] if flip[0] else box[2], box[1] if flip[1] else box[3]]
                    ends = ends[2:] + ends[:2] if head_ and not tail else ends
                    add("pptx/connector@0", seen, anchor, {"line": [round(v, 4) for v in (ends[0] / w, ends[1] / h, ends[2] / w, ends[3] / h)]},
                        **{"from": a, "to": b}, directed=head_ != tail, from_text=labels.get(a), to_text=labels.get(b))
                elif el.tag == qn("p:pic"):
                    image = blob_of(part, el.find(qn("p:blipFill")))
                    if image is None:  # 連結的外部圖片：檔案裡沒有影像
                        flags.add("unsupported_image")
                        add("core/node.picture@0", seen, anchor, name=shape.name, alt=alt)
                        continue
                    picture(part, image, el.find(qn("p:blipFill")), anchor, box, z, size=size, rot=_rot(el), flip=flip,
                            name=shape.name, alt=alt, cell=cell_at(box))
                elif getattr(shape, "has_table", False):
                    payload, grid, head, xs, ys, lines = found[anchor]
                    # 圖片疊在空的儲存格上是常見的排法，不算遮蓋；蓋到有文字的儲存格才記
                    cell_box = lambda r, c: [xs[c], ys[r], xs[c + 1], ys[r + 1]]
                    if any(d["text"] and (hit := _meet(cell_box(r, c), area)) and _area(hit) > COVERED * _area(cell_box(r, c))
                           for (r, c), d in grid.items() for area in [a for a, _ in rects] + vague):
                        flags.add("partly_occluded")
                    add("core/node.table@0", seen, anchor, lines, **payload)
                    for (r, c), d in sorted(grid.items()):  # 儲存格背景圖
                        if (d["row"], d["col"]) != (r, c):
                            continue
                        fill = shape.table.cell(r, c)._tc.find(f"{qn('a:tcPr')}/{qn('a:blipFill')}")
                        if (image := blob_of(part, fill)) is not None:
                            cell_box = [xs[c], ys[r], xs[c + d.get("colspan", 1)], ys[r + d.get("rowspan", 1)]]
                            if _meet(cell_box, canvas):
                                picture(part, image, fill, f"{anchor}/cell:{r},{c}", cell_box, z, name=f"cell-bg {r},{c}", cell={
                                    "row": r, "col": c, "source": "cell_background", "row_header": grid.get((r, 0), {}).get("text", ""), "col_header": head(c)})
                elif getattr(shape, "has_chart", False):
                    if rects or vague:
                        flags.add("partly_occluded")
                    if (payload := _chart(shape.chart))["text"]:
                        add("core/node.chart@0", seen, anchor, **payload)
                elif el.tag == qn("p:graphicFrame"):
                    uri = (el.xpath("./a:graphic/a:graphicData/@uri") or [""])[0]
                    try:  # 嵌入的活頁簿由程式直接讀出 [D140]；連結到外部檔案的物件沒有內容可讀
                        sheet = _sheet(shape.ole_format.blob) if "ole" in uri else None
                    except Exception:
                        sheet = None
                    if sheet:
                        add("core/node.table@0", seen, anchor, **tables.finish(*sheet))
                    else:  # SmartArt、其他嵌入物件：讀不到，須讓人知道
                        flags.add("unsupported_smartart" if "diagram" in uri else "unsupported_embedded" if "ole" in uri else "unsupported_graphic")
                else:
                    fill = el.spPr.find(qn("a:blipFill")) if el.tag == qn("p:sp") else None
                    filled = blob_of(part, fill)
                    if filled is not None:  # 以圖片填滿的圖形
                        picture(part, filled, fill, f"{anchor}/fill", box, z, size=size, rot=_rot(el), flip=flip, name=shape.name, alt=alt)
                    if shape.has_text_frame and shape.text_frame.text.strip():
                        if rects or vague:
                            flags.add("partly_occluded")
                        paragraphs = shape.text_frame.paragraphs
                        dominant, low = _dominant(paragraphs), (box[1] + box[3]) / 2 > h / 2
                        field = shape.is_placeholder and shape.placeholder_format.type in FOOTERS  # 投影片上的頁尾、日期、頁碼版位
                        color = {"fill": boxed[anchor]} if anchor in boxed else {}
                        for para in paragraphs:
                            if (rich := _rich([para], part, dominant))["text"]:
                                add("core/node.text@0", seen, anchor, **rich, **color, **_role(shape, para, template, low),
                                    **({"template": "placeholder"} if field and not template else {}))
                    elif filled is None and not shape.is_placeholder and not template:  # 沒有文字的圖形（框線、色塊、箭頭）
                        geom = el.spPr.find(qn("a:prstGeom")) if el.tag == qn("p:sp") else None
                        # covers：不透明的矩形蓋在別的元素上。它是遮蓋，不是標記（標記解讀不看它）
                        hides = any(cz == z and kind == "rect" for cz, _, kind, _ in covers) and any(
                            _area(_meet(box, low[1])) > COVERED * _area(low[1]) for low in items[:z])
                        add("pptx/shape@0", seen, anchor, name=shape.name, geometry=geom.get("prst") if geom is not None else "freeform",
                            covers=hides or None, **(_paint(el, palette) if el.tag == qn("p:sp") else {}))

            # 穩定的輸出順序：容器，再依位置由上到下、由左到右（同一個圖形的多筆維持原順序），最後是備忘稿
            first, rest = drafts[0], drafts[1:]
            rest.sort(key=lambda d: [round(v, 2) for v in d.support[0]["locator"]["region"][1::-1]])
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
                paragraphs, start = slide.notes_slide.notes_text_frame.paragraphs, len(drafts)
                for para in paragraphs:
                    if (rich := _rich([para], slide.notes_slide.part, _dominant(paragraphs)))["text"]:
                        add("core/node.text@0", None, "notes", **rich, role="note")
                for d in drafts[start:]:
                    d.payload.update(visibility="retained", retained_as="notes")
                rest += drafts[start:]
            for order, d in enumerate([first, *rest]):
                d.support[0]["locator"]["order"] = order
                if "template" not in d.payload:
                    out.append(d)
                elif (key := (d.type, json.dumps(d.payload, sort_keys=True))) in once:  # 範本內容只記一筆，support 列出每一頁 [D154]
                    once[key].support += d.support
                else:
                    out.append(once.setdefault(key, d))

            for code, n in sorted(excluded.items()):
                note("info", code, page, n)
            for code in sorted(flags):
                note("warning", code, page)
    return StageResult(outputs=out, checks=checks, dropped=[Dropped(n["id"], "只用來看表格在畫面上的樣子") for n in images])
