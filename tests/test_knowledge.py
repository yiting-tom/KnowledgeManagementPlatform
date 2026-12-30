"""預設 pipeline 的後半段 [D197]：core.cluster.topics → core.synthesize.topics → core.compose.knowledge → core.compose.okf_any [D197–D204]。

全部用假的 model（make_ctx）。語料是合成的，分群的標準答案已知：關鍵字「漏率」「O-ring」「良率」各是一個主題，其餘的單元在「其他內容」。
假 model 是確定性的替身：依提示裡的關鍵字回答，不看其他內容。
"""
import math
import operator
import random
import re
from urllib.error import HTTPError, URLError

import numpy as np
import pytest
from jsonschema import Draft202012Validator

from kmp import okf
from kmp.types import SCHEMAS
from kmp_platform.services import ServiceUnavailable
from samples.pipeline import score as scoring
from samples.pipeline.score import bcubed, from_relations, stability

from .test_plugins import make_ctx, plugin, records

KEYWORDS = {"漏率": ("腔體漏率", "腔體漏率的量測與異常"), "O-ring": ("O-ring 更換", "O-ring 的更換與週期"), "良率": ("晶圓良率", "晶圓良率的變化")}
CORPUS = [  # （來源, 頁, 文字）
    ("v_a", 1, "EX-07 的腔體漏率在 11/20 量到 5 mTorr/min，超出管制上限。"),
    ("v_a", 2, "EX-07 在 11/21 更換 O-ring，零件號 PN-3301。"),
    ("v_a", 3, "LT-24107 批的晶圓良率為 92.5%。"),
    ("v_b", 1, "EX-07 的腔體漏率上限為 3 mTorr/min。"),
    ("v_b", 2, "O-ring 的更換週期為 90 天。"),
    ("v_b", 3, "LT-24108 批的晶圓良率為 95.1%。"),
    ("v_b", 4, "週會固定在週三下午舉行。"),
]
LATER = [("v_c", 1, "EX-08 的腔體漏率在 12/02 為 2 mTorr/min。"), ("v_c", 2, "LT-24109 批的晶圓良率為 93.0%。")]


def fact(source, page, text, at="2026-12-18T10:00:00+08:00", unit="fact"):
    return {"id": f"{source}/u-{page}{unit[0]}", "type": f"core/unit.{unit}@0", "payload": {"origin": "model", "text": text, "topic": ""},
            "lineage": {"support": [], "locators": [{"source": source, "page": page}]}, "acl": {"project": "p", "classification": "C"},
            "state": "active", "version": {"rev": 1, "at": at, "producer": {"plugin": "core.densify.facts", "plugin_version": "0"}, "fingerprint": "sha256:x"}}


def gold(units):
    return {u["id"]: next((KEYWORDS[k][0] for k in KEYWORDS if k in u["payload"]["text"]), None) for u in units}


def kw(text):
    return next((k for k in KEYWORDS if k in text), None)


def standin(prompt: str) -> str:
    """確定性的替身：依提示最後的格式說明判斷是哪一步。"""
    units = re.findall(r"^(u\d+) (.*)$", prompt, re.M)
    if '"assign"' in prompt:
        codes = {label.replace(" ", ""): c for c, label in re.findall(r"^(t\d+) (.+?)：", prompt, re.M)}
        return json_dump({"assign": [{"unit": u, "topic": codes.get(KEYWORDS[kw(t)][0].replace(" ", "")) if kw(t) else None} for u, t in units]})
    if '"pairs"' in prompt:  # 合併：兩個主題含同一個關鍵字時是同一件事
        pairs = re.findall(r"^(p\d+) (.*)$", prompt, re.M)
        return json_dump({"pairs": [{"pair": c, "same": any(k in t.split("／")[0] and k in t.split("／")[-1] for k in KEYWORDS)}
                                    for c, t in pairs]})
    if '"topics"' in prompt:
        found = {KEYWORDS[k] for k in KEYWORDS if k in prompt.split("現有主題", 1)[-1]}
        return json_dump({"topics": [{"label": l, "note": n} for l, n in sorted(found)]})
    if '"insights"' in prompt:
        facts = re.findall(r"^(f\d+) 〔[^〕]*〕 (.*)$", prompt, re.M)
        allow_summary = "- summary：" in prompt
        # 每三筆事實一個重點，陳述抄第一筆（數字都在引用的事實裡）
        out = [{"kind": "point", "statement": facts[i][1], "refs": [c for c, _ in facts[i:i + 3]]} for i in range(0, len(facts), 3)]
        if allow_summary:
            out.append({"kind": "summary", "statement": "這個主題整理了量測與處置。", "refs": [c for c, _ in facts]})
        return json_dump({"insights": out, "dropped": []})
    if '"summary"' in prompt:
        return json_dump({"summary": "這個主題整理了量測與處置。"})
    raise AssertionError(prompt[-200:])


def json_dump(x):
    import json
    return json.dumps(x, ensure_ascii=False)


def cluster(units, prev=(), answers=standin, embed=None, **cfg):
    manifest, module, defaults = plugin("cluster_topics")
    ctx = make_ctx({}, answers)
    if embed:
        ctx.embed = embed
    res = module.run(ctx, units, list(prev), defaults | cfg)
    return res, records(res, manifest, units), ctx


def synth(inputs, answers=standin, **cfg):
    manifest, module, defaults = plugin("synthesize_topics")
    ctx = make_ctx({}, answers)
    res = module.run(ctx, inputs, [], defaults | cfg)
    return res, records(res, manifest, inputs), ctx


OTHER = "其他內容"


def failures(res):
    """歸類失敗的單元 → 原因。一個單元只有一筆。"""
    found = [(c.target, c.detail) for c in res.checks if c.code == "unit_not_grouped"]
    assert len(found) == len(dict(found))
    return dict(found)


def grouping(rels):
    return {r["payload"]["label"]: set(r["payload"]["members"]) for r in rels}


def valid(res):
    return all(not list(Draft202012Validator(SCHEMAS[d.type]).iter_errors(d.payload)) for d in res.outputs)


# ---- Cluster ----

def test_cluster_groups_each_unit_exactly_once_and_matches_gold():
    units = [fact(*c) for c in CORPUS]
    res, rels, ctx = cluster(units)
    members = [m for r in rels for m in r["payload"]["members"]]
    assert len(members) == len(set(members))  # 每個單元至多一群
    assert set(members) == {u["id"] for u in units}  # 沒有同伴的單元也在輸出裡
    sizes = {r["payload"]["label"]: len(r["payload"]["members"]) for r in rels}
    assert sizes == {"腔體漏率": 2, "O-ring 更換": 2, "晶圓良率": 2, OTHER: 1}  # 主題都來自擬主題的清單。只有「其他內容」可以只有一個成員
    assert all([s["id"] for s in r["lineage"]["support"]] == r["payload"]["members"] for r in rels)
    score = bcubed(from_relations(rels), gold(units))
    assert score["precision"] == 1.0 and score["recall"] == 1.0, score
    assert valid(res) and all(d.payload["origin"] == "model" for d in res.outputs)
    assert all(c["temperature"] == 0 for c in ctx.calls)
    assert any(c.code == "model_calls" for c in res.checks)


def test_cluster_reads_pages_when_configured():
    units = [fact(*c) for c in CORPUS] + [fact(*c, unit="page") for c in CORPUS]
    _, rels, _ = cluster(units, unit="page")
    assert {m[-1] for r in rels for m in r["payload"]["members"]} == {"p"}


def test_cluster_retries_once_then_puts_bad_units_in_other():
    units = [fact(*c) for c in CORPUS[:2] + CORPUS[3:5]]
    asked = []

    def flaky(prompt):  # 第一次歸類：u1 出現兩次、u2 用不存在的代號；重問時正確
        if '"assign"' in prompt and not asked:
            asked.append(1)
            return json_dump({"assign": [{"unit": "u1", "topic": "t1"}, {"unit": "u1", "topic": "t2"}, {"unit": "u2", "topic": "t9"}]})
        return standin(prompt)
    res, rels, ctx = cluster(units, answers=flaky)
    retry = [c for c in ctx.calls if "上一次的回覆有以下問題" in c["prompt"]]
    assert len(retry) == 1 and "u1 出現不只一次" in retry[0]["prompt"] and "t9 不存在" in retry[0]["prompt"]
    assert sum(len(r["payload"]["members"]) for r in rels) == 4

    def broken(prompt):  # 兩次都不合格：放進「其他內容」，記 warning
        if '"assign"' in prompt:
            return json_dump({"assign": [{"unit": "u1", "topic": "t9"}]})
        return standin(prompt)
    res, rels, _ = cluster(units, answers=broken)
    assert grouping(rels) == {OTHER: {u["id"] for u in units}} and len([c for c in res.checks if c.code == "unit_not_grouped"]) == 4
    (total,) = [c for c in res.checks if c.code == "units_not_grouped"]
    assert total.level == "warning" and "4 筆事實中有 4 筆歸類失敗" in total.detail
    assert sorted(failures(res).values()) == ["重問後主題代號仍不存在"] + ["重問後仍沒有這個單元"] * 3


@pytest.mark.parametrize("first", ["none", "single"])  # model 說沒有需要的主題，或每個主題只有一個單元（不輸出）
def test_cluster_puts_units_without_a_topic_in_other_and_regroups_them_next_time(first):
    """小文件：沒有主題的單元放進「其他內容」，不可遺漏（stage 9 實測：1 到 3 筆事實的文件，產出是空的）。
    這個群不沿用：下一份文件加入後，成員要能分到自己的主題。"""
    def by_code(prompt):
        units = re.findall(r"^(u\d+) (\S+ \S+)", prompt, re.M)
        if '"topics"' in prompt:
            assert "其他內容" not in prompt
            return json_dump({"topics": [] if first == "none" and len(units) < 3 else [{"label": t, "note": ""} for t in sorted({t for _, t in units})]})
        codes = {label: c for c, label in re.findall(r"^(t\d+) (.+?)：", prompt, re.M)}
        return json_dump({"assign": [{"unit": u, "topic": codes.get(t)} for u, t in units]})
    a = [fact("A", 1, "咖啡機 CM-21 的水溫是 92 度。"), fact("A", 2, "倉庫 WH-3 的面積是 450 平方公尺。")]
    res, rels, ctx = cluster(a, answers=by_code)
    assert [(r["payload"]["label"], r["payload"]["members"]) for r in rels] == [("其他內容", [u["id"] for u in a])]
    b = [fact("B", 1, "咖啡機 CM-21 的重量是 12 公斤。"), fact("B", 2, "倉庫 WH-3 的高度是 6 公尺。")]
    res, rels, ctx = cluster(a + b, prev=rels, answers=by_code)
    assert {r["payload"]["label"]: r["payload"]["members"] for r in rels} == {"咖啡機 CM-21": ["A/u-1f", "B/u-1f"], "倉庫 WH-3": ["A/u-2f", "B/u-2f"]}


def test_cluster_puts_a_single_leftover_in_other_without_a_warning():
    """model 說都不合適不是失敗：有發佈，所以沒有 warning。"""
    res, rels, ctx = cluster([fact(*c) for c in CORPUS])
    assert grouping(rels)[OTHER] == {"v_b/u-4f"} and valid(res)
    assert not [c for c in res.checks if c.code == "units_not_grouped"]


@pytest.mark.parametrize("unit", ["fact", "page"])
def test_cluster_keeps_the_only_unit_of_a_project(unit):
    units = [fact("v_a", 1, "週會固定在週三下午舉行。", unit=unit)]
    res, rels, _ = cluster(units, unit=unit)
    assert grouping(rels) == {OTHER: {units[0]["id"]}} and valid(res)


def test_cluster_puts_a_batch_that_was_never_assigned_in_other():
    """一整批的歸類沒有合格的回覆：事實仍然發佈，處理結果說明它們沒有真正分類。下一次歸類成功時離開「其他內容」。"""
    units = [fact(*c) for c in CORPUS[:2] + CORPUS[3:5]]
    res, rels, _ = cluster(units, answers=lambda p: "壞掉的回覆" if '"assign"' in p else standin(p))
    assert grouping(rels) == {OTHER: {u["id"] for u in units}} and valid(res)
    assert [c.level for c in res.checks if c.code == "units_not_grouped"] == ["warning"]
    assert failures(res) == {u["id"]: "回覆兩次都不是合格的 JSON" for u in units}
    res, rels, _ = cluster(units, prev=rels)
    assert {k: len(v) for k, v in grouping(rels).items()} == {"腔體漏率": 2, "O-ring 更換": 2}
    assert not [c for c in res.checks if c.code == "units_not_grouped"]


@pytest.mark.parametrize("room, reason", [(9999, "重問的回覆不是合格的 JSON"), (0, "重問的提示太長，沒有送出")])
def test_cluster_tells_why_the_retry_did_not_help(room, reason):
    units = [fact(*c) for c in CORPUS[:2] + CORPUS[3:5]]
    short = {"prompt": "現有主題：{topics}\n{units}"}  # 歸類的提示是最長的一個
    once = lambda p: "壞掉的回覆" if "上一次的回覆有以下問題" in p else json_dump({"assign": [{"unit": "u1", "topic": "t1"}]}) if '"assign"' in p else standin(p)
    size = max(len(c["prompt"]) for c in cluster(units, propose=short)[2].calls)
    res, _, _ = cluster(units, answers=once, propose=short, prompt_chars=size + room)
    assert failures(res) == {u["id"]: reason for u in sorted(units, key=lambda u: u["id"])[1:]}


def test_cluster_moves_the_last_member_of_an_old_group_to_other():
    """舊群刪到只剩一個成員，而且沒有新的單元：不呼叫 model，那個成員仍在輸出裡。其他的群不變。下次執行時重新分。"""
    units = [fact(*c) for c in CORPUS[:2] + CORPUS[3:5]]
    _, rels, _ = cluster(units)
    before = grouping(rels)
    left = [u for u in units if u["id"] != "v_b/u-1f"]
    res, rels, ctx = cluster(left, prev=rels)
    assert ctx.calls == [] and grouping(rels) == {"O-ring 更換": before["O-ring 更換"], OTHER: {"v_a/u-1f"}}
    _, rels, _ = cluster(units, prev=rels)
    assert grouping(rels) == before


def test_a_proposed_label_that_equals_other_does_not_replace_members():
    """model 或舊群的主題名稱正規化後等於「其他內容」：它不能是一般主題，否則「其他內容」會蓋掉它的成員。"""
    units = [fact(*c) for c in CORPUS]
    answer = scripted([("其他 內容", "雜項"), ("腔體漏率", "漏率")])
    _, rels, ctx = cluster(units, answers=answer)
    assert {m for ms in grouping(rels).values() for m in ms} == {u["id"] for u in units}
    assert [r["payload"]["label"] for r in rels if "其他" in r["payload"]["label"]] == [OTHER]
    assert not any("其他 內容" in c["prompt"] for c in ctx.calls)
    _, rels, _ = cluster(units, prev=[old_group("其他 內容", units[:3])], answers=answer)
    assert {m for ms in grouping(rels).values() for m in ms} == {u["id"] for u in units}


def test_cluster_keeps_old_groups_and_only_asks_about_new_units():
    first = [fact(*c) for c in CORPUS]
    _, rels, _ = cluster(first)
    before = from_relations(rels)
    later = first + [fact(*c, at="2026-12-19T10:00:00+08:00") for c in LATER]
    res, rels2, ctx = cluster(later, prev=rels)
    after = from_relations(rels2)
    assert stability(before, after) == 1.0  # 舊的單元都留在原群
    asked = "\n".join(c["prompt"] for c in ctx.calls)
    assert all(u["payload"]["text"] not in asked for u in first if before[u["id"]] != OTHER)  # 沒有再問舊的成員
    assert "v_c/u-1f" in after and "v_c/u-2f" in after
    assert {r["payload"]["label"] for r in rels2} == {r["payload"]["label"] for r in rels}  # 名稱沒有變
    # 沒有新的單元：不呼叫 model，群原樣輸出（origin 改為 program）
    after = {i: label for i, label in after.items() if label != OTHER}
    grouped_only = [u for u in later if u["id"] in after]  # 「其他內容」的單元每次都再問（可能與新的單元成群）
    res3, rels3, ctx3 = cluster(grouped_only, prev=rels2)
    assert ctx3.calls == [] and from_relations(rels3) == after and {d.payload["origin"] for d in res3.outputs} == {"program"}


def test_cluster_duplicate_labels_merge_deterministically():
    units = [fact(*c) for c in CORPUS]

    def dup(prompt):  # 擬主題回覆同一個主題的兩種寫法
        if '"topics"' in prompt:
            return json_dump({"topics": [{"label": "晶圓良率", "note": "甲"}, {"label": " 晶圓 良率 ", "note": "乙"}, {"label": "腔體漏率", "note": ""},
                                         {"label": "O-ring 更換", "note": ""}]})
        return standin(prompt)
    _, rels, _ = cluster(units, answers=dup)
    labels = [r["payload"]["label"] for r in rels]
    assert len(labels) == 4 and "晶圓 良率" in labels  # 正規化後相同：保留排序在前的寫法。第 4 個是「其他內容」
    _, again, _ = cluster(units, answers=dup)
    assert [r["payload"] for r in again] == [r["payload"] for r in rels]


def test_cluster_batches_propose_and_merge_and_stays_within_prompt_limit():
    units = [fact(f"v_{i:02d}", 1, f"第 {i} 號機台的腔體漏率紀錄。" + "說明" * 20) for i in range(40)]
    res, rels, ctx = cluster(units, batch_chars=300, prompt_chars=4000)
    steps = [("propose" if "現有主題" in c["prompt"] and "主題提議" not in c["prompt"] else "merge" if "主題提議" in c["prompt"] else "assign")
             for c in ctx.calls]
    assert steps.count("propose") > 1 and steps.count("assign") > 1  # 擬主題、歸類都分批
    assert steps.count("merge") == 0  # 各批的提議同名：以名稱併成一個，沒有相似的配對，不問 model（design 8.1）
    assert max(len(c["prompt"]) for c in ctx.calls) <= 4000
    assert len(rels) == 1 and len(rels[0]["payload"]["members"]) == 40


def test_cluster_reports_topic_list_too_long_instead_of_sending():
    units = [fact(*c) for c in CORPUS]
    many = [{"id": f"r{i}", "type": "core/relation@1", "payload": {"origin": "model", "kind": "related", "label": f"既有主題{chr(0x4e00 + i)}" + "很長的名稱" * 7,
                                                                       "note": "", "members": ["x", "y"]}} for i in range(200)]
    res, rels, ctx = cluster(units, prev=many, prompt_chars=8000)
    assert max((len(c["prompt"]) for c in ctx.calls), default=0) <= 8000  # 沒有送出超長的提示
    assert any(c.code == "prompt_too_long" for c in res.checks) and grouping(rels) == {OTHER: {u["id"] for u in units}}


def test_cluster_clips_a_unit_longer_than_the_batch():
    units = [fact("v_a", 1, "腔體漏率" + "很長" * 300), fact("v_b", 1, "腔體漏率很短")]
    res, rels, ctx = cluster(units, batch_chars=200)
    assert [c.target for c in res.checks if c.code == "unit_clipped"] == ["v_a/u-1f"]
    assert len(rels) == 1 and "v_a/u-1f" in rels[0]["payload"]["members"]  # support 仍指向它


# ---- Synthesize ----

def grouped(units=None):
    units = units or [fact(*c) for c in CORPUS]
    _, rels, _ = cluster(units)
    return units, rels


def test_synthesize_cites_facts_and_accounts_for_every_member():
    units, rels = grouped()
    res, ins, ctx = synth(units + rels)
    assert valid(res) and {i["payload"]["kind"] for i in ins} == {"summary", "point"}
    for r in rels:
        mine = [i for i in ins if i["payload"]["topic"] == r["payload"]["label"]]
        assert sum(i["payload"]["kind"] == "summary" for i in mine) == 1
        assert all({s["id"] for s in i["lineage"]["support"]} <= set(r["payload"]["members"]) for i in mine)  # support 只有本群引用的事實
        cited = {s["id"] for i in mine for s in i["lineage"]["support"]}
        assert set(r["payload"]["members"]) <= cited  # 交代
    dropped = {d.input_id for d in res.dropped}
    assert dropped == {r["id"] for r in rels}  # 每個單元都屬於一個群，群本身有交代
    assert len(ctx.calls) == len(rels)  # 每群一次


def test_synthesize_rejects_numbers_not_in_cited_facts_after_one_retry():
    units, rels = grouped()

    def wrong(prompt):
        if '"insights"' in prompt:
            facts = re.findall(r"^(f\d+) ", prompt, re.M)
            return json_dump({"insights": [{"kind": "point", "statement": "漏率為 77 mTorr/min。", "refs": [facts[0]]},
                                           {"kind": "summary", "statement": "整理了這個主題。", "refs": facts}], "dropped": []})
        return standin(prompt)
    res, ins, ctx = synth(units + rels, answers=wrong)
    assert sum("上一次的回覆有以下問題" in c["prompt"] for c in ctx.calls) == len(rels)  # 每群重問一次
    assert all("77" not in i["payload"]["statement"] for i in ins)
    assert len([c for c in res.checks if c.code == "insight_rejected"]) == len(rels)


RETRIED = "上一次的回覆有以下問題"
say = lambda kind, refs, statement, note="": {"kind": kind, "statement": statement, "refs": refs, "note": note}
BAD = say("point", ["f1"], "EX-07 的腔體漏率為 77 mTorr/min。")  # 77 不在事實裡：觸發重問


def two_replies(first, second):
    """第一次與重問各回覆一次。回傳（結果, 句子 [(kind, statement, 事實的頁)], 略過的 {頁: 原因}）。每筆事實的頁就是它的代號。"""
    units = [fact("v_a", 1, "EX-07 的腔體漏率上限為 5 mTorr/min。"), fact("v_a", 2, "EX-07 在 11/21 更換 O-ring，扭力 12 N·m。"),
             fact("v_b", 3, "EX-07 的腔體漏率上限為 8 mTorr/min。"), fact("v_b", 4, "週會在週三舉行。")]
    rel = {"id": "rel", "type": "core/relation@1", "version": {"rev": 1}, "lineage": {"support": [], "locators": []},
           "payload": {"origin": "model", "kind": "related", "label": "腔體", "note": "", "members": [u["id"] for u in units]}}
    reply = lambda r: json_dump({"insights": r[0], "dropped": [{"ref": f, "reason": why} for f, why in r[1].items()]}) if isinstance(r, tuple) else r
    res, ins, ctx = synth(units + [rel], answers=lambda p: reply(second if RETRIED in p else first))
    assert len(ctx.calls) == 2 and valid(res)
    page = lambda i: int(i.split("u-")[1][:-1])
    return (res, [(i["payload"]["kind"], i["payload"]["statement"], [page(s["id"]) for s in i["lineage"]["support"]]) for i in ins],
            {page(d.input_id): d.reason for d in res.dropped if d.input_id != "rel"})


LIMIT, RING = say("point", ["f1"], "EX-07 的漏率上限為 5 mTorr/min。"), say("point", ["f2"], "EX-07 在 11/21 更換 O-ring，扭力 12 N·m。")
CLASH = say("conflict", ["f1", "f3"], "EX-07 的漏率上限說法不同。", "一方寫 5 mTorr/min，一方寫 8 mTorr/min")
REST = {"f3": "重複", "f4": "無關"}


def test_retry_keeps_points_that_the_second_reply_left_out():
    """重問只修好一句、漏寫其他句子：第一次通過的 point 留著，排在第二次的句子後面，順序照第一次 [D262]。"""
    res, ins, skipped = two_replies(([RING, BAD, LIMIT], REST), ([say("point", ["f3"], "漏率上限為 8 mTorr/min。")], {"f4": "無關"}))
    assert [refs for *_, refs in ins] == [[3], [2], [1]] and skipped == {4: "無關"}
    assert not [c for c in res.checks if c.code == "insight_rejected"]  # 只報第二次的


@pytest.mark.parametrize("second", [
    [say("point", ["f1"], "漏率上限是 5 mTorr/min（EX-07）。"), say("point", ["f2"], "11/21 換了 O-ring，扭力 12 N·m。")],  # 完整重寫
    [say("point", ["f1"], "漏率上限是 5 mTorr/min。"), say("point", ["f2"], "11/21 換了 O-ring。"), say("point", ["f2"], "扭力", "12 N·m")]])  # 分成多句
def test_retry_that_says_everything_again_is_not_duplicated(second):
    both = say("point", ["f1", "f2"], "EX-07 的上限為 5 mTorr/min，11/21 更換 O-ring，扭力 12 N·m。")
    _, ins, _ = two_replies(([both, LIMIT, BAD], REST), (second, REST))
    assert [st for _, st, _ in ins] == [x["statement"] for x in second]


@pytest.mark.parametrize("kind", ["point", "conflict"])
def test_retry_with_the_same_sentence_and_fewer_refs_is_one_sentence(kind):
    """第一次引用 [1, 2, 3]，第二次同一句只引用 [3, 1]：留一句，引用是聯集，第二次的順序在前 [D265]。"""
    st = "EX-07 的漏率上限為 5 mTorr/min 與 8 mTorr/min。"
    _, ins, skipped = two_replies(([say(kind, ["f1", "f2", "f3"], st), BAD], {"f4": "無關"}), ([say(kind, ["f3", "f1"], st.replace(" ", ""))], {"f2": "重複", "f4": "無關"}))
    assert ins == [(kind, st.replace(" ", ""), [3, 1, 2])] and skipped == {4: "無關"}


DAY = "EX-07 在 {} 更換 O-ring。"


@pytest.mark.parametrize("first, second, count", [
    (DAY.format("2026-10-09"), DAY.format("2026/10/09"), 1), (DAY.format("2026.10.9"), DAY.format("2026-10-09"), 1),
    (DAY.format("2026-10-09"), "O-ring 已於 2026/10/9 更換。", 1),              # 換句話說，日期的寫法也不同
    (DAY.format("2026-10-09"), DAY.format("2026/10/08"), 2), (DAY.format("2026-10-19"), DAY.format("2026/10/1"), 2),
    ("扭力 12 N·m。", "扭力 13 N·m。", 2)])
def test_merge_compares_dates_in_one_form(first, second, count):
    """日期只是寫法不同時是同一句，留第二次的寫法。真的不同的日期與數值仍留兩句。傳入的內容不改 [D265]。"""
    _, module, _ = plugin("synthesize_topics")
    a, b = [("point", first, "", ["f1"])], [("point", second, "", ["f1"])]
    out = module.merge(a, b)
    assert [x[1] for x in out] == [second, first][:count] and (a, b) == ([("point", first, "", ["f1"])], [("point", second, "", ["f1"])])


def test_merge_joins_refs_without_changing_its_input():
    """合成一句時不改傳入的 list。note 不同的不是同一句，照原來的規則判斷 [D265]。"""
    _, module, _ = plugin("synthesize_topics")
    a, b = [("point", "漏氣", "", ["f1", "f2"]), ("point", "漏氣", "另一個說明", ["f3"])], [("point", "漏氣", "", ["f1"])]
    assert module.merge(a, b) == [("point", "漏氣", "", ["f1", "f2"]), a[1]] and b == [("point", "漏氣", "", ["f1"])] and a[0][3] == ["f1", "f2"]


def test_retry_with_fewer_values_keeps_the_first_point():
    """第二次引用同一筆事實，但少了扭力的數值：第一次的留著。"""
    second = [LIMIT, say("point", ["f2"], "EX-07 在 11/21 更換 O-ring。")]
    _, ins, _ = two_replies(([RING, BAD], REST), (second, REST))
    assert [st for _, st, _ in ins] == [x["statement"] for x in second + [RING]]


@pytest.mark.parametrize("second, conflicts", [
    ([LIMIT], 1), ([say("point", ["f1", "f3"], "上限有 5 mTorr/min 與 8 mTorr/min。")], 1),  # 漏寫、改寫成 point
    ([say("conflict", ["f1", "f3"], "上限不一致：5 mTorr/min 與 8 mTorr/min。")], 1)])  # 換句話說：只留第二次的
def test_retry_keeps_a_conflict_that_the_second_reply_left_out(second, conflicts):
    _, ins, _ = two_replies(([CLASH, BAD], {"f2": "無關", "f4": "無關"}), (second, {"f2": "無關", "f4": "無關"}))
    kept = [] if second[0]["kind"] == "conflict" else [CLASH]
    assert [st for _, st, _ in ins] == [x["statement"] for x in second + kept] and sum(k == "conflict" for k, *_ in ins) == conflicts


@pytest.mark.parametrize("second, expected", [([LIMIT, say("summary", ["f1"], "漏率的上限。")], "漏率的上限。"), ([LIMIT], "設備的紀錄。")])
def test_retry_leaves_at_most_one_summary(second, expected):
    _, ins, _ = two_replies(([say("summary", ["f1", "f2"], "設備的紀錄。"), LIMIT, BAD], REST), (second, REST))
    assert [st for k, st, _ in ins if k == "summary"] == [expected]


def test_retry_merges_what_was_skipped():
    """同一個代號以第二次的原因為準。任一次的句子引用的事實不算略過。"""
    first = ([LIMIT, BAD], {"f2": "第一次", "f3": "第一次", "f4": "第一次"})
    _, ins, skipped = two_replies(first, ([RING], {"f1": "第二次", "f3": "第二次"}))  # f1：先引用後略過。f2：先略過後引用
    assert [refs for *_, refs in ins] == [[2], [1]] and skipped == {3: "第二次", 4: "第一次"}


@pytest.mark.parametrize("second", ["壞掉的回覆", ([], {})])
def test_retry_without_a_usable_reply_keeps_the_first_sentences(second):
    _, ins, skipped = two_replies(([LIMIT, BAD], REST), second)
    assert [st for _, st, _ in ins] == [LIMIT["statement"]] and skipped == {3: "重複", 4: "無關"}


def test_synthesize_conflict_needs_two_sources():
    units = [fact("v_a", 1, "EX-07 的腔體漏率上限為 5 mTorr/min。"), fact("v_a", 2, "EX-07 的腔體漏率上限為 4 mTorr/min。"),
             fact("v_b", 1, "EX-07 的腔體漏率上限為 8 mTorr/min。")]
    rel = {"id": "rel", "type": "core/relation@1", "version": {"rev": 1}, "lineage": {"support": [], "locators": []},
           "payload": {"origin": "model", "kind": "related", "label": "腔體漏率", "note": "", "members": [u["id"] for u in units]}}

    def conflicts(prompt):
        if '"insights"' in prompt:
            return json_dump({"insights": [
                {"kind": "conflict", "statement": "EX-07 的漏率上限說法不同。", "note": "文件 A 寫 5 mTorr/min，文件 B 寫 8 mTorr/min", "refs": ["f1", "f3"]},
                {"kind": "conflict", "statement": "EX-07 的漏率上限說法不同。", "refs": ["f1"]},
                {"kind": "summary", "statement": "EX-07 的漏率上限。", "refs": ["f1", "f2", "f3"]}], "dropped": []})
        return standin(prompt)
    res, ins, _ = synth(units + [rel], answers=conflicts)
    kinds = sorted(i["payload"]["kind"] for i in ins)
    assert kinds == ["conflict", "summary"]
    c = next(i for i in ins if i["payload"]["kind"] == "conflict")
    assert {s["id"] for s in c["lineage"]["support"]} == {"v_a/u-1f", "v_b/u-1f"} and "8" in c["payload"]["note"]
    assert any("出處" in c.detail for c in res.checks if c.code == "insight_rejected")


@pytest.mark.parametrize("statement, passes", [("Lot 12 有 34 片已出貨。", True), ("Lot 1234 片已出貨。", False)])
def test_synthesize_basis_keeps_seam_between_cited_facts(statement, passes):
    """核對的依據是引用的事實（design 8.2：主題名稱不再是依據）。兩筆之間有分隔，「…Lot 12」接「34 片…」不會變成 1234。"""
    units = [fact("v_a", 1, "已檢驗的是 Lot 12"), fact("v_a", 2, "34 片已出貨。")]
    rel = {"id": "rel", "type": "core/relation@1", "version": {"rev": 1}, "lineage": {"support": [], "locators": []},
           "payload": {"origin": "model", "kind": "related", "label": "出貨", "note": "", "members": [u["id"] for u in units]}}
    answer = json_dump({"insights": [{"kind": "point", "statement": statement, "refs": ["f1", "f2"]}], "dropped": []})
    res, ins, _ = synth(units + [rel], answers=lambda prompt: answer)
    assert [i["payload"]["statement"] for i in ins] == ([statement] if passes else [])


def big_group(n, at=lambda i: "2026-12-18T10:00:00+08:00"):
    units = [fact(f"v_{i // 5:02d}", i % 5 + 1, f"第 {i} 筆：EX-{i:02d} 的腔體漏率為 {i} mTorr/min。", at=at(i)) for i in range(n)]
    rel = {"id": "rel", "type": "core/relation@1", "version": {"rev": 1}, "lineage": {"support": [], "locators": []},
           "payload": {"origin": "model", "kind": "related", "label": "腔體漏率", "note": "", "members": [u["id"] for u in units]}}
    return units, rel


def test_synthesize_splits_a_big_group_and_builds_summary_from_batch_statements():
    units, rel = big_group(30)
    res, ins, ctx = synth(units + [rel], batch_chars=600)
    batches = [c["prompt"] for c in ctx.calls if '"insights"' in c["prompt"]]
    assert len(batches) > 1 and all("- summary：" not in p for p in batches)  # 多批時各批不產生 summary
    for i in ins:  # 每句的引用只指向同一批（同一個提示）的事實
        if i["payload"]["kind"] == "point":
            texts = [u["payload"]["text"] for u in units if u["id"] in {s["id"] for s in i["lineage"]["support"]}]
            assert sum(all(t in p for t in texts) for p in batches) == 1
    summary = [i for i in ins if i["payload"]["kind"] == "summary"]
    assert len(summary) == 1 and {s["id"] for s in summary[0]["lineage"]["support"]} == {u["id"] for u in units}  # 聯集
    assert '"summary"' in ctx.calls[-1]["prompt"] and "f1 " not in ctx.calls[-1]["prompt"]  # summary 步驟只看句子
    assert {s["id"] for i in ins for s in i["lineage"]["support"]} >= {u["id"] for u in units}  # 交代
    _, _, again = synth(units + [rel], batch_chars=600)
    assert [c["prompt"] for c in again.calls] == [c["prompt"] for c in ctx.calls]  # 同樣的輸入，同樣的批
    assert max(len(c["prompt"]) for c in ctx.calls) <= 40000


def test_synthesize_new_fact_changes_only_the_last_batch():
    units, rel = big_group(30)
    _, _, before = synth(units + [rel], batch_chars=600)
    more, rel2 = big_group(31, at=lambda i: "2026-12-19T10:00:00+08:00" if i == 30 else "2026-12-18T10:00:00+08:00")
    _, _, after = synth(more + [rel2], batch_chars=600)
    b = [c["prompt"] for c in before.calls if '"insights"' in c["prompt"]]
    a = [c["prompt"] for c in after.calls if '"insights"' in c["prompt"]]
    assert a[:len(b) - 1] == b[:-1] and a[len(b) - 1] != b[-1]  # 前面的批不變（命中快取），只有最後一批變


def test_synthesize_skips_summary_when_statements_exceed_budget():
    units, rel = big_group(30)
    res, ins, _ = synth(units + [rel], batch_chars=600, prompt_chars=40000)
    assert any(i["payload"]["kind"] == "summary" for i in ins)  # 對照：句子沒有超過預算時有 summary
    res, ins, _ = synth(units + [rel], batch_chars=120)
    assert any(c.code == "summary_skipped" for c in res.checks) and not any(i["payload"]["kind"] == "summary" for i in ins)


# ---- Compose 與 OKF ----

def compose(inputs):
    manifest, module, defaults = plugin("compose_knowledge")
    res = module.run(make_ctx({}), inputs, [], defaults)
    return res, records(res, manifest, inputs)


CONV = {"label": "knowledge", "sources": [
    {"name": "topics", "type": "graph", "composer": "core.compose.knowledge"},
    {"name": "insights", "type": "retrieval", "composer": "core.compose.knowledge", "label": "insights"},
    {"name": "evidence", "type": "retrieval", "composer": "core.compose.knowledge", "label": "evidence"}]}


def okf_bundle(parts):
    _, module, _ = plugin("compose_okf_any")
    res = module.convert(parts, CONV)
    return res, module.bundle(res)


def test_whole_chain_with_fake_model_passes_okf_check():
    units, rels = grouped()
    _, ins, _ = synth(units + rels)
    res, parts = compose(units + rels + ins)
    assert not res.dropped
    assert sorted(p["payload"]["text"] for p in parts if p["payload"].get("part") == "evidence") == sorted(u["payload"]["text"] for u in units)
    conv, files = okf_bundle(parts)
    assert okf.check(files) == [] and not conv["skipped"]
    page = files["topics/topic/腔體漏率.md"]
    assert "| review | none |" in page and "模型綜合，未經審核" in page  # 未經審核的標示到達主題頁
    assert page.count("出處：[^") == 1 + 2 + 1 + 1  # 點的欄位表、兩段依據、一筆重點、一筆摘要都帶來源註腳
    assert "v_a，第 1 頁" in page  # 依據的標題是出處


def test_a_project_with_one_fact_is_published():
    """一筆事實走完 Cluster、Synthesize、Compose、OKF 轉換：主題頁有它的依據、知識與出處。"""
    units, rels = grouped([fact("v_a", 1, "週會固定在週三下午舉行。")])
    res, ins, ctx = synth(units + rels)
    assert len(ctx.calls) == 1 and valid(res) and not [c for c in res.checks if c.level != "info"]
    res, parts = compose(units + rels + ins)
    conv, files = okf_bundle(parts)
    assert not res.dropped and not conv["skipped"] and okf.check(files) == []
    page = files[f"topics/topic/{OTHER}.md"]
    assert "## v_a，第 1 頁" in page and "週會固定在週三下午舉行。" in page and "| members | 1 |" in page


def test_evidence_stays_when_synthesize_fails():
    units, rels = grouped()
    _, parts = compose(units + rels)  # 沒有任何知識
    _, files = okf_bundle(parts)
    page = files["topics/topic/晶圓良率.md"]
    assert okf.check(files) == [] and "LT-24107" in page and "模型綜合" not in page


def noted_group():
    """群的 note 是舊文件還在時寫的，裡面的數值與說法已經不在任何事實裡。"""
    units, rels = grouped()
    for r in rels:
        r["payload"]["note"] = "良率門檻 87.65%，由值班長核准"
    return units, rels


def test_topic_description_is_the_summary_and_never_the_note():
    """description 是同一個群的 summary，帶同樣的標示，出處包含 summary。沒有 summary 時不寫 description [D260]。"""
    units, rels = noted_group()
    _, ins, ctx = synth(units + rels)
    assert not [c for c in ctx.calls if "87.65" in c["prompt"] or "值班長" in c["prompt"]]  # note 不進提示，所以 summary 不會照抄它
    ins[-1]["payload"]["derived"] = ["figure"]
    summaries = {i["payload"]["topic"]: i for i in ins if i["payload"]["kind"] == "summary"}
    assert ins[-1]["payload"]["kind"] == "summary" and len(summaries) == len(rels)
    _, parts = compose(units + rels + ins)
    nodes = {p["payload"]["key"]: p for p in parts if p["type"] == "core/graph.node@0"}
    for topic, i in summaries.items():
        marks = "（模型綜合，未經審核）" + ("（含圖片判讀的數字）" if i is ins[-1] else "")
        assert nodes[topic]["payload"]["props"]["description"] == i["payload"]["statement"] + marks
        assert i["id"] in {s["id"] for s in nodes[topic]["lineage"]["support"]}
    _, files = okf_bundle(parts)
    assert okf.check(files) == [] and "87.65" not in json_dump(files) and "值班長" not in json_dump(files)
    for some in ([], [i for i in ins if i["payload"]["kind"] != "summary"]):  # 沒有知識，或只少了 summary
        _, parts = compose(units + rels + some)
        assert "87.65" not in json_dump(parts) and all("description" not in p["payload"]["props"] for p in parts if p["type"] == "core/graph.node@0")


def test_knowledge_from_facts_that_are_gone_is_not_published():
    """Synthesize 失敗時，平台留著它上一次的輸出。引用的事實已經不在的知識不發佈，其他的照常。"""
    units, rels = grouped()
    _, ins, _ = synth(units + rels)
    left = [u for u in units if u["id"] != "v_a/u-1f"]  # 腔體漏率的一筆事實
    res, parts = compose(left + rels + ins)
    gone = {i["id"] for i in ins if "v_a/u-1f" in {s["id"] for s in i["lineage"]["support"]}}
    assert gone and gone == {d.input_id for d in res.dropped} and [c.code for c in res.checks] == ["knowledge_outdated"]
    text = {p["payload"]["key"]: p["payload"]["props"].get("description") for p in parts if p["type"] == "core/graph.node@0"}
    assert text["腔體漏率"] is None and text["晶圓良率"]
    assert sum(p["payload"].get("part") == "insights" for p in parts) == len(ins) - len(gone)


def test_chunks_do_not_take_knowledge():
    manifest, module, _ = plugin("compose_chunks")
    assert manifest["input_types"] == ["core/unit.*@0"]


# ---- 出處的頁標示依 locator 的 kind（general-pipeline-formats design 6）----

def located(kind_):
    """CORPUS 的單元，locator 帶 kind。document 的 page 是字元位移（只用來排序），顯示用 label「第 N 行起」。"""
    units = [fact(*c) for c in CORPUS]
    for u in units:
        loc = u["lineage"]["locators"][0]
        if kind_ == "document":
            loc |= {"page": loc["page"] * 1000 + 1, "label": f"第 {loc['page'] + 100} 行起"}
        if kind_:
            loc["kind"] = kind_
    return units


@pytest.mark.parametrize("kind_, shown, footnote", [
    ("document", "第 101 行起", "v_a，第 101 行起"),
    (None, "第 1 頁", "v_a，page 1"),      # 舊紀錄沒有 kind：顯示不變
    ("page", "第 1 頁", "v_a，page 1"),    # pdf：顯示不變
    ("slide", "第 1 頁", "v_a，slide 1"),  # pptx：顯示不變
])
def test_source_place_follows_locator_kind(kind_, shown, footnote):
    """txt 與 md 顯示 locator 的 label（「第 N 行起」），不顯示 page。pptx 與 pdf 沒有 label，顯示不變。"""
    units = located(kind_)
    _, rels = grouped(units)
    _, ins, ctx = synth(units + rels)
    prompt = next(c["prompt"] for c in ctx.calls if "腔體漏率" in c["prompt"])
    assert f"〔文件 A {shown}〕 EX-07 的腔體漏率在 11/20" in prompt
    _, parts = compose(units + rels + ins)
    _, files = okf_bundle(parts)
    page = files["topics/topic/腔體漏率.md"]
    assert f"## v_a，{shown}" in page and f": {footnote}" in page
    assert ("第 1001" not in page) if kind_ == "document" else ("行起" not in page)  # 字元位移不出現在顯示（註腳的標籤 id 仍用 page）



# ---- general-pipeline-formats 第 7 階段：Cluster（design 8.1）----

def uf(source, page, n, text, **kw):
    """id 帶序號的單元：同一頁可以有多筆。"""
    u = fact(source, page, text, **kw)
    u["id"] = f"{source}/u-{page}-{n}"
    return u


def old_group(label, members, note="", rid=None):
    return {"id": rid or f"rel-{label}", "type": "core/relation@1", "version": {"rev": 1}, "lineage": {"support": [], "locators": []},
            "payload": {"origin": "model", "kind": "related", "label": label, "note": note, "members": [m["id"] for m in members]}}


def step(prompt: str) -> str:
    return ("assign" if '"assign"' in prompt else "merge" if '"pairs"' in prompt else "propose" if '"topics"' in prompt else "other")


def scripted(topics, same=lambda a, b: True):
    """假 model：擬主題回覆固定的 topics；合併依 same(甲, 乙)；歸類選名稱出現在單元文字裡、最長的主題。"""
    def answer(prompt):
        if step(prompt) == "propose":
            return json_dump({"topics": [{"label": l, "note": n} for l, n in topics]})
        if step(prompt) == "merge":
            pairs = re.findall(r"^(p\d+) (.+?)：.*?／ (.+?)：", prompt, re.M)
            return json_dump({"pairs": [{"pair": c, "same": same(a, b)} for c, a, b in pairs]})
        codes = re.findall(r"^(t\d+) (.+?)：", prompt, re.M)
        units = re.findall(r"^(u\d+) (.*)$", prompt, re.M)
        pick = lambda t: max((c for c, l in codes if l in t), key=lambda c: len(dict(codes)[c]), default=None)
        return json_dump({"assign": [{"unit": u, "topic": pick(t)} for u, t in units]})
    return answer


def mixed():
    """研究 batches.py 的組成：一份 3,000 筆事實的大表（30 頁）、20 份簡報各 30 筆、5 張影像各 3 筆。"""
    big = [uf("big", 1 + i // 100, i, f"大表 第{i}列 量測紀錄 值為 {i}。") for i in range(3000)]
    decks = [uf(f"deck{d:02d}", 1 + i // 3, i, f"簡報{d:02d} 第{i}點 量測紀錄。") for d in range(20) for i in range(30)]
    images = [uf(f"img{d}", 1, i, f"影像{d} 第{i}點 量測紀錄。") for d in range(5) for i in range(3)]
    return big + decks + images


def test_propose_takes_at_most_n_facts_per_source():
    """7.1：擬主題時每個來源最多取 propose_per_source 筆。大表佔擬主題批次的比例不超過 25%，取樣涵蓋大表的頭尾。歸類仍處理全部事實。"""
    units = mixed()
    res, rels, ctx = cluster(units, answers=scripted([("量測紀錄", "全部")]))
    assert plugin("cluster_topics")[2]["propose_per_source"] == 200
    proposed = [line for c in ctx.calls if step(c["prompt"]) == "propose" for line in re.findall(r"^u\d+ (.*)$", c["prompt"], re.M)]
    big = [int(re.search(r"第(\d+)列", line)[1]) for line in proposed if line.startswith("大表")]
    assert len(proposed) == 200 + 600 + 15 and len(big) == 200 and len(big) / len(proposed) <= 0.25
    assert min(big) < 100 and max(big) >= 2900 and len({b // 100 for b in big}) == 30  # 30 頁都有取到，不只取開頭
    assigned = sum(len(re.findall(r"^u\d+ ", c["prompt"], re.M)) for c in ctx.calls if step(c["prompt"]) == "assign")
    assert assigned == len(units) and sum(len(r["payload"]["members"]) for r in rels) == len(units)
    share = next(c.detail for c in res.checks if c.code == "propose_share")
    assert "big 0.245" in share, share
    _, _, again = cluster(units, answers=scripted([("量測紀錄", "全部")]))
    assert [c["prompt"] for c in again.calls] == [c["prompt"] for c in ctx.calls]  # 確定性的取樣：同樣的輸入，同樣的提示


def test_propose_samples_evenly_over_pages():
    """一個來源 10 頁、每頁 50 筆，上限 20：每頁 2 筆，而且不是每頁的前 2 筆。"""
    units = [uf("doc", p, i, f"文件 第{p}頁 第{i}筆 量測紀錄。") for p in range(1, 11) for i in range(50)]
    _, _, ctx = cluster(units, answers=scripted([("量測紀錄", "全部")]), propose_per_source=20)
    picked = [tuple(map(int, m)) for c in ctx.calls if step(c["prompt"]) == "propose"
              for m in re.findall(r"^u\d+ 文件 第(\d+)頁 第(\d+)筆", c["prompt"], re.M)]
    assert len(picked) == 20 and {p for p, _ in picked} == set(range(1, 11)) and all(sum(q == p for q, _ in picked) == 2 for p in range(1, 11))
    assert {i for _, i in picked} != {0, 1}


LEAK = [("腔體漏率", "腔體漏率的量測"), ("腔體漏率量測", "腔體漏率的量測與異常"), ("O-ring 更換", "O-ring 的更換")]
LEAK_UNITS = [uf("v_a", 1, 0, "EX-07 的腔體漏率為 5。"), uf("v_a", 1, 1, "EX-08 的腔體漏率量測為 3。"),
              uf("v_b", 1, 0, "O-ring 更換週期 90 天。"), uf("v_b", 1, 1, "O-ring 更換了 3 個。")]


def keyword_embed(calls=None):
    """假的 embedding：含「漏率」的文字是 (1, 0)，含「O-ring」的是 (0, 1)，其他是 (0.6, 0.8)。"""
    def embed(texts):
        if calls is not None:
            calls.append(list(texts))
        return [[1.0, 0.0] if "漏率" in t else [0.0, 1.0] if "O-ring" in t else [0.6, 0.8] for t in texts]
    return embed


@pytest.mark.parametrize("with_embed", [False, True])
def test_merge_runs_with_one_batch_and_only_asks_similar_pairs(with_embed):
    """7.2：只有一批時也合併。相似的配對才送 LLM 判斷：model 說要合併時也不會把不相干的主題併在一起。ctx.embed 有與沒有各一次。"""
    seen = []
    res, rels, ctx = cluster(LEAK_UNITS, answers=scripted(LEAK), embed=keyword_embed(seen) if with_embed else None)
    merges = [c["prompt"] for c in ctx.calls if step(c["prompt"]) == "merge"]
    assert len(merges) == 1 and "腔體漏率量測" in merges[0] and "O-ring" not in merges[0]
    assert {r["payload"]["label"]: len(r["payload"]["members"]) for r in rels} == {"腔體漏率": 2, "O-ring 更換": 2}
    assert bool(seen) == with_embed
    assert ctx.calls[-1]["model"] == plugin("cluster_topics")[2]["model"] and step(ctx.calls[-1]["prompt"]) == "assign"  # 最後一次呼叫是 LLM


def test_merge_joins_a_new_topic_into_an_old_one_with_one_batch():
    """只有一批時，新提議也和沿用的舊主題比對：同義的提議併進舊主題，舊主題的名稱不變。"""
    first = LEAK_UNITS[:1] + [uf("v_b", 2, 0, "EX-09 的腔體漏率為 4。")]
    prev = [old_group("腔體漏率", first, "腔體漏率的量測")]
    new = uf("v_c", 1, 0, "EX-10 的腔體漏率量測為 6。")
    res, rels, ctx = cluster(first + [new], prev=prev, answers=scripted(LEAK[1:2]))
    assert [(r["payload"]["label"], len(r["payload"]["members"])) for r in rels] == [("腔體漏率", 3)]


def test_merge_stops_at_the_round_limit():
    """model 每一輪都說要合併：程式在 merge_rounds 停下並記 warning。不相似的主題從沒有送去判斷。一輪中一個主題最多出現在 5 對。"""
    family = [(f"腔體漏率第{i:02d}組", "腔體漏率的量測") for i in range(16)]
    units = [uf("v_a", 1, i, f"{l} 的紀錄 {i}。") for i, (l, _) in enumerate(family)] + LEAK_UNITS[2:]
    counts = {}
    for rounds in (1, 5):
        res, rels, ctx = cluster(units, answers=scripted(family + LEAK[2:]), merge_rounds=rounds)
        merges = [c["prompt"] for c in ctx.calls if step(c["prompt"]) == "merge"]
        assert len(merges) <= rounds and not any("O-ring" in m for m in merges)
        assert all(len(re.findall(f"{l}：", m)) <= 5 for m in merges for l, _ in family)
        last = next(c["prompt"] for c in reversed(ctx.calls) if step(c["prompt"]) == "assign")
        counts[rounds] = len(re.findall(r"^t\d+ ", last, re.M)), any(c.code == "merge_rounds_reached" for c in res.checks)
    assert counts[1][0] > 2 and counts[1][1] and counts[5] == (2, False)  # 夠多輪時漏率剩一個主題，加上 O-ring


def test_similar_but_different_topics_are_all_compared_without_a_warning():
    """stage 9 實測（第 3 組）：8 個主題兩兩相似但都不同。每輪一個主題只比一對時要 7 輪，每次都多 5 次呼叫並誤報 merge_rounds_reached。"""
    family = [(f"機台{c}的用量", "機台的用量") for c in "甲乙丙丁戊己庚辛"]
    units = [uf("v_a", 1, i, f"{family[i // 2][0]} 為 {i}。") for i in range(16)]
    answer = scripted(family)

    def different(prompt):
        return json_dump({"pairs": [{"pair": p, "same": False} for p in re.findall(r"^(p\d+) ", prompt, re.M)]}) if '"pairs"' in prompt else answer(prompt)
    res, rels, ctx = cluster(units, answers=different, merge_similarity_ngram=0.3)
    merges = [c["prompt"] for c in ctx.calls if step(c["prompt"]) == "merge"]
    assert sum(len(re.findall(r"^p\d+ ", m, re.M)) for m in merges) == 28 and len(merges) <= 3
    assert not any(c.code == "merge_rounds_reached" for c in res.checks)


def test_first_file_prompt_says_more_files_will_come():
    """只有一批時（通常是第一份文件），擬主題的提示說明之後還有文件：主題建立後會沿用，第一份分錯就不會改（D245）。其他步驟的提示不變。"""
    _, _, ctx = cluster(LEAK_UNITS, answers=scripted(LEAK))
    for c in ctx.calls:
        assert ("之後還會加入更多文件" in c["prompt"]) == (step(c["prompt"]) == "propose")
    _, _, ctx = cluster(LEAK_UNITS, answers=scripted(LEAK), batch_chars=60)  # 分成多批：改用原本的說明，不重複
    first = [c["prompt"] for c in ctx.calls if step(c["prompt"]) == "propose"]
    assert len(first) > 1 and all("只是全部" in p and "之後還會加入更多文件" not in p for p in first)


@pytest.mark.parametrize("error", [URLError("連不上"), ServiceUnavailable("embedding", "URLError"), HTTPError("http://x", 502, "Bad Gateway", {}, None)])
def test_embedding_failure_propagates(error):
    """有 ctx.embed 而呼叫失敗：錯誤原樣往上傳，不改用字元 2-gram。平台依錯誤決定重試或記為失敗（D244）。"""
    def broken(texts):
        raise error
    with pytest.raises(type(error)) as caught:
        cluster(LEAK_UNITS, answers=scripted(LEAK), embed=broken)
    assert caught.value is error


def test_embedding_with_missing_vectors_is_an_error():
    """回傳的向量數和文字數不同時，分數會對到別的主題：丟出錯誤，不照用。"""
    with pytest.raises(ValueError, match="向量"):
        cluster(LEAK_UNITS, answers=scripted(LEAK), embed=lambda texts: [[1.0, 0.0]] * (len(texts) - 1))


def many_topics(n=800, new=40):
    """規模組：n 個沿用的主題（每個兩個來源各一筆），new 筆新事實。說明很長：整份主題清單超過 prompt_chars。"""
    units, prev = [], []
    for i in range(n):
        pair = [uf(f"s{i % 7}", 1, i, f"主題{i:03d} 的事實甲。"), uf(f"s{(i + 1) % 7}", 2, i, f"主題{i:03d} 的事實乙。")]
        units += pair
        prev.append(old_group(f"主題{i:03d}", pair, "說明" * 20, rid=f"rel-{i}"))
    fresh = [uf("new", 1, i, f"主題{i * 37 % n:03d} 的新事實 {i}。") for i in range(new)]
    return units + fresh, prev, fresh


def angle_embed(n=800):
    """假的 embedding：「主題NNN」放在單位圓上第 NNN 等分的位置。同一個主題的 cosine 是 1。"""
    import math
    def embed(texts):
        out = []
        for t in texts:
            k = int(m[1]) if (m := re.search(r"主題(\d+)", t)) else 0
            out.append([math.cos(2 * math.pi * k / n), math.sin(2 * math.pi * k / n)])
        return out
    return embed


def test_assign_picks_candidates_first_when_topics_are_too_many():
    """7.3：800 個主題，整份清單超過 prompt_chars。有 ctx.embed 時先挑候選：每次提示都不超過上限，沒有被略過的批，新事實都歸到對的主題。"""
    units, prev, fresh = many_topics()
    res, rels, ctx = cluster(units, prev=prev, answers=scripted([]), embed=angle_embed())
    limit = plugin("cluster_topics")[2]["prompt_chars"]
    assert not [c for c in res.checks if c.code == "prompt_too_long"]
    assert max(len(c["prompt"]) for c in ctx.calls) <= limit
    where = {m: r["payload"]["label"] for r in rels for m in r["payload"]["members"]}
    assert all(where.get(u["id"]) == re.search(r"主題\d+", u["payload"]["text"])[0] for u in fresh)
    assert step(ctx.calls[-1]["prompt"]) == "assign"


def test_parallel_assign_keeps_the_order_of_the_batches():
    """D261：歸類的各批同時送出，不論哪一批先做完，成員、checks 的順序與內容和逐批送出相同，包含切成兩半、重問與失敗的單元。"""
    units = [uf(f"v_{i % 3}", 1, i, f"主題{i % 5} 的第 {i:02d} 筆事實。") for i in range(60)]
    base = scripted([(f"主題{i}", "") for i in range(5)])

    def answer(prompt):  # 只看提示決定回覆。單元多時不是 JSON（切半）；含第 1x 筆的漏掉 u2（重問後仍漏）；含第 2x 筆的一直不是 JSON
        if step(prompt) != "assign":
            return base(prompt)
        if prompt.count("筆事實。") > 7 or re.search(r"第 2\d 筆", prompt):
            return "壞" * (1 + int(re.search(r"第 (\d\d) 筆", prompt)[1]))  # 每一批的字數不同，check 的文字也不同
        return re.sub(r'\{"unit": "u2".*?\}, ', "", base(prompt)) if re.search(r"第 1\d 筆", prompt) else base(prompt)
    manifest, module, defaults = plugin("cluster_topics")
    seen = []
    for run_all in (lambda fn, jobs: [fn(j) for j in jobs], lambda fn, jobs: [fn(j) for j in reversed(jobs)][::-1]):  # 後面的批先做完
        ctx = make_ctx({}, answer)
        ctx.map = run_all
        res = module.run(ctx, units, [], defaults | {"batch_chars": 200})
        seen.append(([(d.payload, d.support) for d in res.outputs], res.checks, sorted((c["prompt"], c["cache"]) for c in ctx.calls)))
    assert seen[0] == seen[1]
    assert sum(c.code == "reply_invalid" for c in res.checks) > 1  # 有多筆 check，順序才有意義
    assert set(failures(res).values()) == {"回覆兩次都不是合格的 JSON", "重問後仍沒有這個單元"}


def test_cosines_equal_the_plain_formula_at_the_rounding_boundary():
    """D261：numpy 的加總順序不同。剛好在第 6 位進位邊界的分數（含門檻 0.7 與 0.6），和逐項相加再取位的公式仍完全相同。"""
    module, dim = plugin("cluster_topics")[1], 1024
    rng = random.Random(0)
    h = module.unit_vector([rng.gauss(0, 1) for _ in range(dim)])

    def spread(c):  # 和 spread(1.0) 的內積是 c 的單位向量。以反射把值散到每一維
        v = [c, math.sqrt(1 - c * c)] + [0.0] * (dim - 2)
        d = 2 * sum(x * y for x, y in zip(h, v))
        return module.unit_vector([x - d * y for x, y in zip(v, h)])
    a = np.array([spread(1.0)])
    b = np.array([spread(c) for c in [0.6999995, 0.5999995, 0.7, 1.0, 0.0] + [(rng.randrange(10**6) + 0.5) / 1e6 for _ in range(300)]])
    plain = [round(sum(map(operator.mul, a[0].tolist(), v)), 6) for v in b.tolist()]
    assert module.cosines(a, b).tolist() == [plain]
    assert (np.round(a @ b.T, 6)[0] != plain).any()  # 只換成 numpy 時真的會不同


def test_assign_without_embed_keeps_the_old_behavior():
    """沒有 ctx.embed：整份清單，超過上限時記 prompt_too_long，plugin 仍完成。"""
    units, prev, fresh = many_topics()
    res, rels, ctx = cluster(units, prev=prev, answers=scripted([]))
    assert any(c.code == "prompt_too_long" for c in res.checks) and max((len(c["prompt"]) for c in ctx.calls), default=0) <= 40000
    assert grouping(rels)[OTHER] == {u["id"] for u in fresh} and len(rels) == len(prev) + 1  # 沒有送出的批仍然發佈
    (total,) = [c for c in res.checks if c.code == "units_not_grouped"]  # 同一筆事實只算一次
    assert total.level == "warning" and f"{len(units)} 筆事實中有 {len(fresh)} 筆歸類失敗" in total.detail
    assert failures(res) == {u["id"]: "提示太長，沒有送出" for u in fresh}
    assert all(c.target == "cluster" for c in res.checks if c.code == "prompt_too_long")  # 整批的 check 不指到其中一個單元，報告才不會算到錯的檔
    assert f"影響 {len(fresh)} 筆事實" in next(c.detail for c in res.checks if c.code == "prompt_too_long" and "assign" in c.detail)


def test_reorganize_old_topics_when_most_topics_have_one_source():
    """7.4：單一來源主題的比例超過門檻時，舊主題之間也比對並合併，留 info topics_reorganized。三個分布指標都有 info。"""
    a = [uf("v_a", 1, i, f"EX-0{i} 的腔體漏率紀錄。") for i in range(2)]
    b = [uf("v_b", 1, i, f"EX-1{i} 的腔體漏率紀錄。") for i in range(2)]
    o = [uf("v_a", 2, 0, "O-ring 更換週期。"), uf("v_b", 2, 0, "O-ring 更換數量。")]
    prev = [old_group("腔體漏率A", a, "腔體漏率的量測"), old_group("腔體漏率B", b, "腔體漏率的量測"), old_group("O-ring 更換", o, "O-ring 的更換")]
    new = [uf("v_c", 1, 0, "O-ring 更換的新紀錄。")]
    res, rels, ctx = cluster(a + b + o + new, prev=prev, answers=scripted([]))
    assert {r["payload"]["label"]: len(r["payload"]["members"]) for r in rels} == {"腔體漏率A": 4, "O-ring 更換": 3}
    assert any(c.code == "topics_reorganized" and "腔體漏率B" in c.detail for c in res.checks)
    assert {"topic_sources", "single_source_topics", "propose_share"} <= {c.code for c in res.checks if c.level == "info"}
    _, rels2, ctx2 = cluster(a + b + o + new, prev=prev, answers=scripted([]), reorg_single_source_ratio=0.9)  # 2/3 沒有超過門檻
    assert {r["payload"]["label"] for r in rels2} == {"腔體漏率A", "腔體漏率B", "O-ring 更換"}
    assert not [c for c in ctx2.calls if step(c["prompt"]) == "merge"]


MIXED = [uf("v_a", 1, 0, "早班記下腔體漏率 5。"), uf("v_a", 1, 1, "早班記下 O-ring 更換 2 個。")]  # 第一份文件：兩個對象被併成一個主題
SECOND = [uf("v_b", 1, 0, "腔體漏率上限為 3。"), uf("v_b", 1, 1, "O-ring 更換週期 90 天。")]
SPLIT = {"腔體漏率": {"v_a/u-1-0", "v_b/u-1-0"}, "O-ring 更換": {"v_a/u-1-1", "v_b/u-1-1"}}


@pytest.mark.parametrize("with_embed", [False, True])
def test_a_single_source_topic_is_regrouped_when_a_similar_unit_arrives(with_embed):
    """D259：只有一個來源的主題是暫定的。別的來源帶來相近的單元時重新分，舊名稱不列給 model。沒有 ctx.embed 時用字元 2-gram。"""
    seen, prev = [], [old_group("早班量測紀錄", MIXED)]
    run = lambda units: cluster(units, prev=prev, answers=scripted([LEAK[0], LEAK[2]]), embed=keyword_embed(seen) if with_embed else None)
    res, rels, ctx = run(MIXED + SECOND)
    assert grouping(rels) == SPLIT and valid(res) and bool(seen) == with_embed
    assert not any("早班量測紀錄" in c["prompt"] for c in ctx.calls)
    assert [c.detail for c in res.checks if c.code == "provisional_regrouped"] == ["重新分 1 個暫定主題（只有一個來源）的 2 個單元：新單元和它們的成員相近"]
    assert [c["prompt"] for c in run((MIXED + SECOND)[::-1])[2].calls] == [c["prompt"] for c in ctx.calls]  # 輸入的順序不影響提示


def test_a_topic_with_two_sources_is_never_regrouped():
    old = MIXED + SECOND[:1]
    res, rels, ctx = cluster(old + SECOND[1:], prev=[old_group("早班量測紀錄", old)], answers=scripted([]), embed=keyword_embed())
    assert "早班量測紀錄" in grouping(rels) and not any(c.code == "provisional_regrouped" for c in res.checks)
    assert not any(u["payload"]["text"] in c["prompt"] for c in ctx.calls for u in old)


@pytest.mark.parametrize("new", [uf("v_b", 1, 0, "週會固定在星期三舉行。"), uf("v_a", 2, 0, "腔體漏率上限為 3。")])  # 無關的單元，或同一個來源的單元
@pytest.mark.parametrize("with_embed", [False, True])
def test_a_single_source_topic_stays_when_nothing_similar_arrives_from_another_source(new, with_embed):
    embed = (lambda texts: [[0.0, 1.0] if "週會" in t else [1.0, 0.0] for t in texts]) if with_embed else None
    args = dict(prev=[old_group("早班量測紀錄", MIXED)], answers=scripted([]), embed=embed)
    res, rels, ctx = cluster(MIXED + [new], **args)
    assert {u["id"] for u in MIXED} <= grouping(rels)["早班量測紀錄"]
    assert not any(c.code == "provisional_regrouped" for c in res.checks)
    off, _, ctx_off = cluster(MIXED + [new], **args, provisional_similarity=1, provisional_similarity_ngram=1)
    assert [c["prompt"] for c in ctx.calls] == [c["prompt"] for c in ctx_off.calls] and off.outputs == res.outputs


def test_without_new_units_a_single_source_topic_is_kept_without_any_call():
    """「其他內容」的單元每次都再問，但它們不是新單元，不讓暫定的主題重新分。"""
    def no_embed(texts):
        raise AssertionError("不需要 embedding")
    prev = [old_group("早班量測紀錄", MIXED)]
    res, rels, ctx = cluster(MIXED, prev=prev, embed=no_embed)
    assert ctx.calls == [] and grouping(rels) == {"早班量測紀錄": {u["id"] for u in MIXED}}
    res, rels, ctx = cluster(MIXED + SECOND[:1], prev=prev + [old_group(OTHER, SECOND[:1])], answers=scripted([]))
    assert "早班量測紀錄" in grouping(rels) and not any(c.code == "provisional_regrouped" for c in res.checks)


# ---- D260：沿用的群失去成員時，名稱與說明不可以留著已不存在的內容 ----

STALE = ("良率 95.8% 追蹤", "良率的門檻 95.8%，由值班長核准")


def yields(unit="fact"):
    """三個來源各一筆。第一筆是之後會被取代或移除的。"""
    return [uf("v_a", 1, 0, "良率的門檻是 95.8%。", unit=unit), uf("v_b", 1, 0, "良率在 11 月是 93.1%。", unit=unit), uf("v_c", 1, 0, "良率在 12 月是 94.2%。", unit=unit)]


def clean_of(old, rels, ctx, res):
    said = json_dump([[c["prompt"] for c in ctx.calls], [r["payload"] for r in rels], [c.detail for c in res.checks]])
    return [w for w in old if w in said] == []


@pytest.mark.parametrize("unit", ["fact", "page"])
@pytest.mark.parametrize("added", [[], ["良率的門檻是 96.2%。"], ["良率的門檻是 96.2%。", "良率的目標是 97.5%。"]])  # 移除、取代、同時移除與加入
def test_a_label_with_a_value_that_is_gone_is_regrouped(unit, added):
    old = yields(unit)
    prev = [old_group(STALE[0], old, STALE[1])]
    units = old[1:] + [uf("v_a2", 1, i, t, unit=unit) for i, t in enumerate(added)]
    run = lambda prev, units, answers=scripted([("良率", "良率的變化")]): cluster(units, prev=prev, answers=answers, unit=unit)

    def down(prompt):
        raise ServiceUnavailable("gateway", "timeout")
    with pytest.raises(ServiceUnavailable):
        run(prev, units, down)
    res, rels, ctx = run(prev, units)  # 服務中斷後重跑：prev 沒有變，所以結果和沒有中斷時相同
    assert grouping(rels) == {"良率": {u["id"] for u in units}} and clean_of(("95.8", "值班長", "追蹤"), rels, ctx, res) and valid(res)
    assert [c.detail for c in res.checks if c.code == "outdated_label_regrouped"] == ["1 個主題失去成員，名稱含有現有成員沒有的數字或代號：不沿用名稱，重新分 2 個單元"]
    _, again, ctx = run(rels, units)
    assert ctx.calls == [] and grouping(again) == grouping(rels)  # 只重新分一次
    back = old[1:] + [old[0] | {"id": "v_a3/u-1-0"}]  # 還原：同樣的內容，新的 id
    res, rels, ctx = run(rels, back)
    assert grouping(rels) == {"良率": {u["id"] for u in back}} and clean_of(("值班長", "追蹤", "96.2"), rels, ctx, res)


def test_a_group_that_lost_a_member_keeps_its_name_but_not_its_note():
    """名稱沒有過時的數值：照舊沿用，不為了說明呼叫 model。之後的提示只有名稱。"""
    old = yields()
    res, rels, ctx = cluster(old[1:], prev=[old_group("良率", old, STALE[1])])
    assert ctx.calls == [] and [(r["payload"]["label"], r["payload"]["note"]) for r in rels] == [("良率", "")] and valid(res)
    later = old[1:] + [uf("v_d", 1, 0, "良率在 1 月是 95.5%。")]
    res, rels, ctx = cluster(later, prev=rels, answers=scripted([]))
    assert grouping(rels) == {"良率": {u["id"] for u in later}} and "\n- 良率：\n" in ctx.calls[0]["prompt"]


def test_a_group_that_lost_nothing_is_kept_as_it_is():
    """沒有失去成員：名稱與說明有成員沒有的數值也原樣沿用，照舊列給 model。別的群失去成員時也一樣。"""
    old, gone = yields(), [uf("v_x", 1, i, f"濾網紀錄 {i}。") for i in range(3)]
    prev = [old_group("FDC-SPC-MES 資料流", old, "三個系統的資料流 88.8"), old_group("濾網", gone, "濾網")]
    res, rels, ctx = cluster(old + gone[1:], prev=prev)
    assert ctx.calls == [] and [(r["payload"]["label"], r["payload"]["note"]) for r in rels] == [("FDC-SPC-MES 資料流", "三個系統的資料流 88.8"), ("濾網", "")]
    _, _, ctx = cluster(old + [uf("v_d", 1, 0, "週會在星期三。")], prev=prev[:1], answers=scripted([]))
    assert "- FDC-SPC-MES 資料流：三個系統的資料流 88.8" in ctx.calls[0]["prompt"]


def test_a_composed_name_is_regrouped_only_when_a_member_is_lost():
    """model 組合的名稱，unsupported 會說沒有依據。失去成員的那一次重新分，model 提出同樣的名稱時，之後不再重新分。"""
    old = [uf(f"v_{s}", 1, 0, f"{s} 系統的資料流程。") for s in ("FDC", "SPC", "MES")]
    answer = lambda p: json_dump({"topics": [{"label": "FDC-SPC-MES 資料流", "note": ""}]}) if step(p) == "propose" else json_dump(
        {"assign": [{"unit": u, "topic": "t1"} for u in re.findall(r"^(u\d+) ", p, re.M)]})
    prev = [old_group("FDC-SPC-MES 資料流", old)]
    _, rels, ctx = cluster(old[:2], prev=prev, answers=answer)
    assert [step(c["prompt"]) for c in ctx.calls] == ["propose", "assign"] and list(grouping(rels)) == ["FDC-SPC-MES 資料流"]
    for _ in range(2):
        _, rels, ctx = cluster(old[:2], prev=rels, answers=answer)
        assert ctx.calls == [] and list(grouping(rels)) == ["FDC-SPC-MES 資料流"]


@pytest.mark.parametrize("label, listed", [("EX-07 良率", True), ("EX-07 良率 95.8%", False), ("EX-99 良率", False)])
def test_a_group_that_lost_every_member(label, listed):
    """文件換新版時，成員的 id 全部改變。名稱的代號仍在新單元裡時，名稱留給 model 選。數值或消失的代號不留。"""
    old = [uf("v_a", 1, i, f"{label} 的紀錄 {i}。") for i in range(2)]
    units = [uf("v_a2", 1, i, f"EX-07 良率 的門檻 {t}。") for i, t in enumerate(("95.8%", "96.2%"))]
    res, rels, ctx = cluster(units, prev=[old_group(label, old, STALE[1])], answers=scripted([("良率", "")]))
    assert (f"- {label}：\n" in ctx.calls[0]["prompt"]) == listed and "值班長" not in json_dump([c["prompt"] for c in ctx.calls])
    assert grouping(rels) == {label if listed else "良率": {u["id"] for u in units}}
    assert grouping(cluster([], prev=[old_group(label, old)])[1]) == {}


@pytest.mark.parametrize("units", [[], [uf("v_a", 1, 0, "只有一筆。")], [uf("v_a", 1, i, "相同的事實。") for i in range(3)]])
def test_cluster_edge_cases(units):
    """沒有事實、只有一筆事實、所有事實都相同：不出錯，每一筆都在輸出裡。"""
    res, rels, _ = cluster(units, answers=scripted([("相同", "相同的事實")]))
    assert grouping(rels) == ({"相同" if len(units) == 3 else OTHER: {u["id"] for u in units}} if units else {})


# ---- general-pipeline-formats 第 7 階段：Synthesize（design 7.4、8.2）----

def says(*statements, kind="point"):
    """假 model：每一批回覆同樣的陳述，引用第一筆事實；其餘事實列入 dropped。"""
    def answer(prompt):
        facts = re.findall(r"^(f\d+) ", prompt, re.M)
        return json_dump({"insights": [{"kind": kind, "statement": s, "refs": facts[:1]} for s in statements],
                          "dropped": [{"ref": f, "reason": "略過"} for f in facts[1:]]})
    return answer


@pytest.mark.parametrize("label, page, statement, passes", [
    ("腔體漏率", 7, "漏率為 7。", False),                          # 研究 2.26 實驗二：「第 7 頁」不是依據
    ("2025 年第 4 季", 3, "2025 年第 4 季的腔體漏率超出上限。", False),  # 主題名稱不是依據
    ("腔體漏率", 7, "第 7 頁的腔體漏率超出上限。", True),             # 陳述引用它所引用事實的頁：去掉出處後再核對
    ("腔體漏率", 7, "第 8 頁的腔體漏率超出上限。", False),            # 不是引用事實的頁
    ("腔體漏率", 7, "腔體漏率超出上限。", True),
])
def test_synthesize_basis_is_only_the_cited_facts(label, page, statement, passes):
    """7.5：核對的依據只有引用的事實的文字，不含主題名稱與出處字串（design 8.2）。"""
    units = [fact("v_a", page, "腔體漏率超出上限。")]
    res, ins, _ = synth(units + [old_group(label, units)], answers=says(statement))
    assert [i["payload"]["statement"] for i in ins] == ([statement] if passes else [])


@pytest.mark.parametrize("statement, passes", [("1月良率為45%。", False), ("1月良率約45%。", True), ("1月良率≈45%。", True)])
def test_synthesize_keeps_the_estimate_mark(statement, passes):
    """估讀值的規則（design 7.4 第 1 點）也用在 Synthesize：事實寫「≈45%」，知識不能寫成確定的 45%。"""
    units = [fact("v_a", 1, "圖表：1月良率≈45%。")]
    res, ins, _ = synth(units + [old_group("良率", units)], answers=says(statement))
    assert [i["payload"]["statement"] for i in ins] == ([statement] if passes else [])


def pair_answer(statement="EX-07 的腔體漏率說法不同。", conflict=True, seen=None):
    """假 model：每批照 standin；逐對判斷時回覆 conflict。"""
    def answer(prompt):
        if '"conflict":' in prompt:
            if seen is not None:
                seen.append(prompt)
            lines = re.findall(r"^(f\d+) 〔([^〕]*)〕 (.*)$", prompt, re.M)
            note = "；".join(f"{w}寫 {t.split('為 ')[-1]}" for _, w, t in lines)
            return json_dump({"conflict": conflict, "statement": statement, "note": note})
        return standin(prompt)
    return answer


def cross_batch():
    """EX-07 的漏率在簡報寫 5、在報表寫 8。中間有 12 筆同一台機台、同一個來源的巡檢紀錄，batch_chars 小，兩筆落在不同批。"""
    a = fact("deck", 1, "EX-07 的腔體漏率為 5 mTorr/min。")
    logs = [uf("log", 1, i, f"EX-07 巡檢第 {i} 次：外觀正常，無異音。") for i in range(12)]
    b = fact("report", 9, "EX-07 的腔體漏率為 8 mTorr/min。")
    return [a, *logs, b], a, b


def test_synthesize_finds_a_conflict_across_batches():
    """7.6：同一個代號、遮住數字後文字相近、數值不同、來源不同的兩筆事實落在不同批時，送 LLM 逐對判斷，衝突出現在知識。"""
    units, a, b = cross_batch()
    seen = []
    res, ins, ctx = synth(units + [old_group("腔體漏率", units)], answers=pair_answer(seen=seen), batch_chars=300)
    batches = [c["prompt"] for c in ctx.calls if '"insights"' in c["prompt"]]
    assert len(batches) > 1 and not any("5 mTorr" in p and "8 mTorr" in p for p in batches)  # 不在同一批
    assert len(seen) == 1 and "5 mTorr" in seen[0] and "8 mTorr" in seen[0] and "巡檢" not in seen[0]
    [c] = [i for i in ins if i["payload"]["kind"] == "conflict"]
    assert {s["id"] for s in c["lineage"]["support"]} == {a["id"], b["id"]} and "5" in c["payload"]["note"] and "8" in c["payload"]["note"]
    _, _, again = synth(units + [old_group("腔體漏率", units)], answers=pair_answer(), batch_chars=300)
    assert [x["prompt"] for x in again.calls] == [x["prompt"] for x in ctx.calls]  # 確定性


def test_synthesize_pair_judged_not_a_conflict_adds_nothing():
    units, _, _ = cross_batch()
    res, ins, _ = synth(units + [old_group("腔體漏率", units)], answers=pair_answer(conflict=False), batch_chars=300)
    assert not [i for i in ins if i["payload"]["kind"] == "conflict"]


def test_synthesize_conflict_pairs_are_capped():
    """候選配對超過 conflict_pairs_max 時只送前面的，留 info conflict_pairs_truncated。"""
    units, a, b = cross_batch()
    units += [fact("memo", 2, "EX-07 的腔體漏率為 6 mTorr/min。"), fact("mail", 4, "EX-07 的腔體漏率為 7 mTorr/min。")]
    seen = []
    res, _, _ = synth(units + [old_group("腔體漏率", units)], answers=pair_answer(seen=seen), batch_chars=300, conflict_pairs_max=2)
    assert len(seen) == 2 and any(c.code == "conflict_pairs_truncated" for c in res.checks)


def test_synthesize_sorts_by_code_only_when_a_group_needs_several_batches():
    """依代號排序後切批：同一台機台的事實落在同一批。只有一批時順序不變（提示和改動前相同，命中快取）。"""
    units = [uf(f"v_{i % 3}", 1, i, f"{'EX-07' if i % 2 else 'EX-09'} 的第 {i} 筆紀錄，內容相同。") for i in range(12)]
    rel = old_group("紀錄", units)
    _, _, ctx = synth(units + [rel], answers=pair_answer(conflict=False), batch_chars=200)
    batches = [c["prompt"] for c in ctx.calls if '"insights"' in c["prompt"]]
    assert len(batches) > 1 and sum(("EX-07" in p) and ("EX-09" in p) for p in batches) <= 1
    _, _, one = synth(units + [rel])
    order = re.findall(r"^f\d+ 〔[^〕]*〕 (EX-\d+) 的第 (\d+) 筆", one.calls[0]["prompt"], re.M)
    assert [int(n) for _, n in order] == sorted(range(12), key=lambda i: (f"v_{i % 3}", f"v_{i % 3}/u-1-{i}"))  # 舊的順序：來源、頁、id


def test_synthesize_merges_identical_facts_from_different_sources():
    """7.7：兩個來源有正規化後相同的事實：提示只有一個代號，出處列出兩個來源。知識的 support 有兩筆，不是衝突。"""
    same_a, same_b = fact("deck", 1, "EX-07 的腔體漏率為 5 mTorr/min。"), fact("pdf", 3, "EX-07  的腔體漏率為 5 mTorr/min。")
    other = fact("deck", 2, "EX-07 的 O-ring 已更換。")
    res, ins, ctx = synth([same_a, same_b, other, old_group("腔體漏率", [same_a, same_b, other])])
    facts = re.findall(r"^(f\d+) 〔([^〕]*)〕 (.*)$", ctx.calls[0]["prompt"], re.M)
    assert len(facts) == 2 and any("文件 A 第 1 頁" in w and "文件 B 第 3 頁" in w for _, w, _ in facts)
    cited = {s["id"] for i in ins for s in i["lineage"]["support"]}
    assert {same_a["id"], same_b["id"], other["id"]} <= cited and not [i for i in ins if i["payload"]["kind"] == "conflict"]


# ---- derived：取得方式一路帶到知識與 artifact（design 7.4 第 3、4 點）----

def node(id_, kind_, payload):
    return {"id": id_, "type": f"core/node.{kind_}@0", "version": {"rev": 1},
            "lineage": {"support": [], "locators": [{"source": "s", "page": 1}]}, "payload": payload}


def densified():
    """一頁：標題、圖片的 OCR、圖表的描述（帶 ≈）、原生 chart、內文。假 model 每個元素寫一筆事實。"""
    nodes = [node("title", "text", {"origin": "native", "text": "良率週報", "role": "title"}),
             node("ocr", "ocr", {"origin": "ocr", "target": "pic", "target_type": "picture", "text": "Yield 92.5%",
                                 "lines": [{"text": "Yield 92.5%", "bbox": [0, 0, 1, 1], "confidence": 0.9}]}),
             node("fig", "figure", {"origin": "model", "target": "pic", "figure_type": "chart", "text": "良率趨勢：1月 ≈45%"}),
             node("chart", "chart", {"origin": "native", "text": "2月良率 47"}),
             node("body", "text", {"origin": "native", "text": "3月良率 50", "role": "body"})]
    said = {"ocr": "良率為 92.5%", "figure": "1月良率約45%", "chart": "2月良率為 47", "body": "3月良率為 50"}

    def answer(prompt):
        lines = re.findall(r"^(n\d+) \[([^\]]*)\] ", prompt, re.M)
        return json_dump({"facts": [{"text": said[r], "refs": [c]} for c, r in lines if r in said], "skipped": []})
    manifest, module, cfg = plugin("densify_facts")
    res = module.run(make_ctx({}, answer), nodes, [], cfg)
    return res, records(res, manifest, nodes)


def test_densify_marks_how_a_fact_was_obtained():
    """7.8：引用 OCR 的事實帶 ocr，引用圖片描述的帶 figure，描述帶 ≈ 時另帶 chart_estimate。原生 chart 與內文沒有 derived。"""
    res, facts = densified()
    got = {f["payload"]["text"]: f["payload"].get("derived") for f in facts}
    assert got == {"良率為 92.5%": ["ocr"], "1月良率約45%": ["chart_estimate", "figure"], "2月良率為 47": None, "3月良率為 50": None}, got
    assert valid(res)


def test_knowledge_carries_derived_to_the_artifact():
    """知識的 derived 是引用事實的聯集。主題頁上含圖片判讀的知識標題有「（含圖片判讀的數字）」，只含 OCR 的有「（含 OCR 讀取的文字）」。"""
    _, facts = densified()
    by = {f["payload"]["text"]: f for f in facts}
    rel = old_group("良率", facts)
    code = {t: f"f{i + 1}" for i, t in enumerate(["良率為 92.5%", "1月良率約45%", "2月良率為 47", "3月良率為 50"])}

    def answer(prompt):
        codes = dict((t, c) for c, t in re.findall(r"^(f\d+) 〔[^〕]*〕 (.*)$", prompt, re.M))
        return json_dump({"insights": [
            {"kind": "point", "statement": "1月良率約45%，另一處寫 92.5%。", "refs": [codes["1月良率約45%"], codes["良率為 92.5%"]]},
            {"kind": "point", "statement": "良率為 92.5%。", "refs": [codes["良率為 92.5%"]]},
            {"kind": "point", "statement": "2月良率為 47，3月良率為 50。", "refs": [codes["2月良率為 47"], codes["3月良率為 50"]]}], "dropped": []})
    res, ins, _ = synth(facts + [rel], answers=answer)
    assert valid(res) and len(ins) == 3
    got = {i["payload"]["statement"]: i["payload"].get("derived") for i in ins}
    assert got == {"1月良率約45%，另一處寫 92.5%。": ["chart_estimate", "figure", "ocr"], "良率為 92.5%。": ["ocr"], "2月良率為 47，3月良率為 50。": None}
    _, parts = compose(facts + [rel] + ins)
    titles = {p["payload"]["text"].split("\n")[0] for p in parts if p["payload"].get("part") == "insights"}
    assert titles == {"# 重點（模型綜合，未經審核）（含圖片判讀的數字）", "# 重點（模型綜合，未經審核）（含 OCR 讀取的文字）", "# 重點（模型綜合，未經審核）"}
    _, files = okf_bundle(parts)
    assert okf.check(files) == [] and "（含圖片判讀的數字）" in files["topics/topic/良率.md"]


def test_score_reports_the_cluster_metrics():
    """7.9：score.py 有 design 11.1 的 Cluster 指標：單一來源主題的比例、各來源佔擬主題批次的比例、兩次執行的 ARI。"""
    units = mixed()[:3000:10] + mixed()[3000:]
    res, rels, _ = cluster(units, answers=scripted([("量測紀錄", "全部")]))
    source = {u["id"]: u["lineage"]["locators"][0]["source"] for u in units}
    rels.append(old_group("只有大表", [u for u in units if source[u["id"]] == "big"][:2]))
    assert scoring.single_source(rels, source) == 0.5
    share = scoring.propose_share([{"code": c.code, "detail": c.detail} for c in res.checks])
    assert share["big"] == round(200 / 815, 3) and abs(sum(share.values()) - 1) < 0.01
    a = {"u1": "x", "u2": "x", "u3": "y", "u4": None}
    assert scoring.ari(a, a) == 1.0 and scoring.ari(a, {"u1": "p", "u2": "q", "u3": "q", "u4": "r"}) < 0.5


def test_propose_prompt_groups_by_subject_not_by_source():
    """stage 9 實測（第 3 組）：8 台設備各一個量、分在 4 份文件。舊的擬主題提示詞只說「粒度適中」，model 依文件的種類分成
    「週報」與「管制目標與上限」2 個主題（BCubed F1 0.20，3 次相同）。跨文件的同一件事沒有放在一起，Synthesize 看不到它們的差異。
    提示詞要寫出主題的用途與分法：依講的對象分，不依出處（文件、文件種類、時間、數值的種類）分。"""
    prompt = plugin("cluster_topics")[2]["propose"]["prompt"]
    assert "依單元講的對象來分主題" in prompt and "不要依出處分主題" in prompt and "放在一起比對" in prompt
    assert "{topics}" in prompt and "{units}" in prompt


def test_replies_have_bounded_lists_and_an_invalid_reply_is_reported():
    """stage 9 實測（第 3 組）：model 在 refs 重複列出同樣的代號，直到 max_tokens。重問也一樣，整個主題沒有知識，也沒有任何 check。
    格式要限制清單的長度，兩次都不合格時要記 warning reply_invalid。"""
    broken = '{"insights": [{"kind": "point", "statement": "a", "refs": ["f1","f2","f1","f2"'
    units = [fact(*c) for c in CORPUS]
    _, rels, _ = cluster(units)
    res, _, ctx = synth(units + rels, answers=lambda p: broken)
    assert not res.outputs and [c.level for c in res.checks if c.code == "reply_invalid"] == ["warning"] * len(rels)
    for call in ctx.calls:
        schema = call["response_format"]["json_schema"]["schema"]["properties"]
        n = len(re.findall(r"^f\d+ 〔", call["prompt"], re.M))
        assert schema["insights"]["items"]["properties"]["refs"]["maxItems"] == n and schema["dropped"]["maxItems"] == n
        assert schema["insights"]["maxItems"] >= n
        # refs 只能是這一批的代號，而且排在 note 之前（和提示的範例相同）：順序相反時 model 把 note 的文字寫進 refs，4 個 conflict 全部被擋下
        item = schema["insights"]["items"]["properties"]
        assert item["refs"]["items"]["enum"] == [f"f{i + 1}" for i in range(n)] and list(item).index("refs") < list(item).index("note")
    res, _, ctx = cluster(units, answers=lambda p: '{"topics": [')
    assert any(c.code == "reply_invalid" for c in res.checks)


def test_later_batches_see_the_topics_proposed_so_far():
    """stage 9 實測：各批各自擬主題時，同一台設備在不同批得到不同粒度的主題（「充電次數」與「運行參數」），合併時判為不同（recall 0.58）。
    後面的批要看到前面各批的提議。多批時提示要說明這只是一部分單元，只有一批時不說。"""
    units = [uf(f"v_{i}", 1, i, f"第 {i} 號機台的腔體漏率紀錄。" + "說明" * 20) for i in range(20)]
    _, _, ctx = cluster(units, batch_chars=300)
    asked = [c["prompt"] for c in ctx.calls if step(c["prompt"]) == "propose"]
    assert len(asked) > 1 and "（尚無）" in asked[0] and all("- 腔體漏率：" in p for p in asked[1:])
    assert all("只是全部 20 個單元中的" in p for p in asked)
    _, _, ctx = cluster(units)
    assert not any("只是全部" in c["prompt"] for c in ctx.calls)


def test_a_truncated_batch_is_split_in_half_and_loses_nothing():
    """stage 9 實測（第 4 組）：一批約 200 筆事實，回覆超過 max_tokens 被截斷，同樣的提示重問也一樣，整批知識遺失。
    切成兩半各問一次。原本只有一批時改走多批的 summary。"""
    units = [uf("v_a", 1, i, f"腔體漏率第 {i} 次量測正常。") for i in range(20)]
    rel = old_group("腔體漏率", units, "漏率")

    def limited(prompt):
        n = len(re.findall(r"^f\d+ 〔", prompt, re.M))
        return '{"insights": [{"kind": "point"' if n > 6 else standin(prompt)
    res, _, ctx = synth([rel, *units], answers=limited)
    assert {s["id"] for d in res.outputs if d.payload["kind"] == "point" for s in d.support} == {u["id"] for u in units}
    assert sum(d.payload["kind"] == "summary" for d in res.outputs) == 1
    assert not any(c.code == "reply_invalid" for c in res.checks)


@pytest.mark.parametrize("guess, estimated, kept", [("約為 92%", True, False), ("約為 60%", True, True), ("為 92%", False, True)])
def test_an_estimate_close_to_the_exact_value_is_not_a_conflict(guess, estimated, kept):
    """stage 9 實測（第 2 組）：圖上估讀的「約 92%」和試算表的 91% 被寫成 conflict，5 台都是。差很多的估讀值與精確值之間的差仍是 conflict。"""
    units = [uf("v_a", 1, 0, "EX-03 的良率為 91%。"), uf("v_b", 1, 0, f"EX-03 的良率{guess}。")]
    if estimated:
        units[1]["payload"]["derived"] = ["chart_estimate"]
    rel = old_group("良率", units, "各機台")
    res, _, ctx = synth([rel, *units], answers=lambda p: json_dump({"insights": [
        {"kind": "conflict", "statement": "EX-03 的良率說法不一致。", "refs": ["f1", "f2"], "note": ""}], "dropped": []}))
    assert [d.payload["kind"] for d in res.outputs] == (["conflict"] if kept else [])
    assert any("估讀值" in c.detail for c in res.checks) != kept


def test_a_truncated_cluster_reply_is_split_in_half():
    """stage 9 實測（第 7 組）：一批約 400 個單元，擬主題或歸類的回覆超過 max_tokens 時整批沒有結果。切成兩半各問一次，全部單元都歸群。"""
    normal = scripted(LEAK)
    units = [uf("v_a", 1, i, f"腔體漏率第 {i} 次紀錄。") for i in range(20)]

    def limited(prompt):
        many = len(re.findall(r"^u\d+ ", prompt, re.M)) > 6
        return '{"assign": [{"unit": "u1"' if many and step(prompt) == "assign" else '{"topics": [{"label"' if many and step(prompt) == "propose" else normal(prompt)
    res, rels, _ = cluster(units, answers=limited)
    assert {m for r in rels for m in r["payload"]["members"]} == {u["id"] for u in units}
    assert not any(c.code in ("reply_invalid", "unit_not_grouped") for c in res.checks)


def test_topics_with_different_codes_are_not_sent_to_merge():
    """stage 9 實測（第 7 組）：800 台機台的主題名稱兩兩相似，合併 5 輪後仍有 2,174 對沒有判斷。代號不同就是不同的對象，不送出。"""
    family = [("SC-101 機台", "SC-101 的紀錄"), ("SC-102 機台", "SC-102 的紀錄"), ("SC-102 紀錄", "SC-102 的紀錄")]
    units = [uf("v_a", 1, i, f"{('SC-101 機台', 'SC-102 機台')[i % 2]} 的第 {i} 筆。") for i in range(6)]
    _, _, ctx = cluster(units, answers=scripted(family), merge_similarity_ngram=0.1)
    asked = [line for c in ctx.calls if step(c["prompt"]) == "merge" for line in re.findall(r"^p\d+ .*$", c["prompt"], re.M)]
    assert len(asked) == 1 and "SC-101" not in asked[0]


def test_synthesize_rivals_equal_the_plain_pairwise_search():
    """rivals 用位元運算選 conflict 的候選。和逐對比較的寫法比：總數、選到的配對、順序都相同。"""
    import random
    from kmp.reading import similar
    _, module, _ = plugin("synthesize_topics")

    def plain(facts, close_enough, threshold, most):
        ok = lambda a, b: (a["codes"] & b["codes"] and not a["sources"] & b["sources"] and a["values"] != b["values"])
        pairs, n = set(), range(len(facts))
        for i in (i for i in n if facts[i]["series"] is None):
            a = facts[i]
            pairs |= {(i, j) for j in n[i + 1:] if facts[j]["series"] is None and facts[j]["batch"] != a["batch"] and ok(a, facts[j])}
            for s in {f["series"] for f in facts} - {None}:
                ranks = [(len(a["values"] & b["values"]), similar(a["text"], b["text"]), -j) for j, b in enumerate(facts) if b["series"] == s and ok(a, b)]
                pairs |= {(i, -max(ranks)[2])} if ranks else set()
        found = sorted((-s, i, j) for i, j in pairs if facts[i]["values"] and facts[j]["values"]
                       and not ((facts[i]["guess"] or facts[j]["guess"]) and close_enough(i, j))
                       and (s := round(similar(facts[i]["text"], facts[j]["text"]), 6)) >= threshold)
        return len(found), [(a, b) for _, a, b in found[:most]]
    seen = set()
    for seed in range(300):
        r = random.Random(seed)
        some = lambda xs, k: set(r.sample(xs, r.randint(0, k)))
        facts = [{"codes": some("abcd", 3), "sources": some("xyz", 2) or {""}, "values": some(range(4), 2), "text": r.choice(["漏率 #", "漏率為 #", "溫度 # 度", "壓力", ""]),
                  "batch": None if s is not None else r.randint(0, 2), "series": s, "guess": r.random() < 0.2}
                 for _ in range(r.choice([3, 12, 90])) for s in [r.choice([None, None, None, 0, 1])]]
        near = lambda a, b: (a + b) % 3 == 0
        for most in (0, 3, 10 ** 6):
            args = facts, near, r.choice([0, 0.1, 0.5, 1]), most
            assert module.rivals(*args) == (want := plain(*args)), seed
            seen |= {want[0] > most > 0, "found" if want[1] else "none"}
    assert seen == {True, False, "found", "none"}
