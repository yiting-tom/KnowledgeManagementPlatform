"""合格檢查與 pptx 的陷阱樣本：以內建的 Extract plugin 處理 sample-03（不呼叫 model，OCR 以假的代替）。

有 LibreOffice 時頁面會真的轉成影像：表格的格線與底色、標記的對象都依影像判斷。標記的種類與文字片段由假的 model 回答。
"""
import copy
import io
import json
import re

import pytest
from PIL import Image

from kmp import office

from .acceptance.helpers import SAMPLES
from .conformance.extract import unmet, violations
from .test_plugins import at, feed, kind, make_ctx, parse, plugin, records

EXPECTED = json.loads((SAMPLES / "sample-03.expected.json").read_text(encoding="utf-8"))
RENDER = bool(office.find())  # KMP_NO_TOOLS=1 時當作沒有 LibreOffice
needs_render = pytest.mark.skipif(not RENDER, reason="需要 LibreOffice")
SEGMENTS = {"量測的結果": ("circle", "偏高"), "本週的重點": ("underline", "良率回升"), "處理的方式": ("frame", "清洗"), "風險的等級": ("highlight", "高度注意")}


def see_marks(model, messages, **options):
    """假的視覺 model：依提示詞裡的原文回答 sample-03 第 7、8 頁的標記；其餘一律不是標記。"""
    prompt = messages[0]["content"][0]["text"]
    ids, mark, text = re.findall(r"^(m\d+) \[", prompt, re.M), "none", ""
    opts = prompt.split("方格選項：")[1].split("\n")[0].split("、") if "方格選項：" in prompt else []
    for key, found in SEGMENTS.items():
        mark, text = found if key in prompt else (mark, text)
    mark = "check" if opts or "它是一張圖片" in prompt else "arrow" if "MARKCELL-40" in prompt else mark
    return json.dumps({"marks": [{"id": i, "mark": mark, "target_text": text} for i in ids],
                       "checked": [o for o in opts if o in ("合格", "重工", "否")]}, ensure_ascii=False)


@pytest.fixture(scope="module")
def trap():
    """sample-03 的 Extract 輸出：解析、版面關係、OCR（每張圖回一行固定的字）。"""
    parsed = parse((SAMPLES / "sample-03.pptx").read_bytes(), render=RENDER)
    parsed.nodes += parsed.images
    manifest, module, cfg = plugin("extract_marks")
    ctx, inputs = make_ctx(parsed.blobs), feed(manifest, parsed.nodes)
    ctx.model.call = see_marks
    parsed.marks = module.run(ctx, inputs, [], cfg)
    parsed.nodes += records(parsed.marks, manifest, inputs)
    manifest, module, cfg = plugin("extract_blocks")
    parsed.nodes += records(module.run(make_ctx({}), feed(manifest, parsed.nodes), [], cfg), manifest, parsed.nodes)
    manifest, module, cfg = plugin("extract_ocr")
    pics = [n for n in parsed.nodes if kind(n) == "picture"]
    ocr = module.run(make_ctx(parsed.blobs, ocr=lambda image: [{"text": "x", "bbox": [0, 0, 1, 1], "confidence": 0.99}]), pics, [], cfg)
    parsed.nodes += records(ocr, manifest, pics)
    for n in parsed.nodes:
        if n["payload"].get("origin") in ("ocr", "model"):
            n["version"]["producer"]["model"] = "fake"  # 框架依 gateway 的回報填寫
    return parsed


def test_sample_03_passes_conformance(trap):
    assert violations(trap.nodes, trap.blobs.__getitem__) == []


def test_sample_03_traps(trap):
    texts = [json.dumps(n["payload"], ensure_ascii=False) for n in trap.nodes]
    checks = [(c.level, c.code, c.detail) for c in trap.checks]
    leaked = json.dumps([c.detail for c in trap.checks], ensure_ascii=False)
    for t in EXPECTED["traps"]:
        on_page = "\n".join(json.dumps(n["payload"], ensure_ascii=False).replace("\\n", "\n") for n in trap.nodes if at(n)["page"] == t["slide"])
        for must in t["text"]:
            assert must in on_page, f"{t['trap']}：應出現 {must}"
        for never in t["no_text"]:
            assert not any(never in x for x in texts) and never not in leaked, f"{t['trap']}：不得出現 {never}"
        for level, code in t["checks"]:
            assert any((l, c) == (level, code) and f"第 {t['slide']} 張" in d for l, c, d in checks), f"{t['trap']}：應有 {level} {code}"
    assert {(c.level, c.code) for c in trap.checks if c.level == "info"} == {
        ("info", "excluded_off_canvas"), ("info", "excluded_hidden"), ("info", "excluded_occluded")}
    pictures = {str(page): sum(kind(n) == "picture" and at(n)["page"] == page for n in trap.nodes) for page in (3, 6)}
    assert pictures == EXPECTED["pictures"]


def test_sample_03_retained_and_roles(trap):
    retained = {}
    for n in trap.nodes:
        if n["payload"].get("visibility") == "retained":
            retained.setdefault(n["payload"]["retained_as"], set()).add(at(n)["page"])
    assert {k: sorted(v) for k, v in retained.items()} == EXPECTED["retained"]
    hidden = [n for n in trap.nodes if at(n)["page"] == 2]
    assert hidden and all(n["payload"]["visibility"] == "retained" for n in hidden)  # 隱藏的投影片：容器與每筆 node 都標記
    text = {n["payload"]["text"]: n["payload"] for n in trap.nodes if kind(n) == "text"}
    assert text["講者備忘：這一頁先講背景 NOTES-17"]["role"] == "note"
    assert (text["第一層 LEVEL1-25"]["level"], text["第二層 LEVEL2-26"]["level"]) == (1, 2)
    assert sorted(l["page"] for n in trap.nodes if n["payload"].get("text") == "機密 MASTER-19" and n["payload"]["role"] == "header"
                  for l in n["lineage"]["locators"]) == list(range(1, EXPECTED["slides"] + 1))  # 範本內容一筆（隱藏頁另一筆），locators 列出每頁
    rich = next(p for t, p in text.items() if t.startswith("底壓"))
    marked = {tuple(s["marks"]): rich["text"][s["start"]:s["end"]] for s in rich["spans"]}
    assert marked == {("sup",): "-6", ("sub",): "4", ("strike",): "45 sccm", ("bold", "color"): "NG", ("link",): "規格書"}
    assert next(s for s in rich["spans"] if "color" in s["marks"])["color"] == {"name": "紅", "hex": "#FF0000"}
    assert next(s for s in rich["spans"] if "link" in s["marks"])["link"] == "https://example.invalid/spec"
    assert "spans" not in text["整段都是粗體 ALLBOLD-28"]  # 整段同樣式不算強調


def test_sample_03_table_chart_and_pictures(trap):
    (table,) = [n["payload"] for n in trap.nodes if kind(n) == "table" and at(n)["page"] == 5]
    merged = next(c for c in table["cells"] if c["text"].startswith("量測結果"))
    assert merged["colspan"] == 2 and merged["header"] and len(table["cells"]) == 11  # 合併區只在起點格出現
    assert [c["fill"]["name"] for c in table["cells"] if "fill" in c] == ["紅", "綠", "黃"]
    (chart,) = [n["payload"] for n in trap.nodes if kind(n) == "chart"]
    assert chart["kind"] == "xy_scatter" and chart["series"][0]["points"] == [{"x": 1.0, "y": 2.0}, {"x": 3.0, "y": 4.0}]
    assert chart["axes"]["category"]["title"] == "Pressure XAXIS-31"

    image = lambda n: Image.open(io.BytesIO(trap.blobs[n["payload"]["asset"]])).convert("RGB")
    pics = {at(n)["anchor"]: n for n in trap.nodes if kind(n) == "picture" and at(n)["page"] == 3}
    cropped, rotated, _, clipped, masked, top = (image(pics[f"shape:{i}"]) for i in (3, 4, 5, 6, 7, 10))
    assert cropped.size == (400, 300)                    # 左半被裁掉
    assert rotated.height > rotated.width                # 已旋轉
    assert clipped.width == pytest.approx(400, abs=4)    # 800 寬的圖只有一半在畫布內
    assert masked.getpixel((masked.width * 3 // 4, masked.height // 2)) == (255, 255, 255)  # 被白色方塊蓋住的右半塗掉
    assert masked.getpixel((10, 10)) != (255, 255, 255)
    assert pics["shape:10"]["payload"]["alt"] == "替代文字 ALT-18"
    assert at(pics["shape:6"])["region"][2] == 1.0       # 範圍框裁到畫布
    vector = next(n for n in trap.nodes if kind(n) == "picture" and at(n)["page"] == 6 and at(n)["anchor"] == "shape:4")
    if RENDER:
        assert vector["payload"]["media_type"] == "image/png" and image(vector).width > 0  # EMF 已轉成可讀的格式
    else:  # 沒有 LibreOffice：EMF 保留原格式，留 unsupported_image
        assert vector["payload"]["media_type"] == "image/x-emf"


def test_sample_03_embedded_workbook_and_big_table(trap):
    """嵌入的活頁簿由程式讀出；大表格的空白格保留。兩者都不需要頁面影像。"""
    native = [t for t in EXPECTED["tables"] if t["origin"] == "native" and t["slide"] in (9, 11)]
    assert not unmet({"tables": [t | {"fills": {}} if t["slide"] == 11 and not RENDER else t for t in native]}, trap.nodes)
    sheet = next(n["payload"] for n in trap.nodes if kind(n) == "table" and at(n)["page"] == 9)
    assert sheet["origin"] == "native" and [c["formula"] for c in sheet["cells"] if "formula" in c] == ["=AVERAGE(B3:B4)", "=AVERAGE(C3:C4)"]
    assert [(c["text"], c["rowspan"]) for c in sheet["cells"] if "rowspan" in c] == [("機台 XLSX-37", 2)]
    assert not [c for c in trap.checks if c.code == "unsupported_embedded"]
    big = next(n for n in trap.nodes if kind(n) == "table" and at(n)["page"] == 11)
    assert "欄0: L17 | 欄1:  | 欄2: 17.2 | 欄3: 17.3" in big["payload"]["text"]  # 空白格留著位置


@needs_render
def test_sample_03_fills_follow_the_page_image(trap):
    """底色取自頁面影像：佈景主題色讀得到；表頭與隔列變色不算；列被文字撐高後仍對到正確的格。"""
    assert not unmet({"tables": [t for t in EXPECTED["tables"] if t["origin"] == "native"]}, trap.nodes)
    big = next(n for n in trap.nodes if kind(n) == "table" and at(n)["page"] == 11)
    grid = at(big)["grid"]
    assert len(grid["xs"]) == 11 and 18 < len(grid["ys"]) < 32  # 超出頁面的列沒有格線
    file_height = (at(big)["region"][3] - at(big)["region"][1]) / 31
    assert grid["ys"][18] - grid["ys"][17] > 1.2 * file_height  # 畫面上的列比檔案裡記的高


@needs_render
def test_sample_03_marks(trap):
    assert not unmet({"marks": EXPECTED["marks"]}, trap.nodes) and not trap.marks.checks
    marks = [n for n in trap.nodes if n["payload"].get("kind") == "mark"]
    assert len(marks) == len(EXPECTED["marks"]) and all(n["payload"]["origin"] == "model" for n in marks)
    arrow = next(n["payload"] for n in marks if n["payload"]["mark"] == "arrow")
    assert arrow["cell"] == {"row": 2, "col": 1, "row_header": "MARK-B", "col_header": "結果"} and arrow["target_text"] == "MARKCELL-40"
    drawn = next(n for n in marks if n["payload"].get("checked") == ["重工"])
    kinds = sorted(kind(next(m for m in trap.nodes if m["id"] == i)) for i in drawn["payload"]["members"])
    assert kinds == ["picture"] + ["shape"] * 3 + ["text"] * 3  # 小貼圖的勾、三個方格、三段選項文字
    by_id = {n["id"]: n for n in trap.nodes}
    for n in marks:  # support：頁面影像與成員
        assert [s["id"] for s in n["lineage"]["support"]][1:] == n["payload"]["members"] and kind(by_id[n["lineage"]["support"][0]["id"]]) == "page_image"
    covering = [n for n in trap.nodes if kind(n) == "shape" and n["payload"].get("covers")]
    assert covering and not {n["id"] for n in covering} & {m for n in marks for m in n["payload"]["members"]}  # 遮蓋用的矩形不是標記


@pytest.mark.parametrize("name, damage, expect", [
    ("位置寫進 payload", lambda ns: next(n for n in ns if kind(n) == "text")["payload"].update(page=3), "schema"),
    ("沒有來源位置", lambda ns: next(n for n in ns if kind(n) == "text")["lineage"].update(locators=[]), "沒有來源位置"),
    ("謊報 native", lambda ns: next(n for n in ns if kind(n) == "ocr")["payload"].update(origin="native"), "native"),
    ("OCR 沒有 model", lambda ns: next(n for n in ns if kind(n) == "ocr")["version"]["producer"].pop("model"), "gateway"),
    ("空的文字", lambda ns: next(n for n in ns if kind(n) == "text")["payload"].update(text=""), "schema"),
    ("重複的 node", lambda ns: ns.append(copy.deepcopy(next(n for n in ns if kind(n) == "text")) | {"id": "dup"}), "完全相同"),
    ("儲存格重疊", lambda ns: next(n for n in ns if kind(n) == "table")["payload"]["cells"].append({"row": 0, "col": 2, "text": "x"}), "重疊"),
    ("儲存格超出", lambda ns: next(n for n in ns if kind(n) == "table")["payload"]["cells"].append({"row": 9, "col": 0, "text": "x"}), "超出"),
    ("成員不存在", lambda ns: next(n for n in ns if kind(n) == "structure")["payload"]["members"].append("ghost"), "成員不存在"),
    ("標記的文字不在原文", lambda ns: [n["payload"].update(target_text="不存在的字") for n in ns
                                       if n["payload"].get("kind") == "mark" and "target_text" in n["payload"] and "cell" not in n["payload"]], "原文的一段"),
    ("target 不存在", lambda ns: next(n for n in ns if kind(n) == "ocr")["payload"].update(target="ghost"), "target 不存在"),
    ("缺容器", lambda ns: ns.remove(next(n for n in ns if kind(n) == "container" and at(n)["page"] == 4)), "container record"),
])
def test_conformance_catches_each_defect(trap, name, damage, expect):
    if name.startswith("標記") and not RENDER:
        pytest.skip("需要 LibreOffice")
    nodes = copy.deepcopy(trap.nodes)
    damage(nodes)
    found = violations(nodes, trap.blobs.__getitem__)
    assert found and any(expect in v for v in found), f"{name}：{found[:3]}"


def test_conformance_catches_uncropped_picture_and_leaked_internal_type(trap):
    nodes, blobs = copy.deepcopy(trap.nodes), dict(trap.blobs)
    cropped = next(n for n in nodes if kind(n) == "picture" and at(n)["anchor"] == "shape:3")
    buf = io.BytesIO()
    Image.new("RGB", (800, 300)).save(buf, "PNG")  # 未套用裁切的原圖
    blobs[cropped["payload"]["asset"]] = buf.getvalue()
    assert any(cropped["id"] in v and "長寬比" in v for v in violations(nodes, blobs.__getitem__))
    blobs[cropped["payload"]["asset"]] = b"broken"
    assert any("無法解碼" in v for v in violations(nodes, blobs.__getitem__))
    shape = next(n for n in trap.nodes if n["type"] == "pptx/shape@0")
    unit = {"id": "u1", "type": "core/unit.page@0", "payload": {}, "lineage": {"inputs": [shape["id"]], "support": [], "locators": []}}
    assert any("階段內部" in v for v in violations(trap.nodes, trap.blobs.__getitem__, downstream=[unit], internal={"pptx/shape@0"}))


def test_inserting_a_slide_keeps_fingerprints_of_later_content():
    """位置不在 payload，所以在最前面插入一頁，原有各頁內容的指紋不變 [D135]。"""
    from collections import Counter

    from pptx import Presentation

    from kmp_platform.pipeline import fingerprint
    prs = Presentation(SAMPLES / "sample-02.pptx")
    prs.slides.add_slide(prs.slide_layouts[6])
    ids = prs.slides._sldIdLst
    ids.insert(0, ids[-1])  # 新的一頁移到最前面
    buf = io.BytesIO()
    prs.save(buf)
    before, after = parse((SAMPLES / "sample-02.pptx").read_bytes()), parse(buf.getvalue())
    prints = lambda parsed, shift: Counter((at(n)["page"] + shift, fingerprint(n["type"], n["payload"], [])) for n in parsed.nodes)
    old, new = prints(before, 1), prints(after, 0)
    assert len(old) > 200 and not old - new  # 每一筆都在新版本的下一頁找到相同的指紋
    assert {page for page, _ in new - old} == {1}  # 多出來的只有新的那一頁


@pytest.mark.parametrize("sample", ["sample-01.pptx", "sample-02.pptx", "sample-02-v2.pptx", "sample-03.pptx"])
def test_pptx_parses_every_sample(sample):
    """不呼叫 model：解析每一份樣本都不拋例外、有圖片。螢光標示（a:highlight）沒有 oxml 類別，曾讓 sample-03 解析失敗。"""
    nodes = parse((SAMPLES / sample).read_bytes()).nodes
    pictures = [n for n in nodes if kind(n) == "picture"]
    assert pictures
    if sample == "sample-03.pptx":
        assert {str(p): sum(at(n)["page"] == p for n in pictures) for p in (3, 6)} == EXPECTED["pictures"]
        marked = next(n["payload"] for n in nodes if n["payload"].get("text") == "CD 量測：S1、S2、S3、S4")
        assert [(s["highlight"]["name"], marked["text"][s["start"]:s["end"]]) for s in marked["spans"]] == [("黃", "S2"), ("黃", "S4")]
