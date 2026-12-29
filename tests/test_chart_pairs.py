"""圖表的數值要和名稱寫在一起：沒有名稱時重問，仍沒有就標示，Densify 不替它配對。假的 model，不需要儲存。"""
import json
from types import SimpleNamespace

import pytest
import yaml
from jsonschema import Draft202012Validator

from kmp.types import SCHEMAS
from kmp_platform.pipeline import load_package

from .acceptance.helpers import REPO
from .test_figure_numbers import _rec, figure
from .test_figure_numbers import run as describe

_, facts = load_package(REPO / "plugins" / "densify_facts")
CFG = yaml.safe_load((REPO / "plugins" / "densify_facts" / "defaults.yaml").read_text(encoding="utf-8"))
OCR = "Rainfall (mm)\n100\n64\n58\n31\n50\n0\nOslo\nLima\nCairo"
LOOSE = "Rainfall (mm)\n\n| Rainfall (mm) |\n|---|\n| 58 |\n| 31 |\n| 64 |\n\nCairo 最多，Lima 最少。"
NAMED = "Rainfall (mm)\n\n| City | Rainfall (mm) |\n|---|---|\n| Oslo | 58 |\n| Lima | 31 |\n| Cairo | 64 |\n\nCairo 最多。"


def table(*rows):
    return "\n".join("| " + " | ".join(r) + " |" for r in (rows[0], ["---"] * len(rows[0]), *rows[1:]))


@pytest.mark.parametrize("text, values", [
    (LOOSE, ["58", "31", "64"]),
    (table(["", "量"], ["", "≈5 件"], ["", "≈7 件"], ["", "3 件（最低）"]), ["≈5 件", "≈7 件", "3 件（最低）"]),  # 第一欄是空的。一格有註解
    (table(["名稱", "量"], ["無", "5"], ["無", "7"]), ["5", "7"]),                          # 重問時照規定寫「無」
    (table(["量", "", ""], ["量", "5", "7"]), ["5", "7"]),                                 # 橫的表，欄沒有名稱
    ("| 量 | 5 | 7 |\n|---|---|---|", ["5", "7"]),                                         # 只有表頭
    ("| 量 |\n| 5 |\n| 7 |", ["5", "7"]),                                                  # 沒有分隔列
    (table(["甲", "乙"], ["9", "4"], ["6", "5"], ["8", "3"]), ["9", "6", "8", "4", "5", "3"]),  # 多系列少了類別欄：不是遞增的 X 軸，而且圖上有沒寫到的名稱
    ("各值：\n- 5\n- 7\n- 4", ["5", "7", "4"]), ("數值是 5、9、4。", ["5", "9", "4"])])          # 不是表格
def test_values_without_a_name_are_found(text, values):
    assert [v for g in figure.unpaired(text, OCR) for v in g["values"]] == values


@pytest.mark.parametrize("text", [
    NAMED, table(["量"], ["**Oslo**：58"], ["**Lima**：31"]),                    # 名稱和值寫在同一格（實測）
    table(["", "Oslo", "Lima"], ["量", "58", "31"]), table(["Oslo", "Lima"], ["58", "31"]),  # 橫的表
    table(["量", ""], ["Oslo", "58"], ["Lima", "31"]),                          # 值的欄沒有表頭（實測）
    table(["區間", "次數"], ["10–20", "3"], ["20–30", "9"]),                     # 直方圖
    table(["Rainfall (mm)", "Lima"], ["≈1.2", "≈16"], ["≈1.2", "≈17"], ["≈5", "≈3"]),          # 散布圖，X 重複
    table(["年", "Oslo／Lima"], ["2021", "5"], ["2022", "7"]), table(["月", "量"], ["1月", "5"], ["2月", "3"]),
    table(["組", "時", "量"], ["A", "前", "5"], ["", "後", "6"], ["B", "前", "7"], ["", "後", "8"]),  # 合併的格留空
    table(["", "2024", "2024"], ["", "上半", "下半"], ["甲", "5", "6"], ["乙", "7", "8"]),  # 兩層表頭
    table(["量"], ["58"]), table(["名稱"], ["Oslo"], ["Lima"]), table(["項目", "值"], ["溫度", "85 °C"], ["壓力", "3 bar"]),
    "Oslo、Lima、Cairo 依序是 58、31、64。", "Y 軸刻度 0、20、40、60。", "只有一條上升的曲線。", ""])
def test_ordinary_descriptions_are_not_flagged(text):
    assert figure.unpaired(text, "Rainfall (mm)\nOslo\nLima\nCairo") == []


def test_values_without_a_name_are_asked_again_in_the_same_retry():
    result, calls = describe(LOOSE + "\n數值 77", NAMED, ocr=OCR, confidence=0.99)
    assert len(calls) == 2 and calls[1].startswith(calls[0])
    assert "58、31、64" in calls[1] and "77" in calls[1].split("OCR 在圖上沒有讀到")[1] and "Oslo" in calls[1].split("沒有提到")[1]  # 三種問題，一次重問
    assert result.outputs[0].payload["text"] == NAMED and "unpaired" not in result.outputs[0].payload


def test_named_description_wins_over_a_shorter_list_of_missing_words():
    full = LOOSE + "\nOslo 100 50"  # 沒有漏字，但數值沒有名稱
    for answers in ((full, NAMED), (NAMED, full)):
        result, _ = describe(*answers, ocr=OCR, confidence=0.99)
        assert result.outputs[0].payload["text"] == NAMED and "figure_values_unpaired" not in [c.code for c in result.checks]


def test_still_unnamed_is_reported_and_passed_on():
    result, calls = describe(LOOSE, ocr=OCR)
    [d] = result.outputs
    assert len(calls) == 2 and d.payload["text"] == LOOSE
    assert d.payload["unpaired"] == [{"label": "Rainfall (mm)", "values": ["58", "31", "64"], "lines": [2, 6]}]
    assert [(c.level, c.code, c.target, c.detail) for c in result.checks] == [("warning", "figure_values_unpaired", "pic", "58、31、64")]
    assert not list(Draft202012Validator(SCHEMAS["core/node.figure@0"]).iter_errors(d.payload))


def test_other_figure_types_are_not_checked():
    calls = []
    inputs = [_rec("pic", "picture", {"asset": "a", "media_type": "image/png"}), _rec("type", "figure_type", {"target": "pic", "figure_type": "table"}),
              _rec("ocr", "ocr", {"target": "pic", "text": OCR, "lines": []})]
    ctx = SimpleNamespace(blob=SimpleNamespace(read=lambda a: b"png"),
                          model=SimpleNamespace(call=lambda m, msgs, **k: calls.append(msgs) or LOOSE))
    cfg = yaml.safe_load((REPO / "plugins/extract_figure/defaults.yaml").read_text(encoding="utf-8"))
    result = figure.run(ctx, inputs, [], cfg)
    assert len(calls) == 1 and "unpaired" not in result.outputs[0].payload


def densify(reply, *more, text=LOOSE, unpaired=({"label": "Rainfall (mm)", "values": ["58", "31", "64"], "lines": [2, 6]},), ocr=OCR):
    prompts = []

    def call(model, messages, **options):
        prompts.append(messages[0]["content"][0]["text"])
        return json.dumps({"facts": [{"text": t, "refs": list(r)} for t, *r in reply], "skipped": []}, ensure_ascii=False)
    nodes = [_rec("ocr", "ocr", {"target": "pic", "target_type": "picture", "text": ocr, "lines": [{"text": l} for l in ocr.split("\n")]}),
             _rec("fig", "figure", {"target": "pic", "figure_type": "chart", "text": text} | ({"unpaired": list(unpaired)} if unpaired else {})), *more]
    ctx = SimpleNamespace(model=SimpleNamespace(call=call), map=lambda fn, items: [fn(i) for i in items])
    return facts.run(ctx, nodes, [], CFG), prompts


def test_densify_cannot_pair_values_that_have_no_name():
    """model 照 OCR 的順序配對：它看不到這些數值，寫了也不會通過。數值由程式寫成一筆，說明沒有對應。"""
    result, prompts = densify([("Oslo 的雨量是 64", "n1", "n2"), ("Lima 的雨量是 100", "n1"), ("Cairo 的雨量最多", "n2")])
    sent = prompts[0].split("元素：")[1].split("只輸出 JSON")[0]
    assert "Oslo" in sent and "Cairo 最多" in sent and not any(v in sent for v in ("58", "31", "64", "100", "50"))
    texts = [d.payload["text"] for d in result.outputs]
    assert len(texts) == 2 and texts[1] == "Cairo 的雨量最多"
    assert "31、58、64" in texts[0] and "Rainfall (mm)" in texts[0] and not any(n in texts[0] for n in ("Oslo", "Lima", "Cairo"))
    assert result.outputs[0].payload["origin"] == "program" and result.outputs[0].payload["derived"] == ["figure"]
    assert not any(list(Draft202012Validator(SCHEMAS[d.type]).iter_errors(d.payload)) for d in result.outputs)


def test_densify_still_uses_a_pair_written_elsewhere_on_the_page():
    body = _rec("body", "text", {"text": "Oslo 的雨量是 58 mm", "role": "body"})
    result, _ = densify([("Oslo 的雨量是 58 mm", "n3")], body)
    assert "Oslo 的雨量是 58 mm" in [d.payload["text"] for d in result.outputs]


def test_densify_keeps_the_other_tables_of_the_same_picture():
    text = LOOSE + "\n\n| City | Days |\n|---|---|\n| Oslo | 58 |\n\nLima 是 31。最多的是 Cairo。"
    _, prompts = densify([("Oslo 是 58", "n2")], text=text)
    assert "| Oslo | 58 |" in prompts[0] and "Lima 是 31" not in prompts[0] and "最多的是 Cairo" in prompts[0]


def test_densify_of_a_named_chart_is_unchanged():
    result, prompts = densify([("Oslo 的雨量是 58", "n1", "n2")], text=NAMED, unpaired=())
    assert NAMED in prompts[0] and OCR in prompts[0] and [d.payload["text"] for d in result.outputs][0] == "Oslo 的雨量是 58"


def test_densify_of_a_chart_with_nothing_but_loose_values():
    result, prompts = densify([], text="| 量 |\n|---|\n| 5 |\n| 7 |", unpaired=[{"label": "量", "values": ["≈7", "5"], "lines": [0, 3]}], ocr="5\n7")
    assert not prompts and len(result.outputs) == 1 and "量：" in result.outputs[0].payload["text"] and "5、≈7" in result.outputs[0].payload["text"]
    assert [d.input_id for d in result.dropped] == ["ocr"] and not result.checks
