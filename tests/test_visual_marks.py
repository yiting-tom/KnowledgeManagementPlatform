"""標記與顏色由位置決定的部分 [D290]。用假的元素驗證，不需要 model。只有最後一個測試需要 LibreOffice。"""
import io
import json

import pytest
from jsonschema import Draft202012Validator
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_THEME_COLOR
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.util import Inches

from kmp import office, safety
from kmp.reading import reader
from kmp.types import SCHEMAS

from .test_plugins import make_ctx, plugin, records

RED, GREEN, BLUE, PURPLE = ({"name": n, "hex": h} for n, h in (("紅", "#FF0000"), ("綠", "#00B050"), ("藍", "#2E75B6"), ("紫", "#7030A0")))


def node(i, name, region=None, page=1, loc=None, **payload):
    t = {"connector": "pptx/connector", "shape": "pptx/shape"}.get(name, f"core/node.{name}")
    anchor = {"region": region, "anchor": f"shape:{i}"} if region else {}
    return {"id": i, "type": f"{t}@0", "version": {"rev": 1}, "payload": {"origin": "native", "visibility": "visible", **payload},
            "lineage": {"support": [], "locators": [{"source": "src", "page": page, "kind": "slide"} | anchor | (loc or {})]}}


def text(i, body, region, **k):
    return node(i, "text", region, text=body, role=k.pop("role", "body"), **k)


def boxes(body, region):
    """每個字平均分配在 region 的寬度內。"""
    w = (region[2] - region[0]) / len(body)
    return [[ch, region[0] + w * i, region[1], region[0] + w * (i + 1), region[3]] for i, ch in enumerate(body) if ch.strip()]


def run_marks(nodes, letters=(), answers=("",), pages=(1,), image=True):
    blobs, buf = {"assets/letters": json.dumps(list(letters)).encode()}, io.BytesIO()
    Image.new("RGB", (1440, 810), "white").save(buf, "PNG")
    blobs["assets/page"] = buf.getvalue()
    images = [node(f"img{p}", "page_image", page=p, asset="assets/page", media_type="image/png", width=1440, height=810, text_boxes="assets/letters") for p in pages]
    _, module, cfg = plugin("extract_marks")
    ctx = make_ctx(blobs, list(answers))
    result = module.run(ctx, (images if image else []) + nodes, [], cfg)
    for d in result.outputs:
        assert not list(Draft202012Validator(SCHEMAS[d.type]).iter_errors(d.payload))
    accounted = {s["id"] for d in result.outputs for s in d.support} | {d.input_id for d in result.dropped}
    assert {n["id"] for n in nodes} <= accounted | {n["id"] for n in nodes if result.checks}
    return result, ctx.calls


BODY, AT = "膜厚 45.2 nm 超過上限", [0.1, 0.4, 0.5, 0.46]


def test_position_decides_which_words_are_circled():
    letters = boxes(BODY, AT)
    hit = [c for c in letters if c[0] in "5.2"]  # 只圈到數字的後半：補成整個數字
    oval = node("o", "shape", [hit[0][1], 0.39, hit[-1][3], 0.47], geometry="ellipse")
    result, calls = run_marks([text("t", BODY, AT), oval], letters)
    assert not calls and [(d.payload["origin"], d.payload["mark"], d.payload["target_text"], d.payload["members"]) for d in result.outputs] == [
        ("program", "circle", "45.2", ["o", "t"])]
    # 圖片上的圈只有看圖才知道標到什麼：仍問 model
    picture = node("p", "picture", [0.1, 0.5, 0.6, 0.9], asset="assets/page", media_type="image/png")
    reply = json.dumps({"marks": [{"id": "m1", "mark": "circle", "note": "右側的閥門"}], "checked": []})
    result, calls = run_marks([picture, node("o", "shape", [0.4, 0.6, 0.5, 0.7], geometry="ellipse")], letters, [reply])
    assert len(calls) == 1 and result.outputs[0].payload["origin"] == "model"


def dot(i, x, y, color, geometry="ellipse", page=1, side=0.02):
    return node(i, "shape", [x, y, x + side, y + side * 1.78], page=page, geometry=geometry, fill=color)


def said(nodes, **k) -> list[str]:
    """程式寫出的句子。沒有問 model。"""
    result, calls = run_marks(nodes, **k)
    assert not calls and all(d.payload["origin"] == "program" for d in result.outputs)
    every = nodes + records(result, plugin("extract_marks")[0], [*nodes, *(node(f"img{p}", "page_image") for p in (1, 2, 3))])
    read = reader(every)
    return [read(n) for n in every[len(nodes):]]


def names(*texts, x=0.2):
    return [text(f"t{i}", t, [x, 0.2 + 0.1 * i, x + 0.2, 0.26 + 0.1 * i]) for i, t in enumerate(texts)]


def test_lights_say_the_color_beside_the_text():
    rows, hues = names("甲", "乙", "丙"), (GREEN, RED, GREEN)
    left = [dot(f"d{i}", 0.17, 0.21 + 0.1 * i, c, "triangle") for i, c in enumerate(hues)]
    want = ["「甲」旁邊的三角形是綠色", "「乙」旁邊的三角形是紅色", "「丙」旁邊的三角形是綠色"]
    assert said(rows + left) == want == said(rows + left, image=False)  # 不需要頁面影像
    # 右邊：看字真正的範圍。文字方塊比字寬，圖形在方塊裡也找得到
    right = [dot(f"d{i}", 0.25, 0.21 + 0.1 * i, c) for i, c in enumerate(hues)]
    ink = [c for i, t in enumerate("甲乙丙") for c in boxes(t, [0.21, 0.2 + 0.1 * i, 0.23, 0.26 + 0.1 * i])]
    assert said(rows + right, letters=ink) == [w.replace("三角形", "圓點") for w in want]


def test_colors_that_only_decorate_are_not_said():
    rows = names("甲", "乙", "丙", "丁")
    beside = lambda hues: [dot(f"d{i}", 0.17, 0.21 + 0.1 * i, c) for i, c in enumerate(hues)]
    assert said(rows + beside([BLUE] * 4)) == [] == said(rows + beside([GREEN] * 4))  # 同色的項目符號
    assert said(rows + beside([RED, BLUE, GREEN, PURPLE])) == []                      # 顏色輪流用
    axis = node("axis", "connector", [0.18, 0.1, 0.18, 0.7], loc={"line": [0.18, 0.1, 0.18, 0.7]}, directed=False)
    assert said(rows + beside([RED, GREEN, RED, GREEN]) + [axis]) == []               # 時間軸
    assert said([dot("alone", 0.7, 0.8, RED)]) == []                                  # 旁邊沒有文字
    logos = [n for p in (1, 2, 3) for n in (text(f"h{p}", "標題", [0.2, 0.05, 0.4, 0.12], page=p), dot(f"l{p}", 0.17, 0.06, RED, page=p))]
    assert said(logos, pages=(1, 2, 3)) == []                                         # 跨頁重複


def test_a_legend_is_quoted_and_not_interpreted():
    cells = [{"row": 0, "col": 0, "text": "站點", "header": True}, {"row": 0, "col": 1, "text": "狀態", "header": True}, {"row": 1, "col": 0, "text": "甲"}, {"row": 1, "col": 1, "text": ""}]
    table = node("tb", "table", [0.1, 0.3, 0.5, 0.5], loc={"grid": {"xs": [0.1, 0.3, 0.5], "ys": [0.3, 0.4, 0.5]}}, rows=2, cols=2, header_rows=1, cells=cells, text="")
    legend = [text("l1", "停機", [0.65, 0.3, 0.75, 0.36]), dot("k1", 0.62, 0.31, RED), text("l2", "正常", [0.65, 0.4, 0.75, 0.46]), dot("k2", 0.62, 0.41, GREEN)]
    assert said([table, dot("d1", 0.39, 0.43, RED), *legend]) == [
        "表格（列：甲；欄：狀態）的圓點是紅色，和「停機」旁邊的圖形同色", "「停機」旁邊的圓點是紅色", "「正常」旁邊的圓點是綠色"]
    # 標示的裁決（選裝）：不同顏色分開，方式寫出顏色
    nodes = [table, dot("d1", 0.39, 0.43, RED), *legend]
    result, _ = run_marks(nodes)
    every = nodes + records(result, plugin("extract_marks")[0], [*nodes, node("img1", "page_image")])
    _, module, cfg = plugin("extract_highlight")
    ctx = make_ctx({}, [json.dumps({"groups": [{"id": g, "basis": "legend", "meaning": "停機", "evidence": "停機"} for g in ("g1", "g2", "g3")]})])
    out = module.run(ctx, [n for n in every if n["type"].startswith("core/node.t") or "structure" in n["type"]], [], cfg).outputs
    assert sorted(d.payload["signal"] for d in out) == ["紅色圓點", "紅色圓點", "綠色圓點"]


def test_decor_is_not_asked():
    nodes = [text("t", "標題", [0.05, 0.05, 0.9, 0.15], role="title"), node("rule", "connector", [0.05, 0.16, 0.95, 0.16], loc={"line": [0.05, 0.16, 0.95, 0.16]}, directed=False)]
    nodes += [text("b", BODY, AT), node("under", "connector", [0.2, 0.465, 0.35, 0.465], loc={"line": [0.2, 0.465, 0.35, 0.465]}, directed=False)]
    nodes += [node(f"logo{p}", "shape", [0.3, 0.4, 0.33, 0.43], page=p, geometry="star5") for p in (1, 2, 3)]
    _, module, _ = plugin("extract_marks")
    by_page = {p: [n for n in nodes if n["lineage"]["locators"][0]["page"] == p] for p in (1, 2, 3)}
    assert module._decor(by_page)[0] == {"rule", "logo1", "logo2", "logo3"}
    result, calls = run_marks(nodes, boxes(BODY, AT), pages=(1, 2, 3))
    assert not calls and [d.payload["mark"] for d in result.outputs] == ["underline"]


def test_one_call_per_page_and_only_the_bad_target_is_dropped():
    nodes = [text("t", BODY, AT), text("u", "流量正常", [0.1, 0.6, 0.4, 0.66]), node("a", "shape", [0.2, 0.4, 0.25, 0.45], geometry="ellipse"),
             node("b", "shape", [0.2, 0.6, 0.25, 0.65], geometry="ellipse")]
    reply = lambda *t: json.dumps({"marks": [{"id": f"m{i}", "mark": "circle", "target_text": x} for i, x in enumerate(t, 1)]}, ensure_ascii=False)
    result, calls = run_marks(nodes, answers=[reply("45.2 nm", "壓力")])
    assert len(calls) == 2 and "m2 的 target_text「壓力」" in calls[1]["prompt"]  # 重問一次
    assert [d.payload["target_text"] for d in result.outputs] == ["45.2 nm"] and [c.code for c in result.checks] == ["mark_unresolved"]


def test_blocks_joins_loose_arrows_and_captions():
    a, b = text("a", "塗佈", [0.1, 0.3, 0.2, 0.4]), text("b", "曝光", [0.4, 0.3, 0.5, 0.4])
    arrow = node("ar", "connector", [0.21, 0.35, 0.39, 0.35], loc={"line": [0.21, 0.35, 0.39, 0.35]}, directed=True)
    back = node("bk", "shape", [0.22, 0.36, 0.38, 0.39], geometry="leftArrow")
    pics = [node(f"p{i}", "picture", [0.05 + 0.5 * i, 0.5, 0.45 + 0.5 * i, 0.8]) for i in (0, 1)]
    caps = [text(f"c{i}", f"說明{i}", [0.15 + 0.5 * i, 0.81, 0.35 + 0.5 * i, 0.86]) for i in (0, 1)]
    manifest, module, cfg = plugin("extract_blocks")
    nodes = [a, b, arrow, back, *pics, *caps]
    out = module.run(make_ctx({}), nodes, [], cfg).outputs
    read = reader(all_ := nodes + records(type("R", (), {"outputs": out}), manifest, nodes))
    said = "\n".join(read(n) for n in all_[len(nodes):])
    assert "流程：塗佈 → 曝光" in said and "流程：曝光 → 塗佈" in said
    assert [d.payload["members"] for d in out if d.payload["kind"] == "caption_of"] == [["c0", "p0"], ["c1", "p1"]] and "「說明0」說明的是" in said


def test_a_running_header_is_not_a_caption():
    nodes = [n for p in (1, 2, 3) for n in (
        text(f"h{p}", f"週報 p.{p}", [0.7, 0.12, 0.9, 0.16], page=p), *(node(f"p{p}{i}", "picture", [0.05 + 0.5 * i, 0.18, 0.45 + 0.5 * i, 0.5], page=p) for i in (0, 1)))]
    _, module, cfg = plugin("extract_blocks")
    assert not module.run(make_ctx({}), nodes, [], cfg).outputs
    assert module.run(make_ctx({}), nodes[:3], [], cfg).outputs  # 只出現一次的是圖說


def deck() -> bytes:
    prs = Presentation()
    prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_textbox(0, 0, Inches(3), Inches(1)).text_frame.text = "只有文字"
    s = prs.slides.add_slide(prs.slide_layouts[6])
    table = s.shapes.add_table(4, 2, Inches(1), Inches(1), Inches(4), Inches(2)).table
    for r in range(4):
        for c in range(2):
            table.cell(r, c).text = f"r{r}c{c}"
    table.cell(2, 1).fill.solid()
    table.cell(2, 1).fill.fore_color.theme_color = MSO_THEME_COLOR.ACCENT_2
    dot = s.shapes.add_shape(MSO_SHAPE.OVAL, Inches(6), Inches(1), Inches(0.3), Inches(0.3))
    dot.fill.solid()
    dot.fill.fore_color.rgb = RGBColor(0, 176, 80)
    s.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, 0, 0, Inches(1), 0)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def parse(data):
    manifest, module, cfg = plugin("extract_pptx")
    source = {"id": "src", "type": "core/source@1", "version": {"rev": 1}, "payload": {}}
    return records(module.run(make_ctx({"src": data}), [source], [], cfg), manifest)


def test_colors_come_from_the_file():
    dot_ = next(n["payload"] for n in parse(deck()) if n["payload"].get("geometry") == "ellipse")
    assert dot_["fill"]["name"] == "綠"


def test_theme_colors_of_shapes_are_known():
    """圖形常用佈景主題色。不換算時沒有顏色，燈號就讀不到 [D290]。"""
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    for i, (accent, dark) in enumerate(((MSO_THEME_COLOR.ACCENT_2, 0), (MSO_THEME_COLOR.ACCENT_3, -0.25))):
        o = s.shapes.add_shape(MSO_SHAPE.OVAL, Inches(1), Inches(1 + i), Inches(0.3), Inches(0.3))
        o.fill.solid()
        o.fill.fore_color.theme_color = accent
        o.fill.fore_color.brightness = dark
        s.shapes.add_textbox(Inches(1.4), Inches(0.95 + i), Inches(2), Inches(0.4)).text_frame.text = "甲乙"[i]
    s.shapes.add_shape(MSO_SHAPE.OVAL, Inches(5), Inches(3), Inches(3), Inches(3))  # 沒有指定顏色：樣式帶來的主題色
    buf = io.BytesIO()
    prs.save(buf)
    nodes = parse(buf.getvalue())
    assert [n["payload"]["fill"]["name"] for n in nodes if "geometry" in n["payload"]] == ["紅", "綠", "藍"]
    assert said([n for n in nodes if n["type"] != "core/node.container@0"], image=False) == ["「甲」旁邊的圓點是紅色", "「乙」旁邊的圓點是綠色"]


def test_a_box_that_differs_from_its_group_has_a_fill():
    def fills(colors, kind=MSO_SHAPE.RECTANGLE):
        prs = Presentation()
        s = prs.slides.add_slide(prs.slide_layouts[6])
        for i, c in enumerate(colors):
            b = s.shapes.add_shape(kind, Inches(0.5 + 2 * i), Inches(2), Inches(1.6), Inches(1))
            b.text_frame.text = f"第{i}"
            b.fill.solid()
            b.fill.fore_color.rgb = RGBColor.from_string(c)
        buf = io.BytesIO()
        prs.save(buf)
        return {n["payload"]["text"]: n["payload"]["fill"]["name"] for n in parse(buf.getvalue()) if "fill" in n["payload"]}
    white, red, blue, green = "FFFFFF", "C00000", "2E75B6", "00B050"
    assert fills([white, red, white, white]) == {"第1": "紅"} == fills([blue, red, blue, blue])
    assert fills([red]) == fills([red, white]) == fills([blue] * 4) == fills([red, blue, green, white]) == {}  # 橫幅、整組同色、每個都不同
    shown = text("a", "製卡", [0.1, 0.1, 0.3, 0.2], fill=RED)
    assert said([shown, {**shown, "id": "b"}], image=False) == ["「製卡」的底色是紅色"]  # 同一個方塊的第二段不重複


def test_render_only_where_the_file_is_not_enough():
    _, module, _ = plugin("extract_render")
    prs = Presentation(io.BytesIO(deck()))
    assert [module.wanted(s, prs.slide_width * prs.slide_height) for s in prs.slides] == [False, True]


def rendered(data):
    _, module, cfg = plugin("extract_render")
    return module.run(make_ctx({"src": data}), [{"id": "src", "type": "core/source@1", "version": {"rev": 1}, "payload": {}}], [], cfg)


def test_a_deck_without_shapes_does_not_start_libreoffice(monkeypatch):
    prs = Presentation()
    prs.slides.add_slide(prs.slide_layouts[1]).shapes.title.text = "只有文字"
    buf = io.BytesIO()
    prs.save(buf)
    monkeypatch.setattr(office, "convert", lambda *a, **k: pytest.fail("不應該轉檔"))
    result = rendered(buf.getvalue())
    assert not result.outputs and [(c.level, c.code) for c in result.checks] == [("info", "render_skipped")]


@pytest.mark.parametrize("code", ["converter_missing", "conversion_failed", "conversion_timeout"])
def test_a_failed_conversion_does_not_reject_the_deck(monkeypatch, code):
    monkeypatch.setattr(office, "convert", lambda *a, **k: safety.reject(code, "x"))
    result = rendered(deck())
    assert not result.outputs and [(c.level, c.code) for c in result.checks] == [("warning", "render_unavailable")] and code in result.checks[0].detail


@pytest.mark.skipif(not office.find(), reason="需要 LibreOffice")
def test_letters_have_positions():
    blobs = {"src": deck()}
    _, module, cfg = plugin("extract_render")
    (page,) = module.run(make_ctx(blobs), [{"id": "src", "type": "core/source@1", "version": {"rev": 1}, "payload": {}}], [], cfg).outputs
    assert page.support[0]["locator"]["page"] == 2  # 第 1 頁只有文字
    letters = json.loads(blobs[page.payload["text_boxes"]])
    assert "r0c0" in "".join(c[0] for c in letters) and all(0 <= v <= 1 for c in letters for v in c[1:])


# ---- 程式讀出的標記由程式寫成事實 [D290] ----

def facts_of(nodes):
    manifest, module, cfg = plugin("densify_facts")
    inputs, ctx = [n for n in nodes if n["type"].startswith("core/")], make_ctx({}, ['{"facts": [], "skipped": []}'])
    result = module.run(ctx, inputs, [], cfg)
    for d in result.outputs:
        assert not list(Draft202012Validator(SCHEMAS[d.type]).iter_errors(d.payload))
    accounted = {s["id"] for d in result.outputs for s in d.support} | {d.input_id for d in result.dropped}
    return result, [c["prompt"] for c in ctx.calls], {n["id"] for n in inputs} - accounted


def mark(i, *members, origin="program", kind="other", **payload):
    return node(i, "structure", origin=origin, kind="mark", mark=kind, members=list(members), **payload)


def by_support(result) -> dict:
    return {d.payload["text"]: [s["id"] for s in d.support] for d in result.outputs if d.payload["origin"] == "program"}


def test_program_marks_become_facts_without_the_model():
    title = text("h", "社區修繕進度", [0.1, 0.02, 0.9, 0.1], role="title")
    rows = names("電梯保養", "平日開放到晚上九點。假日提早兩小時", "簽收單要留底")
    cells = [{"row": 0, "col": 0, "text": "館", "header": True}, {"row": 0, "col": 1, "text": "狀態", "header": True}, {"row": 1, "col": 0, "text": "東館"}, {"row": 1, "col": 1, "text": "90"}]
    table = node("tb", "table", [0.6, 0.3, 0.9, 0.5], rows=2, cols=2, header_rows=1, cells=cells, text="館: 東館 | 狀態: 90")
    at = {"row": 1, "col": 1, "row_header": "東館", "col_header": "狀態"}
    marks = [mark("m1", "x1", "t0", color="綠", shape="三角形"), mark("m2", "x2", "t1", kind="circle", target_text="晚上九點"), mark("m3", "x3", "t2", kind="underline", target_text="簽收單要留底"),
             mark("m4", "x4", "tb", kind="arrow", cell=at, target_text="90"), mark("m5", "x5", "tb", cell=at, color="紅", shape="圓點", like="停機")]
    nodes = [title, *rows, table]
    result, prompts, _ = facts_of(nodes + marks)
    got = by_support(result)
    want = {"社區修繕進度：「電梯保養」旁邊的三角形是綠色": ["t0", "m1"],
            "社區修繕進度：文件用圈標出「晚上九點」，原文是「平日開放到晚上九點。」": ["t1", "m2"],
            "社區修繕進度：文件用底線標出「簽收單要留底」": ["t2", "m3"],
            "社區修繕進度：文件用箭頭指向表格（列：東館；欄：狀態）的「90」": ["tb", "m4"],
            "社區修繕進度：表格（列：東館；欄：狀態）的圓點是紅色，和「停機」旁邊的圖形同色": ["tb", "m5"]}
    assert {k: v for k, v in got.items() if k in want} == want
    plain, before, _ = facts_of(nodes)
    assert prompts == before  # 提示和沒有標記時逐位元組相同
    assert [vars(d) for d in result.outputs if not {s["id"] for s in d.support} & {m["id"] for m in marks}] == [vars(d) for d in plain.outputs]
    # 有標記的句子不能遮住「整頁沒有事實」
    assert "no_fact" in {c.code for c in facts_of([title, rows[0], marks[0]])[0].checks}
    # model 讀出的標記照舊送給 model
    _, prompts, _ = facts_of([title, *rows, mark("m1", "x1", "t1", origin="model", kind="circle", target_text="晚上九點")])
    assert "[structure] 被圈起來：「平日開放到晚上九點。假日提早兩小時」的「晚上九點」" in prompts[0]


def test_marks_in_empty_cells_are_part_of_the_row():
    """一句寫「無」、一句寫「紅色」時，綜合會當成矛盾。"""
    def table(status, note=""):
        cells = [{"row": 0, "col": c, "text": t, "header": True} for c, t in enumerate(("設備", "目前情形", "備註"))]
        cells += [{"row": r, "col": c, "text": t} for r, row in enumerate((("投影機", status, note), ("白板", "", "")), 1) for c, t in enumerate(row)]
        loc = {"kind": "slide", "anchor": "shape:9", "grid": {"xs": [0.1, 0.4, 0.6, 0.9], "ys": [0.2, 0.3, 0.4, 0.5]}}
        return node("tb", "table", [0.1, 0.2, 0.9, 0.5], loc=loc, rows=3, cols=3, header_rows=1, cells=cells, text="…")
    at = lambda row, col: {"row": row, "col": col, "row_header": ["", "投影機", "白板"][row], "col_header": ["設備", "目前情形", "備註"][col]}
    title = text("h", "二樓", [0.1, 0.02, 0.9, 0.1], role="title")
    red, green = mark("m1", "x1", "tb", cell=at(1, 1), color="紅", shape="方塊"), mark("m2", "x2", "tb", cell=at(2, 1), color="綠", shape="圓點", like="正常")
    tick, row = mark("m3", "x3", "tb", kind="check", cell=at(2, 2)), mark("m4", "x4", "tb", kind="frame", cell=at(1, 0), target_text="投影機", note="標到整列")
    result, _, left = facts_of([title, table(""), red, green, tick, row])
    assert by_support(result) == {"二樓：設備：投影機；目前情形：紅色方塊；備註：無": ["tb", "m1"], "二樓：設備：白板；目前情形：綠色圓點（和「正常」旁邊的圖形同色）；備註：勾": ["tb", "m2", "m3"],
                                  "二樓：文件用框標出表格（列：投影機；欄：設備）的「投影機」（標到整列）": ["tb", "m4"]} and not left
    # 列的位置還在：標記與表格指到同一個地方
    from kmp_platform.pipeline import _locators
    (loc,) = _locators(result.outputs[0].support, {n["id"]: n for n in (table(""), red | {"lineage": {"locators": [{"source": "src", "page": 1, "kind": "slide"}]}})})
    assert loc["range"] == "A2:C2" and loc["region"] == [0.1, 0.3, 0.9, 0.4]
    # 儲存格有文字時照舊另外寫一句。沒有標記的表格不變
    plain = [vars(d) for d in facts_of([title, table("90")])[0].outputs]
    got = facts_of([title, table("90"), red])[0].outputs
    assert [vars(d) for d in got[:2]] == plain and got[2].payload["text"] == "二樓：表格（列：投影機；欄：目前情形）的方塊是紅色"
    assert [d["payload"]["text"] for d in plain] == ["二樓：設備：投影機；目前情形：90；備註：無", "二樓：設備：白板；目前情形：無；備註：無"]


def test_checked_boxes_are_not_asked_again():
    """model 只看到「□是 □否」時會猜勾了哪一個，所以題目與選項不送。貼上去的勾的描述與 OCR 也不送。"""
    rows = names("是否空腹：□是 □否", "身高", "聽力", "其他內容要照常問 model")
    tick = node("v", "ocr", [0.2, 0.2, 0.22, 0.22], origin="ocr", target="p1", target_type="picture", text="V", lines=[])
    result, prompts, left = facts_of([*rows, text("g", "✓", [0.3, 0.2, 0.32, 0.24]), tick, mark("m1", "g", "t0", kind="check", checked=["否"], unchecked=["是"]),
                                      mark("m2", "p1", "s1", "s2", "t1", "t2", kind="check", checked=["身高"], unchecked=["聽力"])])
    assert by_support(result) == {"是否空腹：已勾選「否」；未勾選「是」": ["g", "t0", "m1"], "方格勾選：已勾選「身高」；未勾選「聽力」": ["t1", "t2", "m2"],
                                  "其他內容要照常問 model": ["t3"]}  # 假的 model 沒有寫 t3，程式用原文補上
    assert "n1 [body] 其他內容要照常問 model" in prompts[0] and "n2 [" not in prompts[0] and not left


def test_many_marks_on_a_page_are_joined():
    rows = [text(f"t{i}", f"設備{i:02d}", [0.2, 0.01 * i, 0.3, 0.01 * i + 0.01]) for i in range(45)]
    result, _, _ = facts_of(rows + [mark(f"m{i}", f"x{i}", f"t{i}", color="綠", shape="圓點") for i in range(45)])
    got = by_support(result)
    assert len(got) == 20 + 3 and [c.code for c in result.checks if c.level == "info"] == ["fact_marks_joined"]
    assert all(any(f"「設備{i:02d}」旁邊的圓點是綠色" in k and {f"t{i}", f"m{i}"} <= set(v) for k, v in got.items()) for i in range(45))  # 沒有遺失


def test_mark_facts_are_not_merged_as_a_series():
    """綜合階段的程式彙整把數值相近的紀錄合成一句。標記的句子不能被合成，否則顏色會不見。"""
    from kmp import series
    rows = [f"巡檢：機台：{i} 號機；讀值：{50 + i % 7}；狀態：{'綠紅'[i % 2]}色圓點" for i in range(30)]
    for one in series.find([{"key": str(i), "text": t, "topic": "巡檢", "table": "tb", "row": i, "place": ("s", 1), "estimate": False} for i, t in enumerate(rows)], 5)["series"]:
        assert ("綠色圓點" in str(one)) != ("紅色圓點" in str(one))  # 顏色不同的列不在同一個序列
    for lines in ([f"巡檢：「設備 {i}」旁邊的圓點是{'綠紅'[i % 2]}色" for i in range(30)], [f"巡檢：表格（列：{i} 號機；欄：狀態）的圓點是{'綠紅'[i % 2]}色" for i in range(30)]):
        assert not series.find([{"key": str(i), "text": t, "topic": "巡檢", "table": None, "row": None, "place": ("s", 1), "estimate": False} for i, t in enumerate(lines)], 5)["series"]
