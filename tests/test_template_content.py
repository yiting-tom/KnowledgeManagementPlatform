"""範本內容（母片、版面配置、頁尾版位）的標示與只記一次 [D154]：以假的 ctx 執行 core.extract.pptx，答案在 samples/gen_sample04.py。"""
import io
import json

from jsonschema import Draft202012Validator
from pptx import Presentation
from pptx.oxml import parse_xml
from pptx.util import Inches

from kmp.types import SCHEMAS

from .acceptance.helpers import SAMPLES
from .test_plugins import _png, kind, parse

EXPECTED = json.loads((SAMPLES / "sample-04.expected.json").read_text(encoding="utf-8"))
NS = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" ' \
     'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
pages = lambda n: [s["locator"]["page"] for s in n["lineage"]["support"]]


def _identity(n) -> dict:
    p = n["payload"]
    return {"type": kind(n), "template": p.get("template"), "pages": pages(n)} | (
        {"text": p["text"], "role": p["role"]} if kind(n) == "text" else {"name": p.get("name")})


def test_sample_04_template_content_once_with_every_page():
    nodes = parse((SAMPLES / "sample-04.pptx").read_bytes()).nodes
    got = sorted((_identity(n) for n in nodes if "template" in n["payload"]), key=lambda e: json.dumps(e, sort_keys=True))
    assert got == sorted(EXPECTED["template"], key=lambda e: json.dumps(e, sort_keys=True))
    # 投影片自己的內容不帶標示；第 4 頁自己的背景不是範本
    assert [_identity(n) for n in nodes if kind(n) == "picture" and "template" not in n["payload"]] == \
        [e | {"template": None} for e in EXPECTED["not_template"]]
    assert all(len(pages(n)) == 1 for n in nodes if "template" not in n["payload"])
    assert not any(n["payload"].get("name") in EXPECTED["absent"] for n in nodes)
    for n in nodes:
        assert not n["type"].startswith("core/") or not list(Draft202012Validator(SCHEMAS[n["type"]]).iter_errors(n["payload"]))
    # 從任一頁都查得到適用的機密標示（第 6 頁隱藏了背景圖形）
    conf = lambda page: [n["payload"]["text"] for n in nodes if "CONF-42" in n["payload"].get("text", "") and page in pages(n)]
    assert all(conf(p) for p in range(1, 6)) and not conf(6)


def test_template_picture_is_not_painted_per_page():
    """母片的背景被第 1 頁的大圖蓋住一部分：背景仍只有一筆，存母片上的樣子，不記 partly_occluded。"""
    prs = Presentation()
    _, rid = prs.slide_master.part.get_or_add_image_part(_png("blue"))
    prs.slide_master._element.cSld.insert(0, parse_xml(
        f'<p:bg {NS}><p:bgPr><a:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></a:blipFill><a:effectLst/></p:bgPr></p:bg>'))
    for i in range(2):
        s = prs.slides.add_slide(prs.slide_layouts[6])
        if i == 0:
            s.shapes.add_picture(_png("red"), Inches(1), Inches(1), Inches(5), Inches(4))
    buf = io.BytesIO()
    prs.save(buf)
    parsed = parse(buf.getvalue())
    (bg,) = [n for n in parsed.nodes if n["payload"].get("name") == "background"]
    assert (bg["payload"]["template"], pages(bg)) == ("master", [1, 2])
    assert parsed.blobs[bg["payload"]["asset"]] == _png("blue").getvalue()
    assert not parsed.checks


def test_highlighted_run_parses():
    """a:highlight 沒有對應的 oxml 類別：不能對它用帶前綴的 xpath（sample-03 曾因此 XPathEvalError）。"""
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[6])
    run = s.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1)).text_frame.paragraphs[0].add_run()
    run.text = "高度注意"
    run.font._rPr.append(parse_xml(f'<a:highlight {NS}><a:srgbClr val="FFFF00"/></a:highlight>'))
    buf = io.BytesIO()
    prs.save(buf)
    assert [n["payload"]["text"] for n in parse(buf.getvalue()).nodes if kind(n) == "text"] == ["高度注意"]
