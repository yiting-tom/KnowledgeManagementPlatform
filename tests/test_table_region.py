"""OCR 服務 /table 的範圍裁切（deploy/ocr/server.py 的 trim）[D149]。

trim 只用 numpy；服務的其他相依套件（cv2、rapidocr、docling）在這裡以空的模組代替，不載入模型。
範圍是版面模型在 <OCR_HOST> 上對 samples/table-shots/ 實際框出的範圍（tests/conformance/table_shots.py 改動前的紀錄）。
"""
import importlib.util
import sys
import types
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

REPO = Path(__file__).resolve().parents[1]
SHOTS = REPO / "samples" / "table-shots"


def _server():
    stubs = {"cv2": types.ModuleType("cv2"), "rapidocr": types.ModuleType("rapidocr")}
    stubs["rapidocr"].RapidOCR = lambda: None
    spec = importlib.util.spec_from_file_location("ocr_server", REPO / "deploy" / "ocr" / "server.py")
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(sys.modules, stubs), mock.patch("importlib.metadata.version", return_value="0"):
        spec.loader.exec_module(module)
    return module


trim = _server().trim


def _cut(name: str, bbox: list[float]) -> tuple[float, float]:
    """以版面模型的範圍裁出灰階圖、呼叫 trim，回傳保留範圍的上下緣（0–1，相對於整張圖）。"""
    img = Image.open(SHOTS / name).convert("L")
    w, h = img.size
    x0, y0, x1, y1 = int(bbox[0] * w), int(bbox[1] * h), int(bbox[2] * w), int(bbox[3] * h)
    top, bottom = trim(np.asarray(img)[y0:y1, x0:x1])
    return (y0 + top) / h, (y0 + bottom) / h


def test_navigation_and_filter_rows_are_cut():
    top, bottom = _cut("01-web-nav.png", [0.0095, 0.132, 0.9903, 0.6629])
    assert 147 / 600 < top < 168 / 600  # 篩選條件那行之下、表頭之上
    assert bottom > 381 / 600


def test_toolbar_is_cut():
    top, _ = _cut("02-app-toolbar.png", [0.0111, 0.0712, 0.9879, 0.4904])
    assert 69 / 520 < top < 93 / 520


def test_kpi_cards_cut_by_row_spacing():
    top, _ = _cut("11-kpi-cards.png", [0.0218, 0.0337, 0.9754, 0.564])
    assert 78 / 520 < top < 124 / 520


def test_correct_tables_untouched():
    for name, bbox in [("03-caption-note.png", [0.0287, 0.1421, 0.5779, 0.549]), ("04-borderless.png", [0.0592, 0.229, 0.5143, 0.5865]),
                       ("12-two-level-ruled.png", [0.0306, 0.1545, 0.7041, 0.63]),  # 橫跨兩欄的上層表頭不算多出的列
                       ("13-two-level-lines.png", [0.0305, 0.1548, 0.7041, 0.6325])]:
        h = Image.open(SHOTS / name).height
        top, bottom = _cut(name, bbox)
        assert abs(top - int(bbox[1] * h) / h) < 1e-9 and abs(bottom - int(bbox[3] * h) / h) < 1e-9, name


def test_too_few_rows_left_alone():
    gray = np.full((60, 200), 255, np.uint8)
    gray[10:20, 10:190] = 0
    assert trim(gray) == (0, 60)


def test_side_tabs_and_dark_filters_are_cut():
    assert 75 / 560 < _cut("06-side-panel.png", [0.1884, 0.1086, 0.7476, 0.573])[0] < 104 / 560  # 頁籤之下、表頭之上
    assert 95 / 560 < _cut("08-dark-theme.png", [0.0181, 0.1016, 0.9843, 0.5839])[0] < 112 / 560  # 篩選下拉之下、表頭之上


def test_sample02_fdc_screenshot():
    """sample-02 第 2 頁的 FDC 網頁截圖：表頭「Time」在 y=170（圖高 620）。"""
    import io
    from pptx import Presentation
    pic = next(s for s in Presentation(REPO / "samples" / "sample-02.pptx").slides[1].shapes if s.shape_type == 13 and s.image.size[0] == 1100)
    img = Image.open(io.BytesIO(pic.image.blob)).convert("L")
    gray = np.asarray(img)[int(0.1343 * 620):int(0.7667 * 620), int(0.01 * 1100):int(0.9887 * 1100)]
    top, bottom = trim(gray)
    assert 152 < int(0.1343 * 620) + top < 170 and bottom == len(gray)
