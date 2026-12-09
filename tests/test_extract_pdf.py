"""PDF 的 Extract [D153]：core.extract.pdf（以假的 /document 回覆）、依格式分派、ctx.ocr.document 經 gateway。不呼叫 model 與 OCR 服務。"""
import hashlib
import io
from types import SimpleNamespace
from urllib.error import URLError

import pypdfium2 as pdfium
import pytest
from PIL import Image

from kmp_platform import gateway, pipeline

from .acceptance.helpers import REPO, SAMPLES
from .test_platform import _mini, _project, stores  # noqa: F401（stores 是 fixture）

PDF = SAMPLES / "sample-pdf-01.pdf"
item = lambda ref, label, bbox, **kw: {"ref": ref, "label": label, "bbox": bbox, **kw}
cell = lambda r, c, text, fill="FFFFFF", **kw: {"row": r, "col": c, "rowspan": 1, "colspan": 1, "text": text, "fill": fill, **kw}
PAGES = [
    {"ocr": False, "items": [item("#/texts/0", "page_header", [0.37, 0.04, 0.63, 0.05], text="頁首"),
                             item("#/texts/1", "section_header", [0.1, 0.13, 0.3, 0.15], text="1. 摘要", level=1),
                             item("#/texts/2", "list_item", [0.12, 0.25, 0.4, 0.26], text="甲", depth=2, marker="•"),
                             item("#/texts/4", "list_item", [0.12, 0.34, 0.4, 0.36], text="丙", depth=2, marker="•"),
                             item("#/texts/3", "list_item", [0.16, 0.29, 0.4, 0.31], text="乙", depth=3, marker="◦"),  # docling 排在丙之後
                             item("#/texts/5", "text", [0.1, 0.4, 0.5, 0.42], text="白色的字", visible=False)]},
    {"ocr": True, "items": [item("#/texts/0", "text", [0.1, 0.1, 0.9, 0.2], text="掃描頁的內文"),
                            item("#/pictures/0", "picture", [0.34, 0.29, 0.66, 0.52], captions=["#/texts/1"])]},
    {"ocr": False, "items": [item("#/tables/0", "table", [0.09, 0.14, 0.91, 0.28], rows=6, cols=4, header_rows=2,
                                  grid={"xs": [0.1, 0.3, 0.5, 0.7, 0.9], "ys": [0.14, 0.16, 0.18, 0.2, 0.22, 0.24, 0.26]},
                                  cells=[cell(0, 0, "機台", rowspan=2), cell(0, 1, "膜厚", colspan=2), cell(0, 3, "判定", rowspan=2),
                                         cell(1, 1, "中心"), cell(1, 2, "邊緣"),
                                         *[cell(r, c, f"{r}{c}") for r in (2, 3) for c in range(4) if (r, c) != (3, 3)], cell(3, 3, "NG", "FF8080"),
                                         cell(4, 0, "CVD-03", rowspan=2), *[cell(r, c, f"{r}{c}") for r in (4, 5) for c in (1, 2, 3)]])]},
    URLError("連不上"),
    {"ocr": False, "items": []},
]


def run_plugin():
    _, module = pipeline.load_package(REPO / "plugins" / "extract_pdf")
    blobs, replies = {"src": PDF.read_bytes()}, iter(PAGES)

    def document(engine, data, media_type):
        assert engine == "docling-2.155.0" and media_type == "application/pdf" and len(pdfium.PdfDocument(data)) == 1
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return {"width": 595.3, "height": 841.9} | reply

    def put(data, media_type):
        blobs[name := f"assets/{hashlib.sha256(data).hexdigest()}"] = data
        return name
    ctx = SimpleNamespace(ocr=SimpleNamespace(document=document), blob=SimpleNamespace(read=blobs.__getitem__, put=put),
                          map=lambda fn, xs: [fn(x) for x in xs])
    src = {"id": "src", "type": "core/source@1", "version": {"rev": 1}, "payload": {"filename": "a.pdf"}}
    return module, module.run(ctx, [src], [], {"engine": "docling-2.155.0", "scale": 1.5, "picture_scale": 3}), blobs


def test_pdf_pages_text_roles_and_order():
    _, result, _ = run_plugin()
    kind = lambda d: d.type.split(".")[1].split("@")[0]
    loc = lambda d: d.support[0]["locator"]
    assert sorted(loc(d)["page"] for d in result.outputs if kind(d) == "container") == [1, 2, 3, 4, 5]
    assert sorted(loc(d)["page"] for d in result.outputs if kind(d) == "page_image") == [1, 2, 3, 4, 5]  # 解析失敗的第 4 頁也有
    first = sorted((d for d in result.outputs if kind(d) == "text" and loc(d)["page"] == 1), key=lambda d: loc(d)["order"])
    assert [(d.payload["text"], d.payload["role"], d.payload.get("level")) for d in first] == [
        ("頁首", "header", None), ("1. 摘要", "heading", 1), ("甲", "list_item", 1), ("乙", "list_item", 2), ("丙", "list_item", 1)]
    assert all(d.payload["origin"] == "native" and loc(d)["kind"] == "page" and "region" in loc(d) and loc(d)["anchor"].startswith("#/") for d in first)
    scanned = next(d for d in result.outputs if kind(d) == "text" and loc(d)["page"] == 2)
    assert scanned.payload["origin"] == "ocr"
    codes = {(c.level, c.code, c.detail.split("：")[0]) for c in result.checks}
    assert {("info", "excluded_invisible", "第 1 頁"), ("warning", "pdf_page_not_parsed", "第 4 頁")} <= codes
    assert not any(d.payload.get("text") == "白色的字" for d in result.outputs)


def test_pdf_table_and_picture():
    _, result, blobs = run_plugin()
    table = next(d for d in result.outputs if d.type == "core/node.table@0")
    p = table.payload
    assert (p["rows"], p["cols"], p["header_rows"], p["origin"]) == (6, 4, 2, "native")
    assert {(c["row"], c["col"]) for c in p["cells"] if c.get("rowspan") == 2} == {(0, 0), (0, 3), (4, 0)}
    assert [(c["row"], c["col"], c["fill"]["name"]) for c in p["cells"] if "fill" in c] == [(3, 3, "紅")]  # 白底不記
    assert "grid" in table.support[0]["locator"]
    pic = next(d for d in result.outputs if d.type == "core/node.picture@0")
    assert pic.payload["origin"] == "native" and pic.payload["name"] == "picture"
    im = Image.open(io.BytesIO(blobs[pic.payload["asset"]]))
    box = pic.support[0]["locator"]["region"]
    assert abs(im.width / im.height / ((box[2] - box[0]) * 595.3 / ((box[3] - box[1]) * 841.9)) - 1) < 0.05  # 裁出的圖與範圍框同比例


def test_single_page_bytes_are_stable():
    module, _, _ = run_plugin()
    pdf = pdfium.PdfDocument(str(PDF))
    assert module.one_page(pdf, 2) == module.one_page(pdf, 2)  # /ID 歸零：gateway 的快取鍵才穩定


def test_formats_route_documents(stores, tmp_path, monkeypatch):
    """宣告 formats 的 plugin 只處理該格式的文件；沒宣告的照舊處理全部 [D153]。"""
    monkeypatch.setattr(pipeline, "_plugins", {})
    for name, out, fmt in (("t.pptx", "x/a@0", ["pptx"]), ("t.pdf", "x/b@0", ["pdf"]), ("t.any", "x/c@0", None)):
        pipeline.install_plugin(_mini(tmp_path, name, "extract", ["core/source@1"], [out], **({"formats": fmt} if fmt else {})))
    dp = _project()
    pptx = pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner="u")
    pdf = pipeline.upload(dp, PDF, classification="C", owner="u")
    assert sorted(pipeline.pending(dp)) == sorted([("t.pptx", pptx), ("t.any", pptx), ("t.pdf", pdf), ("t.any", pdf)])
    while todo := pipeline.pending(dp):
        assert pipeline.run_unit(dp, *todo[0])["status"] == "ok"
    assert pipeline.plan(dp)[("t.pdf", pptx)] == pipeline.plan(dp)[("t.pptx", pdf)] == "ok"  # 不執行，也不算失敗


def test_document_goes_through_gateway(stores, monkeypatch):
    sent, dp = [], _project()
    monkeypatch.setattr(gateway, "_post", lambda url, data, headers: sent.append(url) or {"page": {"ocr": False, "items": []}})
    monkeypatch.setenv("KMP_OCR_URL", "http://gateway.invalid")
    with pytest.raises(PermissionError, match="未宣告"):
        gateway.document(dp, "other", b"%PDF", "application/pdf", allowed=["doc"])
    assert gateway.document(dp, "doc", b"%PDF", "application/pdf", allowed=["doc"]) == gateway.document(dp, "doc", b"%PDF", "application/pdf", allowed=["doc"])
    assert sent == ["http://gateway.invalid/document"]  # 未宣告的不送出；第二次命中快取
