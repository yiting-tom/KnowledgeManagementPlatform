"""把原檔轉成校驗畫面左邊的樣子 [D292]。只給人對照，不寫入紀錄，也不參與 pipeline。

轉換在獨立的子行程執行，一次一個：檔案不可信，pypdfium2 不能同時用在兩個執行緒，LibreOffice 也一次只轉一份。
結果存在本機目錄，名稱是原檔的 sha256 與這個程式的版本。原檔不會變，所以快取不必清。失敗不快取，下次開頁面時可以再試。

    python -m kmp_platform.preview 原檔 副檔名 輸出目錄

一頁是一個 dict：
- image：{page, kind, image: 檔名, words: [[x0, y0, x1, y1, 文字]]}。位置是 0–1。words 是原檔的文字層，掃描的頁沒有。
- grid：{page, kind, name, hidden, rows: [[列號, [文字]]], merged, total_rows, hidden_rows, hidden_cols}。
- text：{page, kind, lines: [文字]}。整份檔是一頁，由呼叫者依紀錄的行號切開。
頁碼和 locator 的 page 相同（投影片含隱藏的，sheet 依 workbook 的順序含隱藏的）。
"""
import collections
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

from kmp import office, safety

VERSION = "1"  # 輸出的內容或格式改變時加一，舊的快取就不再使用
SLIDES, SHEETS, TEXTS = ("pptx", "ppt"), ("xlsx", "xlsm", "xls"), ("txt", "md")
IMAGES = ("png", "jpg", "jpeg", "webp", "tif", "tiff", "svg")  # 不在這裡轉：直接用 Extract 正規化後的影像，位置才對得上
TIMEOUT = 900
SIDE = 1800         # 頁面影像的長邊像素
ROWS, COLS = 5000, 256  # ponytail: 一張 sheet 只給畫面前 5000 列。校驗更大的表時改成分段讀
UNPACKED = 300 * safety.MB  # sheet 的 XML 解開後的大小上限，避免 openpyxl 用完記憶體
# 隱藏的投影片也要輸出，頁碼才會和紀錄一致。和 core.extract.render 相同
PDF = 'pdf:impress_pdf_Export:{"ExportHiddenSlides":{"type":"boolean","value":"true"}}'
_one = threading.Lock()


def pages(data: bytes, ext: str, cache: Path) -> tuple[list[dict], Path]:
    """（每一頁, 影像所在的目錄）。轉不出來時丟出 safety.Rejected，訊息可以直接給人看。"""
    out = cache / f"{hashlib.sha256(data).hexdigest()[:32]}-{ext}-v{VERSION}"
    if not (out / "pages.json").is_file():
        with _one:
            if not (out / "pages.json").is_file():
                _convert(data, ext, out)
    return json.loads((out / "pages.json").read_text(encoding="utf-8")), out


def _convert(data: bytes, ext: str, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = Path(tempfile.mkdtemp(prefix="tmp-", dir=out.parent))
    try:
        (tmp / "source").write_bytes(data)
        try:
            run = subprocess.run([sys.executable, "-m", "kmp_platform.preview", str(tmp / "source"), ext, str(tmp / "out")], stdin=subprocess.DEVNULL,
                                 capture_output=True, timeout=TIMEOUT, cwd=tmp)
        except subprocess.TimeoutExpired:
            safety.reject("conversion_timeout", f"轉換超過 {TIMEOUT // 60} 分鐘，已停止。")
        if run.returncode:
            try:
                said = json.loads(run.stdout.splitlines()[-1])
            except (ValueError, IndexError):  # 子行程當掉。它的輸出可能含檔案內容，不顯示
                said = {"code": "conversion_failed", "message": "這個檔轉不成畫面。請下載原檔對照。"}
            safety.reject(said["code"], said["message"])
        shutil.rmtree(out, ignore_errors=True)
        (tmp / "out").rename(out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---- 以下在子行程執行 ----

def _pdf(data: bytes, out: Path, kind: str) -> list[dict]:
    import ctypes

    import pypdfium2 as pdfium
    import pypdfium2.raw as raw
    try:
        doc = pdfium.PdfDocument(data)
    except pdfium.PdfiumError:
        safety.reject("corrupt_file", "這個 PDF 打不開。檔案可能損壞，或有密碼保護。")
    result = []
    for n in range(len(doc)):
        page = doc[n]
        size = page.get_size()
        page.render(scale=min(SIDE / max(size), 8)).to_pil().convert("RGB").save(out / f"{n + 1}.png")
        text, words = page.get_textpage(), []

        def at(x, y):  # PDF 的座標 → 畫面上的 0–1。處理頁面旋轉與裁切框
            a, b = ctypes.c_int(), ctypes.c_int()
            raw.FPDF_PageToDevice(page, 0, 0, 100000, 100000, 0, x, y, a, b)
            return a.value / 100000, b.value / 100000
        for i in range(text.count_rects()):
            left, bottom, right, top = text.get_rect(i)
            said = " ".join(text.get_text_bounded(left, bottom, right, top).split())
            (x0, y0), (x1, y1) = at(left, top), at(right, bottom)
            box = [round(min(max(v, 0), 1), 4) for v in (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))]
            if said and box[0] < box[2] and box[1] < box[3]:
                words.append([*box, said])
        result.append({"page": n + 1, "kind": kind, "image": f"{n + 1}.png", "words": words})
    return result


def _trim(rows: list[list[str]]) -> tuple[list, int]:
    """（[列號, 值]，去掉尾端的空白；有內容的最後一列）。"""
    last = max((i for i, r in enumerate(rows) if any(r)), default=-1)
    wide = max((j + 1 for r in rows for j, v in enumerate(r) if v), default=0)
    return [[i + 1, r[:wide]] for i, r in enumerate(rows[:last + 1])], last + 1


def _workbook(data: bytes) -> list[dict]:
    import warnings

    from openpyxl import load_workbook
    from openpyxl.worksheet.worksheet import Worksheet

    from kmp import tables
    safety.check_office(data)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if sum(i.file_size for i in z.infolist() if i.filename.startswith("xl/worksheets/") or i.filename == "xl/sharedStrings.xml") > UNPACKED:
            safety.reject("too_large", "這個試算表太大，不能在網頁顯示。")
        for name in z.namelist():
            if name.endswith((".xml", ".rels")):
                with z.open(name) as part:
                    safety.scan_xml(part)
        names = [(e.get("name", ""), e.get("state", "visible")) for e in safety.parse_xml(z.read("xl/workbook.xml")).iter() if e.tag.endswith("}sheet")]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            wb = load_workbook(io.BytesIO(data), data_only=True)
        except Exception:
            safety.reject("corrupt_file", "這個試算表打不開。檔案可能損壞。")
    result = []
    for n, (name, state) in enumerate(names, 1):
        page = {"page": n, "kind": "grid", "name": name, "hidden": state != "visible", "rows": [], "merged": [], "total_rows": 0, "hidden_rows": [], "hidden_cols": []}
        ws = wb[name] if name in wb.sheetnames else None
        if isinstance(ws, Worksheet):
            rows = [[tables.display(c.value, c.number_format) for c in r] for r in ws.iter_rows(min_row=1, max_row=min(ws.max_row, ROWS), min_col=1, max_col=min(ws.max_column, COLS))]
            page["rows"], used = _trim(rows)
            page["total_rows"] = ws.max_row if ws.max_row > ROWS else used
            page["merged"] = [[m.min_row, m.min_col, m.max_row, m.max_col] for m in ws.merged_cells.ranges]
            page["hidden_rows"] = [i for i, d in ws.row_dimensions.items() if d.hidden and i <= used]
            page["hidden_cols"] = sorted({c for d in ws.column_dimensions.values() if d.hidden for c in range(d.min, min(d.max, COLS) + 1)})
        result.append(page)
    return result


def _csv(data: bytes) -> list[dict]:
    text, _ = safety.decode_text(data)
    csv.field_size_limit(len(text) + 1)
    read = lambda d, t=text: csv.reader(io.StringIO(t, newline=""), delimiter=d)

    def score(d):  # 切出的欄數最一致、而且最多的分隔符號
        widths = collections.Counter(len(r) for r, _ in zip(read(d), range(50)) if r)
        cols, times = max(widths.items(), key=lambda x: (x[1], x[0]), default=(1, 0))
        return cols > 1, times, cols
    rows = list(read(max(",;\t|", key=score)))
    kept, used = _trim([[v.strip() for v in r[:COLS]] for r in rows[:ROWS]])
    return [{"page": 1, "kind": "grid", "name": "CSV", "hidden": False, "rows": kept, "merged": [], "total_rows": len(rows) if len(rows) > ROWS else used,
             "hidden_rows": [], "hidden_cols": []}]


def _text(data: bytes) -> list[dict]:
    """行號和 core.extract.text 相同：先統一換行，再去掉控制字元。"""
    text, _ = safety.decode_text(data)
    text = re.sub(r"[\x00-\x08\x0b\x0e-\x1f\x0c]", "", re.sub(r"\r\n|\r", "\n", text))
    return [{"page": 1, "kind": "text", "lines": text.split("\n")}]


def render(data: bytes, ext: str, out: Path) -> list[dict]:
    note = lambda *_: None
    if ext in SLIDES:
        data = office.legacy(data, "ppt", "pptx", note=note)
        safety.check_office(data)
        return _pdf(office.convert(data, "pptx", PDF), out, "image")
    if ext == "pdf":
        safety.check_size(data)
        return _pdf(data, out, "image")
    if ext in SHEETS:
        return _workbook(office.legacy(data, "xls", "xlsx", note=note) if ext == "xls" else data)
    if ext == "csv":
        return _csv(data)
    if ext in TEXTS:
        return _text(data)
    if ext == "json":  # ponytail: 不顯示 AAS 的原文，它沒有頁。需要時改成依元素的路徑顯示對應的 JSON
        safety.reject("unsupported_format", "AAS 的 JSON 沒有頁面可以顯示。請下載原檔，用 AAS 工具打開後對照右邊的表格。")
    safety.reject("unsupported_format", f"網頁不能顯示 {ext or '沒有副檔名'} 的檔。")


def main(source: str, ext: str, out: str) -> int:
    path = Path(out)
    path.mkdir(mode=0o700)
    try:
        got = render(Path(source).read_bytes(), ext, path)
    except safety.Rejected as exc:
        print(json.dumps({"code": exc.code, "message": str(exc)}), flush=True)
        return 1
    with open(path / "pages.json", "w", encoding="utf-8") as f:
        json.dump(got, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
