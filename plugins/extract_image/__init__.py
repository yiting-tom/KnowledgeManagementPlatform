"""Extract 影像（design 4.4、4.5、6）：png、jpg、jpeg、webp、tif、tiff、svg 轉成共用層的 node，不呼叫 model。

- 一張影像一頁，多頁 TIFF 一個 frame 一頁。每頁輸出 container（kind: page，寬高是像素數）、page_image、picture。
  picture 帶 standalone: true，表示它是單獨上傳的影像檔，沒有周圍的文字。OCR、圖片分類、圖片描述、貼圖表格接手讀它。
- 輸入不可信：只開四種格式。像素數在開檔之後、解碼之前比對。TIFF 的 frame 數有上限。損壞與截斷的檔以固定代碼拒收。
- asset 一律是 8-bit RGB 的 PNG：套用 EXIF 方向，ICC 轉成 sRGB，16-bit、12-bit、浮點依實際的值域拉伸，透明依內容選底色。
  存檔時不帶 EXIF、XMP、ICC 與文字 chunk：位置等個人資訊不會留在輸出。
- 長擷圖（長邊超過短邊的 tile_aspect 倍）切成重疊的片，每片一筆 picture，片的寬度不縮小。整張另存一筆 page_image。
  page_image 也帶 standalone: true：它的內容已由 picture 涵蓋，OCR 與整頁解讀略過它。
- locator：page 是 frame 的序號。label 是給人看的位置：單張寫「影像」，多頁 TIFF 寫「第 N 個 frame」。
  片的 anchor 寫「tile:第幾片/共幾片 y:起-迄」（橫的長圖是 x），單位是正規化後影像的像素。

SVG（design 4.5、10.2）：
- 一頁。以 kmp.safety 的 pyexpat 防護解析，取出文字，清除危險的內容（clean），重新寫出不含 DOCTYPE 的 SVG，才交給轉圖工具。
  轉圖工具只看得到清除後的 SVG。text 元素各一筆 role: body 的文字，title、desc 是 caption。轉圖失敗時文字仍輸出。
- 清除：script、foreignObject、動畫元素、on* 屬性 → svg_script_removed。href 只留 # 開頭與 base64 的 PNG、JPEG、WebP，
  其他參照、XInclude、CSS 的 @import 與指向外部的 url() → svg_external_removed。CSS 有反斜線（跳脫可以藏住 url）時整段移除。
  其他 namespace 的元素（Illustrator 的私有資料等）不會被畫出，直接移除。
- <use> 展開後的元素數超過 svg_max_elements、巢狀超過 256 層、<use> 循環：不轉圖，svg_render_failed。
- 輸出大小只由 max_side 決定：轉圖前把根元素的 width、height 改成縮小後的像素數（保留 viewBox）。
- 轉圖：resvg_py。不能 import 時以 LibreOffice 轉 PDF，再以 pypdfium2 轉圖（svg_rendered_by_libreoffice）。都沒有時 svg_render_failed。
  resvg 預設會讀本機檔（絕對路徑與相對於工作目錄的路徑，研究時實測），不連線。清除規則移除了這些參照，
  另外把 resources_dir 指到一個空的暫時目錄。系統字型照常讀：關掉時轉出的影像沒有任何字。
- 轉出的點陣圖走和其他影像相同的路徑（kmp.images）。轉出全白或全透明時 svg_render_empty。
  文字在 resvg 畫不出來時（伺服器沒有中文字型）留 warning svg_font_missing。
"""
import base64
import io
import math
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from xml.sax.saxutils import escape

from PIL import Image

from kmp import office, safety
from kmp.images import fit, opaque, open_image, png, to_rgb  # 影像的正規化與 core.extract.sheet 共用
from kmp.plugin import Check, Draft, StageResult


SVG, XLINK, XINCLUDE = "http://www.w3.org/2000/svg", "http://www.w3.org/1999/xlink", "http://www.w3.org/2001/XInclude"
SCRIPT = {"script", "foreignObject", "handler", "animate", "set", "animateMotion", "animateTransform", "animateColor", "discard"}
SAFE_DATA = re.compile(r"data:image/(png|jpeg|webp);base64,", re.I)
URL = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.I | re.S)
UNITS = {"": 1, "px": 1, "pt": 4 / 3, "pc": 16, "in": 96, "cm": 96 / 2.54, "mm": 96 / 25.4, "em": 16, "ex": 8}
MAX_DEPTH = 256
RESVG_OPTIONS = {}  # 給 resvg_py.svg_to_bytes 的其他參數（測試以 skip_system_fonts 模擬沒有字型）
# SVG 沒有指定字型、或指定的字型沒有安裝時，resvg 用它的預設（Times New Roman、Arial）。Linux 伺服器通常沒有這兩個字型，
# 文字就整個不見（stage 9 在伺服器實測：裝了 CJK 字型也一樣）。預設畫不出來時，依序試下面的字型。
FALLBACK_FONTS = ["Noto Sans CJK TC", "Noto Sans TC", "Noto Sans CJK SC", "Source Han Sans TC", "Microsoft JhengHei", "PingFang TC", "Heiti TC",
                  "WenQuanYi Zen Hei", "Arial Unicode MS", "DejaVu Sans", "Liberation Sans"]
FAMILIES = ("font_family", "serif_family", "sans_serif_family", "cursive_family", "fantasy_family", "monospace_family")


def _resvg():
    """resvg_py 模組。不能 import、或 KMP_NO_TOOLS=1 時回傳 None（design 10.2 的退路只有這一個分支）。"""
    if os.environ.get("KMP_NO_TOOLS"):
        return None
    try:
        import resvg_py
        return resvg_py
    except ImportError:
        return None


def _local(tag: str) -> tuple[str, str]:
    return tuple(tag[1:].split("}", 1)) if tag.startswith("{") else ("", tag)


def _css(text: str, found: Counter) -> str:
    """移除 @import 與指向外部的 url()，保留 url(#id)。"""
    if "\\" in text:
        found["svg_external_removed"] += 1
        return ""
    text, n = re.subn(r"@import[^;]*;?", "", text, flags=re.I)
    found["svg_external_removed"] += n

    def url(m):
        if m.group(2).strip().startswith("#"):
            return m.group(0)
        found["svg_external_removed"] += 1
        return "none"
    return URL.sub(url, text)


def _href_ok(value: str, cfg: dict, found: Counter) -> bool:
    value = value.strip()
    if value.startswith("#"):
        return True
    if not SAFE_DATA.match(value):
        found["svg_external_removed"] += 1
        return False
    try:  # 內嵌的點陣圖也可能是 decompression bomb：解碼之前比對像素數
        w, h = Image.open(io.BytesIO(base64.b64decode(value.split(",", 1)[1]))).size
    except Exception:
        found["svg_external_removed"] += 1
        return False
    if w * h > cfg["max_pixels"]:
        found["image_too_large"] += 1
        return False
    return True


def clean(root: ET.Element, cfg: dict) -> Counter:
    """清除危險的內容（design 4.5 的情況表），直接改寫 root。回傳各代碼的數量。重新寫出的 SVG 見 _write。"""
    if root.tag != f"{{{SVG}}}svg":
        safety.reject("format_mismatch", "內容是 XML，但不是 SVG。請確認副檔名後重新上傳。")
    found, stack = Counter(), [root]
    while stack:
        el = stack.pop()
        for name in list(el.attrib):
            ns, local = _local(name)
            value = el.attrib[name]
            if local.lower().startswith("on"):
                del el.attrib[name]
                found["svg_script_removed"] += 1
            elif local == "href" and ns in ("", XLINK):
                if not _href_ok(value, cfg, found):
                    del el.attrib[name]
            elif local == "style" or "url(" in value.lower() or "\\" in value:
                el.attrib[name] = _css(value, found)
        if _local(el.tag) == (SVG, "style"):
            el.text = _css(el.text or "", found)
            el[:] = []
        for child in list(el):
            ns, local = _local(child.tag)
            if ns == SVG and local not in SCRIPT:
                stack.append(child)
                continue
            el.remove(child)  # ponytail: 其他 namespace 的元素不會被畫出，直接移除，不記代碼
            found["svg_script_removed"] += ns == SVG
            found["svg_external_removed"] += ns == XINCLUDE
    return +found  # 去掉數量是 0 的代碼


def _write(root: ET.Element) -> str:
    """清除後的 SVG，不含 DOCTYPE。SVG 是預設的 namespace：LibreOffice 認不得帶前綴的 <ns0:svg>。
    ponytail: register_namespace 改的是整個程序的 ElementTree 設定（default_namespace 參數不接受沒有 namespace 的屬性）。"""
    ET.register_namespace("", SVG)
    ET.register_namespace("xlink", XLINK)
    return ET.tostring(root, encoding="unicode")


def _expanded(root: ET.Element, limit: int) -> int:
    """<use> 展開後的元素數（design 4.5）。超過 limit、巢狀或 <use> 的串連超過 MAX_DEPTH 層、循環時回傳 limit + 1。"""
    ids, memo = {el.get("id"): el for el in root.iter() if el.get("id")}, {}

    def size(el, depth):
        if depth > MAX_DEPTH:  # 也擋下循環
            return limit + 1
        if id(el) not in memo:
            n = 1
            for child in el:
                n = min(n + size(child, depth + 1), limit + 1)
            if el.tag == f"{{{SVG}}}use" and (ref := el.get("href") or el.get(f"{{{XLINK}}}href") or "").startswith("#") \
                    and (target := ids.get(ref[1:])) is not None:
                n = min(n + size(target, depth + 1), limit + 1)
            memo[id(el)] = n
        return memo[id(el)]
    return size(root, 0)


def _length(value: str | None) -> float | None:
    m = re.fullmatch(r"\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)\s*([a-z]*)\s*", value or "", re.I)
    return float(m.group(1)) * UNITS[m.group(2).lower()] if m and m.group(2).lower() in UNITS else None


def _size(root: ET.Element) -> tuple[float, float] | None:
    """SVG 的大小（px）：width、height，缺少時由 viewBox 推算，都沒有時 100×100（和 resvg 相同）。不是正的有限數時回傳 None。"""
    w, h = _length(root.get("width")), _length(root.get("height"))
    try:
        vb = [float(v) for v in re.split(r"[\s,]+", (root.get("viewBox") or "").strip())]
    except ValueError:
        vb = []
    ratio = vb[2] / vb[3] if len(vb) == 4 and vb[2] > 0 and vb[3] > 0 else None
    if w is None and h is None:
        w, h = (vb[2], vb[3]) if ratio else (100, 100)
    elif w is None:
        w = h * ratio if ratio else 100
    elif h is None:
        h = w / ratio if ratio else 100
    return (w, h) if all(0 < v < math.inf for v in (w, h)) else None


def _blank(im: Image.Image) -> bool:
    """轉出的影像全透明，或全白不透明（LibreOffice 轉出的 PDF 有白底）。"""
    rgba = im.convert("RGBA")
    lo, hi = rgba.getchannel("A").getextrema()
    return hi == 0 or (lo == 255 and all(c == (255, 255) for c in rgba.convert("RGB").getextrema()))


def _ink(png: bytes) -> bool:
    return Image.open(io.BytesIO(png)).convert("RGBA").getchannel("A").getextrema()[1] > 0


def _fonts(words: list[str], rv) -> tuple[dict, list[str]]:
    """（畫得出最多字的字型設定, 仍畫不出來的字）。預設就畫得出來時不改設定，轉出的影像不變。"""
    best = {}, _fonts_missing(words, rv, {})
    for name in FALLBACK_FONTS:
        if not best[1]:
            break
        options = dict.fromkeys(FAMILIES, name)
        if len(missing := _fonts_missing(words, rv, options)) < len(best[1]):
            best = options, missing
    return best


def _fonts_missing(words: list[str], rv, options: dict) -> list[str]:
    """resvg 畫不出來的字（沒有字型時 resvg 不畫，也不畫方框）。英數與其他字分開試。"""
    chars = sorted(set("".join(words)) - set(" \t\n"))
    missing = []
    for group in ("".join(c for c in chars if c.isascii()), "".join(c for c in chars if not c.isascii())):
        if group:
            probe = (f'<svg xmlns="{SVG}" width="{24 * min(len(group), 40) + 20}" height="40"><text x="5" y="30" font-size="24">'
                     f"{escape(group[:40])}</text></svg>")
            if not _ink(bytes(rv.svg_to_bytes(svg_string=probe, **RESVG_OPTIONS | options))):
                missing.append(group[:10])
    return missing


def _svg(data: bytes, cfg: dict, note) -> tuple:
    """回傳（轉出的影像或 None, [(role, 文字)], 原本的大小或 None）。"""
    if not data:
        safety.reject("empty_file", "檔案是空的。請確認檔案內容後重新上傳。")
    safety.over("too_large", len(data), cfg["max_svg_bytes"], "位元組", "請簡化或分割 SVG 後重新上傳。")
    if data[:2] == b"\x1f\x8b":
        safety.reject("format_mismatch", "內容是 gzip 壓縮的 SVG（svgz）。請解壓縮成 svg 後重新上傳。")
    if found := safety.sniff(data):
        safety.reject("format_mismatch", f"內容不是 SVG，偵測到的格式：{found}。請確認副檔名後重新上傳。")
    root = safety.parse_xml(data, entities=True)
    found = clean(root, cfg)
    words = []
    for el in root.iter():
        ns, local = _local(el.tag)
        if ns == SVG and local in ("text", "title", "desc") and (text := " ".join("".join(el.itertext()).split())):
            words.append(("body" if local == "text" else "caption", text))
    for code, n in found.items():
        detail = {"svg_script_removed": "script、foreignObject、動畫或 on* 屬性", "svg_external_removed": "外部參照、XInclude、CSS 的 @import 或外部 url()",
                  "image_too_large": f"內嵌的圖片超過 {cfg['max_pixels']:,} 像素"}[code]
        note("warning" if code == "image_too_large" else "info", code, f"移除 {n} 個{detail}")
    size = _size(root)
    count = _expanded(root, cfg["svg_max_elements"])
    if count > cfg["svg_max_elements"]:
        note("warning", "svg_render_failed", f"<use> 展開後超過 {cfg['svg_max_elements']:,} 個元素，或巢狀超過 {MAX_DEPTH} 層，或 <use> 循環。"
                                             "不轉圖，文字仍輸出")
        return None, words, size
    if size is None:
        note("warning", "svg_render_failed", "SVG 的 width、height、viewBox 不是正的數字，無法決定大小。不轉圖，文字仍輸出")
        return None, words, size
    scale = min(1, cfg["max_side"] / max(size))
    if root.get("viewBox") is None:
        root.set("viewBox", f"0 0 {size[0]:g} {size[1]:g}")
    root.set("width", str(max(1, round(size[0] * scale))))
    root.set("height", str(max(1, round(size[1] * scale))))
    svg_text = _write(root)
    if rv := _resvg():
        try:
            fonts, missing = _fonts([t for role, t in words if role == "body"], rv)
            with tempfile.TemporaryDirectory() as empty:  # 相對路徑只會找到這個空目錄
                png_bytes = bytes(rv.svg_to_bytes(svg_string=svg_text, resources_dir=empty, **RESVG_OPTIONS | fonts))
            im = open_image(png_bytes, cfg["max_pixels"])
        except safety.Rejected:
            raise
        except Exception:
            note("warning", "svg_render_failed", "resvg 轉圖失敗，文字仍輸出")
            return None, words, size
        if missing:
            note("warning", "svg_font_missing", f"這個環境沒有字型可以畫出 SVG 內的部分文字（例：{'、'.join(missing)}），"
                                                "轉出的影像缺這些字。文字已另外輸出。請安裝字型（例 CJK 字型）")
        return im, words, size
    try:
        pdf = office.convert(svg_text.encode("utf-8"), "svg", "pdf", timeout=cfg["timeout"], note=note)
    except safety.Rejected as exc:
        note("warning", "svg_render_failed", f"沒有 resvg_py，以 LibreOffice 轉圖也失敗（{exc.code}）。文字仍輸出")
        return None, words, size
    import pypdfium2 as pdfium  # 只有退路用到
    try:
        doc = pdfium.PdfDocument(pdf)
        page = doc[0]
        im = page.render(scale=int(root.get("width")) / page.get_width()).to_pil()
        doc.close()
    except Exception:
        note("warning", "svg_render_failed", "LibreOffice 轉出的 PDF 讀不出來。文字仍輸出")
        return None, words, size
    note("info", "svg_rendered_by_libreoffice", "沒有 resvg_py，以 LibreOffice 轉圖。版面可能和瀏覽器不同")
    return im, words, size


def _at(src, **locator) -> list[dict]:
    return [{"id": src["id"], "rev": src["version"]["rev"], "locator": {"page": 1, "kind": "page", "label": "影像"} | locator}]


def _text(src, role: str, text: str, order: int) -> Draft:
    return Draft("core/node.text@0", {"origin": "native", "visibility": "visible", "text": text, "role": role}, _at(src, order=order))


def run(ctx, inputs, prev, cfg) -> StageResult:
    out, checks = [], []
    side = cfg["max_side"]
    for src in (n for n in inputs if n["type"].startswith("core/source")):  # 框架只交給這裡影像（manifest 的 formats）
        data, start = ctx.blob.read(src["id"]), len(out)
        is_svg = src["payload"].get("filename", "").lower().endswith(".svg")
        if is_svg:
            im, words, svg_size = _svg(data, cfg, lambda level, code, detail: checks.append(Check(level, code, src["id"], detail)))
            if im is None:  # 沒有轉出影像：只有 container 與文字
                out.append(Draft("core/node.container@0", {"origin": "native", "visibility": "visible", "kind": "page"} |
                                 ({"width": round(svg_size[0]), "height": round(svg_size[1])} if svg_size else {}), _at(src, order=0)))
                out += [_text(src, role, text, order) for order, (role, text) in enumerate(words, 1)]
                continue
        else:
            im, words = open_image(data, cfg["max_pixels"]), []
        try:
            total = im.n_frames if im.format == "TIFF" else 1
            frames = getattr(im, "n_frames", 1)
        except Exception:
            safety.reject("corrupt_file", "影像的 frame 讀不出來。請確認檔案完整，或重新匯出後上傳。")
        advice = "請分割檔案，或把 max_pages 調高。"
        if message := safety.over("too_many_pages", total, cfg["max_pages"], "個 frame", advice, cfg["on_limit"]):
            checks.append(Check("warning", "pages_truncated", src["id"], message))
        for n in range(1, min(total, cfg["max_pages"]) + 1):
            where = "" if total == 1 else f"第 {n} 個 frame："
            note = lambda level, code, detail: checks.append(Check(level, code, src["id"], where + detail))
            try:
                im.seek(n - 1)
            except Exception:
                safety.reject("corrupt_file", f"第 {n} 個 frame 讀不出來。請確認檔案完整，或重新匯出後上傳。")
            w, h = im.size
            safety.over("image_too_large", w * h, cfg["max_pixels"], "像素", "請縮小影像後重新上傳。", what=f"{where}本影像")  # 解碼之前
            tiled = max(w, h) / max(min(w, h), 1) > cfg["tile_aspect"]
            if max(w, h) > side and not tiled:
                if im.format == "JPEG":  # 解碼時就縮小（1/2、1/4、1/8），省記憶體
                    f = side / max(w, h)
                    im.draft(im.mode, (math.ceil(w * f), math.ceil(h * f)))
                note("info", "image_downscaled", f"{w}×{h} 縮小到長邊 {side} px")
            try:
                im.load()
            except Exception:  # 截斷或損壞。不打開 LOAD_TRUNCATED_IMAGES
                safety.reject("corrupt_file", f"{where}影像的內容不完整或損壞。請確認檔案完整，或重新匯出後上傳。")
            if frames > 1 and im.format != "TIFF":  # 動畫 WebP、APNG：只取第一格
                if (share := opaque(im)) < 0.05:
                    note("warning", "animation_frames_ignored", f"共 {frames} 格，只取第一格，第一格只有 {share:.0%} 的像素不透明")
                else:
                    note("info", "animation_first_frame", f"共 {frames} 格，只取第一格")
            frame = to_rgb(im, note)
            size = (h, w) if (frame.width > frame.height) != (w > h) else (w, h)  # 頁的大小是原圖（draft 之前）套用方向之後
            if is_svg:
                size = (round(svg_size[0]), round(svg_size[1]))  # SVG 的頁是原本的大小，轉出的影像可能已縮小
            w, h = frame.size
            label = "影像" if total == 1 else f"第 {n} 個 frame"
            at = lambda **x: [{"id": src["id"], "rev": src["version"]["rev"], "locator": {"page": n, "kind": "page", "label": label} | x}]
            base = {"origin": "native", "visibility": "visible"}
            out.append(Draft("core/node.container@0", base | {"kind": "page", "width": size[0], "height": size[1]}, at(order=0)))
            if is_svg and _blank(im):
                note("warning", "svg_render_empty", "轉出的影像是空白的，不輸出圖片。文字仍輸出")
                continue
            if min(w, h) < cfg["min_side"]:
                note("warning", "image_too_small", f"{w}×{h}，短邊小於 {cfg['min_side']} px，不輸出圖片")
                continue
            whole = fit(frame, side)
            asset = ctx.blob.put(png(whole), "image/png")
            out.append(Draft("core/node.page_image@0", base | {"asset": asset, "media_type": "image/png", "width": whole.width, "height": whole.height,
                                                               "standalone": True}, at()))
            picture = lambda a, **x: Draft("core/node.picture@0", base | {"asset": a, "media_type": "image/png", "standalone": True}, at(**x))
            long, short = max(w, h), min(w, h)
            tile = round(short * cfg["tile_height"])
            if not tiled or tile >= long:
                out.append(picture(asset, region=[0, 0, 1, 1], order=1))
                continue
            # 沿長邊切片：片數取最少、仍讓相鄰的片至少重疊 tile_overlap，起點平均分布，最後一片貼齊尾端
            count = math.ceil((long - tile) / (tile * (1 - cfg["tile_overlap"]))) + 1
            axis = "y" if h > w else "x"
            shrunk = 0
            for k in range(count):
                a = round(k * (long - tile) / (count - 1))
                box, region = ((0, a, w, a + tile), [0, a / long, 1, (a + tile) / long]) if axis == "y" else \
                              ((a, 0, a + tile, h), [a / long, 0, (a + tile) / long, 1])
                # ponytail: 片也照 max_side 縮小。短邊超過 max_side / tile_height（約 4,444 px）的長圖，片的寬度會變小，留 info
                piece = fit(frame.crop(box), side)
                shrunk += piece.size != (box[2] - box[0], box[3] - box[1])
                out.append(picture(ctx.blob.put(png(piece), "image/png"), region=region, order=k + 1,
                                   anchor=f"tile:{k + 1}/{count} {axis}:{a}-{a + tile}"))
            note("info", "image_tiled", f"{w}×{h} 切成 {count} 片，每片 {box[2] - box[0]}×{box[3] - box[1]}")
            if shrunk:
                note("info", "image_tiles_downscaled", f"{shrunk} 片（{box[2] - box[0]}×{box[3] - box[1]}）超過 max_side，縮小到長邊 {side} px")
        im.close()
        pictures = sum(d.type.startswith("core/node.picture") for d in out[start:])
        out += [_text(src, role, text, order) for order, (role, text) in enumerate(words, pictures + 1)]
    return StageResult(outputs=out, checks=checks)
