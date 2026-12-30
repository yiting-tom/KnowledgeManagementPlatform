"""內建 Extract 部件與 Densify 的單元測試：以假的 ctx 執行，不呼叫實際的 model 與 OCR，不需要儲存。"""
import copy
import hashlib
from fnmatch import fnmatchcase
import io
import json
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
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

from kmp import office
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


def _repacked(deck: bytes, extra: dict[str, bytes]) -> bytes:
    """把 deck 重新打包，另加 extra 的成員。"""
    import zipfile
    src, buf = zipfile.ZipFile(io.BytesIO(deck)), io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i in src.infolist():
            z.writestr(i, src.read(i))
        for name, data in extra.items():
            z.writestr(name, data)
    return buf.getvalue()


@pytest.mark.parametrize("make, code, detail", [
    (lambda deck: _repacked(deck, {"ppt/media/bomb.bin": b"\0" * 2_000_000}), "zip_limits", None),  # 壓縮比約 1000 倍
    (lambda deck: b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 504 + "EncryptionInfo".encode("utf-16-le") + b"\0" * 64, "encrypted", "ooxml_password"),
    (lambda deck: b"%PDF-1.4\n" + deck, "format_mismatch", None),
    (lambda deck: _repacked(deck, {})[:-200], "corrupt_file", None),
])
def test_pptx_is_checked_before_opening(deck, make, code, detail):
    """core.extract.pptx 開檔前以 kmp.safety 檢查（design 4.9）：zip bomb、加密、副檔名與內容不符、損壞。"""
    from kmp import safety
    with pytest.raises(safety.Rejected) as info:
        parse(make(deck))
    assert (type(info.value).__name__, info.value.detail) == (code, detail)


# ---- ppt（general-pipeline-formats 第 8 階段，design 4.8）----

def run_plugin(name: str, data: bytes, filename: str = "a.ppt", **setting):
    """回傳（result, records）。"""
    blobs = {"src": data}
    source = {"id": "src", "type": "core/source@1", "version": {"rev": 1}, "payload": {"filename": filename}}
    manifest, module, cfg = plugin(name)
    result = module.run(make_ctx(blobs), [source], [], cfg | setting)
    return result, records(result, manifest, [source])


def test_ppt_is_declared_by_both_plugins():
    assert plugin("extract_pptx")[0]["formats"] == plugin("extract_render")[0]["formats"] == ["pptx", "ppt"]


@pytest.mark.parametrize("name", ["extract_pptx", "extract_render"])
def test_ppt_by_content(name, deck, monkeypatch):
    """副檔名是 ppt：檔頭是 zip 時照 pptx 讀，不轉檔。render 要 LibreOffice 轉圖，沒有時不拒收，只留 warning [D290]。檔頭是 HTML 時拒收 format_mismatch。
    加密的 ppt 在轉檔前拒收 encrypted。沒有 LibreOffice 時拒收 converter_missing。"""
    from kmp import safety
    from .test_safety import current_user
    monkeypatch.setenv("KMP_NO_TOOLS", "1")
    if name == "extract_pptx":
        result, nodes = run_plugin(name, deck)
        assert [at(n)["page"] for n in nodes if kind(n) == "container"] == [1, 2]
        assert "converted_from_legacy" not in {c.code for c in result.checks}
    else:
        result, nodes = run_plugin(name, deck)
        assert not nodes and [(c.level, c.code) for c in result.checks] == [("warning", "render_unavailable")]
    for data, code, detail in [(b"<html><body>\xe7\xb0\xa1\xe5\xa0\xb1</body></html>", "format_mismatch", None),
                               (b"Slide 1 title\nplain text", "format_mismatch", None),
                               (current_user(0xF3D1C4DF), "encrypted", "legacy_password"),
                               (current_user(0xE391C05F), "converter_missing", None)]:
        with pytest.raises(safety.Rejected) as info:
            run_plugin(name, data)
        assert (info.value.code, info.value.detail) == (code, detail)


def ten_slides() -> bytes:
    """10 張投影片，第 4 張隱藏。每張的標題是「投影片 N」。"""
    prs = Presentation()
    for n in range(1, 11):
        slide = prs.slides.add_slide(prs.slide_layouts[5])
        slide.shapes.title.text = f"投影片 {n}"
        slide.shapes.add_textbox(Inches(1), Inches(2), Inches(4), Inches(1)).text_frame.text = f"良率 9{n}.5%"
        if n == 4:
            slide._element.set("show", "0")
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


@pytest.mark.skipif(not office.find(), reason="需要 LibreOffice")
def test_ppt_is_converted_and_both_plugins_agree_on_pages():
    """spec：上傳 10 張投影片的 ppt：產出 10 張投影片的元素與頁面影像，locator 的來源是原本的 ppt。兩個 plugin 的頁碼一致。"""
    from kmp import office, safety
    ppt = office.convert(ten_slides(), "pptx", "ppt")
    assert safety.sniff(ppt) == "cfb" and safety.cfb_encryption(ppt) is None
    parsed_ = run_plugin("extract_pptx", ppt)
    rendered = run_plugin("extract_render", ppt, when_needed=False)
    pages = lambda nodes, k: [at(n)["page"] for n in nodes if kind(n) == k]
    assert pages(parsed_[1], "container") == pages(rendered[1], "page_image") == list(range(1, 11))
    assert all(s["id"] == "src" for n in parsed_[1] + rendered[1] for s in n["lineage"]["support"])
    titles = [n["payload"]["text"] for n in parsed_[1] if n["payload"].get("role") == "title"]
    assert titles == [f"投影片 {n}" for n in range(1, 11)]
    hidden = lambda nodes, k: [at(n)["page"] for n in nodes if kind(n) == k and n["payload"]["visibility"] == "retained"]
    assert hidden(parsed_[1], "container") == hidden(rendered[1], "page_image") == [4]
    for result, _ in (parsed_, rendered):
        assert [c.code for c in result.checks if c.code == "converted_from_legacy"] == ["converted_from_legacy"]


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
            "payload": {"origin": "ocr", "target": pic["id"], "target_type": "picture", "text": "\n".join(l["text"] for l in lines), "lines": lines}}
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


def two_table_images(ocred):
    """兩張分類為表格的圖片，各有 OCR 與類型。內容不同，所以 asset 也不同。"""
    first, second = (table_inputs(ocred, [{"text": t, "bbox": [0, 0, 1, 1], "confidence": 0.99}]) for t in ("LT-01", "LT-02"))
    second = json.loads(json.dumps(second).replace("pic-table", "pic-2").replace("ocr-table", "ocr-2").replace("type-table", "type-2"))
    first[0]["payload"]["asset"], second[0]["payload"]["asset"] = "assets/t1", "assets/t2"
    return first, second, {"assets/t1": _png("red").getvalue(), "assets/t2": _png("blue").getvalue()}


def test_table_image_rejected_by_the_service_does_not_fail_the_others(ocred):
    """服務對一張圖回 4xx：只有這張圖沒有表格，留 warning table_failed。它的 OCR 文字與圖片描述仍在 [D262]。"""
    from urllib.error import HTTPError
    first, second, blobs = two_table_images(ocred)
    inputs = first + second

    def table(image):
        if image == blobs["assets/t1"]:
            raise HTTPError("http://ocr/table", 422, "Unprocessable", {}, None)
        return [{"bbox": [0, 0, 1, 1], "rows": 2, "cols": 1, "header_rows": 1, "cells": [_cell(0, 0, "Lot"), _cell(1, 0, "LT-02")]}]
    manifest, module, cfg = plugin("extract_table_image")
    result = module.run(make_ctx(blobs, table=table), inputs, [], cfg)
    assert [d.support[0]["id"] for d in result.outputs] == ["pic-2"]
    assert [(c.level, c.code, c.target) for c in result.checks] == [("warning", "table_failed", "pic-table")] and "422" in result.checks[0].detail
    assert {d.input_id for d in result.dropped} == {n["id"] for n in first}

    manifest, module, cfg = plugin("extract_figure")
    figures = records(module.run(make_ctx(blobs, lambda prompt: "批號 LT-01 的表" if "LT-01" in prompt else "批號 LT-02 的表"), inputs, [], cfg), manifest, inputs)
    _, densify, cfg = plugin("densify_basic")
    [page] = densify.run(make_ctx({}), first + figures[:1], [], cfg).outputs
    assert "圖中文字（OCR）：LT-01" in page.payload["text"] and "批號 LT-01 的表" in page.payload["text"]


@pytest.mark.parametrize("error", [lambda: __import__("urllib.error").error.HTTPError("http://ocr/table", 429, "Too Many", {}, None),
                                   lambda: __import__("urllib.error").error.HTTPError("http://ocr/table", 503, "Unavailable", {}, None),
                                   lambda: ConnectionError("down")])
def test_table_image_other_failures_still_stop_the_unit(ocred, error):
    first, _, blobs = two_table_images(ocred)
    manifest, module, cfg = plugin("extract_table_image")
    with pytest.raises(type(error())):
        module.run(make_ctx(blobs, table=lambda image: (_ for _ in ()).throw(error())), first, [], cfg)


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
    assert "- m2" not in ctx.calls[0]["prompt"]  # 蓋住文字的不透明矩形是遮蓋，不是標記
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
    assert not ctx.calls  # 頁上只剩標題，表格已由程式拆成事實：不問 model（stage 9）
    assert [d.payload["text"] for d in result.outputs] == [
        "量測：批號：L01；量測結果 / CD：45.2；量測結果 / 判定：OK",
        "量測：批號：L01（同上）；量測結果 / CD：無；量測結果 / 判定：NG（紅底）",
        "量測：批號：L02；量測結果 / CD：44.8；量測結果 / 判定：44.8（同左）"]
    assert all(d.payload["origin"] == "program" and d.payload["topic"] == "量測" for d in result.outputs)
    assert not any(list(Draft202012Validator(SCHEMAS[d.type]).iter_errors(d.payload)) for d in result.outputs)
    rows = records(result, manifest, [title, table])
    assert [at(r).get("region") for r in rows] == [[0.1, 0.4, 0.7, 0.5], [0.1, 0.5, 0.7, 0.6], [0.1, 0.2, 0.7, 0.6]]  # 看不到的列退回整張表
    assert [at(r)["range"] for r in rows] == ["A3:C3", "A4:C4", "A5:C5"] and not any("grid" in at(r) for r in rows)
    assert [(d.input_id, d.reason) for d in result.dropped] == [("h", "只有標題，表格已由程式處理")]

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
                              fact("蝕刻異常：CH_PRESS 達 92 mTorr", "n3"),    # 引用錯了元素：改引用同一頁有依據的 n2（stage 9）
                              fact("蝕刻異常：停機很久", "n9"),                # 不存在的代號
                              fact("講者打算先講背景", "n4"), skipped=["n1"])])
    result = module.run(ctx, nodes, [], cfg)
    prompt = ctx.calls[0]["prompt"]
    assert "這一頁的主題：蝕刻異常" in prompt and "n2 [body] CH_PRESS 達 92 mTorr" in prompt and "n4 [note] 〔備忘稿〕講者備忘" in prompt
    assert "第 3 頁" not in prompt  # 頁首頁尾不交給 model
    assert [(d.payload["text"], [s["id"] for s in d.support]) for d in result.outputs] == [
        ("蝕刻異常：CH_PRESS 達 92 mTorr，超過 UCL 85", ["a"]), ("蝕刻異常觸發的警報是 ALM-2031", ["a"]), ("蝕刻異常：CH_PRESS 達 92 mTorr", ["a"]),
        ("〔備忘稿〕講者打算先講背景", ["c"])]
    assert [d.payload.get("retained_as") for d in result.outputs] == [None, None, None, "notes"]  # 沿用依據的 node 的 visibility
    assert all(d.payload["origin"] == "model" and not list(Draft202012Validator(SCHEMAS[d.type]).iter_errors(d.payload)) for d in result.outputs)
    first, second, repaired = result.checks  # 不通過的每一筆一個 check，帶整句與原因
    assert {(c.level, c.code, c.target) for c in (first, second)} == {("warning", "fact_rejected", "h")}
    assert first.detail == "第 1 頁：「蝕刻異常：停機 8 hr」含引用的元素裡沒有的 8" and "「蝕刻異常：停機很久」引用不存在的代號" in second.detail
    assert (repaired.level, repaired.code) == ("info", "fact_refs_repaired") and "1 筆" in repaired.detail
    # 每個輸入都有交代：a、c 被引用，h 與 d 有略過的原因；b 沒有被引用也沒有被略過，留給框架記 input_unaccounted
    assert {s["id"] for d in result.outputs for s in d.support} == {"a", "c"} and {d.input_id for d in result.dropped} == {"h", "d"}

    result = module.run(make_ctx({}, [reply(fact("停機 8 hr", "n3"))]), nodes, [], cfg)  # 一頁沒有任何事實通過
    assert [(d.payload["origin"], d.support[0]["id"]) for d in result.outputs] == [("program", "a"), ("program", "c")]  # 遺失的兩個正文由程式補上原文 [D265]
    assert {(c.level, c.code) for c in result.checks} == {("warning", "fact_rejected"), ("warning", "fact_content_lost"), ("error", "no_fact")}
    ctx = make_ctx({}, [reply(fact("蝕刻異常：停機 7.5 hr", "n3", "n2", "n4"), skipped=["n1"])])  # 正常的回覆：一頁問一次，讀快取，prompt 與之前相同
    assert [d.payload["text"] for d in module.run(ctx, nodes, [], cfg).outputs] == ["〔備忘稿〕蝕刻異常：停機 7.5 hr"] and [c["cache"] for c in ctx.calls] == [True]
    assert ctx.calls[0]["prompt"] == prompt


def _ask_facts(nodes, *replies):
    """（結果, ctx）。replies：[(facts, skipped)]，facts 是 (句子, *代號)，skipped 是代號。"""
    manifest, module, cfg = plugin("densify_facts")
    ctx = make_ctx({}, [json.dumps({"facts": [{"text": t, "refs": list(r)} for t, *r in facts],
                                    "skipped": [{"ref": r, "reason": "沒有資訊"} for r in skipped]}, ensure_ascii=False) for facts, skipped in replies])
    return module.run(ctx, nodes, [], cfg), ctx


@pytest.mark.parametrize("said, kept", [
    ("n1 描述 Lid 位於進氣口下方", "Lid 位於進氣口下方"), ("根據 n1 的圖，EX-07 的良率為 88.5%", "根據 圖，EX-07 的良率為 88.5%"),
    ("n1 與 n2 的表格顯示 EX-07 為 NG", "表格顯示 EX-07 為 NG"), ("EX-07 的良率為 88.5%（n1、n2）", "EX-07 的良率為 88.5%"),
    ("第 8 頁記載 EX-07 的良率為 88.5%", "EX-07 的良率為 88.5%"), ("週報第 8 頁的良率為 88.5%", "週報的良率為 88.5%"),
    ("進氣是 N2，流量 88.5", "進氣是 N2，流量 88.5"),        # N2 是原文的字，不是元素代號
    ("批號 n3 的結果見第 9 頁", "批號 n3 的結果見第 9 頁")])   # 原文有 n3 與第 9 頁
def test_facts_with_element_codes_or_the_page_number_are_kept_without_them(said, kept):
    nodes = [_node("a", "text", page=8, text="週報：Lid 位於進氣口下方的圖，進氣是 N2，EX-07 的良率為 88.5%", role="body"),
             _node("b", "text", page=8, text="表格顯示 EX-07 為 NG，批號 n3 的結果見第 9 頁", role="body")]
    result, ctx = _ask_facts(nodes, ([(said, "n1", "n2")], []))
    assert [d.payload["text"] for d in result.outputs] == [kept] and len(ctx.calls) == 1 and not result.checks


def test_facts_rejected_or_missing_are_asked_again_once():
    """不通過的事實與沒有交代的元素，在同一次重問裡補上。通過的不變，重問的回覆同樣要核對。"""
    nodes = [_node("a", "text", text="停機 7.5 hr", role="body"), _node("b", "text", text="良率 88.5%", role="body"),
             _node("c", "text", text="更換 O-ring 後恢復", role="body")]
    first = [("停機 8 hr", "n1"), ("良率為 88.5%", "n2")]
    result, ctx = _ask_facts(nodes, (first, []), ([("停機 7.5 hr", "n1"), ("更換 O-ring 後恢復", "n3"), ("本週良率 88.5%", "n2")], []))
    again = ctx.calls[1]["prompt"].removeprefix(ctx.calls[0]["prompt"])
    assert len(ctx.calls) == 2 and "「停機 8 hr」（n1）：含引用的元素裡沒有的 8" in again and "也沒有略過：n1、n3" in again and "良率" not in again
    assert [d.payload["text"] for d in result.outputs] == ["良率為 88.5%", "停機 7.5 hr", "更換 O-ring 後恢復"] and not result.checks  # 沒有問到的元素不收
    assert "['n1', 'n3']" in str(ctx.calls[1]["response_format"])
    # 第二次仍捏造：擋下，不再問第三次
    result, ctx = _ask_facts(nodes, (first, ["n3"]), ([("停機 9 hr", "n1")], []))
    assert len(ctx.calls) == 2 and [d.payload["text"] for d in result.outputs] == ["良率為 88.5%"]
    assert [(c.code, "8 hr" in c.detail, "9 hr" in c.detail) for c in result.checks] == [("fact_rejected", True, False), ("fact_rejected", False, True)]


def test_pages_are_asked_at_the_same_time_and_kept_in_page_order():
    """每一頁都在等別的頁的呼叫送出，後面的頁先回覆。結果和逐頁問相同 [D270]。"""
    from kmp import tables
    manifest, module, cfg = plugin("densify_facts")
    count, nodes = 4, [_node("t", "table", page=5, **tables.finish(2, 1, [{"row": r, "col": 0, "rowspan": 1, "colspan": 1, "text": t} for r, t in enumerate(("值", "7"))], 1))]
    for p in range(count, 0, -1):
        nodes += [_node(f"h{p}", "text", page=p, text=f"標題 {p}", role="title"), _node(f"b{p}", "text", page=p, text=f"壓力 {p}0 mTorr", role="body")]

    def reply(prompt):  # 第 2 頁只有不通過的事實，會重問
        p = int(re.search(r"標題 (\d)", prompt)[1])
        return json.dumps({"facts": [{"text": f"壓力是 {99 if p == 2 else p * 10} mTorr", "refs": ["n2"]}], "skipped": []}, ensure_ascii=False)
    want = module.run(make_ctx({}, reply), nodes, [], cfg)
    gate, last = threading.Barrier(count, timeout=10), {p: threading.Event() for p in range(1, count + 2)}
    last[count + 1].set()

    def slow(prompt):
        p = int(re.search(r"標題 (\d)", prompt)[1])
        if "你上一次的回覆" not in prompt:
            gate.wait()  # 逐頁問時等不到別的頁
            last[p + 1].wait(10)
            last[p].set()
        return reply(prompt)
    ctx = make_ctx({}, slow)
    with ThreadPoolExecutor(count + 1) as pool:
        ctx.map = lambda fn, items: list(pool.map(fn, items))
        got = module.run(ctx, nodes, [], cfg)
    assert got == want and [d.payload["text"] for d in got.outputs] == ["壓力是 10 mTorr", "壓力是 30 mTorr", "壓力是 40 mTorr", "值：7"]
    assert [c.code for c in got.checks] == ["fact_rejected", "no_fact"]


def test_facts_retry_reply_that_is_not_json_keeps_the_first_facts():
    nodes = [_node("a", "text", text="停機 7.5 hr", role="body"), _node("b", "text", text="良率 88.5%", role="body")]
    manifest, module, cfg = plugin("densify_facts")
    ctx = make_ctx({}, ['{"facts": [{"text": "良率為 88.5%", "refs": ["n2"]}], "skipped": []}', '{"facts": [{"te'])
    assert [d.payload["text"] for d in module.run(ctx, nodes, [], cfg).outputs] == ["良率為 88.5%"] and len(ctx.calls) == 2


def test_facts_ask_again_about_content_the_model_skipped():
    """實測：model 把備忘稿與操作步驟列為略過，內容沒有留下痕跡。正文被略過時一起重問，仍略過的記 warning，帶理由。標題與短的字照舊接受。"""
    nodes = [_node("h", "text", text="量測機 MT-29 的操作規範與步驟", role="heading"), _node("a", "text", text="1. 開機並等待暖機完成。", role="list_item"),
             _node("n", "text", text="講者備忘：先講背景", role="note", visibility="retained", retained_as="notes"), _node("w", "text", text="wafer", role="body"),
             _node("b", "text", text="良率 88.5%", role="body")]
    kept = [("良率為 88.5%", "n5")]
    result, ctx = _ask_facts(nodes, (kept, ["n1", "n2", "n3", "n4"]), ([("操作步驟是開機並等待暖機完成", "n2")], ["n3"]))
    assert len(ctx.calls) == 2 and "卻被略過：n2、n3。" in ctx.calls[1]["prompt"] and [d.support[0]["id"] for d in result.outputs] == ["b", "a"]
    assert [(c.level, c.code, c.target) for c in result.checks] == [("warning", "fact_content_skipped", "n")] and "沒有資訊" in result.checks[0].detail
    _, ctx = _ask_facts(nodes, ([*kept, ("暖機", "n2"), ("先講背景", "n3")], ["n1", "n4"]))
    assert len(ctx.calls) == 1


def test_facts_repair_keeps_a_ref_that_is_part_of_the_basis():
    """實測：「LT-1 #07 的 particle 集中在 7–9 點鐘方向」引用正文，批號在標題。補上標題，不換掉正文。"""
    nodes = [_node("h", "text", text="缺陷分析 LT-1 #07", role="body"), _node("a", "text", text="particle 集中在 7–9 點鐘方向 edge", role="body"),
             _node("f", "text", text="LT-1 #07 的缺陷圖：particle 集中在晶圓邊緣，7 點鐘到 9 點鐘方向", role="body")]
    result, _ = _ask_facts(nodes, ([("LT-1 #07 的 particle 集中在 7–9 點鐘方向 edge", "n2")], ["n1", "n3"]))
    assert "a" in [s["id"] for s in result.outputs[0].support]


def test_facts_lost_content_is_filled_with_the_original_text_but_labels_are_not():
    """重問後仍沒有交代：正文由程式補上原文，記 warning [D265]。圖上的零碎標籤不補。同一張圖的 OCR 與描述有一個被引用就算有交代。"""
    long = "• Tool down time：14:33–22:05，共 7.5 hr"
    nodes = [_node("a", "text", text="良率 88.5%", role="body"), _node("b", "text", text=long, role="body"),
             _node("c", "text", text="wafer", role="body"), _node("d", "text", text="② Impact zone", role="body"),
             _node("o", "ocr", target="pic", target_type="picture", text="Leak rate 8.2 mTorr, spec 5 mTorr, 10 min", lines=[]),
             _node("f", "figure", target="pic", figure_type="chart", text="圖中的漏率是 8.2 mTorr，超過規格 5 mTorr")]
    kept = [("良率為 88.5%", "n1"), ("漏率是 8.2 mTorr", "n5")]
    result, ctx = _ask_facts(nodes, (kept, []))
    assert len(ctx.calls) == 2 and [(c.level, c.code, c.target) for c in result.checks] == [("warning", "fact_content_lost", "b")]
    assert long in result.checks[0].detail and "已由程式用原文補上，可能缺前後文" in result.checks[0].detail and not result.dropped
    assert [(d.payload["origin"], d.payload["text"], d.support) for d in result.outputs][2:] == [("program", long, [{"id": "b", "rev": 1}])]
    result, ctx = _ask_facts(nodes, (kept, []), ([], ["n2", "n3", "n4", "n6"]))  # 重問後 model 說明略過：有交代
    assert not result.checks and {d.input_id for d in result.dropped} == {"b", "c", "d", "f"} and len(result.outputs) == 2  # 略過的不補
    result, _ = _ask_facts(nodes, ([*kept, ("Tool down time 共 9 hr", "n2")], ["n3", "n4", "n6"]), ([], ["n2"]))  # 事實沒有通過才改口略過：不算交代
    assert [c.code for c in result.checks] == ["fact_rejected", "fact_content_lost"] and result.outputs[-1].payload["text"] == long


def test_facts_filled_text_keeps_the_topic_the_marks_and_the_whole_text():
    """補上的原文和表格的事實一樣以主題開頭。不截斷，空白正規化，derived 與 retained 照常 [D265]。"""
    words = "Particle 集中在 7–9  點鐘方向\nedge " + "很長的正文" * 100
    nodes = [_node("h", "text", text="缺陷分析", role="title"), _node("a", "text", text="良率 88.5%", role="body"), _node("b", "text", text=words, role="body"),
             _node("n", "text", text="講者備忘：先講背景", role="note", visibility="retained", retained_as="notes"),
             _node("f", "figure", target="pic", figure_type="chart", text="圖中的漏率≈8.2 mTorr，超過規格 5 mTorr")]
    result, _ = _ask_facts(nodes, ([("良率為 88.5%", "n2")], ["n1"]), ([], []))
    filled = {d.support[0]["id"]: d.payload for d in result.outputs if d.payload["origin"] == "program"}
    assert len(result.outputs) == 4 and filled["b"] == {"origin": "program", "text": "缺陷分析：" + " ".join(words.split()), "topic": "缺陷分析"}
    assert filled["n"]["retained_as"] == "notes" and filled["n"]["text"].count("〔備忘稿〕") == 1
    assert filled["f"]["derived"] == ["chart_estimate", "figure"]
    assert all(not list(Draft202012Validator(SCHEMAS[d.type]).iter_errors(d.payload)) for d in result.outputs)


ONE, TWO = "Particle 集中在 7–9 點鐘方向 edge", "Tool down time 共 7.5 hr，已更換 O-ring"


@pytest.mark.parametrize("texts, second, filled, codes", [
    ([ONE], [], [ONE], [("warning", "fact_content_lost")]),                       # 只有一句話的頁：補上就不缺內容
    ([ONE, "wafer"], [], [ONE], [("warning", "fact_content_lost")]),              # 短文字不是正文
    ([ONE, TWO], [], [ONE, TWO], [("warning", "fact_content_lost")] * 2 + [("error", "no_fact")]),   # 整頁失敗
    ([ONE, TWO], ["n2"], [ONE], [("warning", "fact_content_lost"), ("warning", "fact_content_skipped"), ("error", "no_fact")]),
    ([ONE], ["n1"], [], [("warning", "fact_content_skipped"), ("error", "no_fact")]),   # model 略過的不補
    (["wafer"], [], [], [("error", "no_fact")])])                                   # 只有短文字
def test_facts_of_a_page_without_any_model_fact(texts, second, filled, codes):
    """no_fact 只看 model 通過的事實。例外：頁上剛好一個正文，而且程式已補上原文 [D265]。"""
    nodes = [_node(f"t{i}", "text", text=t, role="body") for i, t in enumerate(texts)]
    result, _ = _ask_facts(nodes, ([], second))
    assert [d.payload["text"] for d in result.outputs] == filled and [(c.level, c.code) for c in result.checks] == codes


def test_facts_of_a_lost_picture_count_its_ocr_and_description_separately():
    """同一張圖的 OCR 與描述都遺失時，content() 兩個都列：都補原文，也算兩個正文，所以仍記 no_fact [D265]。"""
    nodes = [_node("o", "ocr", target="pic", target_type="picture", text="Leak rate 8.2 mTorr, spec 5 mTorr, 10 min", lines=[]),
             _node("f", "figure", target="pic", figure_type="chart", text="圖中的漏率是 8.2 mTorr，超過規格 5 mTorr")]
    result, _ = _ask_facts(nodes, ([], []))
    assert [d.support[0]["id"] for d in result.outputs] == ["o", "f"] and [c.code for c in result.checks] == ["fact_content_lost"] * 2 + ["no_fact"]


def test_facts_do_not_ask_about_text_repeated_on_every_page():
    """作者自己貼的頁首：帶頁碼的不問 model，不帶頁碼的只在第一頁問。同樣位置、數字不是頁碼的內容照問。"""
    at = lambda y: {"region": [0.1, y, 0.9, y + 0.05]}
    nodes = [n for p in (1, 2, 3) for n in (
        _node(f"head{p}", "text", p, at(0), text=f"Weekly | W45 | p.{p}", role="body"), _node(f"foot{p}", "text", p, at(0.9), text="內部資料", role="body"),
        _node(f"body{p}", "text", p, at(0.5), text=f"良率 {90 + p * 2}%", role="body"))]
    result, ctx = _ask_facts(nodes, ([], ["n1", "n2"]))
    asked = [re.findall(r"^n\d+ \[body\] (.*)$", c["prompt"], re.M) for c in ctx.calls]
    assert asked == [["內部資料", "良率 92%"], ["良率 94%"], ["良率 96%"]]
    assert {"head1", "head2", "head3", "foot2", "foot3"} <= {d.input_id for d in result.dropped}
    _, ctx = _ask_facts(nodes[:6], ([], ["n1", "n2", "n3"]))  # 只有兩頁：不判斷
    assert "p.1" in ctx.calls[0]["prompt"]


def test_facts_reply_that_is_not_json_is_split_in_half():
    """回覆不是合格的 JSON（例如超過 max_tokens 被截斷）：節點分成兩半各問一次。成功那一半的事實保留，失敗那一半記 fact_reply_invalid。"""
    nodes = [_node("h", "text", text="蝕刻異常", role="title"), _node("a", "text", text="CH_PRESS 達 92 mTorr", role="body"),
             _node("b", "text", text="停機 7.5 hr", role="body"), _node("c", "text", text="更換 O-ring 後恢復", role="body")]
    manifest, module, cfg = plugin("densify_facts")
    cut = '{"facts": [{"text": "蝕刻異常：停機 7.5 hr", "refs": ["n3"]}, {"text": "蝕刻異常：更換'  # 截斷的 JSON

    def answer(prompt):
        if "n1 [title]" in prompt and "n4 [body]" not in prompt:  # 前一半
            return json.dumps({"facts": [{"text": "蝕刻異常：CH_PRESS 達 92 mTorr", "refs": ["n2"]}, {"text": "蝕刻異常：停機 7.5 hr", "refs": ["n3"]}],
                               "skipped": [{"ref": "n1", "reason": "主題"}]}, ensure_ascii=False)
        return cut
    ctx = make_ctx({}, answer)
    result = module.run(ctx, nodes, [], cfg)
    assert len(ctx.calls) == 4 and all(c["cache"] for c in ctx.calls)  # 整頁一次，兩半各一次，前一半有不通過的事實，重問一次
    assert ["n4 [body]" in c["prompt"] for c in ctx.calls] == [True, False, True, False] and "n2 [body]" not in ctx.calls[2]["prompt"]
    assert [d.payload["text"] for d in result.outputs] == ["蝕刻異常：CH_PRESS 達 92 mTorr"]  # 前一半引用了不在這一半的 n3：不通過
    codes = [(c.level, c.code, c.target) for c in result.checks]
    assert ("error", "fact_reply_invalid", "h") in codes and "no_fact" not in [c[1] for c in codes]
    (bad,) = [c for c in result.checks if c.code == "fact_reply_invalid"]
    assert f"{len(cut)} 字" in bad.detail and "max_tokens" in bad.detail and "第 1 頁" in bad.detail and "更換" not in bad.detail  # 不帶回覆內容

    ctx = make_ctx({}, [cut])  # 每一次都截斷：只剩一個節點時不再分，直接記
    result = module.run(ctx, nodes[1:2], [], cfg)
    assert len(ctx.calls) == 1 and not result.outputs and [(c.level, c.code) for c in result.checks] == [("error", "fact_reply_invalid")]
    ctx = make_ctx({}, [cut])
    result = module.run(ctx, nodes, [], cfg)
    assert len(ctx.calls) == 3 and [c.code for c in result.checks] == ["fact_reply_invalid", "fact_reply_invalid"] and not result.outputs


def test_facts_with_a_wrong_ref_are_repointed_to_the_element_that_supports_them():
    """stage 9 實測（第 3 組 topics.txt）：model 把 8 筆事實都引用到標題行 n1，數字在 n2，8 筆全被丟掉。
    事實的數字與代號在同一頁的另一個元素裡時，程式把那個元素加進引用，事實保留，記 info fact_refs_repaired。
    單獨就有依據的元素優先，所以出處只指到 n2。同一頁都找不到依據的照舊丟掉。"""
    nodes = [_node("h", "text", text="設備週報補充", role="body"),
             _node("a", "text", text="甲機 AB-1 的用量本週平均為 53.6 公升。\n乙機 CD-2 的壓力本週平均為 11.5 mTorr。", role="body")]
    manifest, module, cfg = plugin("densify_facts")
    reply = json.dumps({"facts": [{"text": "甲機 AB-1 的用量本週平均為 53.6 公升。", "refs": ["n1"]},
                                  {"text": "乙機 CD-2 的壓力本週平均為 11.5 mTorr。", "refs": ["n1"]},
                                  {"text": "乙機 CD-2 的壓力為 99 mTorr。", "refs": ["n1"]}], "skipped": []}, ensure_ascii=False)
    result = module.run(make_ctx({}, [reply]), nodes, [], cfg)
    assert [(d.payload["text"], [s["id"] for s in d.support]) for d in result.outputs] == [
        ("甲機 AB-1 的用量本週平均為 53.6 公升。", ["a"]), ("乙機 CD-2 的壓力本週平均為 11.5 mTorr。", ["a"])]
    codes = [(c.level, c.code) for c in result.checks]
    assert codes == [("warning", "fact_rejected"), ("info", "fact_refs_repaired")]
    assert "2 筆" in result.checks[1].detail and "99" in result.checks[0].detail


def test_facts_are_not_repointed_to_an_unrelated_element_with_the_same_number():
    """數字剛好相同、內容無關的元素不是依據：核對不因修復引用而變鬆。有依據的元素不只一個時，取文字最接近的那個。"""
    nodes = [_node("h", "text", text="交接事項", role="body"), _node("a", "text", text="週會在 8 樓會議室舉行。", role="body")]
    manifest, module, cfg = plugin("densify_facts")
    reply = lambda text: json.dumps({"facts": [{"text": text, "refs": ["n1"]}], "skipped": []}, ensure_ascii=False)
    result = module.run(make_ctx({}, [reply("蝕刻機停機時間為 8 小時")]), nodes, [], cfg)
    assert [d.payload["text"] for d in result.outputs] == ["週會在 8 樓會議室舉行。"]  # 沒有依據的句子不產出，頁上唯一的正文由程式補上原文 [D265]
    assert [c.code for c in result.checks] == ["fact_rejected", "fact_content_lost"]
    nodes += [_node("b", "text", text="蝕刻機停機時間為 8 小時，原因是漏氣。", role="body")]
    result = module.run(make_ctx({}, [reply("蝕刻機停機時間為 8 小時")]), nodes, [], cfg)
    assert [(d.payload["origin"], [s["id"] for s in d.support]) for d in result.outputs] == [("model", ["b"]), ("program", ["a"])]  # a 沒有交代，由程式補上原文 [D265]


def test_facts_ask_the_model_when_a_table_page_has_another_heading():
    """頁的主題以外的小標題可能帶內容（「結論：…」），不能當成只有 sheet 名稱而略過。"""
    from kmp import tables
    cell = lambda r, c, text: {"row": r, "col": c, "text": text}
    nodes = [_node("s", "text", text="週報", role="heading"), _node("c", "text", text="結論：改用 B 料", role="heading"),
             _node("t", "table", **tables.finish(2, 2, [cell(0, 0, "設備"), cell(0, 1, "數值"), cell(1, 0, "甲"), cell(1, 1, "3")], 1))]
    manifest, module, cfg = plugin("densify_facts")
    ctx = make_ctx({}, ['{"facts": [{"text": "週報的結論是改用 B 料", "refs": ["n2"]}], "skipped": [{"ref": "n1", "reason": "標題"}]}'])
    assert len(module.run(ctx, nodes, [], cfg).outputs) == 2 and len(ctx.calls) == 1


def test_facts_of_a_sheet_with_a_report_table_and_only_its_name_do_not_ask_the_model():
    """stage 9 實測（第 3 組 topics.xlsx）：報表（layout: report）的列已由程式產生 8 筆事實，頁上只剩 sheet 名稱。
    model 回覆 0 筆，結果記了 error no_fact，但這一頁有 8 筆事實。頁上只剩標題時不問 model。
    一頁有程式產生的事實時，model 沒有事實通過也不記 no_fact（fact_rejected 與 fact_content_lost 仍記）。"""
    from kmp import tables
    cell = lambda r, c, text: {"row": r, "col": c, "text": text}
    table = _node("t", "table", layout="report", **tables.finish(3, 2, [cell(0, 0, "設備"), cell(0, 1, "數值"), cell(1, 0, "AB-1"),
                                                                         cell(1, 1, "59.6"), cell(2, 0, "CD-2"), cell(2, 1, "47.1")], 1))
    title = _node("s", "text", text="管制", role="title")
    manifest, module, cfg = plugin("densify_facts")
    ctx = make_ctx({}, ['{"facts": [], "skipped": [{"ref": "n1", "reason": "只有主題名稱"}]}'])
    result = module.run(ctx, [title, table], [], cfg)
    assert len(result.outputs) == 2 and not ctx.calls and not result.checks
    assert [d.input_id for d in result.dropped] == ["s"]
    body = _node("b", "text", text="備註：AB-1 於 3 月保養", role="body")
    result = module.run(make_ctx({}, ['{"facts": [{"text": "AB-1 於 4 月保養", "refs": ["n2"]}], "skipped": []}']), [title, table, body], [], cfg)
    assert [d.payload["text"] for d in result.outputs][2:] == ["管制：備註：AB-1 於 3 月保養"]  # 遺失的正文由程式補上原文 [D265]
    assert [c.code for c in result.checks] == ["fact_rejected", "fact_content_lost"]


@pytest.mark.parametrize("claim, passes", [("Lot 12 有 34 片已出貨，A 線 56 片、另 78 片待出貨", True),  # 接縫兩邊的數字各自是依據
                                            ("Lot 1234 片", False),    # 主題與元素接起來才有的數字不是依據
                                            ("A 線 5678 片", False)])  # 兩個元素接起來才有的數字不是依據
def test_facts_basis_keeps_seams_between_pieces(claim, passes):
    """核對的依據是主題與各元素的文字。各段之間有分隔，「…12」接「34…」不會變成 1234。"""
    nodes = [_node("h", "text", text="Lot 12", role="title"), _node("a", "text", text="34 片已出貨，A 線 56", role="body"),
             _node("b", "text", text="78 片待出貨", role="body")]
    manifest, module, cfg = plugin("densify_facts")
    reply = json.dumps({"facts": [{"text": claim, "refs": ["n2", "n3"]}], "skipped": []}, ensure_ascii=False)
    result = module.run(make_ctx({}, [reply]), nodes, [], cfg)
    assert [d.payload["text"] for d in result.outputs if d.payload["origin"] == "model"] == ([claim] if passes else [])  # 不通過時，正文由程式補上原文 [D265]


@pytest.mark.skipif(not office.find(), reason="需要 LibreOffice")
def test_render_one_image_per_page(parsed):
    manifest, module, cfg = plugin("extract_render")
    result = module.run(make_ctx(parsed.blobs), [parsed.source], [], cfg | {"when_needed": False})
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


def _as_document(nodes):
    """把 pptx 的 node 改成 pdf 的樣子：locator 的 kind 是 page。"""
    out = copy.deepcopy(nodes)
    for n in out:
        for loc in n["lineage"]["locators"]:
            loc["kind"] = "page"
    return out


def _sent(parsed, ocred, nodes):
    """圖片分類與圖片描述送出的每次呼叫（提示詞與選項）的 sha256。gateway 以 messages 與選項當快取的鍵。"""
    pics, rest = [n for n in nodes if kind(n) == "picture"], [n for n in nodes if kind(n) != "picture"]
    manifest, module, cfg = plugin("extract_figure_type")
    old = cfg["classifier"]["prompt"].replace("這張圖片是{origin}。", "這張圖片出自半導體製造相關的簡報。")  # 只有這一行在 0.6.0 改了 [D269]，其他逐字相同
    cfg = cfg | {"classifier": cfg["classifier"] | {"prompt": old}}
    ctx = make_ctx(parsed.blobs, ['{"type": "chart"}'])
    types = records(module.run(ctx, pics, [], cfg), manifest, pics)
    calls = ctx.calls
    manifest, module, cfg = plugin("extract_figure")
    ctx = make_ctx(parsed.blobs, ["一張管制圖，Yield 92.5%"])
    module.run(ctx, pics + rest + types, [], cfg)
    return hashlib.sha256(json.dumps(calls + ctx.calls, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


# 改動前（core.extract.figure_type 0.3.0、core.extract.figure 0.7.0）送出的呼叫。逐字相同時，既有 project 的 gateway 快取仍然命中
BEFORE_ORIGIN = {"slide": "6da87bdf7e077e514084b62dadf22800a2e4c307b2d042e5d89032406b6f2447",
                 "page": "6da87bdf7e077e514084b62dadf22800a2e4c307b2d042e5d89032406b6f2447"}


def test_prompts_of_slides_and_documents_are_unchanged(parsed, ocred):
    """加 {origin}、screen、code 之後，簡報與文件的圖片送出的提示詞與改動前逐字相同（general-pipeline-formats 4.5）。分類提示的第一行例外 [D269]。"""
    nodes = ocred.pics + ocred.nodes + [n for n in parsed.nodes if kind(n) == "text"]
    assert {"slide": _sent(parsed, ocred, nodes), "page": _sent(parsed, ocred, _as_document(nodes))} == BEFORE_ORIGIN


def test_the_classifier_does_not_name_a_field(parsed, ocred):
    """分類的提示只寫圖片的來源，不說它屬於哪個領域 [D269]：general pipeline 收所有領域的文件。單獨上傳的影像照舊。"""
    _, module, cfg = plugin("extract_figure_type")
    for pics, first in ((ocred.pics, "這張圖片是簡報中的圖片。"), (_as_document(ocred.pics), "這張圖片是文件中的圖片。")):
        ctx = make_ctx(parsed.blobs, ['{"type": "chart"}'])
        module.run(ctx, pics, [], cfg)
        assert {c["prompt"].split("\n")[0] for c in ctx.calls} == {first}
    assert "半導體" not in str(cfg)


def standalone(size=(200, 120), color="white"):
    """core.extract.image 讀一張合成的影像：回傳（records, blobs）。"""
    manifest, module, cfg = plugin("extract_image")
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    blobs = {"img": buf.getvalue()}
    src = {"id": "img", "type": "core/source@1", "version": {"rev": 1}, "payload": {"filename": "a.png"}}
    return records(module.run(make_ctx(blobs), [src], [], cfg), manifest, [src]), blobs


ORIGINS = {"slide": "簡報中的圖片", "page": "文件中的圖片", "standalone": "單獨上傳的影像檔，沒有周圍的文字"}


def test_figure_type_knows_a_standalone_image_and_offers_screen_and_code(parsed, ocred):
    """spec：單獨上傳的擷圖。送出的提示詞含「單獨上傳的影像檔」，類別清單含 screen 與 code。簡報與文件的清單沒有它們。"""
    recs, blobs = standalone()
    pics = [r for r in recs if kind(r) == "picture"]
    manifest, module, cfg = plugin("extract_figure_type")
    ctx = make_ctx(blobs, ['{"type": "screen"}'])
    (typed,) = module.run(ctx, pics, [], cfg).outputs
    prompt = ctx.calls[0]["prompt"]
    assert "單獨上傳的影像檔" in prompt and "- screen：" in prompt and "- code：" in prompt and "簡報" not in prompt.split("\n")[0]
    assert typed.payload["figure_type"] == "screen"
    ctx = make_ctx(parsed.blobs, ['{"type": "screen"}'])  # 簡報的圖片沒有 screen 這個選項：回答它也不算
    assert [d.payload["figure_type"] for d in module.run(ctx, ocred.pics, [], cfg).outputs] == ["other", "other"]
    assert "- screen：" not in ctx.calls[0]["prompt"]


def test_origin_variable_for_three_sources(parsed, ocred):
    """{origin} 在三種來源各自填入對應的文字（design 4.4）。預設的提示詞只在單獨上傳的影像用到它，project 的提示詞可以用它。"""
    from kmp_platform import profile
    recs, blobs = standalone()
    blobs |= parsed.blobs
    pics = {"slide": ocred.pics[:1], "page": _as_document(ocred.pics[:1]), "standalone": [r for r in recs if kind(r) == "picture"]}
    for name in ("extract_figure_type", "extract_figure"):
        manifest, module, cfg = plugin(name)
        assert "origin" in manifest["prompt_variables"]
        if name == "extract_figure_type":
            cfg = cfg | {"classifier": cfg["classifier"] | {"prompt": "來源：{origin}\n{types}", "standalone": {"prompt": "來源：{origin}\n{types}"}}}
        else:
            cfg = cfg | {"types": cfg["types"] | {"other": {"prompt": "來源：{origin}\n{context}"}}}
        profile.validate(manifest, plugin(name)[2], {k: cfg[k] for k in ("classifier", "types") if k in cfg})  # 儲存設定時接受 {origin}
        for where, inputs in pics.items():
            ctx = make_ctx(blobs, ['{"type": "other"}' if name == "extract_figure_type" else "一張圖"])
            module.run(ctx, inputs, [], cfg)
            assert ctx.calls[0]["prompt"].startswith(f"來源：{ORIGINS[where]}\n"), (name, where)


def test_figure_describes_a_standalone_image_by_its_type():
    """單獨上傳的影像：上下文寫出它的來源。screen 與 code 各有提示詞，dashboard 的估讀值加「≈」，code 保留縮排。"""
    recs, blobs = standalone()
    pic = next(r for r in recs if kind(r) == "picture")
    manifest, module, cfg = plugin("extract_figure")
    for figure_type, words in (("screen", ["畫面名稱", "≈"]), ("code", ["縮排"]), ("logo", None)):
        typed = {"id": "t", "type": "core/node.figure_type@0", "version": {"rev": 1}, "lineage": pic["lineage"],
                 "payload": {"origin": "model", "target": pic["id"], "figure_type": figure_type}}
        ocr = {"id": "o", "type": "core/node.ocr@0", "version": {"rev": 1}, "lineage": pic["lineage"],
               "payload": {"origin": "ocr", "target": pic["id"], "target_type": "picture", "text": "", "lines": []}}
        ctx = make_ctx(blobs, ["一個登入畫面"])
        result = module.run(ctx, [pic, typed, ocr], [], cfg)
        if words is None:  # logo 不描述
            assert not ctx.calls
            continue
        prompt = ctx.calls[0]["prompt"]
        assert prompt.startswith("圖片來源：單獨上傳的影像檔，沒有周圍的文字\n") and all(w in prompt for w in words), figure_type
        assert [d.payload["figure_type"] for d in result.outputs] == [figure_type] and not result.checks


def test_standalone_tiles_are_not_dropped_by_area():
    """長擷圖的片佔整張的比例可能小於 min_area：單獨上傳的影像不看 min_area，只看 min_side。"""
    recs, blobs = standalone((20, 20000))
    pics = [r for r in recs if kind(r) == "picture"]
    assert len(pics) > 100 and (at(pics[0])["region"][3] - at(pics[0])["region"][1]) < 0.003
    manifest, module, cfg = plugin("extract_figure_type")
    ctx = make_ctx(blobs, ['{"type": "text"}'])
    assert len(module.run(ctx, pics[:2], [], cfg).outputs) == 2


def test_screen_and_code_are_not_sent_to_the_table_engine(ocred):
    """貼圖表格只辨識 types 列出的類型（預設 table）：screen 與 code 不送表格引擎。"""
    manifest, module, cfg = plugin("extract_table_image")
    for figure_type in ("screen", "code"):
        inputs = table_inputs(ocred, [])
        inputs[2]["payload"]["figure_type"] = figure_type
        sent = []
        result = module.run(make_ctx({}, table=lambda image: sent.append(image) or []), inputs, [], cfg)
        assert not sent and not result.outputs


def test_densify_reads_code_and_screen_descriptions_verbatim():
    """Densify 的 reading 不依類型改寫描述：code 的縮排與換行原樣交給 model，screen 的「≈」保留。"""
    from kmp.reading import reader
    code = {"id": "f1", "type": "core/node.figure@0", "lineage": {"locators": [{"page": 1}]},
            "payload": {"origin": "model", "target": "p", "figure_type": "code", "text": "def f(x):\n    return x + 1"}}
    screen = {"id": "f2", "type": "core/node.figure@0", "lineage": {"locators": [{"page": 1}]},
              "payload": {"origin": "model", "target": "p2", "figure_type": "screen", "text": "良率 ≈92%"}}
    text = reader([code, screen])
    assert text(code) == "def f(x):\n    return x + 1" and text(screen) == "良率 ≈92%"


def _locators_before_label(support, by_id):
    """加 label 之前的 _locators（原樣保留），用來比對 pptx 與 pdf 的結果沒有變。"""
    from kmp_platform.pipeline import canonical
    found = {}
    for s in support:
        for loc in [{"source": s["id"], **s["locator"]}] if "locator" in s else by_id[s["id"]]["lineage"].get("locators", []):
            if "within" in s:
                loc = {k: v for k, v in loc.items() if k != "grid"} | s["within"]
            found.setdefault((loc["source"], loc["page"]), {})[canonical(loc)] = loc
    return [next(iter(locs.values())) if len(locs) == 1 else
            {"source": source, "page": page} | {k: v for k, v in next(iter(locs.values())).items() if k == "kind"}
            for (source, page), locs in sorted(found.items())]


def test_locators_of_pptx_and_pdf_are_unchanged_by_label(parsed):
    """_locators 保留 label 的改動（general-pipeline-formats design 6）：沒有 label 的 locator 合併結果逐位元組相同。"""
    from .test_extract_pdf import run_plugin
    _, pdf, _ = run_plugin()
    groups = [[s for n in parsed.nodes for s in n["lineage"]["support"]], [s for d in pdf.outputs for s in d.support]]
    for support in groups:
        cases = [[s] for s in support] + [support] + [support[i:i + 2] for i in range(len(support) - 1)]
        for case in cases:
            old, new = _locators_before_label(case, {}), _locators(case, {})
            assert json.dumps(new, ensure_ascii=False, sort_keys=False).encode() == json.dumps(old, ensure_ascii=False, sort_keys=False).encode()
        assert not any("label" in s["locator"] for s in support)


def test_locators_keep_label_when_a_page_merges():
    support = [{"id": "s", "locator": {"page": 57, "kind": "document", "label": "第 3 行起", "order": i, "anchor": f"line:{i}-{i}"}} for i in (1, 2)]
    assert _locators(support, {}) == [{"source": "s", "page": 57, "kind": "document", "label": "第 3 行起"}]
    assert _locators(support[:1], {}) == [{"source": "s"} | support[0]["locator"]]


def three_pictures():
    """三張單獨上傳的影像（顏色不同）與一張 10×10 的小圖：回傳（pictures, blobs）。"""
    pics, blobs = [], {}
    for i, (color, size) in enumerate([("red", (60, 40)), ("green", (60, 40)), ("blue", (60, 40)), ("black", (10, 10))]):
        buf = io.BytesIO()
        Image.new("RGB", size, color).save(buf, "PNG")
        blobs[asset := f"assets/{i}"] = buf.getvalue()
        pics.append({"id": f"pic{i}", "type": "core/node.picture@0", "version": {"rev": 1},
                     "lineage": {"locators": [{"source": "img", "page": i + 1, "kind": "page", "region": [0, 0, 1, 1]}]},
                     "payload": {"origin": "native", "asset": asset, "media_type": "image/png", "standalone": True}})
    return pics, blobs


def test_ocr_rejecting_one_picture_does_not_fail_the_others():
    """spec：一張圖被 OCR 拒絕。另外兩張有 OCR 文字，被拒絕的那張有 ocr_failed，處理單位不是 failed。小於 16 px 的圖沒有送出。"""
    from urllib.error import HTTPError
    pics, blobs = three_pictures()
    sent = []

    def read(image):
        sent.append(image)
        if image == blobs["assets/1"]:
            raise HTTPError("http://ocr/ocr", 400, "Bad Request", {}, None)
        return OCR_LINES[:1]
    manifest, module, cfg = plugin("extract_ocr")
    result = module.run(make_ctx(blobs, ocr=read), pics, [], cfg | {"enlarge_max": 1})  # 不放大：下面比對送出的位元組
    assert [d.payload["target"] for d in result.outputs] == ["pic0", "pic2"]
    assert [(c.level, c.code, c.target) for c in result.checks] == [("warning", "ocr_failed", "pic1")] and "400" in result.checks[0].detail
    assert blobs["assets/3"] not in sent and [d.input_id for d in result.dropped] == ["pic3"]  # 小圖不送 OCR

    ocr = records(result, manifest, pics)
    describe = lambda prompt: "一張照片，Yield 92.5%" if "Yield" in prompt else "一張照片"  # 沒有 OCR 的圖：描述不寫數值
    for name, answer in (("extract_figure_type", ['{"type": "photo"}']), ("extract_figure", describe)):
        manifest, module, cfg = plugin(name)
        ctx = make_ctx(blobs, answer)
        result = module.run(ctx, pics + ocr, [], cfg)
        assert len(ctx.calls) == 3  # 小圖不分類、不描述
        assert [d.payload["target"] for d in result.outputs] == ["pic0", "pic1", "pic2"]
    assert [(c.level, c.code, c.target) for c in result.checks] == [("warning", "figure_without_ocr", "pic1")]  # 描述仍執行


@pytest.mark.parametrize("error", [lambda: __import__("urllib.error").error.HTTPError("http://ocr/ocr", 429, "Too Many", {}, None),
                                   lambda: ConnectionError("down")])
def test_ocr_other_failures_still_stop_the_unit(error):
    """4xx 以外（429、連不上）：例外照樣丟出。gateway 把它們轉成 ServiceUnavailable，處理單位之後重試（design 9.3）。"""
    pics, blobs = three_pictures()
    manifest, module, cfg = plugin("extract_ocr")
    with pytest.raises(Exception):
        module.run(make_ctx(blobs, ocr=lambda image: (_ for _ in ()).throw(error())), pics, [], cfg)


def test_ocr_skips_the_page_image_of_a_standalone_image(parsed):
    """單獨上傳的影像：整張的 page_image 不送 OCR，內容由 picture（或各片）涵蓋。pptx 與 pdf 的 page_image 照常送出。"""
    recs, blobs = standalone((1080, 6000))
    manifest, module, cfg = plugin("extract_ocr")
    sent = []
    result = module.run(make_ctx(blobs, ocr=lambda image: sent.append(image) or []), feed(manifest, recs), [], cfg)
    page = next(r for r in recs if kind(r) == "page_image")
    assert blobs[page["payload"]["asset"]] not in sent and len(sent) == len([r for r in recs if kind(r) == "picture"]) > 1
    assert [d.input_id for d in result.dropped] == [page["id"]] and not result.checks
    _, image = page_inputs(parsed)
    result = module.run(make_ctx(parsed.blobs, ocr=lambda image: OCR_LINES), [image], [], cfg)
    assert [d.payload["target"] for d in result.outputs] == [image["id"]]



def test_ocr_can_leave_the_page_images_out(parsed):
    """page_images: false：整頁影像不送 OCR，列為略過並附原因 [D267]。圖片照常。預設是 true，和之前相同。"""
    _, image = page_inputs(parsed)
    pics = [n for n in parsed.nodes if kind(n) == "picture"]
    manifest, module, cfg = plugin("extract_ocr")
    assert cfg["page_images"] is True
    Draft202012Validator(manifest["config_schema"]).validate(cfg)
    before, sent = module.run(make_ctx(parsed.blobs, ocr=lambda i: OCR_LINES), [image, *pics], [], cfg), []
    result = module.run(make_ctx(parsed.blobs, ocr=lambda i: sent.append(i) or OCR_LINES), [image, *pics], [], cfg | {"page_images": False})
    assert parsed.blobs[image["payload"]["asset"]] not in sent and len(sent) == 2
    assert result.outputs == [d for d in before.outputs if d.payload["target"] != image["id"]] and len(before.outputs) == 3
    assert result.dropped[0].input_id == image["id"] and "page_images" in result.dropped[0].reason and result.dropped[1:] == before.dropped


@pytest.mark.parametrize("always", [False, True])
def test_page_skips_a_standalone_image(always):
    """單獨上傳的影像不做整頁解讀：整張圖已由圖片描述處理。always: true 也一樣。不呼叫 model，留 info page_not_read。"""
    recs, blobs = standalone((300, 200))
    manifest, module, cfg = plugin("extract_page")
    ctx = make_ctx(blobs, ['{"relations": [], "unmatched": ["x"]}'])
    result = module.run(ctx, feed(manifest, recs), [], cfg | {"always": always})
    assert not ctx.calls and not result.outputs
    assert [(c.level, c.code) for c in result.checks] == [("info", "page_not_read")] and "單獨上傳的影像" in result.checks[0].detail


def _densified(nodes) -> str:
    """頁單元與原子事實的輸出（payload、support、check、略過）加上送給 model 的每次呼叫，取 sha256。"""
    def answer(prompt):
        listed = re.findall(r"^(n\d+) \[[^\]]+\] (.*)$", prompt, re.M)
        return json.dumps({"facts": [{"text": t, "refs": [c]} for c, t in listed], "skipped": []}, ensure_ascii=False)
    out = []
    for name in ("densify_basic", "densify_facts"):
        manifest, module, cfg = plugin(name)
        ctx = make_ctx({}, answer)
        res = module.run(ctx, feed(manifest, nodes), [], cfg)
        # derived（第 7 階段，design 7.4）不算：它只加在引用 OCR 或圖片描述的事實上，test_densify_derived_only_on_ocr_and_figure_facts 另外檢查
        out.append([[d.type, {k: v for k, v in d.payload.items() if k != "derived"}, d.support] for d in res.outputs]
                   + [[c.level, c.code, c.target, c.detail] for c in res.checks]
                   + [[d.input_id, d.reason] for d in res.dropped]
                   # 回覆的格式不算：第 9 階段加了清單的長度上限（test_replies_have_bounded_lists）
                   + [{k: v for k, v in c.items() if k != "response_format"} for c in ctx.calls])
    return hashlib.sha256(json.dumps(out, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


# 改動前（core.densify.basic 0.5.0、core.densify.facts 0.2.0，第 5 階段之前）pptx 與 pdf 的頁單元、事實與提示詞。
# 第 9 階段：雜湊不再含回覆的格式，所以值重算一次。用 core.densify.facts 0.3.0 算出的值相同
# core.densify.facts 0.5.0 改了提示詞，所以值再重算一次。用 0.4.0 的程式加上新的提示詞算出的值相同
BEFORE_LAYOUT = {"slide": "ca91b428740d7ba44a27707dff2efc390df60c66a55cd2db3386313d14e4887c",
                 "page": "ca91b428740d7ba44a27707dff2efc390df60c66a55cd2db3386313d14e4887c"}


def test_densify_of_slides_and_documents_is_unchanged_by_layout(parsed, ocred):
    """table 加 layout 之後，沒有 layout 的表（pptx、pdf）的頁單元、事實、提示詞與改動前逐字相同（tasks 5.3、5.4）。"""
    nodes = parsed.nodes + ocred.nodes
    assert any(kind(n) == "table" for n in nodes)
    assert {"slide": _densified(nodes), "page": _densified(_as_document(nodes))} == BEFORE_LAYOUT


def test_densify_derived_only_on_ocr_and_figure_facts(parsed, ocred):
    """第 7 階段加的 derived：pptx 的事實中，只有引用 OCR 或圖片描述的帶 derived，提示詞不變（上一個測試的雜湊含提示詞）。"""
    nodes = parsed.nodes + ocred.nodes
    by_id = {n["id"]: n for n in nodes}
    manifest, module, cfg = plugin("densify_facts")
    def answer(prompt):
        listed = re.findall(r"^(n\d+) \[[^\]]+\] (.*)$", prompt, re.M)
        return json.dumps({"facts": [{"text": t, "refs": [c]} for c, t in listed], "skipped": []}, ensure_ascii=False)
    res = module.run(make_ctx({}, answer), feed(manifest, nodes), [], cfg)
    from_image = lambda d: any(kind(by_id[s["id"]]) in ("ocr", "figure") or by_id[s["id"]]["payload"].get("origin") == "ocr" for s in d.support)
    assert any("derived" in d.payload for d in res.outputs)
    assert all(("derived" in d.payload) == from_image(d) for d in res.outputs)


def sheet_records(text: str, name="a.csv", **cfg) -> list[dict]:
    """core.extract.sheet 讀一份合成的 csv，回傳 records。"""
    manifest, module, defaults = plugin("extract_sheet")
    src = {"id": "src", "type": "core/source@1", "version": {"rev": 1}, "payload": {"filename": name}}
    return records(module.run(make_ctx({"src": text.encode()}), [src], [], defaults | cfg), manifest, [src])


def test_basic_unit_carries_layout_sheet_and_range():
    """清單的表：頁單元的 tables 另帶 layout、sheet 名稱、範圍（tasks 5.3）。值是 cell 的原文，不合併空白，欄內換行保留。"""
    recs = sheet_records('機台,備註\nEX-07,"需複查\n第二次"\n\nEX-08,  正常  \n')
    manifest, densify, _ = plugin("densify_basic")
    (unit,) = densify.run(make_ctx({}), feed(manifest, recs), [], {}).outputs
    table_id = next(r["id"] for r in recs if kind(r) == "table")
    assert unit.payload["tables"] == [{"node": table_id, "headers": ["機台", "備註"], "rows": [["EX-07", "需複查\n第二次"], ["", ""], ["EX-08", "  正常  "]],
                                       "layout": "list", "sheet": "CSV", "range": "A1:B4"}]
    recs = sheet_records("批號,良率\n" + "".join(f"L{i},0.9\n" for i in range(8)), list_max_rows=5, on_limit="truncate")
    (unit,) = densify.run(make_ctx({}), feed(manifest, recs), [], {}).outputs
    assert unit.payload["tables"][0]["total_rows"] == 8 and "〔已截斷：本 sheet 有 8 列，只讀前 5 列〕" in unit.payload["text"]


def test_basic_unit_text_of_a_large_list_is_a_preview():
    """3,000 列的清單：頁單元的可讀文字只留前段（檢索段落有大小上限），tables 帶全部的列給 core.compose.sheets。"""
    from kmp import sheets
    recs = sheet_records("批號,機台,良率\n" + "".join(f"L{i:05d},T{i % 5},0.9{i % 10}\n" for i in range(3000)))
    manifest, densify, _ = plugin("densify_basic")
    (unit,) = densify.run(make_ctx({}), feed(manifest, recs), [], {}).outputs
    assert len(unit.payload["text"]) < sheets.PREVIEW + 100 and "資料清單共 3,000 列" in unit.payload["text"]
    assert "批號: L00000 | 機台: T0 | 良率: 0.90" in unit.payload["text"] and len(unit.payload["tables"][0]["rows"]) == 3000


def _facts(recs, **cfg):
    manifest, module, defaults = plugin("densify_facts")
    ctx = make_ctx({}, ['{"facts": [], "skipped": []}'])
    res = module.run(ctx, feed(manifest, recs), [], defaults | cfg)
    return res, ctx


LOTS = "批號,機台,良率,日期,備註\n" + "".join(f"L{i:05d},T{i % 5},{'N/A' if i % 8 == 0 else f'0.9{i % 10}'},2026-01-{i % 28 + 1:02d},ok\n"
                                            for i in range(3000))


def test_facts_of_a_3000_row_list_is_one_description():
    """3,000 列的清單只產生一筆表說明（origin: program）：min、max、最常見的 3 個值、3 列樣本。不逐列產生事實，不問 model（tasks 5.4）。"""
    from kmp.reading import unsupported
    recs = sheet_records(LOTS)
    res, ctx = _facts(recs)
    (desc,) = res.outputs
    text = desc.payload["text"]
    assert desc.payload["origin"] == "program" and not list(Draft202012Validator(SCHEMAS[desc.type]).iter_errors(desc.payload))
    assert ctx.calls == [] and [(d.input_id, d.reason) for d in res.dropped] == [(recs[1]["id"], "只有標題，表格已由程式處理")]
    assert not [c for c in res.checks if c.level != "info"]
    assert "3,000 列" in text and "最小 0.90，最大 0.99" in text and "最小 2026-01-01，最大 2026-01-28" in text
    assert "最常見 T0（600 次）、T1（600 次）、T2（600 次）" in text and "非空 2,625" in text
    assert "第 2 列：批號：L00000；機台：T0；良率：N/A；日期：2026-01-01；備註：ok" in text and "第 4 列：" in text and "第 5 列：" not in text
    # 表說明的數字：程式算的計數之外，每個值都出自原表，所以引用它的知識能通過核對
    source = next(r for r in recs if kind(r) == "table")["payload"]["text"]
    values = re.sub(r"非空 [\d,]+|相異 [\d,]+|（[\d,]+ 次）|第 \d+ 列|前 \d+ 列|[\d,]+ 列|範圍 [A-Z]+\d+:[A-Z]+\d+|rdb 欄名 \w+|表 \w+|sheet「\w+」", "", text)
    assert unsupported(values, source) == []
    assert unsupported("良率的最大值是 0.99，共 3000 列", text) == [] and unsupported("良率的最大值是 0.98", text) == ["0.98"]


def test_facts_of_a_list_without_samples_or_top_values():
    """隱私：sample_rows、top_values 設成 0 時，表說明不帶樣本列與最常見的值。"""
    res, _ = _facts(sheet_records(LOTS), sample_rows=0, top_values=0)
    (desc,) = res.outputs
    assert "樣本" not in desc.payload["text"] and "最常見" not in desc.payload["text"] and "L00000" not in desc.payload["text"]


def test_facts_of_a_glossary_keep_one_fact_per_row():
    """術語表：說明欄平均超過 long_text_chars（30 字），每一列產生一筆含術語與說明的事實，位置指到該列（design 5.2）。"""
    rows = "".join(f"TERM-{i},第 {i} 個術語的說明，描述它在製程中的意義、使用的情境與常見的誤解，長度超過三十個字。\n" for i in range(60))
    recs = sheet_records("術語,說明\n" + rows)
    res, ctx = _facts(recs)
    desc, *rows = res.outputs
    assert desc.payload["text"].startswith("資料清單：表 ") and len(rows) == 60 and ctx.calls == []
    assert rows[0].payload["text"] == "CSV：術語：TERM-0；說明：第 0 個術語的說明，描述它在製程中的意義、使用的情境與常見的誤解，長度超過三十個字。"
    manifest, *_ = plugin("densify_facts")
    located = records(res, manifest, recs)
    assert [at(r)["range"] for r in located[1:3]] == ["A2:B2", "A3:B3"] and at(located[1])["anchor"] == "sheet:CSV row:2"
    assert at(located[1])["label"] == "sheet「CSV」"


def test_facts_of_a_truncated_list_say_so():
    recs = sheet_records("批號,良率\n" + "".join(f"L{i},0.9\n" for i in range(8)), list_max_rows=5, on_limit="truncate")
    res, ctx = _facts(recs)
    desc, note = res.outputs
    assert note.payload["text"].endswith("〔已截斷：本 sheet 有 8 列，只讀前 5 列〕")  # 假 model 沒有交代截斷說明，由程式補上原文 [D265]
    assert "只讀前 5 列，原有 8 列" in desc.payload["text"] and "select 的計數與加總只涵蓋前 5 列" in desc.payload["text"]
    assert len(ctx.calls) == 2  # 頁上的截斷說明是一般文字，照常交給 model。假 model 沒有交代它，所以重問一次


def test_facts_of_a_report_csv_are_rows_as_before():
    """layout_overrides 改成報表的 csv：照一般的表格逐列產生事實。"""
    recs = sheet_records("區域,營收\n北,100\n南,200\n小計,300\n", "季報.csv", layout_overrides=[{"file": "季報.csv", "layout": "report"}])
    res, _ = _facts(recs)
    assert [d.payload["text"] for d in res.outputs] == ["CSV：區域：北；營收：100", "CSV：區域：南；營收：200", "CSV：區域：小計；營收：300"]


def test_embedded_workbook_uses_the_shared_number_formats():
    """general-pipeline-formats 7.3：pptx 內嵌 workbook 的 cell 以 kmp.tables.display 產生，和 core.extract.sheet 同一套規則。
    spec：1234.5 配 #,##0 寫成 1,235。百分比、明確的日期（加 ISO 8601）、依地區而變的日期（只寫 ISO 8601）也一樣。"""
    import datetime as dt
    from openpyxl import Workbook
    from pptx.enum.shapes import PROG_ID
    wb = Workbook()
    ws = wb.active
    ws.append(["項目", "值"])
    for v, f in [(1234.5, "#,##0"), (0.153, "0.0%"), (dt.datetime(2026, 1, 5), "yyyy/m/d"), (dt.datetime(2026, 1, 5), "mm-dd-yy")]:
        ws.append(["x", v])
        ws.cell(ws.max_row, 2).number_format = f
    book = io.BytesIO()
    wb.save(book)
    book.seek(0)
    prs = Presentation()
    prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_ole_object(book, PROG_ID.XLSX, Inches(1), Inches(1), Inches(4), Inches(2))
    deck = io.BytesIO()
    prs.save(deck)
    (t,) = [n for n in parse(deck.getvalue()).nodes if kind(n) == "table"]
    assert [c["text"] for c in t["payload"]["cells"] if c["col"] == 1][1:] == ["1,235", "15.3%", "2026/1/5（2026-01-05）", "2026-01-05"]


def test_ocr_enlarges_small_images_only():
    """stage 9 實測：720×440 的長條圖，原尺寸只讀到 5 個數值標籤中的 1 個，放大後全部讀到。大圖原樣送出，快取照舊命中。"""
    manifest, module, cfg = plugin("extract_ocr")
    def sent(size):
        buf, seen = io.BytesIO(), []
        Image.new("RGB", size, "white").save(buf, "JPEG")
        node = _node("i", "picture", asset="a", media_type="image/jpeg", role="body")
        res = module.run(make_ctx({"a": buf.getvalue()}, ocr=lambda image: seen.append(image) or [{"text": "x", "bbox": [0, 0, 1, 1], "confidence": 1.0}]), [node], [], cfg)
        assert len(res.outputs) == 1
        return Image.open(io.BytesIO(seen[0])).size, seen[0] == buf.getvalue()
    assert sent((720, 440)) == ((2000, 1222), False)
    assert sent((300, 200)) == ((900, 600), False)  # 最多 3 倍
    assert sent((1920, 1080)) == ((1920, 1080), True)
