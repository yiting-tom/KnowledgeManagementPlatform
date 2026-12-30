"""校驗網頁的示範與試做資料 [D292]。5 份合成檔，7 個刻意放入的錯。說明見同目錄的 README.md。

    uv run python samples/review_demo/demo.py build     # 重建 project review-demo，處理檔案，發佈並 release「校驗前」的版本
    uv run python samples/review_demo/demo.py review    # 開校驗網頁。選項和 samples/pipeline/run.py review 相同
    uv run python samples/review_demo/demo.py check     # 比對校驗前（最早 release）與校驗後（現在 release）的成品：錯的值消失、對的值出現、沒改的內容不變
    uv run python samples/review_demo/demo.py answers   # 印出刻意放入的錯與答案。試做的人先不要看
    uv run python samples/review_demo/demo.py files     # 重新產生 files/（需要 macOS 的黑體字型）
    uv run python samples/review_demo/demo.py clean

**這裡的 model 與 OCR 都是假的。** 它們照 ERRORS 固定地出錯，所以每個人看到相同的錯，改正後重跑的結果也可以重現。
其他內容照原檔回答。所以這份資料能測網頁與流程，不能測真的 model 有多準。
"""
import io
import json
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from samples.pipeline import run  # noqa: E402
from samples.pipeline.compare_search import standin  # noqa: E402

FILES = Path(__file__).parent / "files"
PROJECT = os.environ.get("KMP_PROJECT", "review-demo")
PUMP, AIR = "冷卻水泵 PX-11", "空壓機 AC-07"
TABLE = [["項目", "數值", "單位", "上限"], ["振動", "2.3", "mm/s", "4.5"], ["流量", "118", "L/min", "150"], ["馬達電流", "15.6", "A", "18"], ["軸封洩漏", "0.4", "mL/h", "2"]]
WARNING = "警報 E-41 出現時，先關閉進氣閥，再通知值班工程師。重新啟動前，要確認壓力已經降到零。"
# 每張影像：尺寸（也用來認出是哪一張），[(文字, 左, 上, 字級)]。假的 OCR 直接用這份清單，所以位置和畫面一致
SCANS = {
    (1240, 1754): [(f"{AIR} 巡檢紀錄", 120, 120, 56), (f"{AIR} 的排氣壓力為 7.1 bar，在管制範圍內。", 120, 280, 34), ("機油液位在中線，顏色正常。", 120, 380, 34),
                   ("進氣濾網壓差為 0.15 kPa，低於更換標準。", 120, 480, 34), ("巡檢日期為 2026-12-18，由日班完成。", 120, 580, 34)],
    (1240, 1755): [(f"{AIR} 處置說明", 120, 120, 56), ("散熱片每月清潔一次，清潔後紀錄溫度。", 120, 280, 34), (WARNING[:25], 120, 400, 34), (WARNING[25:], 120, 450, 34),
                   ("冷凝水排放閥已在本月更換，運作正常。", 120, 570, 34)],
    (900, 560): [(f"{AIR} 銘牌", 280, 70, 44), ("額定電壓 380 V", 130, 190, 36), ("額定電流 18.5 A", 130, 270, 36), ("額定功率 7.5 kW", 130, 350, 36), ("製造日期 2024-03", 130, 430, 36)],
}
TABLE_SIZE = (960, 420)
# 刻意放入的錯。where：檔案與頁。wrong：平台會讀到或寫出的字。right：原檔的字（漏讀與沒有根據的事實另見 kind）
ERRORS = [
    {"id": "E1", "kind": "OCR 讀錯數字", "file": "空壓機銘牌.png", "page": 1, "wrong": "額定電流 13.5 A", "right": "額定電流 18.5 A"},
    {"id": "E2", "kind": "OCR 讀錯數字", "file": "空壓機巡檢掃描.pdf", "page": 1, "wrong": "0.75 kPa", "right": "0.15 kPa"},
    {"id": "E3", "kind": "表格一格讀錯", "file": "冷卻水泵週報.pptx", "page": 2, "wrong": "2.8", "right": "2.3"},
    {"id": "E4", "kind": "漏讀一段", "file": "空壓機巡檢掃描.pdf", "page": 2, "wrong": "", "right": WARNING},
    {"id": "E5", "kind": "model 寫錯一筆事實", "file": "冷卻水泵週報.pptx", "page": 1, "wrong": "由 4.2 bar 上升到 3.6 bar", "right": "由 4.2 bar 下降到 3.6 bar"},
    {"id": "E6", "kind": "model 寫錯一筆事實", "file": "交接事項.md", "page": 1, "wrong": "備用機已經完成測試，可以切換", "right": "備用機尚未完成測試，先不要切換"},
    {"id": "E7", "kind": "model 多寫一筆沒有根據的事實", "file": "冷卻水泵週報.pptx", "page": 3, "wrong": "更換後的冷卻水泵已經通過客戶驗收", "right": ""},
]
MISREAD = {e["right"]: e["wrong"] for e in ERRORS[:2]}  # OCR
MISWRITTEN = {e["right"]: e["wrong"] for e in ERRORS[4:6]}  # model


# ---- 檔案 ----

def files() -> dict[str, bytes]:
    from openpyxl import Workbook
    from openpyxl.worksheet.table import Table, TableStyleInfo
    from PIL import Image, ImageDraw, ImageFont
    from pptx import Presentation
    from pptx.util import Inches, Pt

    from samples.gen_formats import fixed_zip, save_xlsx
    font = lambda size: ImageFont.truetype("/System/Library/Fonts/STHeiti Medium.ttc", size)

    def scan(size, plate=False):
        im = Image.new("RGB", size, "#E4E7EA" if plate else "#FBFAF6")
        d = ImageDraw.Draw(im)
        if plate:
            d.rounded_rectangle([40, 30, 860, 530], 20, outline="#3A414B", width=5)
        for text, x, y, pt in SCANS[size]:
            d.text((x, y), text, font=font(pt), fill="#222B38")
        return im

    def png(im, **kw):
        buf = io.BytesIO()
        im.save(buf, "PNG", **kw)
        return buf.getvalue()
    grid = Image.new("RGB", TABLE_SIZE, "white")
    d = ImageDraw.Draw(grid)
    for r, row in enumerate(TABLE):
        for c, text in enumerate(row):
            box = [c * 240, r * 84, c * 240 + 239, r * 84 + 83]
            d.rectangle(box, fill="#DDE6F0" if r == 0 else "white", outline="#8A929C")
            d.text((box[0] + 24, box[1] + 24), text, font=font(32), fill="#222B38")

    deck = Presentation()
    deck.core_properties.author = deck.core_properties.last_modified_by = "review_demo"
    deck.slide_width, deck.slide_height = Inches(13.333), Inches(7.5)

    def slide(title, lines):
        s = deck.slides.add_slide(deck.slide_layouts[5])
        s.shapes.title.text = title
        s.shapes.title.left, s.shapes.title.top, s.shapes.title.width, s.shapes.title.height = Inches(0.6), Inches(0.4), Inches(12), Inches(1)
        for i, line in enumerate(lines):
            box = s.shapes.add_textbox(Inches(0.8), Inches(1.6 + i * 0.75), Inches(11.7), Inches(0.6)).text_frame
            box.text = line
            box.paragraphs[0].font.size = Pt(24)
        return s
    slide(f"{PUMP} 週報", [f"{PUMP} 的出口壓力由 4.2 bar 下降到 3.6 bar。", f"{PUMP} 的軸承溫度為 62 °C，在管制範圍內。", "下週四停機，檢查葉輪與軸封。", "資料由設備課整理，內容全為虛構。"])
    slide(f"{PUMP} 量測值", ["量測日期為 2026-12-21，儀器已經校正。"]).shapes.add_picture(io.BytesIO(png(grid)), Inches(0.8), Inches(2.5), width=Inches(9.6))
    table = slide(f"{PUMP} 零件更換", ["更換由設備課執行，工時為 3.5 小時。"]).shapes.add_table(4, 3, Inches(0.8), Inches(2.6), Inches(9.6), Inches(2.4)).table
    for r, row in enumerate([["零件", "型號", "更換日期"], ["軸封", "SE-204", "2026-12-03"], ["軸承", "BR-6205", "2026-12-03"], ["聯軸器", "CP-18", "2026-12-04"]]):
        for c, text in enumerate(row):
            table.cell(r, c).text = text
    buf = io.BytesIO()
    deck.save(buf)

    book = Workbook()
    sheet = book.active
    sheet.title = "備品庫存"
    for row in [["料號", "品名", "庫存", "安全存量", "儲位"], *([f"SP-{101 + i}", name, stock, low, f"A-{i + 1:02d}"] for i, (name, stock, low) in enumerate(
            [("軸封 SE-204", 6, 4), ("軸承 BR-6205", 3, 4), ("聯軸器 CP-18", 2, 1), ("進氣濾網", 12, 6), ("機油 5 公升", 8, 4), ("散熱片", 1, 1), ("壓力計", 5, 2), ("排放閥", 0, 2)]))]:
        sheet.append(row)
    for col, width in zip("ABCDE", (12, 20, 10, 12, 10)):
        sheet.column_dimensions[col].width = width
    listed = Table(displayName="Stock", ref="A1:E9")  # Excel 的表格物件：平台把它當成可以查詢的清單
    listed.tableStyleInfo = TableStyleInfo(name="TableStyleLight9", showRowStripes=True)
    sheet.add_table(listed)
    old = book.create_sheet("舊資料")
    old.append(["這張表已經停用"])
    old.sheet_state = "hidden"

    pdf = io.BytesIO()
    first, second = (scan(s) for s in list(SCANS)[:2])
    first.save(pdf, "PDF", resolution=150, save_all=True, append_images=[second], creationDate=None, modDate=None)
    notes = ("# 交接事項（虛構）\n\n## 冷卻水泵 PX-11 的狀態\n\n冷卻水泵 PX-11 的備用機尚未完成測試，先不要切換。\n\n冷卻水泵 PX-11 的入口閥維持全開，出口閥開度為 60 %。\n\n"
             "## 空壓機 AC-07 的狀態\n\n空壓機 AC-07 的運轉時數為 12800 小時，距離下次保養還有 200 小時。\n\n夜班每 2 小時紀錄一次排氣溫度。\n")
    return {"冷卻水泵週報.pptx": fixed_zip(buf.getvalue()), "空壓機巡檢掃描.pdf": pdf.getvalue(), "空壓機銘牌.png": png(scan((900, 560), plate=True)),
            "備品庫存.xlsx": save_xlsx(book), "交接事項.md": notes.encode()}


# ---- 假的 OCR 與 model ----

def _swap(text: str, table: dict[str, str]) -> str:
    for right, wrong in table.items():
        text = text.replace(right, wrong)
    return text


def _lines(size) -> list[dict]:
    w, h = size
    return [{"text": _swap(t, MISREAD), "bbox": [x / w, y / h, min((x + pt * sum(0.55 if ord(c) < 128 else 1 for c in t)) / w, 1), (y + pt * 1.1) / h], "confidence": 0.97}
            for t, x, y, pt in SCANS.get(size, []) if t not in (WARNING[:25], WARNING[25:])]


def _size(data: bytes):
    """是哪一張影像。平台可能先放大再送來，所以比長寬的比例。"""
    from PIL import Image
    w, h = Image.open(io.BytesIO(data)).size
    return min([*SCANS, TABLE_SIZE], key=lambda s: abs(s[0] / s[1] - w / h))


def ocr(project, engine, image, media_type, **_):
    if (size := _size(image)) == TABLE_SIZE:
        return [{"text": t, "bbox": [(c * 240 + 24) / 960, (r * 84 + 24) / 420, (c * 240 + 150) / 960, (r * 84 + 60) / 420], "confidence": 0.97}
                for r, row in enumerate(_table()) for c, t in enumerate(row)]
    return _lines(size)


def _table():
    return [["2.8" if t == "2.3" else t for t in row] for row in TABLE]


def table(project, engine, image, media_type, **_):
    if _size(image) != TABLE_SIZE:
        return []
    return [{"rows": 5, "cols": 4, "header_rows": 1, "bbox": [0, 0, 1, 1], "cells": [{"row": r, "col": c, "text": t} for r, row in enumerate(_table()) for c, t in enumerate(row)]}]


def document(project, engine, data, media_type, **_):
    """單頁 PDF：由頁面高度認出是哪一頁。"""
    height = float(re.search(rb"/MediaBox\s*\[\s*0(?:\.0)?\s+0(?:\.0)?\s+[\d.]+\s+([\d.]+)", data)[1])
    size = min(list(SCANS)[:2], key=lambda s: abs(s[1] * 72 / 150 - height))
    return {"width": 595.2, "height": height, "ocr": True, "items": [
        {"ref": f"#/texts/{i}", "label": "section_header" if i == 0 else "text", "bbox": l["bbox"], "text": l["text"]} for i, l in enumerate(_lines(size))]}


def call(project, model, messages, *, allowed, cache=True, **options):
    content = messages[-1]["content"]
    prompt = content if isinstance(content, str) else "\n".join(p.get("text", "") for p in content)
    if '{"type": "類型名稱"}' in prompt:
        return json.dumps({"type": "text" if "單獨上傳" in prompt else "table"}), "stand-in"
    if not isinstance(content, str) and any(p["type"] == "image_url" for p in content):
        read = re.search(r"OCR 讀到的圖中文字[^：]*：(.*?)(?=\n請|\n\S{2,8}：|\n\n|\Z)", prompt, re.S)
        return "圖上的文字：" + "，".join((read[1] if read else "").split("\n")) + "。", "stand-in"
    if '"facts"' in prompt:
        return _facts(prompt), "stand-in"
    if '"insights"' in prompt:
        return _insights(prompt), "stand-in"
    of = lambda text: PUMP if "冷卻水泵" in text else AIR if "空壓機" in text else "備品庫存" if "SP-" in text or "備品" in text else "交接與其他事項"
    if '"assign"' in prompt:  # 失去成員的主題沒有說明，所以只認名稱
        code = {label: c for c, label in re.findall(r"^(t\d+) (.+?)：", prompt, re.M)}
        return json.dumps({"assign": [{"unit": u, "topic": code.get(of(t))} for u, t in re.findall(r"^(u\d+) (.+)$", prompt, re.M)]}), "stand-in"
    return standin(prompt, of), "stand-in"


def _facts(prompt: str) -> str:
    title = re.search(r"這一頁的主題：(.*)", prompt)[1]
    named = [m for m in (PUMP, AIR) if m in title]
    machine = named[0] if len(named) == 1 else ""
    out, skipped = [], []
    for code, role, text in re.findall(r"^(n\d+) \[([^\]]*)\] (.+)$", prompt, re.M):
        if role in ("title", "heading"):
            skipped.append({"ref": code, "reason": "標題"})
            continue
        text = _swap(text, MISWRITTEN)
        out.append({"text": text if not machine or machine in text else f"{machine}：{text}", "refs": [code]})
        if "零件更換" in title and "設備課執行" in text:
            out.append({"text": f"{ERRORS[6]['wrong']}。", "refs": [code]})
    return json.dumps({"facts": out, "skipped": skipped}, ensure_ascii=False)


def _insights(prompt: str) -> str:
    """表格的列合成一句重點，其他每筆事實一句。"""
    facts = re.findall(r"^(f\d+) 〔[^〕]*〕 (.*)$", prompt, re.M)
    rows = [c for c, t in facts if "；" in t]
    out = [{"kind": "point", "statement": t, "refs": [c]} for c, t in facts if c not in rows]
    if rows:
        out.append({"kind": "point", "statement": "數值與庫存以表格的內容為準。", "refs": rows})
    return json.dumps({"insights": out, "dropped": []}, ensure_ascii=False)


def fake() -> None:
    """把這個行程的 gateway 換成假的。只影響這個行程。"""
    from kmp_platform import gateway
    gateway.call, gateway.ocr, gateway.table, gateway.document = call, ocr, table, document
    os.environ.pop("KMP_EMBED_URL", None)  # 只用關鍵字檢索，結果才能重現


# ---- 指令 ----

def clean(project: str) -> None:
    """刪除 project，與校驗網頁存在本機的紀錄：工作狀態、送出的結果、每頁的時間。"""
    import shutil
    from kmp_platform import control, review
    if dp := control.data_project(project):
        review.set_policy(project, "none", by="review_demo")  # 政策不隨 project 刪除。重建時要先發佈校驗前的版本
        shutil.rmtree(REPO / "out" / "review" / dp["key"], ignore_errors=True)
    run.clean(project)


def build(project: str = PROJECT) -> str:
    from kmp_platform import control, review
    fake()
    control.init()
    if control.data_project(project):
        clean(project)
    res = run.build(sorted(map(str, FILES.iterdir())), project=project)
    if res["failed"]:
        raise RuntimeError(f"處理失敗：{res['failed']}")
    version = run.release(f"{project}/knowledge")
    review.set_policy(project, "all", by="review_demo")  # 校驗後的版本要全部看過才能發佈。校驗前的版本在這之前已經發佈
    return version


def texts(project: str, version: str) -> dict[str, list[str]]:
    """一個內容版本裡每個部件的文字。"""
    from kmp_platform import review_web
    out = {}
    for item in review_web.snapshot(f"{project}/knowledge", version):
        out.setdefault(item["part"], []).append(review_web.said(item["type"], item["payload"]))
    return out


def check(project: str = PROJECT) -> list[str]:
    """比對最早 release 與現在 release 的版本。回傳每一項的結果，X 開頭的表示不符。"""
    from kmp_platform import artifact as registry
    from kmp_platform import review_web
    name = f"{project}/knowledge"
    released = [v["version"] for v in registry.versions(name)]
    old, new = released[0], registry.resolve(name)["version"]
    before, after = texts(project, old), texts(project, new)
    out = [f"校驗前 {old}，校驗後 {new}"]
    parts = [p for p in after if p != "report"]
    flat = lambda t: {p: re.sub(r"[\s，,;；|]|項目：", "", "\n".join(t.get(p, []))) for p in parts}
    a, b = flat(before), flat(after)
    clean_ = lambda s: re.sub(r"[\s，,;；|]", "", s)
    for e in ERRORS:
        wrong, right = ("振動數值：2.8", "振動數值：2.3") if e["id"] == "E3" else (clean_(e["wrong"]), clean_(e["right"]))
        was = any(wrong in t for t in a.values()) if wrong else not any(right in t for t in a.values())
        left = [p for p in parts if wrong and wrong in b[p]]
        ok = was and not left and (not right or any(right in t for t in b.values()))
        out.append(f"{'O' if ok else 'X'} {e['id']} {e['kind']}：校驗前{'有' if was else '沒有'}這個錯，校驗後{'仍有錯的部件 ' + '、'.join(left) if left else '沒有錯的值' if not right else '有對的值' if ok else '沒有對的值'}")
    # 沒改的內容不變：evidence 是由檔案寫出的句子。消失的每一句都要含一個錯，新增的每一句都要和一個錯有關
    was, now = (set(t["evidence"]) for t in (before, after))
    about = [x for e in ERRORS if e["id"] != "E3" for x in (e["wrong"], e["right"]) if x] + ["振動", "2.8", "2.3"]
    odd = [t for t in was ^ now if not any(clean_(x) in clean_(t) for x in about)]
    out.append(f"{'X' if odd else 'O'} 沒改的內容：{len(was & now)} 句相同，{len(was - now)} 句消失，{len(now - was)} 句新增" + (f"，和放入的錯無關的 {odd}" if odd else "。消失與新增的都和放入的錯有關"))
    site = review_web.Site(project, run.artifacts(project), REPO / "out" / "review")
    names = {i: s["payload"]["filename"] for i, s in site.book()["sources"].items()}
    out += [f"  {t['reviewer']}：{names.get(t['source'], t['source'])} 第 {t['page']} 頁，{t['seconds']} 秒，開啟 {t['opened']} 次{'' if t['passed_at'] else '，沒有通過'}" for t in site.times()]
    return out


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    if cmd == "files":
        FILES.mkdir(exist_ok=True)
        for name, data in files().items():
            (FILES / name).write_bytes(data)
        print(f"已寫入 {FILES}")
    elif cmd == "build":
        print(f"已 release {PROJECT}/knowledge@{build()}。下一步：uv run python samples/review_demo/demo.py review")
    elif cmd == "review":
        fake()
        return run.cli_review(argv[1:], project=PROJECT)
    elif cmd == "check":
        print("\n".join(lines := check()))
        return int(any(line.startswith("X") for line in lines))
    elif cmd == "answers":
        for e in ERRORS:
            print(f"{e['id']}  {e['file']} 第 {e['page']} 頁：{e['kind']}\n    平台寫的：{e['wrong'] or '（沒有這一段）'}\n    原檔：{e['right'] or '（沒有這件事）'}")
    elif cmd == "clean":
        clean(PROJECT)
        print(f"已刪除 {PROJECT} 與它的成品")
    else:
        print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
