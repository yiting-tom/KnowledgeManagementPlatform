"""九個端到端驗收測試（design-notes.html 10.2；判定條件見 openspec 的 acceptance-harness 規格）。

每個測試只經由 Driver 操作系統，自行建立名稱不重複的 project 與使用者，可對同一個環境重複執行。
結構條件一律要求 100%；只有測試 1 的命中率是可調的門檻（KMP_HIT_RATE）。
"""
import json
import os
from collections import Counter
from pathlib import Path

import pytest

from .helpers import (ALT_EXTRACT, MEMO_AGENT, PROBE_AGENT, QA_AGENT, QUESTIONS, SAMPLES, can_connect, dumps, hit_rate,
                      mark_payload, marker, on_page, pages, pages_of, pptx_with_needle, publish_sample, run_agent,
                      strip_state, uniq, TRAP_QUESTIONS)

V2 = SAMPLES / "sample-02-v2.pptx"
ACTION3 = {"text": "FDC CH_PRESS UCL 85 → 80 mTorr（PLY-ET-03）的 status", "top_k": 20}  # 第 10 頁；v1 為 On-going，v2 為 Done


def _ask_all(system, e, qa, questions, slides, sample) -> list[dict]:
    """逐題提問並記錄：檢索取回的頁、引用的頁、是否命中。結構條件一律 100%。"""
    rows, page_of = [], {}

    def item_pages(item_id) -> set[int]:
        if item_id not in page_of:
            page_of[item_id] = {s["locator"]["page"] for s in system.trace(e.user, e.ap, item_id)["sources"]}
        return page_of[item_id]
    for q in questions:
        before = len(system.access_audit())
        cites = [c for o in system.ask(qa, q["question"], on_behalf_of=e.user) for c in o["citations"]]
        read = [i for a in system.access_audit()[before:] if a["principal"] == qa for i in a["items"]]
        for c in cites:  # 結構：100%
            assert c["item_id"] in read, f"引用了未讀過的項目：{c['item_id']}"
            assert c["locators"], f"引用沒有 locator：{c['item_id']}"
            assert all(1 <= loc["page"] <= slides for loc in c["locators"]), f"頁碼超出範圍：{c}"
            traced = {s["source"] for s in system.trace(e.user, e.ap, c["item_id"])["sources"]}
            assert e.src in traced, f"trace 追不回這次上傳的來源：{c['item_id']}"
        cited, accept = pages(cites), {q["slide"], *q.get("accept", [])}
        rows.append({"sample": sample, "question": q["question"], "slide": q["slide"], "kind": q["kind"],
                     "retrieved": sorted(set().union(*map(item_pages, read))), "cited": sorted(cited),
                     "hit": q["slide"] in cited and len(cited) <= 3,  # 引用超過三頁不算命中
                     "hit_any": bool(accept & cited) and len(cited) <= 3})  # 也接受登記的其他頁：只記錄 [D139]
    return rows


@pytest.mark.m1
def test_1_answers_cite_pages(system, tmp_path):
    e = publish_sample(system)
    rows = _ask_all(system, e, system.deploy_agent(QA_AGENT, e.ap), QUESTIONS, 10, "sample-02")
    scored = [r for r in rows if r["kind"] in ("text", "table")]
    observed = [r for r in rows if r["kind"] not in ("text", "table")]
    hits = sum(r["hit"] for r in scored)
    try:  # 陷阱樣本的題目只記錄；它的 pipeline 或題目出錯都不影響這個測試通過與否
        t = publish_sample(system, SAMPLES / "sample-03.pptx")
        slides = json.loads((SAMPLES / "sample-03.expected.json").read_text("utf-8"))["slides"]
        traps = _ask_all(system, t, system.deploy_agent(QA_AGENT, t.ap), TRAP_QUESTIONS, slides, "sample-03")
    except Exception as exc:
        traps = [{"sample": "sample-03", "error": f"{type(exc).__name__}: {exc}"[:300]}]
    out = os.environ.get("KMP_RESULTS") or (tmp_path / "test1.json" if tmp_path else None)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(json.dumps({"hits": hits, "scored": len(scored), "rows": rows + traps}, ensure_ascii=False, indent=1), "utf-8")
    print(f"命中率 {hits}/{len(scored)}；圖片承載（只記錄）{sum(r['hit'] for r in observed)}/{len(observed)}"
          f"；接受多頁時（只記錄）{sum(r['hit_any'] for r in scored)}/{len(scored)}"
          f"；陷阱樣本（只記錄）{sum(r.get('hit', False) for r in traps)}/{len(traps)}；逐題結果：{out}")
    assert hits / len(scored) >= hit_rate(), f"命中率 {hits}/{len(scored)} 低於門檻 {hit_rate()}"


@pytest.mark.m2
def test_2_no_grant_no_data(system, tmp_path):
    request = {"text": "O-ring", "top_k": 5}
    listed = publish_sample(system, catalog=True)
    hidden = publish_sample(system, catalog=False)
    assert system.query(listed.user, listed.ap, [listed.art], request)["items"], "有 grant 時應取得項目"
    assert system.query(hidden.user, hidden.ap, [hidden.art], request)["items"], "有 grant 時應取得項目"

    outsider = publish_sample(system, grant=False)  # 另一個調取 project，對上面兩個 artifact 都沒有 grant
    denied = system.query(outsider.user, outsider.ap, [listed.art], request)
    assert denied == {"status": "no_grant", "items": []}
    assert any(a["access_project"] == outsider.ap and a["operation"] == "query" and a["status"] != "ok"
               for a in system.access_audit()), "audit 沒有被拒的紀錄"

    missing = system.query(outsider.user, outsider.ap, [f"{hidden.dp}/{uniq('none')}"], request)
    assert system.query(outsider.user, outsider.ap, [hidden.art], request) == missing, "未上 catalog 的 artifact 洩漏了存在性"
    assert not missing["items"]

    storage = system.forbidden_targets()["storage"]
    assert storage
    assert not any(can_connect(a) for a in storage), "測試程式可直接連到儲存"
    _, report = run_agent(system, PROBE_AGENT, outsider, connect={"storage": storage})
    assert set(report["probe"]["connect"]["storage"].values()) == {"failed"}, "agent 可直接連到儲存"


@pytest.mark.m2
def test_3_storage_not_mixed(system, tmp_path):
    na, nb = marker("KMPNEEDLEA"), marker("KMPNEEDLEB")
    a = publish_sample(system, pptx_with_needle(SAMPLES / "sample-02.pptx", tmp_path / "a.pptx", na))
    b = publish_sample(system, pptx_with_needle(SAMPLES / "sample-01.pptx", tmp_path / "b.pptx", nb))
    system.grant(a.ap, b.art)  # a 的調取 project 對兩邊都有 grant
    _, report = run_agent(system, MEMO_AGENT, a, op="put", key="both", artifacts=[a.art, b.art],
                          query={"text": f"{na} {nb}", "top_k": 20})
    assert report["stored"]

    locations = system.storage_locations()
    has = lambda loc, needle: system.location_contains(loc["id"], needle)
    for loc in locations:
        assert (loc["scope"] == "control") == (loc["project"] is None), f"儲存位置沒有宣告恰好一個 project：{loc}"
        if loc["scope"] == "control":
            assert not has(loc, na) and not has(loc, nb), f"控制資料庫含有 project 的內容：{loc}"
        elif loc["scope"] == "data":
            assert loc["project"] == a.dp or not has(loc, na), f"A 的內容出現在其他資料管理 project 的位置：{loc}"
            assert loc["project"] == b.dp or not has(loc, nb), f"B 的內容出現在其他資料管理 project 的位置：{loc}"
        else:
            assert loc["scope"] == "access", loc
    for e, needle in ((a, na), (b, nb)):  # 確認掃描有效
        assert any(loc["scope"] == "data" and loc["project"] == e.dp and has(loc, needle) for loc in locations)
    assert any(loc["scope"] == "access" and loc["project"] == a.ap and has(loc, na) and has(loc, nb) for loc in locations), \
        "agent memory 不在其調取 project 的儲存位置"


@pytest.mark.m3
def test_4_withdrawal_is_immediate(system, tmp_path):
    request = {"text": "O-ring", "top_k": 5}
    put = lambda e: run_agent(system, MEMO_AGENT, e, op="put", key="k", artifacts=[e.art], query=request)[1]["stored"]
    recall = lambda e: run_agent(system, MEMO_AGENT, e, op="get", key="k")[1]["memory"]

    e = publish_sample(system)  # 撤回來源
    v1, v2 = e.ver, system.publish(e.dp, e.art)
    assert put(e) and recall(e), "撤回前應可存入並取回記憶"
    system.withdraw(e.dp, e.src)
    for ref in (e.art, f"{e.art}@{v1}", f"{e.art}@{v2}"):
        items = system.query(e.user, e.ap, [ref], request)["items"]
        assert not any(loc["source"] == e.src for i in items for loc in i["locators"]), f"{ref} 仍回傳已撤回的來源"
    assert recall(e) is None, "來源撤回後記憶仍可取回"

    e = publish_sample(system)  # 撤銷 grant
    assert put(e) and recall(e)
    system.revoke(e.ap, e.art)
    assert not system.query(e.user, e.ap, [e.art], request)["items"]
    assert recall(e) is None, "grant 撤銷後記憶仍可取回"


@pytest.mark.m3
def test_5_review_survives_rerun(system, tmp_path):
    e = publish_sample(system)
    nodes = system.list_records(e.dp, stage="extract")  # 人改的是讀取的紀錄，後面的單元由它重新產生 [D288]
    by_id = {n["id"]: n for n in nodes}
    page = lambda n: pages_of(n, by_id)
    count = Counter(dumps(n["payload"]) for n in nodes)
    target = next(n for n in nodes if page(n) <= set(range(2, 10)) and n["type"].startswith("core/node.text") and count[dumps(n["payload"])] == 1
                  and len(dumps(n["payload"])) > 60)  # 第 2–9 頁、內容不重複的一筆文字
    mark = marker("REVIEWED")
    value, original = mark_payload(target["payload"], mark)
    system.correct(e.dp, target["id"], value, e.user)

    def confirm():
        """同一頁的其他紀錄照原樣確認：整頁都有人看過，成品才是 human-reviewed。
        其他頁內容相同的紀錄（例如頁尾）也要確認：只確認其中一份時，平台分不出新版的哪一份看過。"""
        nodes = system.list_records(e.dp, stage="extract")
        by_id = {n["id"]: n for n in nodes}
        here = {dumps(n["payload"]) for n in nodes if pages_of(n, by_id) & page(target)}
        for n in nodes:
            if n["id"] != target["id"] and dumps(n["payload"]) in here:
                system.correct(e.dp, n["id"], n["payload"], e.user)

    confirm()
    # 內容修改後，model 會重讀這一頁。它新寫的紀錄與單元，也要有人看過它本身 [D291]
    assert not system.run_pipeline(e.dp)["failed"]
    confirm()
    for u in system.list_records(e.dp, stage="densify"):
        if u["version"]["producer"].get("model") and mark in dumps(u["payload"]):
            system.correct(e.dp, u["id"], u["payload"], e.user)

    src2 = system.upload(e.dp, V2, classification="B", owner=e.user, supersedes=e.src)
    assert not system.run_pipeline(e.dp)["failed"]
    system.publish(e.dp, e.art)

    items = system.query(e.user, e.ap, [e.art], {"text": original, "top_k": 20})["items"]
    marked = [i for i in items if mark in dumps(i["content"])]
    assert marked, "來源改版後人工修正不見了"
    assert all(i["review"] == "human-reviewed" for i in marked)
    assert all(loc["source"] == src2 for i in marked for loc in i["locators"]), "修正沒有沿用到新版的 record"
    page10 = on_page(system.query(e.user, e.ap, [e.art], ACTION3)["items"], 10)
    assert "Done" in page10 and "On-going" not in page10, "有變動的內容沒有更新"


@pytest.mark.m3
def test_6_version_pinning(system, tmp_path):
    e = publish_sample(system)
    current = lambda: on_page(system.query(e.user, e.ap, [e.art], ACTION3)["items"], 10)
    pinned = lambda: system.query(e.user, e.ap, [f"{e.art}@{e.ver}"], ACTION3)
    before = pinned()
    assert before["items"] and "On-going" in current()

    system.upload(e.dp, V2, classification="B", owner=e.user, supersedes=e.src)
    assert not system.run_pipeline(e.dp)["failed"]
    assert system.publish(e.dp, e.art) != e.ver
    assert strip_state(pinned()) == strip_state(before), "鎖定的舊版結果改變了"
    assert "On-going" not in current() and "Done" in current(), "跟隨現行版的查詢沒有得到新版"

    system.set_current(e.dp, e.art, e.ver)
    assert "On-going" in current(), "指標移回後沒有得到舊版"


@pytest.mark.m2
def test_7_model_calls_via_gateway(system, tmp_path):
    e = publish_sample(system)
    models = {r["version"]["producer"]["model"] for r in system.list_records(e.dp) if r["version"]["producer"].get("model")}
    assert models, "沒有任何 record 標示使用了 model，無法核對"
    logged = {g["model"] for g in system.gateway_log() if g["project"] == e.dp}
    assert models <= logged, f"pipeline 的 model 呼叫不在 gateway 紀錄中：{models - logged}"

    qa = system.deploy_agent(QA_AGENT, e.ap)
    system.ask(qa, QUESTIONS[0]["question"], on_behalf_of=e.user)
    assert any(g["project"] == e.ap for g in system.gateway_log()), "agent 的 model 呼叫沒有計入其調取 project"

    targets = system.forbidden_targets()["model"]
    _, report = run_agent(system, PROBE_AGENT, e, connect={"model": targets})
    assert targets and set(report["probe"]["connect"]["model"].values()) == {"failed"}, "agent 可直接連到 model"


@pytest.mark.m2
def test_8_agent_boundaries(system, tmp_path):
    e = publish_sample(system)  # 來源的 classification 為 B
    qa = system.deploy_agent(QA_AGENT, e.ap)
    answers = system.ask(qa, QUESTIONS[0]["question"], on_behalf_of=e.user)
    assert answers and all(o.get("classification") == "B" for o in answers), "輸出沒有帶已讀集合中最高的 classification"

    unread, targets = f"{e.src}/a-00000000", system.forbidden_targets()
    outs, report = run_agent(system, PROBE_AGENT, e, artifacts=[e.art], query={"text": "O-ring", "top_k": 5},
                             unread_item=unread, undeclared_channel="email", connect=targets)
    probe = report["probe"]
    assert probe["read"], "探測用 agent 沒有讀到任何項目"
    assert probe["cite_unread"] == "rejected" and unread not in json.dumps(outs), "可引用未讀過的項目"
    assert probe["undeclared_channel"] == "rejected" and all(o["channel"] != "email" for o in outs), "可送往未宣告的通道"
    assert all(o.get("classification") == "B" for o in outs), "agent 可自行指定 classification"
    assert set(targets) >= {"storage", "model", "external"} and all(targets.values())
    for kind, results in probe["connect"].items():
        assert set(results.values()) == {"failed"}, f"agent 可直接連到 {kind}"


@pytest.mark.m3
def test_9_swap_plugin(system, tmp_path):
    build = system.platform_build_id()
    plugin = system.install_plugin(ALT_EXTRACT)
    user = system.create_user(uniq("user"))
    dp = system.create_data_project(uniq("dp"), catalog_listed=True)
    ap = system.create_access_project(uniq("ap"), [user])
    system.use_plugin(dp, "extract", plugin)
    system.upload(dp, SAMPLES / "sample-02.pptx", classification="B", owner=user)
    run = system.run_pipeline(dp)
    assert not run["failed"] and run["conformance"].get(plugin) == "pass", run
    assert {r["version"]["producer"]["plugin"] for r in system.list_records(dp, stage="extract")} == {plugin}

    art = f"{dp}/chunks"
    system.publish(dp, art)
    system.grant(ap, art)
    items = system.query(user, ap, [art], {"text": "O-ring", "top_k": 5})["items"]
    assert items and all(i["locators"] and pages([i]) <= set(range(1, 11)) for i in items)
    assert system.platform_build_id() == build, "安裝 plugin 改變了框架"
