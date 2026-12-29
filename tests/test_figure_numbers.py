"""圖片描述的數值核對 [D150]：描述裡的數值與代碼要在這張圖的 OCR 裡，或標成估計值。假的 model，不需要儲存。"""
from types import SimpleNamespace

import yaml
from jsonschema import Draft202012Validator

from kmp.types import SCHEMAS
from kmp_platform.pipeline import load_package

from .acceptance.helpers import REPO

PATH = REPO / "plugins" / "extract_figure"
_, figure = load_package(PATH)
CFG = yaml.safe_load((PATH / "defaults.yaml").read_text(encoding="utf-8"))
OCR = "FDC Dashboard\nLT-24107 / #07 CH_PRESS 92 mTorr USL 85\n112.5 1,234 ALM-2O31"  # 2O31：OCR 把 0 讀成 O


def _rec(id_, kind, payload, region=(0.1, 0.2, 0.6, 0.8)):
    return {"id": id_, "type": f"core/node.{kind}@0", "version": {"rev": 1},
            "lineage": {"locators": [{"page": 1, "region": list(region)}]}, "payload": {"origin": "model"} | payload}


def run(*answers, ocr=OCR, confidence=0.2):
    calls, queue = [], list(answers)

    def call(model, messages, *, cache=True, **options):
        calls.append(messages[0]["content"][0]["text"])
        return queue.pop(0) if len(queue) > 1 else queue[0]
    inputs = [_rec("pic", "picture", {"origin": "native", "asset": "a", "media_type": "image/png"}),
              _rec("type", "figure_type", {"target": "pic", "figure_type": "chart"}),
              _rec("title", "text", {"origin": "native", "text": "2024 Q3 FDC 報告 LT-55555", "role": "title"}, (0, 0, 1, 0.1))]
    if ocr is not None:
        inputs.append(_rec("ocr", "ocr", {"origin": "ocr", "target": "pic", "text": ocr,
                                         "lines": [{"text": l, "bbox": [0, 0, 1, 1], "confidence": confidence} for l in ocr.splitlines()]}))
    ctx = SimpleNamespace(model=SimpleNamespace(call=call), blob=SimpleNamespace(read=lambda a: b"png"))
    result = figure.run(ctx, inputs, [], CFG)
    return result, calls


def test_supported_values_pass_without_retry():
    """全形、千分位、單位黏著、代碼裡的 O/0 混淆、估計值與條列編號都不擋。"""
    result, calls = run("1. 類型：FDC 圖\n2. LT-24107 的 #07 壓力 ９２ mTorr，超過 USL 85；112.5、1234；ALM-2031；平均 ≈88 mTorr，約 3–5 點")
    [d] = result.outputs
    assert len(calls) == 1 and not result.checks and "unsupported" not in d.payload
    assert "≈" in calls[0] and "標題與附近文字裡的數值" in calls[0]  # 程式附加的規則


def test_fabricated_and_miscopied_values_are_flagged_not_deleted():
    """編造的批號、抄錯一位數（12.5 不是 112.5 的一部分）、周圍文字裡的代碼都不算依據；重問後仍不符就標示。"""
    text = "LT-24107 壓力 93 mTorr（應為 92），數值 12.5；批號 LT-99999；報告 LT-55555"
    result, calls = run(text)
    [d] = result.outputs
    assert len(calls) == 2 and "LT-99999" in calls[1] and "請輸出完整的描述" in calls[1]
    assert d.payload["text"] == text and d.payload["unsupported"] == ["93", "12.5", "LT-99999", "LT-55555"]
    assert [(c.level, c.code, c.target, c.detail) for c in result.checks if c.code == "figure_number_unsupported"] == [
        ("warning", "figure_number_unsupported", "pic", "93、12.5、LT-99999、LT-55555")]
    assert not list(Draft202012Validator(SCHEMAS["core/node.figure@0"]).iter_errors(d.payload))


def test_retry_that_marks_estimates_is_accepted():
    # 圖上沒有字（OCR 執行了、讀不到文字）：計數必須標成估計。沒有 OCR 紀錄表示 OCR 拒絕了這張圖，另有 figure_without_ocr
    result, calls = run("缺陷 3 個，集中在邊緣", "缺陷 ≈3 個，集中在邊緣", ocr="")
    [d] = result.outputs
    assert len(calls) == 2 and "\n3\n" in calls[1]
    assert d.payload["text"] == "缺陷 ≈3 個，集中在邊緣" and "unsupported" not in d.payload and not result.checks


def test_one_retry_for_both_directions():
    """OCR 讀到的沒寫（ocr_not_covered）與描述多寫的數值，合併成一次重問。"""
    result, calls = run("數值 77", ocr="Yield 92.5%", confidence=0.99)
    assert len(calls) == 2 and "92.5%" in calls[1] and "77" in calls[1].split("OCR 在圖上沒有讀到")[1]
    assert sorted(c.code for c in result.checks) == ["figure_number_unsupported", "ocr_not_covered"]


def test_worse_retry_keeps_the_first_description():
    """漏掉的加沒有依據的：第二次比較多或一樣多時留第一次，比較少才換 [D268]。check 與 unsupported 說的是留下的那一次。"""
    ocr = "Yield 92.5%\nAlpha\nBeta"
    first, worse = "良率 92.5%，Yield，Alpha", "良率 92.5%，數值 77"  # 漏 Beta，第二次漏 3 個字、多 1 個數值
    result, calls = run(first, worse, ocr=ocr, confidence=0.99)
    assert len(calls) == 2 and result.outputs[0].payload["text"] == first and "unsupported" not in result.outputs[0].payload
    assert [c.code for c in result.checks] == ["ocr_not_covered"]
    result, _ = run(first, "良率 92.5%，Yield，Beta", ocr=ocr, confidence=0.99)  # 一樣多：第一次
    assert result.outputs[0].payload["text"] == first
    result, _ = run(first + "，數值 77", "良率 92.5%，Yield，Alpha", ocr=ocr, confidence=0.99)  # 變少：第二次，雖然還漏一個
    assert result.outputs[0].payload["text"] == first and "unsupported" not in result.outputs[0].payload


def test_retry_that_did_not_see_the_picture_never_wins():
    """第二次看不到圖：漏的字可能比較少（它抄了提示裡的清單），仍留第一次。"""
    for blind in ("", "無法看到圖片。OCR 讀到 Yield、92.5%、Alpha"):
        result, calls = run("良率 92.5%", blind, ocr="Yield 92.5%\nAlpha", confidence=0.99)
        assert len(calls) == 2 and result.outputs[0].payload["text"] == "良率 92.5%"


def test_glued_words_are_not_missing():
    """OCR 把字黏在一起、少了連字號、把 l 讀成 I：不算漏，不重問 [D268]。真的漏掉的字與數字的規則不變。"""
    assert figure.missing_from("chamberleak UCL-85--- MFG-Shift CI2", "chamber leak；UCL 85；MFG Shift；Cl2") == []
    assert figure.missing_from("Valve_7 pump 12.5 40%", "valve 8，1 2.5，40") == ["Valve_7", "pump", "12.5"]
    # 短的詞不能跨過別的詞對上
    for word, said in [("PM", "The temp max is high"), ("NG", "open in Gate"), ("SEM", "these maps"), ("RF", "for four")]:
        assert figure.missing_from(word, said) == [word]
    assert figure.missing_from("E01 LOT-A1O3 chamber-leak", "e-01；lot a103；chamberleak") == []
    assert figure.missing_from("SEM20.0kX5.0kVWD 4.1mm", "SEM 20.0kX 5.0kV WD 4.1mm") == []


def test_numbers_extraction():
    assert figure.numbers("1. 第 2 張：Q3 的 12.5nm、45%、1,234 與 ≈10~20") == [
        ("Q3", False), ("12.5", False), ("45", False), ("1,234", False), ("10", True), ("20", True)]


def test_labels_and_page_numbers():
    """實測發現的誤擋：粗體的條列編號、提示詞要的「區塊 N」不取；p.12 的 12 對得上，112.5 裡的 12.5 對不上。"""
    assert figure.numbers("**1. 呈現的結構**\n區塊 6：文字\n子圖 2") == []
    assert figure.unsupported_numbers("頁碼 12，數值 12.5", "p.12 | 112.5") == ["12.5"]


def test_confusable_mapping_does_not_break_glued_letters():
    """OCR 把 LCL 45 讀成 LGL45：o/i/l 轉換會把它變成 1G145，原樣也要比。"""
    assert figure.unsupported_numbers("LGL 45、LOT-A103", "-LGL45- | LOT-A1O3") == []


def test_trailing_zeros_are_the_same_value():
    assert figure.unsupported_numbers("刻度 5、12.5、12", "5.0 | 12.50 | 12.6") == ["12"]


def test_dates_and_times_compare_as_a_whole():
    """實測：OCR 有 2026/10/09，描述寫成 2026/09；逐個數字比都找得到，整串比才抓得到。"""
    assert figure.unsupported_numbers("Date: 2026/09，14:41，頁 2/5，10/09", "2026/10/09 (Fri) 14:41 | 2 / 5") == ["2026/09"]


def test_reader_marks_unverified_values():
    """寫出 figure 的文字時，unsupported 的數值前加「〔未核對〕」，其他數值不變（design 7.4 第 2 點）。"""
    from kmp.reading import reader
    result, _ = run("LT-24107 壓力 93 mTorr（應為 92），數值 12.5。批號 LT-99999。報告 LT-55555")
    [d] = result.outputs
    node = {"id": "fig", "type": d.type, "payload": d.payload}
    assert reader([node])(node) == "LT-24107 壓力 〔未核對〕93 mTorr（應為 92），數值 〔未核對〕12.5。批號 〔未核對〕LT-99999。報告 〔未核對〕LT-55555"


def test_unverified_mark_only_on_whole_values():
    """數值要整個對上才標：1993、112.5、12.55、LT-99999A 不標。全形的數字也標，原文的字不變。"""
    from kmp.reading import reader
    node = {"id": "fig", "type": "core/node.figure@0",
            "payload": {"origin": "model", "target": "pic", "text": "1993 年 93 點、１２.５、112.5、12.55、LT-99999A、LT-99999。",
                        "unsupported": ["93", "12.5", "LT-99999"]}}
    assert reader([node])(node) == "1993 年 〔未核對〕93 點、〔未核對〕１２.５、112.5、12.55、LT-99999A、〔未核對〕LT-99999。"
    page = {"id": "pg", "type": "core/node.figure@0", "payload": node["payload"] | {"figure_type": "page", "text": "數值 93"}}
    assert reader([page])(page) == "頁面上另有（僅來自整頁解讀）：數值 〔未核對〕93"
