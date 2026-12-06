"""內建 Extract 部件與 Densify 的單元測試：以假的 ctx 執行，不呼叫實際的 model 與 OCR，不需要儲存。"""
import copy
import hashlib
from fnmatch import fnmatchcase
import io
import json
import shutil
from types import SimpleNamespace

import pytest
import yaml
from jsonschema import Draft202012Validator
from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.opc.packuri import PackURI
from pptx.oxml import parse_xml
from pptx.util import Inches

from kmp.types import POSITION_KEYS as _POSITION_KEYS, SCHEMAS
from kmp_platform.pipeline import _locators, load_package

from .acceptance.helpers import REPO

PLUGINS = REPO / "plugins"
POSITION_KEYS = set(_POSITION_KEYS)
A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _png(color) -> io.BytesIO:
    buf = io.BytesIO()
    Image.new("RGB", (80, 60), color).save(buf, "PNG")
    buf.seek(0)
    return buf


@pytest.fixture(scope="module")
def deck() -> bytes:
    """兩頁：第 1 頁是四個方框以三條箭頭相連；第 2 頁有表格與格內圖片、群組、外框、一張獨立圖片、一張 emf。"""
    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[5])
    s1.shapes.title.text = "製程流程"
    boxes = []
    for i, name in enumerate(["塗佈", "曝光", "顯影", "蝕刻"]):
        box = s1.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.5 + 2.3 * i), Inches(3), Inches(1.6), Inches(0.8))
        box.text_frame.text = name
        boxes.append(box)
    for a, b in zip(boxes, boxes[1:]):
        c = s1.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, 0, 0, 0, 0)
        c.begin_connect(a, 3)
        c.end_connect(b, 1)
        c.line._get_or_add_ln().append(parse_xml(f'<a:tailEnd xmlns:a="{A}" type="triangle"/>'))

    s2 = prs.slides.add_slide(prs.slide_layouts[5])
    s2.shapes.title.text = "量測結果"
    table = s2.shapes.add_table(3, 2, Inches(0.5), Inches(1.5), Inches(4), Inches(1.5)).table
    for r, row in enumerate([["機台", "管制圖"], ["ETCH-01", ""], ["ETCH-02", "正常"]]):
        for c, v in enumerate(row):
            table.cell(r, c).text = v
    s2.shapes.add_picture(_png("red"), Inches(2.7), Inches(2.05), Inches(1.5), Inches(0.4))  # 疊在第 1 列第 1 欄
    group = s2.shapes.add_group_shape()
    for i, t in enumerate(["甲", "乙"]):
        group.shapes.add_textbox(Inches(5 + i), Inches(1.5), Inches(0.8), Inches(0.4)).text_frame.text = t
    s2.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(5), Inches(3), Inches(4), Inches(2))  # 沒有文字的外框
    s2.shapes.add_textbox(Inches(5.2), Inches(3.2), Inches(2), Inches(0.5)).text_frame.text = "注意：良率 92.5%"
    s2.shapes.add_picture(_png("blue"), Inches(0.5), Inches(4), Inches(3), Inches(2.5))
    emf = s2.shapes.add_picture(_png("green"), Inches(8), Inches(6), Inches(1), Inches(1))
    part = s2.part.related_part(emf._element.blip_rId)  # python-pptx 不能直接加 emf：把這張圖的 part 改成 emf
    part.partname, part._content_type = PackURI("/ppt/media/image99.emf"), "image/x-emf"
    part._blob = b"not an image"  # 轉不了檔的情況
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def plugin(name: str):
    path = PLUGINS / name
    manifest, module = load_package(path)
    defaults = yaml.safe_load((path / "defaults.yaml").read_text(encoding="utf-8")) if (path / "defaults.yaml").exists() else {}
    return manifest, module, defaults


def records(result, manifest, inputs=()) -> list[dict]:
    """把 plugin 交回的 Draft 補成 record，供下一個 plugin 當輸入（框架的工作，這裡只做到測試夠用）。"""
    by_id = {r["id"]: r for r in inputs}
    return [{"id": f"{manifest['name']}#{i}", "type": d.type, "payload": d.payload,
             "lineage": {"support": d.support, "inputs": [], "locators": _locators(d.support, by_id)},
             "acl": {"project": "p", "classification": "C"}, "state": "active",
             "version": {"rev": 1, "at": "", "producer": {"plugin": manifest["name"], "plugin_version": manifest["version"]}, "fingerprint": "sha256:x"}}
            for i, d in enumerate(result.outputs)]


def feed(manifest, nodes) -> list[dict]:
    """框架只把 plugin 認領的 type 交給它。"""
    return [n for n in nodes if any(fnmatchcase(n["type"], t) for t in manifest["input_types"])]


def make_ctx(blobs: dict, answers=(), ocr=lambda image: []):
    """假的 ctx。answers：model 依序回覆的文字，用完後重複最後一個；calls 記下每次呼叫。"""
    calls, queue = [], list(answers)

    def call(model, messages, *, cache=True, **options):
        calls.append({"model": model, "prompt": messages[0]["content"][0]["text"], "cache": cache, **options})
        return queue.pop(0) if len(queue) > 1 else queue[0]

    def put(data, media_type):
        blobs[name := f"assets/{hashlib.sha256(data).hexdigest()}"] = data
        return name
    return SimpleNamespace(model=SimpleNamespace(call=call), ocr=SimpleNamespace(read=lambda engine, image, media_type: ocr(image)),
                           blob=SimpleNamespace(read=blobs.__getitem__, put=put), log=lambda *a, **k: None, metric=lambda *a: None, calls=calls)


def kind(r) -> str:
    return r["type"].split("@")[0].split("/")[-1].split(".")[-1]


def at(r) -> dict:
    return r["lineage"]["locators"][0]


def parse(data: bytes, render: bool = False):
    """render：先把頁面轉成影像（需要 LibreOffice），解析時用它看表格在畫面上的樣子。"""
    blobs = {"src": data}
    source = {"id": "src", "type": "core/source@1", "version": {"rev": 1}, "payload": {}}
    images = []
    if render:
        manifest, module, cfg = plugin("extract_render")
        images = records(module.run(make_ctx(blobs), [source], [], cfg), manifest)
    manifest, module, cfg = plugin("extract_pptx")
    result = module.run(make_ctx(blobs), [source, *images], [], cfg)
    return SimpleNamespace(nodes=records(result, manifest), images=images, checks=result.checks, blobs=blobs, source=source)


@pytest.fixture(scope="module")
def parsed(deck):
    return parse(deck)


def test_parse_puts_position_in_locator_only(parsed):
    assert {kind(n) for n in parsed.nodes} == {"container", "text", "table", "picture", "connector", "shape"}
    for n in parsed.nodes:
        (support,) = n["lineage"]["support"]
        assert support["id"] == "src" and support["locator"]["kind"] == "slide" and not POSITION_KEYS & n["payload"].keys()
        assert kind(n) == "container" or all(0 <= v <= 1 for v in support["locator"]["region"])
        assert n["type"].startswith("pptx/") or (n["payload"]["origin"], n["payload"]["visibility"]) == ("native", "visible")
        assert not n["type"].startswith("core/") or not list(Draft202012Validator(SCHEMAS[n["type"]]).iter_errors(n["payload"]))
    assert [(at(n)["page"], n["payload"]["title"]) for n in parsed.nodes if kind(n) == "container"] == [(1, "製程流程"), (2, "量測結果")]
    assert [n["payload"]["text"] for n in parsed.nodes if n["payload"].get("role") == "title"] == ["製程流程", "量測結果"]
    orders = [[at(n)["order"] for n in parsed.nodes if at(n)["page"] == page] for page in (1, 2)]
    assert all(o == list(range(len(o))) for o in orders)  # 輸出順序即閱讀順序


def test_parse_table_is_one_node_with_cells(parsed):
    (table,) = [n["payload"] for n in parsed.nodes if kind(n) == "table"]
    assert (table["rows"], table["cols"], table["header_rows"]) == (3, 2, 1) and len(table["cells"]) == 6
    assert table["text"] == "機台: ETCH-01 | 管制圖: \n機台: ETCH-02 | 管制圖: 正常"  # 每列帶表頭
    assert [c["text"] for c in table["cells"] if c.get("header")] == ["機台", "管制圖"]


def test_parse_connectors_cells_groups_and_emf(parsed):
    links = [n["payload"] for n in parsed.nodes if kind(n) == "connector"]
    assert [(c["from_text"], c["to_text"], c["directed"]) for c in links] == [("塗佈", "曝光", True), ("曝光", "顯影", True), ("顯影", "蝕刻", True)]
    assert all(c["from"].startswith("shape:") for c in links)  # 兩端以 anchor 表示
    pics = [n["payload"] for n in parsed.nodes if kind(n) == "picture"]
    assert [p.get("cell") and (p["cell"]["row"], p["cell"]["col"], p["cell"]["row_header"], p["cell"]["col_header"], p["cell"]["source"])
            for p in pics] == [(1, 1, "ETCH-01", "管制圖", "overlay"), None, None]
    assert [p["media_type"] for p in pics] == ["image/png", "image/png", "image/x-emf"]  # 轉不了的格式仍有 node
    assert [(c.level, c.code, c.detail) for c in parsed.checks] == [("warning", "unsupported_image", "第 2 張投影片")]
    grouped = [n for n in parsed.nodes if at(n).get("anchor", "").startswith("group:")]
    assert [g["payload"]["text"] for g in grouped] == ["甲", "乙"] and len({at(g)["anchor"].split("/")[0] for g in grouped}) == 1
    assert at(grouped[0])["region"][0] == pytest.approx(0.5, abs=0.01)  # 群組內的座標已換算回投影片（5 吋 / 10 吋）


def test_blocks(parsed):
    manifest, module, cfg = plugin("extract_blocks")
    inputs = feed(manifest, parsed.nodes)
    result = module.run(make_ctx({}), inputs, [], cfg)
    by_id = {n["id"]: n for n in inputs}
    blocks = {b.payload["kind"]: b for b in result.outputs}
    assert sorted(blocks) == ["cell", "contain", "flow", "group"] and len(result.outputs) == 4
    assert all(b.type == "core/node.structure@0" and b.payload["origin"] == "program" for b in result.outputs)
    flow = blocks["flow"].payload
    assert [(e["from_text"], e["to_text"], e["directed"]) for e in flow["edges"]] == [("塗佈", "曝光", True), ("曝光", "顯影", True), ("顯影", "蝕刻", True)]
    assert [by_id[m]["payload"]["text"] for m in flow["members"] if kind(by_id[m]) == "text"] == ["塗佈", "曝光", "顯影", "蝕刻"]
    assert all(by_id[e["from"]]["payload"]["text"] == e["from_text"] for e in flow["edges"])
    assert [s["id"] for s in blocks["flow"].support] == flow["members"]  # support 指向成員
    assert [(c["row"], c["col"], c["source"]) for c in blocks["cell"].payload["cells"]] == [(1, 1, "overlay")]
    assert [by_id[m]["payload"]["text"] for m in blocks["group"].payload["members"]] == ["甲", "乙"]
    contain = blocks["contain"].payload
    assert kind(by_id[contain["container"]]) == "shape"
    assert [by_id[m]["payload"].get("text") for m in contain["members"]] == [None, "注意：良率 92.5%"]
    accounted = {m for b in result.outputs for m in b.payload["members"]} | {d.input_id for d in result.dropped}
    assert accounted == set(by_id)  # 交代不變量：每筆輸入不是在某個關係裡，就是列在 dropped


OCR_LINES = [{"text": "Yield 92.5%", "bbox": [0.1, 0.1, 0.5, 0.2], "confidence": 0.97},
             {"text": "LCL", "bbox": [0.1, 0.5, 0.2, 0.6], "confidence": 0.55}]


@pytest.fixture(scope="module")
def ocred(parsed):
    manifest, module, cfg = plugin("extract_ocr")
    pics = [n for n in parsed.nodes if kind(n) == "picture"]
    result = module.run(make_ctx(parsed.blobs, ocr=lambda image: OCR_LINES), pics, [], cfg)
    return SimpleNamespace(nodes=records(result, manifest, pics), result=result, pics=pics)


def test_ocr_is_its_own_record(ocred):
    assert [o["payload"]["target"] for o in ocred.nodes] == [p["id"] for p in ocred.pics[:2]]
    assert ocred.nodes[0]["payload"]["lines"] == OCR_LINES and ocred.nodes[0]["payload"]["text"] == "Yield 92.5%\nLCL"
    assert all(o["payload"]["origin"] == "ocr" and at(o) == at(p) for o, p in zip(ocred.nodes, ocred.pics))  # 位置跟著圖片，不在 payload
    assert [(c.code, c.target) for c in ocred.result.checks] == [("ocr_low_confidence", p["id"]) for p in ocred.pics[:2]]
    assert [d.input_id for d in ocred.result.dropped] == [ocred.pics[2]["id"]]  # emf：略過並記錄原因


def figure_inputs(parsed, ocred, answer='{"type": "chart"}'):
    manifest, module, cfg = plugin("extract_figure_type")
    ctx = make_ctx(parsed.blobs, [answer])
    types = records(module.run(ctx, ocred.pics, [], cfg), manifest, ocred.pics)
    return ocred.pics + ocred.nodes + types + [n for n in parsed.nodes if kind(n) == "text"], types, ctx


def test_figure_type(parsed, ocred):
    _, types, ctx = figure_inputs(parsed, ocred)
    assert [t["payload"]["figure_type"] for t in types] == ["chart", "chart"] and "- chart：" in ctx.calls[0]["prompt"]
    assert [t["payload"]["figure_type"] for t in figure_inputs(parsed, ocred, "不確定")[1]] == ["other", "other"]


def test_figure_uses_type_prompt_ocr_and_context(parsed, ocred):
    inputs, _, _ = figure_inputs(parsed, ocred)
    manifest, module, cfg = plugin("extract_figure")
    ctx = make_ctx(parsed.blobs, ["Yield 為 92.5%，下方標示 LCL"])
    result = module.run(ctx, inputs, [], cfg)
    assert len(result.outputs) == 2 and len(ctx.calls) == 2 and not result.checks
    assert all(d.payload["origin"] == "model" and not POSITION_KEYS & d.payload.keys() for d in result.outputs)
    first = ctx.calls[0]["prompt"]
    assert "管制界限" in first  # chart 的提示詞
    assert "Yield 92.5%" in first and "投影片標題：量測結果" in first and "所在表格列：ETCH-01" in first and "所在表格欄：管制圖" in first
    supports = [{s["id"] for s in d.support} for d in result.outputs]
    assert all(p["id"] in s and o["id"] in s for p, o, s in zip(ocred.pics, ocred.nodes, supports))  # 描述與 OCR 都指向該圖片，各自一筆
    assert {d.input_id for d in result.dropped} | set().union(*supports) == {n["id"] for n in inputs}
    assert all(c["chat_template_kwargs"] == {"enable_thinking": False} for c in ctx.calls)  # 預設不推理
    ctx = make_ctx(parsed.blobs, ["Yield 為 92.5%，下方標示 LCL"])
    module.run(ctx, inputs, [], cfg | {"reasoning": True, "max_tokens": 4096})
    assert all(c["chat_template_kwargs"] == {"enable_thinking": True} and c["max_tokens"] == 4096 for c in ctx.calls)


def test_figure_retries_without_cache_when_model_sees_nothing(parsed, ocred):
    inputs, _, _ = figure_inputs(parsed, ocred)
    manifest, module, cfg = plugin("extract_figure")
    ctx = make_ctx(parsed.blobs, ["抱歉，我看不到圖片"])
    result = module.run(ctx, inputs, [], cfg)
    assert not result.outputs and [(c.level, c.code) for c in result.checks] == [("error", "figure_not_seen")] * 2
    assert [c["cache"] for c in ctx.calls] == [True, False, False] * 2  # 重問不讀快取


def test_figure_coverage_check_appends_never_replaces(parsed, ocred):
    inputs, _, _ = figure_inputs(parsed, ocred)
    manifest, module, cfg = plugin("extract_figure")
    ctx = make_ctx(parsed.blobs, ["一張管制圖"])
    result = module.run(ctx, inputs, [], cfg)
    assert len(result.outputs) == 2 and len(ctx.calls) == 4  # 每張圖片重問一次
    assert "92.5%" in ctx.calls[1]["prompt"] and "LCL" not in ctx.calls[1]["prompt"].split("沒有提到")[1]  # 低信心值的行不列入
    assert [(c.level, c.code, c.target) for c in result.checks] == [("warning", "ocr_not_covered", p["id"]) for p in ocred.pics[:2]]
    assert [d.payload["text"] for d in result.outputs] == ["一張管制圖"] * 2  # 描述仍保存
    skipped = module.run(make_ctx(parsed.blobs, ["x"]), inputs, [], cfg | {"types": cfg["types"] | {"chart": {"skip": True}}})
    assert not skipped.outputs  # 類型設定為不描述


def table_picture() -> bytes:
    """一張表格的截圖：3 列 2 欄，有格線，第 2 列第 1 欄紅底。"""
    from PIL import ImageDraw
    im = Image.new("RGB", (201, 91), "white")
    draw = ImageDraw.Draw(im)
    for r in range(3):
        for c in range(2):
            draw.rectangle([c * 100, r * 30, c * 100 + 100, r * 30 + 30], fill="#D9D9D9" if r == 0 else "red" if (r, c) == (2, 1) else "white", outline="black")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def test_figure_turns_a_table_picture_into_a_table(parsed, ocred):
    """貼圖的表格：描述之外另有一筆 core/node.table（origin: model），底色從圖片取樣，數字以 OCR 核對 [D140]。"""
    blobs = dict(parsed.blobs) | {"assets/table": table_picture()}
    pic = copy.deepcopy(ocred.pics[1]) | {"id": "pic-table"}
    pic["payload"]["asset"] = "assets/table"
    read = {"id": "ocr-table", "type": "core/node.ocr@0", "version": {"rev": 1}, "lineage": pic["lineage"],
            "payload": {"origin": "ocr", "target": pic["id"], "text": "Lot Result A1002 87",
                        "lines": [{"text": "Lot Result A1002 87", "bbox": [0, 0, 1, 1], "confidence": 0.99}]}}
    typed = {"id": "type-table", "type": "core/node.figure_type@0", "version": {"rev": 1}, "lineage": pic["lineage"],
             "payload": {"origin": "model", "target": pic["id"], "figure_type": "table"}}
    manifest, module, cfg = plugin("extract_figure")
    answer = json.dumps({"header_rows": 1, "rows": [["Lot", "Result"], ["A1001", "OK"], ["A1002", "NG"]]})
    ctx = make_ctx(blobs, ["| Lot | Result |\n| A1002 | 87 |", answer])
    result = module.run(ctx, [pic, read, typed], [], cfg)
    figure, table = result.outputs
    assert (figure.type, table.type, table.payload["origin"]) == ("core/node.figure@0", "core/node.table@0", "model")
    assert not list(Draft202012Validator(SCHEMAS[table.type]).iter_errors(table.payload))
    assert (table.payload["rows"], table.payload["cols"], table.payload["header_rows"]) == (3, 2, 1)
    assert table.payload["text"] == "Lot: A1001 | Result: OK\nLot: A1002 | Result: NG（紅底）"
    assert {(c["row"], c["col"]): c["fill"]["name"] for c in table.payload["cells"] if "fill" in c} == {(2, 1): "紅"}  # 表頭的灰底不算
    assert [s["id"] for s in table.support] == ["pic-table", "ocr-table", "type-table"]
    assert ctx.calls[1]["response_format"]["type"] == "json_schema" and ctx.calls[1]["max_tokens"] == cfg["table_max_tokens"]
    assert [(c.level, c.code) for c in result.checks] == [("warning", "table_ocr_not_covered")]  # OCR 讀到的 87 不在表格裡
    # 回覆不是每列欄數相同的表格：不讀快取重問一次，仍不合格就只留描述
    ctx = make_ctx(blobs, ["| Lot | Result | A1002 | 87 |", json.dumps({"rows": [["a", "b"], ["c"]]})])
    result = module.run(ctx, [pic, read, typed], [], cfg)
    assert [d.type for d in result.outputs] == ["core/node.figure@0"] and [c["cache"] for c in ctx.calls] == [True, True, False]
    assert [(c.level, c.code) for c in result.checks] == [("warning", "table_not_read")]
    assert not module.run(make_ctx(blobs, ["表格 A1002 87"]), [pic, read, typed], [], cfg | {"table_types": []}).outputs[1:]  # 可以關閉


def marks_deck():
    """一頁：一段文字上疊著橢圓；一條分隔線；一個蓋住文字的白色矩形。"""
    from pptx.dml.color import RGBColor
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    s.shapes.add_textbox(Inches(1), Inches(1), Inches(6), Inches(0.6)).text_frame.text = "膜厚 45.2 nm 超過上限"
    oval = s.shapes.add_shape(MSO_SHAPE.OVAL, Inches(1.8), Inches(1), Inches(1.2), Inches(0.6))
    oval.fill.background()
    s.shapes.add_textbox(Inches(1), Inches(4), Inches(6), Inches(0.6)).text_frame.text = "被蓋住一部分的文字"
    patch = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(4), Inches(4), Inches(1), Inches(0.6))
    patch.fill.solid()
    patch.fill.fore_color.rgb = RGBColor(255, 255, 255)
    buf = io.BytesIO()
    prs.save(buf)
    parsed = parse(buf.getvalue())
    inputs, image = page_inputs(parsed, 1, "extract_marks")
    return parsed, inputs, image


def test_marks_verifies_the_text_and_never_drops_silently():
    """model 指出的片段必須是原文的一段：不是就重問一次，仍不是則不產出並留下 warning [D140]。"""
    parsed, inputs, image = marks_deck()
    manifest, module, cfg = plugin("extract_marks")
    reply = lambda mark, text="": json.dumps({"marks": [{"id": "m1", "mark": mark, "target_text": text}], "checked": []}, ensure_ascii=False)
    ctx = make_ctx(parsed.blobs, [reply("circle", "45.2 nm")])
    result = module.run(ctx, inputs, [], cfg)
    (mark,) = result.outputs
    oval, text = (next(n for n in inputs if pick(n)) for pick in (lambda n: n["payload"].get("geometry") == "ellipse", lambda n: n["payload"].get("text", "").startswith("膜厚")))
    assert len(ctx.calls) == 1 and "原文：「膜厚 45.2 nm 超過上限」" in ctx.calls[0]["prompt"] and "m1 [圖形 ellipse]" in ctx.calls[0]["prompt"]
    assert "m2" not in ctx.calls[0]["prompt"]  # 蓋住文字的不透明矩形是遮蓋，不是標記
    assert mark.payload == {"origin": "model", "visibility": "visible", "kind": "mark", "mark": "circle", "members": [oval["id"], text["id"]],
                            "target_text": "45.2 nm"}
    assert not list(Draft202012Validator(SCHEMAS[mark.type]).iter_errors(mark.payload)) and not result.checks
    assert [s["id"] for s in mark.support] == [image["id"], oval["id"], text["id"]]

    ctx = make_ctx(parsed.blobs, [reply("circle", "45.3 nm")])  # 原文沒有這一段
    result = module.run(ctx, inputs, [], cfg)
    assert not result.outputs and len(ctx.calls) == 2 and "不是原文裡的一段" in ctx.calls[1]["prompt"]
    assert [(c.level, c.code, c.target) for c in result.checks] == [("warning", "mark_unresolved", image["id"])] and "第 1 張投影片" in result.checks[0].detail
    ctx = make_ctx(parsed.blobs, [reply("circle", "45.3 nm"), reply("circle", "45.2 nm")])  # 重問後改對
    assert [d.payload["target_text"] for d in module.run(ctx, inputs, [], cfg).outputs] == ["45.2 nm"]
    result = module.run(make_ctx(parsed.blobs, [reply("none")]), inputs, [], cfg)  # 只是裝飾：不產出，也不必警告
    assert not result.outputs and not result.checks
    assert {d.input_id for d in result.dropped} | {image["id"], oval["id"]} == {n["id"] for n in inputs}  # 每筆輸入都有交代


def test_marks_options_come_from_the_text():
    manifest, module, _ = plugin("extract_marks")
    assert module.options("判定：□ 合格　□ 不合格　☐ 待確認") == ["合格", "不合格", "待確認"]
    assert module.options("沒有方格") == [] and module.options("□□") == []


def page_inputs(parsed, page=2, reader="extract_page"):
    image = {"id": f"img{page}", "type": "core/node.page_image@0", "version": {"rev": 1},
             "payload": {"origin": "native", "visibility": "visible", "asset": "assets/page", "media_type": "image/png", "width": 80, "height": 60},
             "lineage": {"locators": [{"source": "src", "page": page, "kind": "slide"}]}}
    parsed.blobs["assets/page"] = _png("white").getvalue()
    manifest, _, _ = plugin(reader)
    return [image] + [n for n in feed(manifest, parsed.nodes) if at(n)["page"] == page], image


def test_page_outputs_one_structure_per_relation(parsed):
    inputs, image = page_inputs(parsed)
    manifest, module, cfg = plugin("extract_page")
    answer = json.dumps({"relations": [{"kind": "emphasis", "members": ["e1"], "note": "紅框"}, {"kind": "caption_of", "members": ["e1", "e2"]}],
                         "unmatched": ["右下角的浮水印"]}, ensure_ascii=False)
    ctx = make_ctx(parsed.blobs, [f"```json\n{answer}\n```"])
    (emphasis, caption, extra), ids = module.run(ctx, inputs, [], cfg).outputs, {n["id"] for n in inputs}
    assert len(ctx.calls) == 1 and "e1 [text]" in ctx.calls[0]["prompt"] and ctx.calls[0]["response_format"]["type"] == "json_schema"
    assert [(d.type, d.payload["kind"], d.payload["origin"]) for d in (emphasis, caption)] == [
        ("core/node.structure@0", "emphasis", "model"), ("core/node.structure@0", "caption_of", "model")]
    assert emphasis.payload["note"] == "紅框" and len(caption.payload["members"]) == 2
    for d in (emphasis, caption):  # 成員都是該頁已存在的元素；support 含頁面影像與成員
        assert set(d.payload["members"]) <= ids and [s["id"] for s in d.support] == [image["id"], *d.payload["members"]]
    # 沒有元素對應的內容：model 對頁面影像的描述
    assert (extra.type, extra.payload["target"], extra.payload["figure_type"], extra.payload["text"]) == ("core/node.figure@0", image["id"], "page", "右下角的浮水印")


def test_page_does_not_repeat_what_marks_already_said(parsed):
    """標記解讀已經說明過的元素，整頁解讀不再回報為強調 [D140]。"""
    inputs, image = page_inputs(parsed)
    elems = sorted((n for n in inputs if "region" in at(n)), key=lambda n: (at(n)["region"][1], at(n)["region"][0]))
    mark = {"id": "mark1", "type": "core/node.structure@0", "version": {"rev": 1}, "lineage": {"locators": [{"source": "src", "page": 2}]},
            "payload": {"origin": "model", "kind": "mark", "mark": "frame", "members": [elems[0]["id"], elems[1]["id"]]}}
    manifest, module, cfg = plugin("extract_page")
    answer = json.dumps({"relations": [{"kind": "emphasis", "members": ["e1", "e2"]}, {"kind": "emphasis", "members": ["e2", "e3"]}], "unmatched": []})
    ctx = make_ctx(parsed.blobs, [answer])
    result = module.run(ctx, inputs + [mark], [], cfg)
    assert "mark：e1、e2" in ctx.calls[0]["prompt"]
    assert [len(set(d.payload["members"]) & set(mark["payload"]["members"])) for d in result.outputs] == [1]  # 只剩有新成員的那一筆


def test_page_retries_then_drops_bad_references(parsed):
    inputs, image = page_inputs(parsed)
    manifest, module, cfg = plugin("extract_page")
    bad = json.dumps({"relations": [{"kind": "group", "members": ["e1", "e999"]}, {"kind": "emphasis", "members": ["e2"]}], "unmatched": []})
    ctx = make_ctx(parsed.blobs, [bad])
    result = module.run(ctx, inputs, [], cfg)
    assert len(ctx.calls) == 2 and "e999" in ctx.calls[1]["prompt"]
    assert [d.payload["kind"] for d in result.outputs] == ["emphasis"]
    assert [(c.level, c.code, c.target) for c in result.checks] == [("warning", "layout_bad_ref", image["id"])]


def test_densify_merges_page_and_renders_relations(parsed, ocred):
    manifest, module, cfg = plugin("extract_blocks")
    inputs = feed(manifest, parsed.nodes)
    blocks = records(module.run(make_ctx({}), inputs, [], cfg), manifest, inputs)
    emphasis = {"id": "rel1", "type": "core/node.structure@0", "version": {"rev": 1}, "lineage": {"locators": [{"source": "src", "page": 1}]},
                "payload": {"origin": "model", "kind": "emphasis", "note": "紅框",
                            "members": [next(n["id"] for n in parsed.nodes if n["payload"].get("text") == "曝光")]}}
    exposure, coating = (next(n["id"] for n in parsed.nodes if n["payload"].get("text") == t) for t in ("曝光", "塗佈"))
    relation = lambda i, **payload: {"id": i, "type": "core/node.structure@0", "version": {"rev": 1}, "lineage": {"locators": [{"source": "src", "page": 1}]},
                                     "payload": {"origin": "model", "kind": "mark", **payload}}
    marks = [relation("m1", mark="circle", members=["shape-x", exposure], target_text="曝"),
             relation("m2", mark="check", members=["shape-y", coating], checked=["合格"], unchecked=["退回", "保留"]),
             relation("m3", mark="arrow", members=["line-z", "table-t"], target_text="NG", cell={"row": 2, "col": 1, "row_header": "ETCH-02", "col_header": "結果"})]
    manifest, densify, _ = plugin("densify_basic")
    inputs = feed(manifest, parsed.nodes + blocks + ocred.nodes) + [emphasis, *marks]
    assert not [n for n in inputs if n["type"].startswith("pptx/")]  # 下游不讀格式專屬的 type
    one, two = densify.run(make_ctx({}), inputs, [], {}).outputs
    assert "製程流程" in one.payload["text"] and "流程：塗佈 → 曝光" in one.payload["text"] and "被強調：「曝光」（紅框）" in one.payload["text"]
    assert "被圈起來：「曝光」的「曝」" in one.payload["text"] and "方格勾選：已勾選「合格」；未勾選「退回」、「保留」" in one.payload["text"]
    assert "被箭頭指向：表格（列：ETCH-02；欄：結果）的「NG」" in one.payload["text"]
    assert "機台: ETCH-01 |" in two.payload["text"] and "圖中文字（OCR）：Yield 92.5%" in two.payload["text"]
    assert {s["id"] for u in (one, two) for s in u.support} == {n["id"] for n in inputs}


@pytest.mark.skipif(not shutil.which("soffice"), reason="需要 LibreOffice")
def test_render_one_image_per_page(parsed):
    manifest, module, cfg = plugin("extract_render")
    result = module.run(make_ctx(parsed.blobs), [parsed.source], [], cfg)
    assert [d.support[0]["locator"] for d in result.outputs] == [{"page": 1, "kind": "slide"}, {"page": 2, "kind": "slide"}]
    assert all(parsed.blobs[d.payload["asset"]][:4] == b"\x89PNG" and d.payload["origin"] == "native" and "page" not in d.payload for d in result.outputs)
