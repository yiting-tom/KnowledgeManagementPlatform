"""Extract 答案集 [D148]：答案檔與樣本、產生器沒有脫節；比對規則算得出正確、不符、多出。不需要實際系統。"""
import json
import re
import zipfile

import pytest

from kmp.reading import flat
from tests.acceptance.helpers import SAMPLES
from tests.conformance.extract_score import score

NAMES = ["sample-01", "sample-02", "sample-03"]


def xml_text(pptx) -> dict:
    """{投影片序號: 該頁所有文字}，另有 "notes"（全部備忘稿）與 "all"（整個檔案）。"""
    z = zipfile.ZipFile(pptx)
    text = lambda name: "".join(re.findall(r"<a:t>([^<]*)</a:t>", z.read(name).decode()))
    out = {int(m[1]): text(n) for n in z.namelist() if (m := re.fullmatch(r"ppt/slides/slide(\d+)\.xml", n))}
    out["notes"] = "".join(text(n) for n in z.namelist() if n.startswith("ppt/notesSlides/notesSlide"))
    out["all"] = "".join(text(n) for n in z.namelist() if n.endswith(".xml"))
    return {k: flat(v.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")) for k, v in out.items()}


@pytest.mark.parametrize("name", NAMES)
def test_answers_match_sample(name):
    answers = json.loads((SAMPLES / f"{name}.extract.json").read_text(encoding="utf-8"))
    xml = xml_text(SAMPLES / answers["file"])
    source = flat((SAMPLES / answers["generator"]).read_text(encoding="utf-8"))
    where = lambda a: xml["notes"] if a.get("retained_as") == "notes" else xml["all"] if a.get("template") else xml[a["slide"]]
    stale = [a["text"] for a in answers.get("text", []) if flat(a["text"]) not in where(a)]
    stale += [v for t in answers.get("tables", []) for row in t["cells"] for v in row  # 嵌入的活頁簿不在投影片的 XML 裡：對產生器
              if flat(v) not in (source if t.get("embedded") else xml["all"])]
    stale += [x for p in answers.get("pictures", []) for x in p.get("ocr", []) + p.get("no_ocr", []) for w in x.split() if flat(w) not in source]
    assert not stale, f"答案與樣本或產生器不符：{stale[:10]}"


def rec(id_, type_, slide, region=None, **payload):
    loc = {"source": "src", "page": slide, "anchor": "shape:1"} | ({"region": region} if region else {})
    return {"id": id_, "type": f"core/node.{type_}@0", "payload": {"origin": "native"} | payload, "lineage": {"locators": [loc], "support": []}}


def test_score_counts_correct_wrong_and_extra():
    answers = {
        "text_complete": True,
        "text": [{"slide": 1, "text": "甲"}, {"slide": 1, "text": "乙"}, {"slide": 1, "text": "備忘", "retained_as": "notes"}],
        "tables": [{"slide": 1, "header_rows": 1, "cells": [["A", "B"], ["1", "2"]], "fills": {"1,1": "紅"}}],
        "charts": [{"slide": 1, "series": [{"name": "s", "points": [["W1", 1], ["W2", 2]]}]}],
        "pictures": [{"slide": 1, "at": [1.0, 1.0], "type": ["chart"], "ocr": ["UCL 85", "LCL 45"]}],
        "blocks": [{"slide": 1, "kind": "flow", "edges": [["甲", "乙"], ["乙", "丙"]]}],
    }
    expected = {"facts": [{"slide": 1, "kind": "image-only", "fact": "管制圖：UCL 85、LCL 45"}]}
    cells = [{"row": 0, "col": 0, "text": "A"}, {"row": 0, "col": 1, "text": "B"}, {"row": 1, "col": 0, "text": "1"},
             {"row": 1, "col": 1, "text": "3", "fill": {"name": "紅", "hex": "#FF0000"}}]
    records = [
        rec("c", "container", 1, width=10 * 914400, height=5 * 914400, kind="slide"),
        rec("t1", "text", 1, text="甲", role="body"), rec("t2", "text", 1, text="丙", role="body"),
        rec("n", "text", 1, text="備忘", role="note", visibility="retained", retained_as="notes"),
        rec("tb", "table", 1, rows=2, cols=2, header_rows=1, cells=cells, text=""),
        rec("ch", "chart", 1, text="", series=[{"name": "s", "points": [{"category": "W1", "y": 1.0}, {"category": "W2", "y": 5.0}]}]),
        rec("p", "picture", 1, region=[0.1, 0.2, 0.5, 0.6]),
        rec("o", "ocr", 1, target="p", text="UCL 85\nLCL 4S", lines=[]),
        rec("ft", "figure_type", 1, target="p", figure_type="chart"),
        rec("f", "figure", 1, target="p", text="管制圖，UCL 為 85"),
        rec("fl", "structure", 1, kind="flow", members=["t1"], edges=[{"from_text": "甲", "to_text": "乙"}]) | {"payload": {
            "origin": "program", "kind": "flow", "members": ["t1"], "edges": [{"from_text": "甲", "to_text": "乙"}]}},
    ]
    s = score("x.pptx", records, [], answers, expected)
    assert (s["text"]["correct"], s["text"]["expected"], s["text"]["extra"]) == (1, 2, 1)
    assert "丙" in s["text"]["extras"][0] and "乙" in s["text"]["misses"][0]
    assert (s["retained"]["correct"], s["retained"]["expected"]) == (1, 1)
    assert (s["table"]["correct"], s["table"]["expected"]) == (4, 5) and "(1,1)" in s["table"]["misses"][0]
    assert (s["table_fill"]["correct"], s["table_fill"]["extra"]) == (1, 0)
    assert (s["chart"]["correct"], s["chart"]["expected"], s["chart"]["extra"]) == (1, 2, 1)
    assert (s["picture"]["correct"], s["figure_type"]["correct"]) == (1, 1)
    assert (s["ocr"]["correct"], s["ocr"]["expected"]) == (1, 2)
    assert (s["blocks"]["correct"], s["blocks"]["expected"]) == (1, 2)
    assert (s["figure"]["correct"], s["figure"]["expected"]) == (2, 4) and "45" in s["figure"]["misses"][0]
