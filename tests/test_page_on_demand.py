"""整頁解讀只在需要時呼叫 model [D152]：假的元素組合 → 該不該看。"""
import copy
import io
import json

from PIL import Image, ImageDraw

from .test_plugins import make_ctx, plugin

manifest, module, CFG = plugin("extract_page")


def node(i, kind, region=None, **payload):
    t = {"connector": "pptx/connector", "shape": "pptx/shape"}.get(kind, f"core/node.{kind}")
    return {"id": i, "type": f"{t}@0", "version": {"rev": 1}, "payload": {"origin": "native", **payload},
            "lineage": {"support": [], "locators": [{"source": "src", "page": 1} | ({"region": region} if region else {})]}}


def png(draw=None, bg="white") -> bytes:
    im = Image.new("RGB", (400, 300), bg)
    if draw:
        draw(ImageDraw.Draw(im))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


IMAGE = node("img", "page_image", media_type="image/png", asset="assets/page")
TITLE = node("t", "text", [0.05, 0.05, 0.95, 0.15], text="後續行動", role="body")
TABLE = node("tb", "table", [0.06, 0.25, 0.92, 0.6], text="項目 | 負責單位")
COLUMN = [IMAGE, TITLE, node("line", "connector", [0.05, 0.15, 0.95, 0.15], directed=False), TABLE,
          node("b", "text", [0.06, 0.65, 0.9, 0.72], text="• 第一點"), node("c", "text", [0.06, 0.74, 0.9, 0.8], text="• 第二點")]


def reasons(nodes, image=None):
    return module.reasons(nodes, image or png(), CFG)


def test_text_and_native_table_in_one_column_is_skipped():
    assert reasons(COLUMN) == []
    # 整頁的背景色塊不算圖形；背景色不是白色也一樣
    bg = node("bg", "shape", [0, 0, 1, 1], geometry="rect")
    assert reasons(COLUMN + [bg], png(bg="#203040")) == []
    # 連接線接上兩個圖形：關係已由 blocks 的 flow 決定
    assert reasons(COLUMN + [node("f", "connector", [0.3, 0.62, 0.5, 0.64], directed=True, **{"from": "shape:1", "to": "shape:2"})]) == []


def test_signals_that_need_the_page_read():
    cases = {
        "有圖片": node("p", "picture", [0.1, 0.62, 0.4, 0.9]),
        "有圖表": node("ch", "chart", [0.1, 0.62, 0.4, 0.9]),
        "沒有文字的圖形": node("s", "shape", [0.05, 0.3, 0.5, 0.4], geometry="rect"),
        "沒有接上兩個圖形的箭頭": node("a", "connector", [0.5, 0.3, 0.7, 0.5], directed=True),
        "左右並排": node("side", "text", [0.93, 0.3, 0.99, 0.45], text="唯一重工的批號"),
    }
    for want, extra in cases.items():
        got = reasons(COLUMN + [extra])
        assert got and want.replace("左右並排", "左右並排的元素") in "".join(got), (want, got)
    # 疊在表格上、同一個圖形拆成兩段文字（範圍相同）不算並排
    assert reasons(COLUMN + [node("b2", "text", [0.06, 0.65, 0.9, 0.72], text="同一框的第二段")]) == []


def test_content_outside_every_element():
    ocr = lambda *lines: node("o", "ocr", target="img", lines=[{"text": t, "bbox": b, "confidence": 0.9} for t, b in lines])
    # OCR 讀到的字都在元素裡：不算；有一行落在元素以外：要看
    assert reasons(COLUMN + [ocr(("後續行動", [0.1, 0.06, 0.3, 0.12]))]) == []
    got = reasons(COLUMN + [ocr(("後續行動", [0.1, 0.06, 0.3, 0.12]), ("右下角的手寫註記", [0.8, 0.88, 0.98, 0.95]))])
    assert got == ["OCR 讀到元素以外的文字：右下角的手寫註記"]
    # 畫在頁面上卻沒有成為元素的圖形（沒有字）：以頁面影像找出元素範圍以外的非背景區域
    blob = png(lambda d: d.rectangle([300, 260, 390, 295], fill="black"))
    assert "非背景區域" in reasons(COLUMN, blob)[0]
    assert reasons(COLUMN, png(lambda d: d.rectangle([40, 80, 360, 170], fill="black"))) == []  # 在表格範圍內：屬於表格
    assert reasons(COLUMN, png(lambda d: d.point((390, 290), fill="black"))) == []  # 低於門檻的雜點


def test_skipped_page_leaves_a_record_and_always_restores_reading():
    answer = json.dumps({"relations": [{"kind": "caption_of", "members": ["e1", "e3"]}], "unmatched": []})
    ctx = make_ctx({"assets/page": png()}, [answer])
    result = module.run(ctx, COLUMN, [], CFG)
    assert not ctx.calls and not result.outputs
    assert [(c.level, c.code, c.target) for c in result.checks] == [("info", "page_not_read", "img")] and "第 1 頁" in result.checks[0].detail
    assert {d.input_id: d.reason for d in result.dropped}["img"].startswith("只有文字與原生結構")
    ctx = make_ctx({"assets/page": png()}, [answer])
    result = module.run(ctx, COLUMN, [], copy.deepcopy(CFG) | {"always": True})
    assert len(ctx.calls) == 1 and [d.payload["kind"] for d in result.outputs] == ["caption_of"] and not result.checks


def test_template_content_belongs_to_every_page_but_is_no_reason_to_read():
    """範本內容一份文件一筆、每頁一個 locator [D154]：歸到每一頁；它不是需要看的理由，但它範圍內的 OCR 文字有歸屬。"""
    logo = node("logo", "picture", [0.85, 0.01, 0.98, 0.06], template="master")
    footer = node("ft", "text", [0.03, 0.93, 0.33, 0.99], text="KMP 頁尾 FOOTER-20", role="footer", template="master")
    number = node("pn", "text", [0.9, 0.93, 0.98, 0.99], text="3", role="footer", template="placeholder")
    ocr = node("o", "ocr", target="img", lines=[{"text": "KMP 頁尾 FOOTER-20", "bbox": [0.04, 0.94, 0.3, 0.98], "confidence": 0.9}])
    assert reasons(COLUMN + [logo, footer, number, ocr]) == []

    def on_pages(n, *pages):  # 框架算好的 locators：每頁一個，各自的位置
        n = copy.deepcopy(n)
        n["lineage"]["locators"] = [{"source": "src", "page": p, "region": n["lineage"]["locators"][0]["region"]} for p in pages]
        return n
    second = [copy.deepcopy(n) for n in (IMAGE, TITLE, TABLE)]
    for n in second:
        n["id"] += "-2"
        n["lineage"]["locators"][0]["page"] = 2
    answer = json.dumps({"relations": [{"kind": "group", "members": ["e1", "e2"]}], "unmatched": []})
    ctx = make_ctx({"assets/page": png()}, [answer])
    result = module.run(ctx, COLUMN + second + [on_pages(footer, 1, 2)], [], copy.deepcopy(CFG) | {"always": True})
    assert len(ctx.calls) == 2 and all("FOOTER-20" in c["prompt"] for c in ctx.calls)  # 兩頁的元素清單都有它
