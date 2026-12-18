"""預設 pipeline 的後半段 [D197]：core.cluster.topics → core.synthesize.topics → core.compose.knowledge → core.compose.okf_any [D197–D204]。

全部用假的 model（make_ctx）。語料是合成的，分群的標準答案已知：關鍵字「漏率」「O-ring」「良率」各是一個主題，其餘的單元不成群。
假 model 是確定性的替身：依提示裡的關鍵字回答，不看其他內容。
"""
import re

from jsonschema import Draft202012Validator

from kmp import okf
from kmp.types import SCHEMAS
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


def cluster(units, prev=(), answers=standin, **cfg):
    manifest, module, defaults = plugin("cluster_topics")
    ctx = make_ctx({}, answers)
    res = module.run(ctx, units, list(prev), defaults | cfg)
    return res, records(res, manifest, units), ctx


def synth(inputs, answers=standin, **cfg):
    manifest, module, defaults = plugin("synthesize_topics")
    ctx = make_ctx({}, answers)
    res = module.run(ctx, inputs, [], defaults | cfg)
    return res, records(res, manifest, inputs), ctx


def valid(res):
    return all(not list(Draft202012Validator(SCHEMAS[d.type]).iter_errors(d.payload)) for d in res.outputs)


# ---- Cluster ----

def test_cluster_groups_each_unit_exactly_once_and_matches_gold():
    units = [fact(*c) for c in CORPUS]
    res, rels, ctx = cluster(units)
    members = [m for r in rels for m in r["payload"]["members"]]
    assert len(members) == len(set(members))  # 每個單元至多一群
    assert {r["payload"]["label"] for r in rels} == {"腔體漏率", "O-ring 更換", "晶圓良率"}  # 主題都來自擬主題的清單
    assert all(len(r["payload"]["members"]) >= 2 and [s["id"] for s in r["lineage"]["support"]] == r["payload"]["members"] for r in rels)
    assert "v_b/u-4f" not in members  # 沒有同伴的單元不成群
    score = bcubed(from_relations(rels), gold(units))
    assert score["precision"] == 1.0 and score["recall"] == 1.0, score
    assert valid(res) and all(d.payload["origin"] == "model" for d in res.outputs)
    assert all(c["temperature"] == 0 for c in ctx.calls)
    assert any(c.code == "model_calls" for c in res.checks)


def test_cluster_reads_pages_when_configured():
    units = [fact(*c) for c in CORPUS] + [fact(*c, unit="page") for c in CORPUS]
    _, rels, _ = cluster(units, unit="page")
    assert {m[-1] for r in rels for m in r["payload"]["members"]} == {"p"}


def test_cluster_retries_once_then_leaves_bad_units_ungrouped():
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

    def broken(prompt):  # 兩次都不合格：不歸群，記 warning
        if '"assign"' in prompt:
            return json_dump({"assign": [{"unit": "u1", "topic": "t9"}]})
        return standin(prompt)
    res, rels, _ = cluster(units, answers=broken)
    assert rels == [] and len([c for c in res.checks if c.code == "unit_not_grouped"]) == 4


def test_cluster_keeps_old_groups_and_only_asks_about_new_units():
    first = [fact(*c) for c in CORPUS]
    _, rels, _ = cluster(first)
    before = from_relations(rels)
    later = first + [fact(*c, at="2026-12-19T10:00:00+08:00") for c in LATER]
    res, rels2, ctx = cluster(later, prev=rels)
    after = from_relations(rels2)
    assert stability(before, after) == 1.0  # 舊的單元都留在原群
    asked = "\n".join(c["prompt"] for c in ctx.calls)
    assert all(u["payload"]["text"] not in asked for u in first if u["id"] in before)  # 沒有再問舊的成員
    assert "v_c/u-1f" in after and "v_c/u-2f" in after
    assert {r["payload"]["label"] for r in rels2} == {r["payload"]["label"] for r in rels}  # 名稱沒有變
    # 沒有新的單元：不呼叫 model，群原樣輸出（origin 改為 program）
    grouped_only = [u for u in later if u["id"] in after]  # 沒有成群的單元每次都再問（可能與新的單元成群）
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
    assert len(labels) == 3 and "晶圓 良率" in labels  # 正規化後相同：保留排序在前的寫法
    _, again, _ = cluster(units, answers=dup)
    assert [r["payload"] for r in again] == [r["payload"] for r in rels]


def test_cluster_batches_propose_and_merge_and_stays_within_prompt_limit():
    units = [fact(f"v_{i:02d}", 1, f"第 {i} 號機台的腔體漏率紀錄。" + "說明" * 20) for i in range(40)]
    res, rels, ctx = cluster(units, batch_chars=300, prompt_chars=4000)
    steps = [("propose" if "現有主題" in c["prompt"] and "主題提議" not in c["prompt"] else "merge" if "主題提議" in c["prompt"] else "assign")
             for c in ctx.calls]
    assert steps.count("propose") > 1 and steps.count("assign") > 1 and steps.count("merge") >= 1  # 擬主題、合併、歸類都分批
    assert max(len(c["prompt"]) for c in ctx.calls) <= 4000
    assert len(rels) == 1 and len(rels[0]["payload"]["members"]) == 40


def test_cluster_reports_topic_list_too_long_instead_of_sending():
    units = [fact(*c) for c in CORPUS]
    many = [{"id": f"r{i}", "type": "core/relation@1", "payload": {"origin": "model", "kind": "related", "label": f"既有主題 {i}",
                                                                       "note": "很長的說明" * 10, "members": ["x", "y"]}} for i in range(200)]
    res, rels, ctx = cluster(units, prev=many, prompt_chars=8000)
    assert max((len(c["prompt"]) for c in ctx.calls), default=0) <= 8000  # 沒有送出超長的提示
    assert any(c.code == "prompt_too_long" for c in res.checks) and rels == []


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
    assert "v_b/u-4f" in dropped and {r["id"] for r in rels} <= dropped  # 不屬於任何主題的單元、群本身都有交代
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
    assert not [d for d in res.dropped if d.input_id in {u["id"] for u in units} and d.input_id != "v_b/u-4f"]
    conv, files = okf_bundle(parts)
    assert okf.check(files) == [] and not conv["skipped"]
    page = files["topics/topic/腔體漏率.md"]
    assert "| review | none |" in page and "模型綜合，未經審核" in page  # 未經審核的標示到達主題頁
    assert page.count("出處：[^") == 1 + 2 + 1 + 1  # 點的欄位表、兩段依據、一筆重點、一筆摘要都帶來源註腳
    assert "v_a，第 1 頁" in page  # 依據的標題是出處


def test_evidence_stays_when_synthesize_fails():
    units, rels = grouped()
    _, parts = compose(units + rels)  # 沒有任何知識
    _, files = okf_bundle(parts)
    page = files["topics/topic/晶圓良率.md"]
    assert okf.check(files) == [] and "LT-24107" in page and "模型綜合" not in page


def test_chunks_do_not_take_knowledge():
    manifest, module, _ = plugin("compose_chunks")
    assert manifest["input_types"] == ["core/unit.*@0"]
