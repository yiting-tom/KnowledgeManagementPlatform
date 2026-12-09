"""OCR 服務：把 RapidOCR 與表格辨識包成 HTTP 端點，只由平台的 gateway 呼叫 [D117, D143]。CPU 執行，不佔 GPU。

  POST /ocr    body 是影像的位元組。回傳 {"engine", "lines": [{"text", "bbox": [x0, y0, x1, y1], "confidence"}]}
  POST /table  body 是影像的位元組。回傳 {"engine", "tables": [{"bbox", "rows", "cols", "header_rows", "grid"（有框線時）,
               "cells": [{"row", "col", "rowspan", "colspan", "text", "bbox", "fill"}]}]}
               docling 的版面模型找出表格、TableFormer 判定結構、RapidOCR 讀字；格線與每格底色由 OpenCV 從影像取得。
               版面模型的範圍吃進表格外的內容時，裁掉後再辨識一次（trim）；只有一欄的不回傳 [D149]。
  POST /document  body 是單頁 PDF。回傳 {"engine", "page": {"width", "height"（點）, "ocr", "items": [{"ref", "label", "bbox", "text"?,
               "level"?, "depth"?, "marker"?, "visible"?, "captions"?, 表格另有 /table 的欄位}]}} [D153]
               docling 的 PDF pipeline 依閱讀順序列出元素；畫面上沒有任何像素的文字標 visible: false；
               沒有看得到的文字層（掃描檔、隱形的 OCR 文字層）或文字層多半是亂碼的頁改以 OCR 讀出，ocr 為 true。
  GET  /       回傳 {"engine", "table_engine", "document_engine"}

bbox 與格線都正規化到 0–1（相對於送入的影像）。帶 X-Engine 時必須與該端點的引擎名稱相同。
不保存、不記錄影像與辨識出的文字。
"""
import io
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from pathlib import Path

import cv2
import numpy as np
import rapidocr
from PIL import Image
from rapidocr import RapidOCR

ENGINE = f"rapidocr-{version('rapidocr')}"  # 名稱帶版本：換引擎或升版時，gateway 的快取與 plugin 的設定都會跟著換
TABLE_ENGINE = f"docling-tableformer-{version('docling')}-trim1"  # 字尾：/table 的後處理改變時加一，gateway 不會拿到舊的快取；plugin 的 engine 要一起改 [D149]
DOCUMENT_ENGINE = f"docling-{version('docling')}"
MODELS = Path.home() / "ke-docling" / "models"  # 版面模型與 TableFormer；81.x 沒有對外網路，不下載
_ocr, _lock = RapidOCR(), threading.Lock()  # ponytail: 一次辨識一張；吞吐不夠時改成多個行程
_docling, _table_lock, _pdf = None, threading.Lock(), {}  # /document 的 converter：{是否 OCR: converter}。docling 與 pdfium 一律在 _table_lock 內


def _rgb(data: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(data)).convert("RGBA")
    return Image.alpha_composite(Image.new("RGBA", img.size, "white"), img).convert("RGB")  # 透明背景當作白底


def read(data: bytes) -> list[dict]:
    img = _rgb(data)
    w, h = img.size
    with _lock:
        res = _ocr(np.asarray(img)[:, :, ::-1])  # RGB -> BGR
    if res.txts is None:
        return []
    return [{"text": t, "confidence": round(float(s), 4),
             "bbox": [round(float(v), 4) for v in (b[:, 0].min() / w, b[:, 1].min() / h, b[:, 0].max() / w, b[:, 1].max() / h)]}
            for b, t, s in zip(np.asarray(res.boxes), res.txts, res.scores)]


def _converter():
    """docling 在第一次呼叫 /table 時才載入：只用 OCR 的話不必付 torch 與兩個模型的記憶體。"""
    global _docling
    if _docling is None:
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions, RapidOcrOptions, TableStructureOptions
        from docling.document_converter import DocumentConverter, ImageFormatOption
        m = Path(rapidocr.__file__).parent / "models"  # 與 /ocr 同一組 RapidOCR 模型（隨 wheel 附帶）
        opts = PdfPipelineOptions(artifacts_path=MODELS, do_table_structure=True,
                                  table_structure_options=TableStructureOptions(mode="accurate", do_cell_matching=True),
                                  ocr_options=RapidOcrOptions(det_model_path=str(m / "PP-OCRv6_det_small.onnx"), rec_model_path=str(m / "PP-OCRv6_rec_small.onnx"),
                                                              cls_model_path=str(m / "ch_ppocr_mobile_v2.0_cls_mobile.onnx")))
        _docling = DocumentConverter(format_options={InputFormat.IMAGE: ImageFormatOption(pipeline_options=opts)})
    return _docling


def lines(gray: np.ndarray, horizontal: bool) -> list[float]:
    """影像上的橫線（horizontal）或直線的位置（像素）。比周圍暗的細線才算，所以整塊的底色不會被當成線。"""
    ink = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 15, 10)
    # ponytail: 線段至少長 1/8 的表格寬（高），字的筆畫與底線不算；超過 8 欄而且有跨列的格時，只跨一格的線段會漏掉
    n = max(40, gray.shape[1 if horizontal else 0] // 8)
    found = np.flatnonzero(cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, n) if horizontal else (n, 1), np.uint8)).any(axis=1 if horizontal else 0))
    return [float(g.mean()) for g in np.split(found, np.flatnonzero(np.diff(found) > 3) + 1) if g.size]


def _runs(mask: np.ndarray, gap: int) -> list[tuple[int, int]]:
    """一維布林陣列中 True 的連續段 [(起, 迄))；相隔不超過 gap 的段併成一段。"""
    xs = np.flatnonzero(mask)
    return [(int(g[0]), int(g[-1]) + 1) for g in np.split(xs, np.flatnonzero(np.diff(xs) > gap) + 1) if g.size]


def trim(gray: np.ndarray) -> tuple[int, int]:
    """版面模型框出的範圍裡，屬於表格的上下界（像素，相對於 gray）[D149]。

    範圍切成一條條文字列（每一列像素以最多的顏色當底色，與底色差異大的是筆畫；貫穿大半高度的直線是框線，不算）。
    中間一半的文字列當作表身，取出表身各欄之間的空白欄。從正中間那列往上、往下逐列檢查，遇到不延續表格的列就切在它與上一列之間：
    - 有一段字蓋過整條空白欄，而且起點或終點落在空白欄裡（橫跨數欄的表頭，起訖都落在欄內，不算）；
    - 與相鄰列的間距超過所有列距中位數的 1.5 倍。
    """
    mode = np.array([np.bincount(row, minlength=256).argmax() for row in gray])
    ink = np.abs(gray.astype(int) - mode[:, None]) > 40
    ink[:, ink.mean(axis=0) > 0.5] = False
    bands = [b for b in _runs(ink.sum(axis=1) >= 2, 2) if b[1] - b[0] >= 4]  # 只有一兩像素高的是橫線
    n, k = len(bands), len(bands) // 4
    if n < 3:
        return 0, len(gray)
    segs = [_runs(ink[t:b].any(axis=0), b - t) for t, b in bands]  # 字距小於字高的併成一段
    cov = np.zeros(gray.shape[1], bool)
    for l, r in (s for i in range(k, n - k) for s in segs[i]):
        cov[l:r] = True
    lo, hi = np.flatnonzero(cov)[[0, -1]]
    gaps = [(l + lo, r + lo) for l, r in _runs(~cov[lo:hi], 1)]
    pitch = np.median([bands[i + 1][0] - bands[i][1] for i in range(n - 1)])
    in_col = lambda x: lo <= x <= hi and cov[x]
    stray = lambda i: any(l < gl and r > gr and not (in_col(l) and in_col(r - 1)) for l, r in segs[i] for gl, gr in gaps)
    # ponytail: 只看文字的位置與列距；沒有框線、兩層表頭的上層字又剛好起訖落在空白欄的表會被切掉一列，靠樣本再調
    fits = lambda i, j: not stray(i) and abs(bands[max(i, j)][0] - bands[min(i, j)][1]) <= 1.5 * pitch
    top = bottom = n // 2
    while top > 0 and fits(top - 1, top):
        top -= 1
    while bottom < n - 1 and fits(bottom + 1, bottom):
        bottom += 1
    return ((bands[top - 1][1] + bands[top][0]) // 2 if top else 0,
            (bands[bottom][1] + bands[bottom + 1][0]) // 2 if bottom < n - 1 else len(gray))


def _tables(img: Image.Image) -> list:
    """docling 找到的表格：[(item, 把 docling 的 bbox 換成像素座標的函式)]。"""
    from docling.datamodel.base_models import DocumentStream
    png, w, h = io.BytesIO(), *img.size
    img.save(png, "PNG")
    png.seek(0)
    with _table_lock:
        doc = _converter().convert(DocumentStream(name="table.png", stream=png)).document
    out = []
    for item in doc.tables:
        page = doc.pages[item.prov[0].page_no].size
        sx, sy, ph = w / page.width, h / page.height, page.height  # docling 的座標 -> 像素

        def px(bbox, sx=sx, sy=sy, ph=ph):
            b = bbox.to_top_left_origin(ph)
            return b.l * sx, b.t * sy, b.r * sx, b.b * sy
        out.append((item, px))
    return out


def table(data: bytes) -> list[dict]:
    img = _rgb(data)
    w, h = img.size
    rgb = np.asarray(img)
    out = []
    for item, px in _tables(img):
        tl, tt, tr, tb = px(item.prov[0].bbox)
        x0, y0, x1, y1 = max(int(tl) - 4, 0), max(int(tt) - 4, 0), min(int(tr) + 5, w), min(int(tb) + 5, h)  # 外框線常落在範圍邊上
        top, bottom = trim(cv2.cvtColor(rgb[y0:y1, x0:x1], cv2.COLOR_RGB2GRAY))
        if top > 0 or bottom < y1 - y0:  # 範圍吃進了表格以外的內容：範圍外塗成切開處的底色，再辨識一次 [D149]
            colors, counts = np.unique(rgb[min(y0 + (top or bottom), h - 1), x0:x1], axis=0, return_counts=True)
            masked = np.empty_like(rgb)
            masked[:] = colors[counts.argmax()]
            masked[y0 + top:y0 + bottom, x0:x1] = rgb[y0 + top:y0 + bottom, x0:x1]
            again = _tables(Image.fromarray(masked))
            if again:  # 再辨識落空時沿用原本的結果
                item, px = max(again, key=lambda t: (lambda b: (b[2] - b[0]) * (b[3] - b[1]))(t[1](t[0].prov[0].bbox)))
                tl, tt, tr, tb = px(item.prov[0].bbox)
        if item.data.num_cols < 2:  # 只有一欄的不是表格（例如資訊卡上下排的字）
            continue
        out.append(_cells(item, px, rgb, (tl, tt, tr, tb)))
    return out


def _cells(item, px, rgb: np.ndarray, box) -> dict:
    """一張 docling 表格 -> /table 的形狀：每格的文字、範圍與底色，有框線時另有格線。box 是表格的像素範圍。"""
    h, w = rgb.shape[:2]
    tl, tt, tr, tb = box
    x0, y0, x1, y1 = max(int(tl) - 4, 0), max(int(tt) - 4, 0), min(int(tr) + 5, w), min(int(tb) + 5, h)  # 外框線常落在範圍邊上
    d = item.data
    gray = cv2.cvtColor(np.ascontiguousarray(rgb[y0:y1, x0:x1]), cv2.COLOR_RGB2GRAY)
    xs, ys = [x0 + v for v in lines(gray, False)], [y0 + v for v in lines(gray, True)]
    ruled = len(xs) > d.num_cols and len(ys) > d.num_rows  # 每條列欄的分界都找得到線，才算有框線
    cells = []
    for c in d.table_cells:
        l, t, r, b = px(c.bbox)
        if ruled:  # 儲存格範圍向格線對齊：往外找最近的線
            l, r = max((x for x in xs if x <= l + 2), default=l), min((x for x in xs if x >= r - 2), default=r)
            t, b = max((y for y in ys if y <= t + 2), default=t), min((y for y in ys if y >= b - 2), default=b)
        dx, dy = (r - l) * 0.2, (b - t) * 0.2  # 內縮後取眾數：格線與文字筆畫不影響底色
        crop = rgb[int(t + dy):int(b - dy) + 1, int(l + dx):int(r - dx) + 1].reshape(-1, 3)
        colors, counts = np.unique(crop, axis=0, return_counts=True)
        cells.append({"row": c.start_row_offset_idx, "col": c.start_col_offset_idx, "rowspan": c.row_span, "colspan": c.col_span,
                      "text": c.text, "bbox": [round(l / w, 4), round(t / h, 4), round(r / w, 4), round(b / h, 4)],
                      "fill": "%02X%02X%02X" % tuple(colors[counts.argmax()])})
    head = next((r for r in range(d.num_rows) if not any(c.column_header for c in d.table_cells if c.start_row_offset_idx == r)), d.num_rows)
    # ponytail: 空白的格 TableFormer 不輸出，這裡也不補，所以空白格的底色取不到
    return ({"bbox": [round(tl / w, 4), round(tt / h, 4), round(tr / w, 4), round(tb / h, 4)], "rows": d.num_rows, "cols": d.num_cols,
             "header_rows": min(head, max(d.num_rows - 1, 0)), "cells": cells}
            | ({"grid": {"xs": [round(x / w, 4) for x in xs], "ys": [round(y / h, 4) for y in ys]}} if ruled else {}))


INVISIBLE = 0.01  # 文字範圍內改變的像素比例低於這個值，算是讀者看不到 [D153]
GARBLED = 0.1     # 文字層的字有這個比例以上是 U+FFFD 或私用區，當作沒有文字層


def _pdf_converter(ocr: bool):
    """docling 的 PDF pipeline，第一次呼叫 /document 時才載入。OCR 版讀整頁影像，不用文字層。"""
    if ocr not in _pdf:
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import OcrMode, PdfPipelineOptions, RapidOcrOptions, TableStructureOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption
        m = Path(rapidocr.__file__).parent / "models"
        opts = PdfPipelineOptions(artifacts_path=MODELS, do_table_structure=True, do_ocr=ocr, generate_page_images=True, images_scale=2.0,
                                  table_structure_options=TableStructureOptions(mode="accurate", do_cell_matching=True),
                                  ocr_options=RapidOcrOptions(mode=OcrMode.FULL_PAGE, det_model_path=str(m / "PP-OCRv6_det_small.onnx"),
                                                              rec_model_path=str(m / "PP-OCRv6_rec_small.onnx"),
                                                              cls_model_path=str(m / "ch_ppocr_mobile_v2.0_cls_mobile.onnx")))
        _pdf[ocr] = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})
    return _pdf[ocr]


def _ink(page) -> np.ndarray:
    """這一頁上「文字畫出來的像素」（72 dpi）：完整轉圖減去移除文字物件後的轉圖 [D153]。

    含文字的 form XObject 整個移除：裡面若有蓋住文字的圖，那段文字會被當成看得到（寧可多留，不可漏掉）。
    """
    import pypdfium2.raw as raw
    full = np.asarray(page.render(scale=1).to_pil().convert("L"), dtype=int)
    for obj in list(page.get_objects(max_depth=1)):
        if obj.type == raw.FPDF_PAGEOBJ_TEXT or (obj.type == raw.FPDF_PAGEOBJ_FORM and any(
                o.type == raw.FPDF_PAGEOBJ_TEXT for o in page.get_objects(form=obj))):
            page.remove_obj(obj)
    page.gen_content()
    return np.abs(full - np.asarray(page.render(scale=1).to_pil().convert("L"), dtype=int)) > 24


def _layer(data: bytes):
    """文字層：（頁寬, 頁高, 文字的像素, [(字, 範圍)]）。pdfium 的物件都在這裡開、關，呼叫端要持有 _table_lock。"""
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(data)
    try:
        page = pdf[0]
        tp = page.get_textpage()
        chars = [(tp.get_text_range(i, 1), tp.get_charbox(i)) for i in range(tp.count_chars())]
        return (*page.get_size(), _ink(page), [(c, b) for c, b in chars if c.strip()])
    finally:
        pdf.close()  # 連同 page、textpage、bitmap 一起關：不留給其他執行緒的垃圾回收去呼叫 pdfium


def document(data: bytes) -> dict:
    from docling.datamodel.base_models import DocumentStream
    from docling.utils.locks import pypdfium2_lock
    from docling_core.types.doc import ContentLayer, ListItem, PictureItem, SectionHeaderItem, TableItem
    # pdfium 不是 thread-safe，docling 的 PDF 後端也用它：文字層與轉換在同一把鎖內，任何時刻只有一個執行緒碰 pdfium。
    # 文字層另持 docling 自己的 pdfium 鎖（不可重入，轉換前放開），docling 內部的執行緒也不會同時用到
    with _table_lock:
        with pypdfium2_lock:
            pw, ph, ink, chars = _layer(data)
        seen = lambda l, t, r, b: ink[max(int(t), 0):int(b) + 1, max(int(l), 0):int(r) + 1]  # 72 dpi，左上原點
        visible = sum(seen(l, ph - t, r, ph - b).any() for _, (l, b, r, t) in chars)
        garbled = sum(c == "\ufffd" or "\ue000" <= c <= "\uf8ff" for c, _ in chars)
        # ponytail: 看得到的字不到一半就整頁走 OCR；掃描頁上疊少量真正的文字（例如頁碼）時，那些字改由 OCR 讀
        ocr = visible < len(chars) / 2 or garbled >= GARBLED * len(chars) or not chars
        doc = _pdf_converter(ocr).convert(DocumentStream(name="page.pdf", stream=io.BytesIO(data))).document
    pg = doc.pages[1]
    rgb = np.asarray(pg.image.pil_image.convert("RGB"))
    sx, sy = rgb.shape[1] / pg.size.width, rgb.shape[0] / pg.size.height
    norm = lambda b: [round(b.l / pg.size.width, 4), round(b.t / pg.size.height, 4), round(b.r / pg.size.width, 4), round(b.b / pg.size.height, 4)]
    items = []
    for item, depth in doc.iterate_items(included_content_layers={ContentLayer.BODY, ContentLayer.FURNITURE}):
        if not getattr(item, "prov", None):
            continue
        b = item.prov[0].bbox.to_top_left_origin(pg.size.height)
        e = {"ref": item.self_ref, "label": str(item.label.value), "bbox": norm(b)}
        if getattr(item, "text", None):
            e["text"] = item.text
            if not ocr and seen(b.l, b.t, b.r, b.b).mean() < INVISIBLE:
                e["visible"] = False
        if isinstance(item, SectionHeaderItem):
            e["level"] = item.level
        if isinstance(item, ListItem):
            e |= {"depth": depth, "marker": item.marker}
        if isinstance(item, TableItem):
            px = lambda bbox: (lambda t: (t.l * sx, t.t * sy, t.r * sx, t.b * sy))(bbox.to_top_left_origin(pg.size.height))
            e |= {k: v for k, v in _cells(item, px, rgb, px(item.prov[0].bbox)).items() if k != "bbox"}
        if isinstance(item, (PictureItem, TableItem)):
            e["captions"] = [r.cref for r in item.captions]
        items.append(e)
    return {"width": round(pw, 2), "height": round(ph, 2), "ocr": ocr, "items": items}


class Handler(BaseHTTPRequestHandler):
    ROUTES = {"/ocr": (ENGINE, "lines", read), "/table": (TABLE_ENGINE, "tables", table), "/document": (DOCUMENT_ENGINE, "page", document)}

    def _send(self, code: int, body: dict) -> None:
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(200, {"engine": ENGINE, "table_engine": TABLE_ENGINE, "document_engine": DOCUMENT_ENGINE})

    def do_POST(self):
        if self.path not in self.ROUTES:
            return self._send(404, {"error": "只有 POST /ocr、/table、/document"})
        engine, key, fn = self.ROUTES[self.path]
        if self.headers.get("X-Engine", engine) != engine:
            return self._send(400, {"error": f"{self.path} 的引擎是 {engine}"})
        try:
            result = fn(self.rfile.read(int(self.headers["Content-Length"])))
        except Exception as exc:
            return self._send(400, {"error": f"{type(exc).__name__}: {exc}"})
        self._send(200, {"engine": engine, key: result})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"{ENGINE} / {TABLE_ENGINE} listening on :{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
