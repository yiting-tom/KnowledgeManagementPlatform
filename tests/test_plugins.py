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


def make_ctx(blobs: dict, answers=(), ocr=lambda image: [], table=lambda image: []):
    """假的 ctx。answers：model 依序回覆的文字，用完後重複最後一個；或是函式 prompt -> 回覆。calls 記下每次呼叫。"""
    calls, queue = [], answers if callable(answers) else list(answers)

    def call(model, messages, *, cache=True, **options):
        calls.append({"model": model, "prompt": messages[0]["content"][0]["text"], "cache": cache, **options})
        if callable(queue):
            return queue(messages[0]["content"][0]["text"])
        return queue.pop(0) if len(queue) > 1 else queue[0]

    def put(data, media_type):
        blobs[name := f"assets/{hashlib.sha256(data).hexdigest()}"] = data
        return name
    return SimpleNamespace(model=SimpleNamespace(call=call), ocr=SimpleNamespace(read=lambda engine, image, media_type: ocr(image),
                                                                                 table=lambda engine, image, media_type: table(image)),
                           blob=SimpleNamespace(read=blobs.__getitem__, put=put), log=lambda *a, **k: None, metric=lambda *a: None, calls=calls,
                           map=lambda fn, items: [fn(i) for i in items])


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


def _cell(row, col, text, fill="FFFFFF", **span):
    return {"row": row, "col": col, "rowspan": 1, "colspan": 1, "text": text, "bbox": [0, 0, 1, 1], "fill": fill} | span


def table_inputs(ocred, lines):
    """一張被分類為表格的圖片（頁面上的位置是第一張圖的），加上它的 OCR 與類型。"""
    pic = copy.deepcopy(ocred.pics[1]) | {"id": "pic-table"}
    read = {"id": "ocr-table", "type": "core/node.ocr@0", "version": {"rev": 1}, "lineage": pic["lineage"],
            "payload": {"origin": "ocr", "target": pic["id"], "text": "\n".join(l["text"] for l in lines), "lines": lines}}
    typed = {"id": "type-table", "type": "core/node.figure_type@0", "version": {"rev": 1}, "lineage": pic["lineage"],
             "payload": {"origin": "model", "target": pic["id"], "figure_type": "table"}}
    return [pic, read, typed]


def test_table_image_merged_cells_and_fills(parsed, ocred):
    """貼圖的表格由辨識引擎還原（origin: ocr），合併的表頭只出現一次，底色經 keep_fills [D143]。"""
    found = [{"bbox": [0.1, 0.2, 0.9, 0.8], "rows": 4, "cols": 3, "header_rows": 2, "cells": [
        _cell(0, 0, "機台", "D9D9D9", rowspan=2), _cell(0, 1, "膜厚", "D9D9D9", colspan=2), _cell(1, 1, "中心", "D9D9D9"), _cell(1, 2, "邊緣", "D9D9D9"),
        _cell(2, 0, "ETCH-01"), _cell(2, 1, "45.2"), _cell(2, 2, "47.9", "FF0000"),
        _cell(3, 0, "ETCH-02", "EAF1FB"), _cell(3, 1, "44.8", "EAF1FB"), _cell(3, 2, "45.1", "EAF1FB")]}]
    inputs = table_inputs(ocred, [{"text": "ETCH-01", "bbox": [0.1, 0.5, 0.3, 0.6], "confidence": 0.99}])
    manifest, module, cfg = plugin("extract_table_image")
    sent = []
    ctx = make_ctx(parsed.blobs, table=lambda image: sent.append(image) or found)
    result = module.run(ctx, inputs, [], cfg)
    [table] = result.outputs
    assert sent == [parsed.blobs[inputs[0]["payload"]["asset"]]] and not ctx.calls  # 不呼叫 model
    assert (table.type, table.payload["origin"]) == ("core/node.table@0", "ocr") and manifest["deterministic"]
    assert not list(Draft202012Validator(SCHEMAS[table.type]).iter_errors(table.payload))
    assert (table.payload["rows"], table.payload["cols"], table.payload["header_rows"]) == (4, 3, 2)
    assert [c for c in table.payload["cells"] if c["text"] == "膜厚"] == [{"row": 0, "col": 1, "text": "膜厚", "colspan": 2, "header": True}]
    assert {(c["row"], c["col"]): c["fill"]["name"] for c in table.payload["cells"] if "fill" in c} == {(2, 2): "紅"}  # 表頭灰底、整列淺藍不算
    assert table.payload["text"].splitlines()[0] == "機台: ETCH-01 | 膜厚 / 中心: 45.2 | 膜厚 / 邊緣: 47.9（紅底）"
    assert [s["id"] for s in table.support] == ["pic-table", "ocr-table", "type-table"] and not result.checks
    region = at(inputs[0])["region"]  # 表格在圖片中的範圍換算到頁面
    assert table.support[0]["within"]["region"] == [round(region[0] + (region[2] - region[0]) * 0.1, 4), round(region[1] + (region[3] - region[1]) * 0.2, 4),
                                                    round(region[0] + (region[2] - region[0]) * 0.9, 4), round(region[1] + (region[3] - region[1]) * 0.8, 4)]


def test_table_image_two_tables_and_uncovered_ocr(parsed, ocred):
    """一張圖兩張表各一筆；表格範圍內的 OCR 行不在表格裡時記 warning，範圍外的不算。"""
    found = [{"bbox": [0, 0, 1, 0.4], "rows": 2, "cols": 2, "header_rows": 0, "cells": [_cell(0, 0, "Lot"), _cell(0, 1, "Qty"), _cell(1, 0, "L001"), _cell(1, 1, "25")]},
             {"bbox": [0, 0.6, 1, 1], "rows": 2, "cols": 1, "header_rows": 1, "cells": [_cell(0, 0, "Tool"), _cell(1, 0, "T-11")]}]
    lines = [{"text": "L001 25", "bbox": [0, 0.2, 1, 0.3], "confidence": 0.99},  # 跨兩格的一行：算有
             {"text": "Table 2", "bbox": [0, 0.45, 0.3, 0.55], "confidence": 0.99},  # 兩張表之間的標題：不在範圍內
             {"text": "T-12", "bbox": [0, 0.9, 0.3, 1], "confidence": 0.99},  # 引擎漏了一列
             {"text": "?", "bbox": [0, 0.9, 0.3, 1], "confidence": 0.3}]  # 信心值低：不核對
    manifest, module, cfg = plugin("extract_table_image")
    result = module.run(make_ctx(parsed.blobs, table=lambda image: found), table_inputs(ocred, lines), [], cfg)
    assert [(t.payload["rows"], t.payload["cols"], t.payload["header_rows"]) for t in result.outputs] == [(2, 2, 1), (2, 1, 1)]  # 引擎沒標表頭：第一列
    assert [(c.level, c.code, c.target) for c in result.checks] == [("warning", "table_ocr_not_covered", "pic-table")]


def test_table_image_no_table_and_not_a_table(parsed, ocred):
    """引擎沒有找到表格：不產出，記 table_not_read。不是表格類型的圖片不送辨識。"""
    manifest, module, cfg = plugin("extract_table_image")
    inputs = table_inputs(ocred, [])
    result = module.run(make_ctx(parsed.blobs), inputs, [], cfg)
    assert not result.outputs and [(c.code, c.target) for c in result.checks] == [("table_not_read", "pic-table")]
    assert {d.input_id for d in result.dropped} == {n["id"] for n in inputs}
    inputs[2]["payload"]["figure_type"] = "chart"
    called = []
    result = module.run(make_ctx(parsed.blobs, table=lambda image: called.append(1) or []), inputs, [], cfg)
    assert not result.outputs and not result.checks and not called


def test_figure_no_longer_turns_tables_into_tables(parsed, ocred):
    """圖片描述只產出描述；表格改由 core.extract.table_image 處理 [D143]。"""
    manifest, module, cfg = plugin("extract_figure")
    ctx = make_ctx(parsed.blobs, ["| Lot | Result |"])
    result = module.run(ctx, table_inputs(ocred, []), [], cfg)
    assert [d.type for d in result.outputs] == ["core/node.figure@0"] and len(ctx.calls) == 1
    assert manifest["output_types"] == ["core/node.figure@0"]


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


def test_basic_unit_carries_tables():
    """頁單元帶結構化的表格（Compose 讀不到 Extract）：哪一張表、表頭、每列各欄的值；合併儲存格的值放進它涵蓋的每一格。"""
    from kmp import tables
    cell = lambda r, c, text, **more: {"row": r, "col": c, "text": text, **more}
    cells = [cell(0, 0, "批號", rowspan=2), cell(0, 1, "量測結果", colspan=2), cell(1, 1, "CD"), cell(1, 2, "判定"),
             cell(2, 0, "L01", rowspan=2), cell(2, 1, "45.2"), cell(2, 2, " OK "), cell(3, 1, ""), cell(3, 2, "NG")]
    table = _node("t", "table", **tables.finish(4, 3, cells, 2))
    title = _node("h", "text", text="量測", role="title")
    _, densify, _ = plugin("densify_basic")
    (unit,) = densify.run(make_ctx({}), [title, table], [], {}).outputs
    assert unit.payload["tables"] == [{"node": "t", "headers": ["批號", "量測結果 / CD", "量測結果 / 判定"],
                                       "rows": [["L01", "45.2", "OK"], ["L01", "", "NG"]]}]
    (plain,) = densify.run(make_ctx({}), [title], [], {}).outputs
    assert "tables" not in plain.payload  # 沒有表格的頁，payload 與之前相同


def _node(i, type_, page=1, at_=None, **payload):
    return {"id": i, "type": f"core/node.{type_}@0", "version": {"rev": 1}, "payload": {"origin": "native", **payload},
            "lineage": {"support": [], "locators": [{"source": "src", "page": page} | (at_ or {})]}}


def test_facts_split_tables_by_row_without_the_model():
    """表格逐列成為事實 [D139]：帶多層表頭、空白寫「無」、合併儲存格註明同上同左、位置指到該列。"""
    from kmp import tables
    cell = lambda r, c, text, **more: {"row": r, "col": c, "text": text, **more}
    cells = [cell(0, 0, "批號", rowspan=2), cell(0, 1, "量測結果", colspan=2), cell(1, 1, "CD"), cell(1, 2, "判定"),
             cell(2, 0, "L01", rowspan=2), cell(2, 1, "45.2"), cell(2, 2, "OK"),
             cell(3, 1, ""), cell(3, 2, "NG", fill={"name": "紅", "hex": "#FF0000"}), cell(4, 0, "L02"), cell(4, 1, "44.8", colspan=2)]
    grid = {"xs": [0.1, 0.3, 0.5, 0.7], "ys": [0.2, 0.3, 0.4, 0.5, 0.6]}  # 最後一列在影像上看不到
    table = _node("t", "table", at_={"region": [0.1, 0.2, 0.7, 0.6], "grid": grid}, **tables.finish(5, 3, cells, 2))
    title = _node("h", "text", text="量測", role="title")
    manifest, module, cfg = plugin("densify_facts")
    ctx = make_ctx({}, ['{"facts": [], "skipped": [{"ref": "n1", "reason": "只有主題名稱"}]}'])
    result = module.run(ctx, [title, table], [], cfg)
    assert [d.payload["text"] for d in result.outputs] == [
        "量測：批號：L01；量測結果 / CD：45.2；量測結果 / 判定：OK",
        "量測：批號：L01（同上）；量測結果 / CD：無；量測結果 / 判定：NG（紅底）",
        "量測：批號：L02；量測結果 / CD：44.8；量測結果 / 判定：44.8（同左）"]
    assert all(d.payload["origin"] == "program" and d.payload["topic"] == "量測" for d in result.outputs)
    assert not any(list(Draft202012Validator(SCHEMAS[d.type]).iter_errors(d.payload)) for d in result.outputs)
    assert "45.2" not in ctx.calls[0]["prompt"]  # 表格不交給 model
    rows = records(result, manifest, [title, table])
    assert [at(r).get("region") for r in rows] == [[0.1, 0.4, 0.7, 0.5], [0.1, 0.5, 0.7, 0.6], [0.1, 0.2, 0.7, 0.6]]  # 看不到的列退回整張表
    assert [at(r)["range"] for r in rows] == ["A3:C3", "A4:C4", "A5:C5"] and not any("grid" in at(r) for r in rows)
    assert [(d.input_id, d.reason) for d in result.dropped] == [("h", "只有主題名稱")]

    plain = _node("p", "table", **tables.finish(1, 2, [cell(0, 0, "甲"), cell(0, 1, "乙")]))  # 只有一列：判斷不出表頭
    result = module.run(make_ctx({}), [plain], [], cfg)
    assert [d.payload["text"] for d in result.outputs] == ["甲 | 乙"] and [(c.level, c.code, c.target) for c in result.checks] == [("warning", "table_header_unclear", "p")]


def test_facts_from_the_model_are_verified():
    """引用的代號要存在、數字與代號要出自引用的元素；不通過的不產出 [D139]。"""
    nodes = [_node("h", "text", text="蝕刻異常", role="title"),
             _node("a", "text", text="CH_PRESS 達 92 mTorr（UCL 85），觸發 ALM-2031", role="body"),
             _node("b", "text", text="停機 7.5 hr", role="body"),
             _node("c", "text", text="講者備忘：先講背景", role="note", visibility="retained", retained_as="notes"),
             _node("d", "text", text="第 3 頁", role="footer")]
    manifest, module, cfg = plugin("densify_facts")
    fact = lambda text, *refs: {"text": text, "refs": list(refs)}
    reply = lambda *facts, skipped=(): json.dumps({"facts": list(facts), "skipped": [{"ref": r, "reason": "頁碼"} for r in skipped]}, ensure_ascii=False)
    ctx = make_ctx({}, [reply(fact("蝕刻異常：CH_PRESS 達 92 mTorr，超過 UCL 85", "n2"), fact("蝕刻異常觸發的警報是 ALM-2031", "n2"),
                              fact("蝕刻異常：停機 8 hr", "n3"),               # 數字不在引用的元素裡
                              fact("蝕刻異常：CH_PRESS 達 92 mTorr", "n3"),    # 引用錯了元素
                              fact("蝕刻異常：停機很久", "n9"),                # 不存在的代號
                              fact("講者打算先講背景", "n4"), skipped=["n1"])])
    result = module.run(ctx, nodes, [], cfg)
    prompt = ctx.calls[0]["prompt"]
    assert "這一頁的主題：蝕刻異常" in prompt and "n2 [body] CH_PRESS 達 92 mTorr" in prompt and "n4 [note] 〔備忘稿〕講者備忘" in prompt
    assert "第 3 頁" not in prompt  # 頁首頁尾不交給 model
    assert [(d.payload["text"], [s["id"] for s in d.support]) for d in result.outputs] == [
        ("蝕刻異常：CH_PRESS 達 92 mTorr，超過 UCL 85", ["a"]), ("蝕刻異常觸發的警報是 ALM-2031", ["a"]), ("〔備忘稿〕講者打算先講背景", ["c"])]
    assert [d.payload.get("retained_as") for d in result.outputs] == [None, None, "notes"]  # 沿用依據的 node 的 visibility
    assert all(d.payload["origin"] == "model" and not list(Draft202012Validator(SCHEMAS[d.type]).iter_errors(d.payload)) for d in result.outputs)
    (warning,) = result.checks
    assert (warning.level, warning.code, warning.target) == ("warning", "fact_rejected", "h") and "第 1 頁：3 筆" in warning.detail and "8" in warning.detail
    # 每個輸入都有交代：a、c 被引用，h 與 d 有略過的原因；b 沒有被引用也沒有被略過，留給框架記 input_unaccounted
    assert {s["id"] for d in result.outputs for s in d.support} == {"a", "c"} and {d.input_id for d in result.dropped} == {"h", "d"}

    result = module.run(make_ctx({}, [reply(fact("停機 8 hr", "n3"))]), nodes, [], cfg)  # 一頁沒有任何事實通過
    assert not result.outputs and [(c.level, c.code) for c in result.checks] == [("warning", "fact_rejected"), ("error", "no_fact")]
    ctx = make_ctx({}, ["不是 JSON", reply(fact("蝕刻異常：停機 7.5 hr", "n3"))])  # 回覆不是合格的 JSON：不讀快取重問一次
    assert [d.payload["text"] for d in module.run(ctx, nodes, [], cfg).outputs] == ["蝕刻異常：停機 7.5 hr"] and [c["cache"] for c in ctx.calls] == [True, False]


@pytest.mark.skipif(not shutil.which("soffice"), reason="需要 LibreOffice")
def test_render_one_image_per_page(parsed):
    manifest, module, cfg = plugin("extract_render")
    result = module.run(make_ctx(parsed.blobs), [parsed.source], [], cfg)
    assert [d.support[0]["locator"] for d in result.outputs] == [{"page": 1, "kind": "slide"}, {"page": 2, "kind": "slide"}]
    assert all(parsed.blobs[d.payload["asset"]][:4] == b"\x89PNG" and d.payload["origin"] == "native" and "page" not in d.payload for d in result.outputs)


# ---- 標示的裁決 [D145] ----
def _hl_page():
    """一頁：12 格紅底與 1 格綠底的表格、圖例、一段有螢光標示的文字、一個圈住文字的標記、純裝飾的藍色首欄。"""
    from kmp import tables
    red, green, blue = ({"name": n, "hex": h} for n, h in (("紅", "#FF0000"), ("綠", "#00B050"), ("藍", "#BDD7EE")))
    cells = [{"row": 0, "col": c, "text": t} for c, t in enumerate(["批號", "W1", "W2", "W3"])]
    for r in range(1, 6):
        cells.append({"row": r, "col": 0, "text": f"L{r}", "fill": blue})
        cells += [{"row": r, "col": c, "text": f"5{r}.{c}", **({"fill": red} if (r - 1) * 3 + c <= 12 else {"fill": green})} for c in range(1, 4)]
    table = _node("t", "table", **tables.finish(6, 4, cells))
    title = _node("h", "text", text="膜厚管制", role="title")
    legend = _node("l", "text", text="紅色：超出 UCL 50 nm　綠色：正常", role="body")
    sites = _node("s", "text", text="待確認：S2、S4 與 S5", role="body",
                  spans=[{"start": 4, "end": 6, "marks": ["highlight"], "highlight": {"name": "黃", "hex": "#FFFF00"}},
                         {"start": 7, "end": 9, "marks": ["highlight"], "highlight": {"name": "黃", "hex": "#FFFF00"}}])
    circled = _node("c", "text", text="結論是偏高", role="body")
    mark = {"id": "m", "type": "core/node.structure@0", "version": {"rev": 1}, "lineage": {"locators": [{"source": "src", "page": 1}]},
            "payload": {"origin": "model", "kind": "mark", "mark": "circle", "members": ["shape-o", "c"], "target_text": "偏高"}}
    return [title, table, legend, sites, circled, mark]


def _verdicts(**groups):
    return json.dumps({"groups": [{"id": i} | v for i, v in groups.items()]}, ensure_ascii=False)


def test_highlight_groups_and_adjudicates():
    """同一個對象上同一種標示是一組（12 格紅底一筆）；圖例、上下文產出，裝飾不產出也不警告 [D145]。"""
    manifest, module, cfg = plugin("extract_highlight")
    nodes = _hl_page()
    reply = _verdicts(g1={"basis": "decorative"}, g2={"basis": "legend", "meaning": "超出 UCL 50 nm", "evidence": "紅色：超出 UCL 50 nm"},
                      g3={"basis": "legend", "meaning": "正常", "evidence": "綠色：正常"}, g4={"basis": "context", "meaning": "待確認的站點"},
                      g5={"basis": "unknown"})
    ctx = make_ctx({}, [reply])
    result = module.run(ctx, nodes, [], cfg)
    prompt = ctx.calls[0]["prompt"]
    assert len(ctx.calls) == 1 and ctx.calls[0]["response_format"]["type"] == "json_schema" and ctx.calls[0]["chat_template_kwargs"] == {"enable_thinking": False}
    assert "g2 表格 e5 的 12 格" in prompt and "紅色底色" in prompt and "g4 文字 e3 中的「S2」「S4」：黃色螢光標示" in prompt and "g5 文字 e4 中的「偏高」：被圈起來" in prompt
    assert "e2 [body] 紅色：超出 UCL 50 nm" in prompt
    red, green, sites = result.outputs
    assert all(d.type == "core/node.structure@0" and not list(Draft202012Validator(SCHEMAS[d.type]).iter_errors(d.payload)) for d in result.outputs)
    assert red.payload == {"origin": "model", "kind": "emphasis", "members": ["t"], "signal": "紅色底色", "basis": "legend", "meaning": "超出 UCL 50 nm",
                           "evidence": "紅色：超出 UCL 50 nm", "cells": [{"row": r, "col": c} for r in range(1, 5) for c in range(1, 4)]}
    assert [s["id"] for s in red.support] == ["t", "l"]  # 依據的原文所在的元素也在 support
    assert (sites.payload["basis"], sites.payload["target_text"], "evidence" in sites.payload) == ("context", "S2、S4", False)
    assert [(c.level, c.code, c.target) for c in result.checks] == [("info", "highlight_unknown", "c")]  # 看不出來：只記 info
    assert {d.input_id: d.reason for d in result.dropped} == {"h": "沒有標示，或僅作為上下文", "c": "標示的意義看不出來", "m": "標示的意義看不出來"}


def test_highlight_verifies_evidence_and_meaning():
    """編造的圖例、原文沒有的數字：重問一次，仍不通過就不產出並記 highlight_unresolved [D145]。"""
    manifest, module, cfg = plugin("extract_highlight")
    nodes = _hl_page()[:3]  # 只剩紅底與綠底兩組
    fake = _verdicts(g1={"basis": "decorative"}, g2={"basis": "legend", "meaning": "超出規格", "evidence": "紅色：超出規格上限"},
                     g3={"basis": "context", "meaning": "低於 45 nm"})
    ctx = make_ctx({}, [fake])
    result = module.run(ctx, nodes, [], cfg)
    assert len(ctx.calls) == 2 and "g2 的 evidence「紅色：超出規格上限」不是頁面原文" in ctx.calls[1]["prompt"] and "45" in ctx.calls[1]["prompt"]
    assert not result.outputs and [(c.level, c.code, c.target) for c in result.checks] == [("warning", "highlight_unresolved", "t")] * 2
    assert "第 1 頁" in result.checks[0].detail
    fixed = _verdicts(g2={"basis": "legend", "meaning": "超出 UCL", "evidence": "紅色 ： 超出ＵＣＬ"}, g3={"basis": "decorative"})  # 全形、空白不影響比對
    result = module.run(make_ctx({}, [fake, fixed]), nodes, [], cfg)
    assert [d.payload["meaning"] for d in result.outputs] == ["超出 UCL"] and not result.checks
    assert not module.run(make_ctx({}, ["x"]), [nodes[0]], [], cfg).outputs  # 沒有標示的頁不呼叫 model


def test_emphasis_schema_requires_basis_and_evidence():
    v = Draft202012Validator(SCHEMAS["core/node.structure@0"])
    base = {"origin": "model", "kind": "emphasis", "members": ["t"]}
    assert not list(v.iter_errors(base | {"note": "紅框"}))  # 既有的強調關係仍然合格
    assert list(v.iter_errors(base | {"meaning": "超出 UCL"}))  # 有意義就要有依據
    assert list(v.iter_errors(base | {"meaning": "超出 UCL", "basis": "legend"}))  # legend 要有原文
    assert list(v.iter_errors(base | {"meaning": "超出 UCL", "basis": "guess"}))
    assert not list(v.iter_errors(base | {"meaning": "超出 UCL", "basis": "context", "signal": "紅色底色", "cells": [{"row": 1, "col": 1}]}))


def _judged(nodes):
    manifest, module, cfg = plugin("extract_highlight")
    reply = _verdicts(g1={"basis": "decorative"}, g2={"basis": "legend", "meaning": "超出 UCL", "evidence": "紅色：超出 UCL 50 nm"},
                      g3={"basis": "decorative"}, g4={"basis": "context", "meaning": "待確認"}, g5={"basis": "unknown"})
    return records(module.run(make_ctx({}, [reply]), nodes, [], cfg), manifest, nodes)


def test_reading_and_facts_carry_the_meaning():
    """頁單元寫出意義（context 用推測的語氣）；表格逐列的事實在句尾帶上該列被標示的格的意義 [D145]。"""
    from kmp.reading import reader
    nodes = _hl_page()
    red, sites = judged = _judged(nodes)
    text = reader(nodes + judged)
    assert text(red).startswith("「批號 | W1 | W2 | W3") is False and "L1／W1：51.1" in text(red)
    assert text(red).endswith("（紅色底色：表示超出 UCL）（依據頁面上的「紅色：超出 UCL 50 nm」）")
    assert text(sites).endswith("中「S2、S4」（黃色螢光標示：可能表示待確認）")
    manifest, module, cfg = plugin("densify_facts")
    ctx = make_ctx({}, ['{"facts": [], "skipped": []}'])
    result = module.run(ctx, nodes + judged, [], cfg)
    rows = [d.payload["text"] for d in result.outputs]
    assert rows[0].endswith("；W1、W2、W3的紅色底色表示超出 UCL") and rows[4] == "膜厚管制：批號：L5（藍底）；W1：55.1（綠底）；W2：55.2（綠底）；W3：55.3（綠底）"
    assert rows[3].endswith("；W1、W2、W3的紅色底色表示超出 UCL") and [s["id"] for s in result.outputs[0].support][1:] == [red["id"]]
    assert "表示超出 UCL" not in ctx.calls[0]["prompt"]  # 已寫進列的裁決不再交給 model
    assert "可能表示待確認" in ctx.calls[0]["prompt"]


def test_figure_and_page_get_the_highlights(parsed, ocred):
    """圖片描述與整頁解讀的提示詞帶入已裁決的標示；整頁解讀不重複回報 [D145]。"""
    inputs, _, _ = figure_inputs(parsed, ocred)
    pic = ocred.pics[0]
    judged = {"id": "hl", "type": "core/node.structure@0", "version": {"rev": 1}, "lineage": {"locators": [at(pic)]},
              "payload": {"origin": "model", "kind": "emphasis", "members": [pic["id"]], "signal": "被打勾", "basis": "context", "meaning": "已確認"}}
    manifest, module, cfg = plugin("extract_figure")
    ctx = make_ctx(parsed.blobs, ["Yield 為 92.5%，下方標示 LCL"])
    result = module.run(ctx, inputs + [judged], [], cfg)
    assert "作者加在這張圖片上的標示（已裁決）：被打勾：可能表示已確認" in ctx.calls[0]["prompt"] and "已裁決" not in ctx.calls[1]["prompt"]
    assert "hl" in {s["id"] for s in result.outputs[0].support}

    page, image = page_inputs(parsed)
    elems = sorted((n for n in page if "region" in at(n)), key=lambda n: (at(n)["region"][1], at(n)["region"][0]))
    judged = judged | {"payload": judged["payload"] | {"members": [elems[1]["id"]], "signal": "紅色底色", "basis": "legend", "evidence": "x"}}
    manifest, module, cfg = plugin("extract_page")
    answer = json.dumps({"relations": [{"kind": "emphasis", "members": ["e2"]}, {"kind": "emphasis", "members": ["e3"]}], "unmatched": []})
    ctx = make_ctx(parsed.blobs, [answer])
    result = module.run(ctx, page + [judged], [], cfg)
    assert "e2：紅色底色，表示已確認" in ctx.calls[0]["prompt"] and "emphasis：e2" not in ctx.calls[0]["prompt"]
    assert [d.payload["members"] for d in result.outputs] == [[elems[2]["id"]]]


def test_figure_type_classifier_settings(parsed, ocred):
    """分類的 max_tokens 與 reasoning 可設定；預設的呼叫與改動前相同（不送 chat_template_kwargs）[D145]。"""
    manifest, module, cfg = plugin("extract_figure_type")
    ctx = make_ctx(parsed.blobs, ['{"type": "chart"}'])
    module.run(ctx, ocred.pics, [], cfg)
    assert all(c["max_tokens"] == 50 and "chat_template_kwargs" not in c for c in ctx.calls)
    ctx = make_ctx(parsed.blobs, ['{"type": "chart"}'])
    module.run(ctx, ocred.pics, [], cfg | {"classifier": cfg["classifier"] | {"max_tokens": 2000, "reasoning": True}})
    assert all(c["max_tokens"] == 2000 and c["chat_template_kwargs"] == {"enable_thinking": True} for c in ctx.calls)
