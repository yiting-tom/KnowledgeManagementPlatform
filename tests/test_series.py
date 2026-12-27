"""程式彙整 [D248、D249]：kmp.series 的每條規則，與 core.synthesize.topics 的整合。Model 是假的。資料是合成的。"""
import re

import pytest

from kmp import okf, series

from .test_knowledge import compose, fact, json_dump, okf_bundle, old_group, standin, synth, uf, valid

DAYS = [3, 5, 8, 11, 14, 20, 23]


def items(texts, table="", topic="", **more):
    return [{"key": f"f{i}", "text": t, "topic": topic, "table": table, "row": i + 2 if table else None, "place": ("s", 1), "estimate": False} | more
            for i, t in enumerate(texts)]


def log(name="KD-7", n=6, value=lambda i: 40 + i, tail="。"):
    return [f"4 月 {DAYS[i]} 日，{name} 的水位為 {value(i)} 公分{tail}" for i in range(n)]


def row(i, v, status="正常", unit="", key="RX"):
    return f"批次：{key}-{100 + i}；日期：04/{i + 10}；濃度：{v}{unit}；判定：{status}"


def keys(found):
    return [set(s["keys"]) for s in found["series"]]


# ---- 會彙整的 ----

def test_sentences_with_the_same_wording_become_one_series():
    [s] = series.find(items(log()), 5)["series"]
    assert s["keys"] == [f"f{i}" for i in range(6)]
    assert "6 筆" in s["statement"] and "〔40 至 45〕 公分" in s["statement"] and "〔4 月 3 日 至 4 月 20 日〕" in s["statement"] and "KD-7" in s["statement"]
    assert all(f"4 月 {DAYS[i]} 日：{40 + i}" in s["note"] for i in range(6))  # 逐筆的原值在 note


def test_table_rows_become_one_series_with_row_range_and_unit():
    [s] = series.find(items([row(i, 1.5 + i, unit=" ppm") for i in range(6)], table="t"), 5)["series"]
    assert "6 筆" in s["statement"] and "濃度：〔1.5 至 6.5〕 ppm" in s["statement"] and "判定：正常" in s["statement"]
    assert "第 2 至 7 列" in s["statement"] and "RX-100" in s["statement"] and "RX-105" in s["statement"]


def test_numbers_are_compared_as_numbers_and_keep_the_source_writing():
    [s] = series.find(items([row(i, v) for i, v in enumerate(["9", "1,250", "980", "87.50", "-3"])], table="t"), 5)["series"]
    assert "〔-3 至 1,250〕" in s["statement"]


def test_fewer_than_the_minimum_is_not_a_series():
    assert not series.find(items(log(n=4)), 5)["series"] and not series.find(items(log()), 0)["series"]


def test_order_of_input_does_not_change_the_result():
    a = items(log())
    assert series.find(a, 5)["series"][0]["statement"] == series.find(a[::-1], 5)["series"][0]["statement"]


# ---- 不彙整的 ----

@pytest.mark.parametrize("why, texts", [
    ("單位不同", [row(i, i + 1, unit=" ppm" if i % 2 else " mg") for i in range(8)]),
    ("值的寫法混雜：文字", [row(i, v) for i, v in enumerate(["1", "2", "<3", "4", "5", "6"])]),
    ("值的寫法混雜：科學記號", [row(i, v) for i, v in enumerate(["1200", "1.3E+03", "1400", "1500", "1600", "1700"])]),
    ("值的寫法混雜：千分位", [row(i, v) for i, v in enumerate(["1,200", "1300", "1,400", "1,500", "1,600", "1,700"])]),
    ("值的寫法混雜：前面補零", [row(i, v) for i, v in enumerate(["0012", "13", "14", "15", "16", "17"])]),
    ("沒有數值欄", [f"批次：RX-{i}；日期：04/{i + 10}；判定：正常" for i in range(8)]),
    ("沒有時間也沒有鍵", [f"站別：北；濃度：{i}" for i in range(8)]),
    ("每列各說一件事", [f"事項：{t}；日期：04/1{i}；費用：{i * 10}" for i, t in enumerate(["換濾網", "清水塔", "修馬達", "校正", "巡管線", "補藥劑"])]),
])
def test_table_is_left_alone_when(why, texts):
    assert not series.find(items(texts, table="t"), 5)["series"], why


@pytest.mark.parametrize("why, texts", [
    ("單位不同", [f"4 月 {d} 日，KD-7 的水位為 {d} {'公分' if i % 2 else '公尺'}。" for i, d in enumerate(DAYS)]),
    ("實際值與目標值", [f"4 月 {d} 日，KD-7 的水位{'目標' if i % 2 else ''}為 {d} 公分。" for i, d in enumerate(DAYS)]),
    ("不同對象", [f"4 月 {d} 日，KD-{d} 的水位為 {d} 公分。" for d in DAYS]),
    ("以數字命名的對象", [f"4 月 {d} 日，{d} 號閘門的水位為 {d + 1} 公分。" for d in DAYS]),
    ("以數字命名的對象，帶「的」", [f"4 月 3 日，北區 {d} 廠的水位為 {d + 1} 公分。" for d in DAYS]),
    ("沒有時間", [f"KD-7 的水位為 {d} 公分。" for d in DAYS]),
    ("估讀值", [f"4 月 {d} 日，KD-7 的水位約 {d} 公分。" for d in DAYS]),
    ("估讀值", [f"4 月 {d} 日，KD-7 的水位為 {d} 公分左右。" for d in DAYS]),
])
def test_sentences_are_left_alone_when(why, texts):
    assert not series.find(items(texts), 5)["series"], why


def test_estimates_from_charts_do_not_mix_with_exact_values():
    assert not series.find(items(log(), estimate=True), 5)["series"]


def test_same_object_and_time_with_different_values_leaves_both_out():
    """同一對象同一時間有不同的值：兩筆都不彙整，也不影響其他筆。內容相同、寫在兩處的不算。"""
    found = series.find([*items(log(n=7)), {**items(["4 月 5 日，KD-7 的水位為 99 公分。"])[0], "key": "x", "place": ("other", 1)}], 5)
    assert keys(found) == [{"f0", "f2", "f3", "f4", "f5", "f6"}] and {"f1", "x"} <= found["near"]
    assert "99" not in found["series"][0]["statement"]


def test_contradiction_between_a_table_and_a_sentence_is_left_out():
    rows = items([f"設備：KD-7；日期：04/{i + 10}；水位：{40 + i}" for i in range(7)], table="t")
    other = {**items(["04/12，KD-7 的水位為 77。"])[0], "key": "x", "place": ("memo", 1)}
    assert keys(series.find([*rows, other], 5)) == [{"f0", "f1", "f3", "f4", "f5", "f6"}]


def test_two_versions_of_a_table_keep_the_changed_row_out():
    old, new = [row(i, 10 + i) for i in range(8)], [row(i, 10 + i if i != 4 else 99) for i in range(8)]
    a, b = items(old, table="a"), [x | {"key": "n" + x["key"], "place": ("v2", 1)} for x in items(new, table="b") if x["text"] not in old]
    found = series.find(a + b, 5)
    assert keys(found) == [{"f0", "f1", "f2", "f3", "f5", "f6", "f7"}] and {"f4", "nf4"} <= found["near"]


# ---- 異常不能消失 ----

@pytest.mark.parametrize("tail", ["，觸發低水位警報。", "，已停機檢查。", "，超出規格。", "，改由備援供水。", "，泵浦有異音。"])
def test_a_record_that_says_something_else_stays_out(tail):
    """不靠關鍵字：寫法和同一序列不同就不併入。最後兩句沒有任何警示的字。"""
    texts = log()
    texts[2] = texts[2].replace("。", tail)
    found = series.find(items(texts), 5)
    assert keys(found) == [{"f0", "f1", "f3", "f4", "f5"}] and "f2" in found["near"]


def test_repeated_alarms_are_their_own_series_and_keep_the_wording():
    texts = log(n=7) + [f"5 月 {d} 日，KD-7 的水位為 {d} 公分，觸發低水位警報。" for d in DAYS]
    found = series.find(items(texts), 5)["series"]
    assert len(found) == 2 and sum("觸發低水位警報" in s["statement"] for s in found) == 1
    alarm = next(s for s in found if "警報" in s["statement"])
    assert all(f"5 月 {d} 日：{d}" in alarm["note"] for d in DAYS)


def test_table_rows_with_another_status_or_mark_stay_out():
    texts = [row(i, 10 + i, "退件" if i == 3 else "正常") for i in range(8)]
    texts[5] = texts[5].replace("15", "15（紅底）")
    found = series.find(items(texts, table="t"), 5)
    assert keys(found) == [{"f0", "f1", "f2", "f4", "f6", "f7"}] and {"f3", "f5"} <= found["near"]


def test_a_far_value_is_counted_and_also_listed_on_its_own():
    [s] = series.find(items(log(value=lambda i: 400 if i == 2 else 40 + i)), 5)["series"]
    assert "400" in s["statement"] and s["far"] == ["f2"]


def test_a_long_series_is_split_below_the_platform_limits():
    found = series.find(items([f"批次：RX-{i}；日期：04/10；濃度：{i}" for i in range(series.FACTS_MAX + 10)], table="t"), 5)["series"]
    assert [len(s["keys"]) for s in found] == [series.FACTS_MAX, 10]
    assert "逐筆的值見本主題的依據" in found[0]["note"]


# ---- 和 Synthesize 的整合 ----

def topic(texts, extra=()):
    units = [uf("log", 1, i, t) for i, t in enumerate(texts)] + list(extra)
    return units + [old_group("水位", units)], units


def points(ins):
    return [i for i in ins if i["payload"]["kind"] == "point"]


def test_series_becomes_a_program_point_without_asking_the_model():
    inputs, units = topic(log())
    res, ins, ctx = synth(inputs)
    [p] = points(ins)
    assert p["payload"]["origin"] == "program" and {s["id"] for s in p["lineage"]["support"]} == {u["id"] for u in units} and valid(res)
    assert len(ctx.calls) == 1 and '"insights"' not in ctx.calls[0]["prompt"]  # 只問 summary
    assert [i for i in ins if i["payload"]["kind"] == "summary"]
    assert {d.input_id for d in res.dropped} == {inputs[-1]["id"]}


def test_topic_without_series_sends_the_same_prompts():
    inputs, _ = topic(log(n=4))
    _, a, x = synth(inputs)
    _, b, y = synth(inputs, series_min=0)
    assert [c["prompt"] for c in x.calls] == [c["prompt"] for c in y.calls] and [i["payload"] for i in a] == [i["payload"] for i in b]


def drops_all(prompt):
    """假 model：把每筆事實都列入 dropped。"""
    if '"insights"' in prompt:
        return json_dump({"insights": [], "dropped": [{"ref": f, "reason": "不重要"} for f in re.findall(r"^(f\d+) ", prompt, re.M)]})
    return standin(prompt)


def test_an_exception_survives_even_when_the_model_drops_it():
    texts = log(n=7)
    texts[3] = texts[3].replace("。", "，已停機檢查。")
    inputs, units = topic(texts)
    res, ins, ctx = synth(inputs, answers=drops_all)
    assert any(texts[3] in c["prompt"] for c in ctx.calls)  # 原樣交給 LLM
    kept = [p for p in points(ins) if p["payload"]["statement"] == texts[3]]
    assert len(kept) == 1 and [s["id"] for s in kept[0]["lineage"]["support"]] == [units[3]["id"]] and kept[0]["payload"]["origin"] == "program"
    assert units[3]["id"] not in {d.input_id for d in res.dropped}


def test_a_far_value_gets_its_own_point():
    texts = log(value=lambda i: 400 if i == 2 else 40 + i)
    _, ins, _ = synth(topic(texts)[0])
    assert any(p["payload"]["statement"] == texts[2] for p in points(ins)) and len(points(ins)) == 2


def test_conflict_between_a_series_and_another_document_is_still_asked():
    """序列裡的事實不進批次，但仍是跨批 conflict 的候選。每筆外面的事實對每個序列只問最接近的一筆。"""
    memo = fact("memo", 1, "4 月 8 日盤點，KD-7 的水位應為 90 公分。")
    inputs, units = topic(log(), [memo])
    asked = []

    def answer(prompt):
        if '"conflict":' in prompt:
            asked.append(prompt)
            return json_dump({"conflict": True, "statement": "KD-7 的水位說法不同。", "note": "42 與 90"})
        return standin(prompt)
    _, ins, _ = synth(inputs, answers=answer)
    assert len(asked) == 1 and "42 公分" in asked[0] and "90 公分" in asked[0]
    [c] = [i for i in ins if i["payload"]["kind"] == "conflict"]
    assert {s["id"] for s in c["lineage"]["support"]} == {units[2]["id"], memo["id"]}


def test_topic_page_shows_the_series_and_every_original_value():
    inputs, units = topic(log())
    _, ins, _ = synth(inputs)
    _, parts = compose(inputs + ins)
    _, files = okf_bundle(parts)
    page = files["topics/topic/水位.md"]
    assert okf.check(files) == [] and "重點（程式彙整，未經審核）" in page
    assert all(u["payload"]["text"] in page for u in units)  # 每筆原始事實都在依據裡
