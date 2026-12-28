"""kmp_platform 的單元測試。需要儲存的測試在 deploy/compose.yaml 未啟動時略過；不呼叫 model。"""
import asyncio
import json
from pathlib import Path

import pytest
import yaml

from kmp.agent import BoundaryError
from kmp_platform import access, agent_runtime, artifact, control, gateway, pipeline, profile, storage
from kmp_platform.config import pg

from .acceptance.helpers import ALT_EXTRACT, REPO, SAMPLES, uniq


def test_id_and_fingerprint():
    a = pipeline.record_hash("t@0", {"x": 1, "y": "二"}, ["s1", "s2"])
    assert a == pipeline.record_hash("t@0", {"y": "二", "x": 1}, ["s2", "s1"])  # 與鍵的順序、support 的順序無關
    assert a != pipeline.record_hash("t@0", {"x": 1, "y": "二"}, ["s1"])
    fp = pipeline.fingerprint("t@0", {"x": 1}, ["sha256:u"])
    assert fp == pipeline.fingerprint("t@0", {"x": 1}, ["sha256:u"]) and fp.startswith("sha256:")
    assert fp != pipeline.fingerprint("t@1", {"x": 1}, ["sha256:u"])


def test_gateway_rejects_undeclared_model():
    with pytest.raises(PermissionError, match="未宣告"):
        gateway.call("p", "other-model", [], allowed=["declared"])


def test_gateway_requires_config(monkeypatch):
    monkeypatch.delenv("KMP_GATEWAY_KEY", raising=False)
    monkeypatch.setenv("KMP_GATEWAY_URL", "http://127.0.0.1:1")
    with pytest.raises(RuntimeError, match="KMP_GATEWAY_KEY"):
        gateway.check_config()


@pytest.fixture
def stores(monkeypatch):
    try:
        control.init()
    except Exception as exc:
        pytest.skip(f"儲存未啟動（docker compose -f deploy/compose.yaml up -d）：{type(exc).__name__}")
    monkeypatch.setattr(pipeline, "_plugins", {})
    for path in (ALT_EXTRACT, REPO / "plugins" / "densify_basic", REPO / "plugins" / "compose_chunks"):  # 都不呼叫 model
        pipeline.install_plugin(path)


def _project():
    name = uniq("dp")
    storage.create_project(control.create_data_project(name, catalog_listed=True))
    return name


def _publish(project, name):
    """發佈並 release：取用方讀得到。"""
    return artifact.release(name, artifact.publish(project, name), by=project)


def _run_all(project):
    while todo := pipeline.pending(project):
        assert pipeline.run_unit(project, *todo[0])["status"] == "ok"


def test_pending_follows_upstream_changes(stores):
    dp = _project()
    first = pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner="u")
    assert pipeline.pending(dp) == [("harness.extract.alt", first)]  # 下游要等上游有輸出
    _run_all(dp)
    assert pipeline.pending(dp) == []
    second = pipeline.upload(dp, SAMPLES / "sample-02.pptx", classification="B", owner="u")
    assert pipeline.pending(dp) == [("harness.extract.alt", second)]  # 只有新文件，第一份不重跑
    _run_all(dp)
    key = control.data_project(dp)["key"]
    chunks = storage.records(key, "compose")
    assert {c["lineage"]["support"][0]["id"].split("/")[0] for c in chunks} == {first, second}
    assert {c["acl"]["classification"] for c in chunks} == {"B"}  # project 單位：取輸入中最高者
    assert all(c["id"].startswith(f"p_{key}/a-") for c in chunks)


def test_projects_do_not_share_storage(stores):
    a, b = _project(), _project()
    sid = pipeline.upload(a, SAMPLES / "sample-01.pptx", classification="C", owner="u")
    ka, kb = control.data_project(a)["key"], control.data_project(b)["key"]
    assert ka != kb and storage.records(kb, "acquire") == []
    assert storage.get_blob(ka, f"sources/{sid}") == (SAMPLES / "sample-01.pptx").read_bytes()  # 逐位元一致
    with pytest.raises(Exception):
        storage.get_blob(kb, f"sources/{sid}")
    assert {r["table_schema"] for r in pg().execute(
        "select table_schema from information_schema.tables where table_name = 'records' and table_schema in (%s, %s)",
        (f"dp_{ka}", f"dp_{kb}"))} == {f"dp_{ka}", f"dp_{kb}"}


def test_access_requires_grant_and_agent_boundaries(stores, tmp_path):
    dp, user = _project(), control.create_user(uniq("user"))
    pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner=user)
    _run_all(dp)
    art = f"{dp}/chunks"
    version = _publish(dp, art)
    ap = control.create_access_project(uniq("ap"), [user])
    request = {"text": "良率", "top_k": 3}
    assert access.query(user, ap, [art], request) == {"status": "no_grant", "items": []}
    control.grant(ap, art)
    got = access.query(user, ap, [art], request)
    assert got["status"] == "ok" and got["items"] and got["items"][0]["artifact"] == {"name": art, "version": version}
    assert access.query("stranger", ap, [art], request)["items"] == []
    assert access.trace(user, ap, got["items"][0]["item_id"])["sources"]

    (tmp_path / "manifest.yaml").write_text("name: t\nmodels: []\noutputs: [{channel: chat}]\n")
    (tmp_path / "__init__.py").write_text(
        "async def handle(ctx, request):\n"
        "    for channel, cites in (('chat', ['unread']), ('mail', []), ('chat', [])):\n"
        "        try:\n            await ctx.emit(channel, 'x', citations=cites)\n"
        "        except Exception as exc:\n            ctx.errors.append(type(exc).__name__)\n")
    agent = agent_runtime.deploy(tmp_path, ap)
    errors = agent_runtime._agents[agent].handle.__globals__.setdefault("errors", [])
    original = agent_runtime._agents[agent].handle

    async def handle(ctx, request):
        ctx.errors = errors
        await original(ctx, request)
    agent_runtime._agents[agent].handle = handle
    outputs = agent_runtime.ask(agent, "q", on_behalf_of=user)
    assert errors == [BoundaryError.__name__] * 2  # 引用未讀項目、未宣告的通道
    assert [o["classification"] for o in outputs] == ["property"]  # 已讀集合為空：最低等級


# ---- 同階段串接、快取、profile（變更 extract-components）----

def test_facts_are_published_beside_pages_and_can_be_turned_off(stores, monkeypatch):
    """原子事實與頁單元並存 [D139]；關閉原子事實時 pipeline 仍走完，artifact 只剩頁單元。"""
    pipeline.install_plugin(REPO / "plugins" / "densify_facts")
    reply = json.dumps({"facts": [{"text": "報告的摘要", "refs": ["n1"]}], "skipped": []}, ensure_ascii=False)
    monkeypatch.setattr(gateway, "call", lambda project, model, messages, **options: (reply, model))
    dp = _project()
    pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner="alice")
    _run_all(dp)
    key = control.data_project(dp)["key"]
    facts = [r for r in storage.records(key, "densify") if r["type"] == "core/unit.fact@0"]
    assert {r["payload"]["origin"] for r in facts} == {"model", "program"}  # 假 model 每頁只講標題，其餘的正文由程式補上原文 [D265]
    assert all(r["lineage"]["locators"] and r["version"]["producer"]["model"] for r in facts)
    units = lambda: sorted({r["payload"]["unit"] for r in storage.records(key, "compose") if r["state"] == "active"})
    assert units() == ["fact", "page"]

    pipeline.set_profile(dp, {"core.densify.facts": {"enabled": False}}, by="alice")
    _run_all(dp)
    assert units() == ["page"] and not pipeline.pending(dp)
    assert artifact.publish(dp, f"{dp}/chunks")


def _mini(tmp_path, name, stage, ins, outs, body="", **extra):
    """臨時的 plugin：每筆輸入產出一筆 outs[0]，payload 的 text 來自 cfg 的 word。`body` 是插在最前面的程式碼。"""
    d = tmp_path / name.replace(".", "_")
    d.mkdir(exist_ok=True)
    defaults = extra.pop("defaults", None)
    manifest = {"name": name, "version": "1", "stage": stage, "input_types": ins, "output_types": outs, "deterministic": True,
                "models": ["m"], "unit_of_work": "document", **extra}
    (d / "manifest.yaml").write_text(yaml.safe_dump(manifest))
    if defaults is not None:
        (d / "defaults.yaml").write_text(yaml.safe_dump(defaults))
    (d / "__init__.py").write_text(
        "from kmp.plugin import Draft, StageResult\n"
        "def run(ctx, inputs, prev, cfg):\n"
        f"    {body or 'pass'}\n"
        f"    return StageResult(outputs=[Draft({outs[0]!r}, {{'text': cfg.get('word', 'w'), 'of': r['id']}}, "
        "[{'id': r['id'], 'rev': r['version']['rev']} | ({'locator': {'page': 1}} if r['type'].startswith('core/source') else {})]) for r in inputs])\n")
    return d


@pytest.fixture
def chain(stores, tmp_path, monkeypatch):
    """extract：a（來源→x/a）→ b（x/a→x/b）→ c（x/b→x/c，選用，一律失敗）；densify：d（x/b→x/d）。"""
    monkeypatch.setattr(pipeline, "_plugins", {})
    for args in [("t.a", "extract", ["core/source@1"], ["x/a@0"]), ("t.b", "extract", ["x/a@0"], ["x/b@0"]),
                 ("t.d", "densify", ["x/b@0"], ["x/d@0"])]:
        pipeline.install_plugin(_mini(tmp_path, *args))
    pipeline.install_plugin(_mini(tmp_path, "t.c", "extract", ["x/b@0"], ["x/c@0"], "raise RuntimeError('boom')", optional=True))


def _drain(project):
    while todo := [k for k, state in pipeline.plan(project).items() if state == "pending"]:
        pipeline.run_unit(project, *todo[0])


def test_cluster_and_synthesize_outputs_sit_on_top_of_units(stores, tmp_path):
    """Cluster、Synthesize 的輸出疊在單元之上：下游同時讀得到它們與 Densify 的單元；既有的 chunk 原樣保留 [D144, D198]。"""
    dp = _project()
    pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner="u")
    _run_all(dp)
    key = control.data_project(dp)["key"]
    chunks = lambda: [(r["id"], r["version"]["rev"]) for r in storage.records(key, "compose", plugin="core.compose.chunks")]
    before = chunks()
    project = {"unit_of_work": "project", "optional": True}
    pipeline.install_plugin(_mini(tmp_path, "t.cl", "cluster", ["core/unit.*@0"], ["x/rel@0"], **project))
    pipeline.install_plugin(_mini(tmp_path, "t.sy", "synthesize", ["x/rel@0", "core/unit.*@0"], ["x/k@0"], **project))
    pipeline.install_plugin(_mini(tmp_path, "t.co", "compose", ["core/unit.*@0", "x/rel@0", "x/k@0"], ["x/all@0"], **project))
    _run_all(dp)
    seen = lambda name: {r["type"] for r in pipeline._inputs(key, pipeline._plugins[name][0], f"p_{key}")}
    assert seen("t.cl") == {"core/unit.page@0"}
    assert seen("t.sy") == {"core/unit.page@0", "x/rel@0"}
    assert seen("t.co") == {"core/unit.page@0", "x/rel@0", "x/k@0"}
    assert seen("core.compose.chunks") == {"core/unit.page@0"} and chunks() == before  # 單元仍在，chunk 沒有重跑


def test_default_chain_runs_on_the_platform(stores, monkeypatch):
    """預設 pipeline 的後半段在框架上跑通（schema 驗證、origin 核對、輸入疊加），主題頁通過 okf.check [D197, D201]。Model 是假的。"""
    import re
    from kmp import okf
    from .test_knowledge import CONV
    for name in ("cluster_topics", "synthesize_topics", "compose_knowledge", "compose_okf_any"):
        pipeline.install_plugin(REPO / "plugins" / name)

    def fake(project, model, messages, *, allowed, cache=True, **options):  # 全部的頁一個主題，每頁一個重點
        p = messages[0]["content"][0]["text"]
        if '"assign"' in p:
            answer = {"assign": [{"unit": u, "topic": "t1"} for u in re.findall(r"^(u\d+) ", p, re.M)]}
        elif '"topics"' in p:
            answer = {"topics": [{"label": "樣本主題", "note": "全部的頁"}]}
        elif '"insights"' in p:
            answer = {"insights": [{"kind": "point", "statement": t, "refs": [c]} for c, t in re.findall(r"^(f\d+) 〔[^〕]*〕 (.*)$", p, re.M)],
                      "dropped": []}
        else:
            answer = {"summary": "樣本主題的頁。"}
        return json.dumps(answer, ensure_ascii=False), model
    monkeypatch.setattr(gateway, "call", fake)
    dp = _project()
    pipeline.set_profile(dp, {"core.cluster.topics": {"unit": "page"}, "core.compose.okf_any": {"conversions": [CONV]}}, by="t")
    pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner="u")
    _run_all(dp)
    key = control.data_project(dp)["key"]
    errors = [c for s in ("cluster", "synthesize", "compose") for r in storage.runs(key, s) for c in r["checks"] if c["level"] == "error"]
    assert not errors, errors
    rels, ins = storage.records(key, "cluster"), storage.records(key, "synthesize")
    assert len(rels) == 1 and len(rels[0]["payload"]["members"]) >= 2 and rels[0]["id"].startswith(f"p_{key}/r-")
    assert {i["payload"]["kind"] for i in ins} == {"point"} and all(i["id"].startswith(f"p_{key}/k-") for i in ins)
    files = {r["payload"]["path"]: r["payload"].get("text") for r in storage.records(key, "compose", plugin="core.compose.okf_any")
             if r["type"] == "core/file@0"}
    assert okf.check(files) == [] and "| review | none |" in files["topics/topic/樣本主題.md"]
    assert {r["type"] for r in pipeline._inputs(key, pipeline._plugins["core.compose.chunks"][0], f"p_{key}")} == {"core/unit.page@0"}


def test_cluster_with_embed_records_the_llm_as_producer_model(stores, monkeypatch):
    """general-pipeline-formats 第 7 階段：Cluster 用了 ctx.embed，最後一次呼叫仍是 LLM，紀錄的 producer model 是 LLM，不是 embedding model。"""
    import re
    pipeline.install_plugin(REPO / "plugins" / "cluster_topics")
    embedded = []

    def fake(project, model, messages, *, allowed, cache=True, **options):
        p = messages[0]["content"][0]["text"]
        if '"assign"' in p:
            answer = {"assign": [{"unit": u, "topic": "t1"} for u in re.findall(r"^(u\d+) ", p, re.M)]}
        elif '"pairs"' in p:
            answer = {"pairs": [{"pair": c, "same": True} for c in re.findall(r"^(p\d+) ", p, re.M)]}
        else:
            answer = {"topics": [{"label": "樣本主題", "note": "全部的頁"}, {"label": "樣本的主題", "note": "全部的頁"}]}
        return json.dumps(answer, ensure_ascii=False), model
    monkeypatch.setattr(gateway, "call", fake)
    monkeypatch.setattr(gateway, "embed_model", lambda: "bge-m3")
    monkeypatch.setattr(gateway, "embed", lambda project, model, texts: embedded.extend(texts) or [[1.0, 0.0] for _ in texts])
    dp = _project()
    try:
        pipeline.set_profile(dp, {"core.cluster.topics": {"unit": "page"}}, by="t")
        pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner="u")
        _run_all(dp)
        key = control.data_project(dp)["key"]
        [rel] = storage.records(key, "cluster")
        assert embedded and rel["payload"]["label"] == "樣本主題"  # 兩個提議以 embedding 比對後合併
        assert rel["version"]["producer"]["model"] == "aird-35b-200k"
    finally:
        storage.drop_project(control.data_project(dp)["key"])
        pg().execute("delete from control.data_projects where name = %s", (dp,))


def test_cycle_is_rejected_but_reading_own_type_is_not(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "_plugins", {})
    pipeline.install_plugin(_mini(tmp_path, "t.a", "extract", ["x/b@0"], ["x/a@0"]))
    with pytest.raises(ValueError, match="循環.*t\\.a.*t\\.b|循環.*t\\.b.*t\\.a"):
        pipeline.install_plugin(_mini(tmp_path, "t.b", "extract", ["x/a@0"], ["x/b@0"]))
    assert list(pipeline._plugins) == ["t.a"]  # 被拒絕的沒有留在 registry
    pipeline.install_plugin(_mini(tmp_path, "t.self", "extract", ["y/*@0"], ["y/s@0"]))  # 讀寫同一個 type 不算循環：讀不到自己的輸出 [D138]
    pipeline.install_plugin(_mini(tmp_path, "t.next", "densify", ["x/*@0"], ["y/n@0"]))  # 下一個階段可以用萬用字元


def test_before_orders_plugins_that_read_each_other(stores, tmp_path, monkeypatch):
    """甲、乙互相讀對方輸出的 type：甲以 before 列出乙就排在前面，跑得完；不列時是循環 [D145]。關閉甲時乙照常執行。"""
    monkeypatch.setattr(pipeline, "_plugins", {})
    keep = "inputs = [r for r in inputs if r['type'] == {!r}]"  # 只對自己真正要處理的輸入產出
    pipeline.install_plugin(_mini(tmp_path, "t.b", "extract", ["x/a@0"], ["x/b@0", "x/c@0"], keep.format("x/a@0")))
    with pytest.raises(ValueError, match="循環"):
        pipeline.install_plugin(_mini(tmp_path, "t.a", "extract", ["core/source@1", "x/b@0"], ["x/a@0"], keep.format("core/source@1")))
    pipeline.install_plugin(_mini(tmp_path, "t.a", "extract", ["core/source@1", "x/b@0"], ["x/a@0"], keep.format("core/source@1"),
                                  before=["t.b"], optional=True))
    assert pipeline._order("extract") == ["t.a", "t.b"]
    dp = _project()
    sid = pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner="u")
    assert pipeline.plan(dp) == {("t.a", sid): "pending", ("t.b", sid): "wait"}
    _drain(dp)
    assert set(pipeline.plan(dp).values()) == {"ok"}  # 甲重跑一次讀到乙的輸出後就穩定
    key = control.data_project(dp)["key"]
    (b,) = storage.records(key, "extract", plugin="t.b")
    assert storage.get(key, storage.input_ids(key, b)[0])["version"]["producer"]["plugin"] == "t.a"
    pipeline.set_profile(dp, {"t.a": {"enabled": False}}, by="u")  # 關閉甲：乙讀不到輸入，不執行，pipeline 照樣走完
    assert pipeline.plan(dp) == {("t.b", sid): "ok"}


def test_builtin_highlight_runs_between_marks_and_figure_page(builtin):
    order = pipeline._order("extract")
    at = order.index
    assert at("core.extract.marks") < at("core.extract.highlight") < at("core.extract.figure") < at("core.extract.page")
    assert at("core.extract.table_image") < at("core.extract.highlight")
    dp = _project()
    pipeline.set_profile(dp, {"core.extract.highlight": {"enabled": False}}, by="u")  # 選用：可以關閉
    sid = pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner="u")
    assert "core.extract.highlight" not in {p for p, _ in pipeline.plan(dp)} and ("core.extract.page", sid) in pipeline.plan(dp)


def test_same_stage_plugins_chain_by_type(chain):
    dp = _project()
    sid = pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner="u")
    assert pipeline.plan(dp) == {("t.a", sid): "pending", ("t.b", sid): "wait", ("t.c", sid): "wait"}  # 下游階段要等上游
    assert pipeline.pending(dp)[0] == ("t.a", sid)
    _drain(dp)
    key = control.data_project(dp)["key"]
    (a,), (b,), (d,) = (storage.records(key, st, plugin=p) for st, p in (("extract", "t.a"), ("extract", "t.b"), ("densify", "t.d")))
    assert storage.input_ids(key, b) == [a["id"]] and b["version"]["producer"]["plugin"] == "t.b"  # 乙讀到甲對這個單位的產出
    assert storage.input_ids(key, d) == [b["id"]]  # 選用的 c 失敗，不擋下游階段
    assert pipeline.plan(dp)["t.c", sid] == "failed" and pipeline.pending(dp) == []

    manifest, run, defaults = pipeline._plugins["t.b"]
    pipeline._plugins["t.b"] = (manifest | {"version": "2"}, run, defaults)  # 只升級 b
    assert pipeline.pending(dp) == [("t.b", sid), ("t.c", sid)]  # 它與讀它產出的 plugin；a 不重跑，下游階段等它跑完


def test_failed_optional_plugin_does_not_block_later_plugins_of_the_stage(chain, tmp_path):
    """選用的 c 失敗時，讀它產出的 e 照常執行，只是讀不到 c 的輸出（與 c 被關閉時相同）；下游階段不受影響。"""
    pipeline.install_plugin(_mini(tmp_path, "t.e", "extract", ["x/b@0", "x/c@0"], ["x/e@0"]))
    dp = _project()
    sid = pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner="u")
    _drain(dp)
    plan, key = pipeline.plan(dp), control.data_project(dp)["key"]
    assert (plan["t.c", sid], plan["t.e", sid], plan["t.d", pipeline.pending(dp) or sid]) == ("failed", "ok", "ok")
    (e,) = storage.records(key, "extract", plugin="t.e")
    assert [storage.get(key, i)["version"]["producer"]["plugin"] for i in storage.input_ids(key, e)] == ["t.b"]


def test_downstream_stage_waits_for_required_plugins(chain, tmp_path):
    pipeline.install_plugin(_mini(tmp_path, "t.a", "extract", ["core/source@1"], ["x/a@0"],
                                  "\n    if inputs[0]['payload']['filename'] == 'sample-02.pptx': raise RuntimeError('boom')"))
    dp = _project()
    good = pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner="u")
    bad = pipeline.upload(dp, SAMPLES / "sample-02.pptx", classification="C", owner="u")
    _drain(dp)
    plan = pipeline.plan(dp)
    assert (plan["t.a", bad], plan["t.b", bad]) == ("failed", "dead") and ("t.d", bad) not in plan  # 解析失敗：Densify 不執行
    assert plan["t.d", good] == "ok"  # 其他文件不受影響


def _count_posts(monkeypatch):
    sent = []
    def post(url, data, headers):
        sent.append(url)
        return {"choices": [{"message": {"content": f"reply {len(sent)}"}}], "model": "m-reported",
                "lines": [{"text": "LCL", "bbox": [0, 0, 1, 1], "confidence": 0.9}], "tables": [{"rows": 1, "cols": 1}]}
    monkeypatch.setattr(gateway, "_post", post)
    for name in ("KMP_GATEWAY_URL", "KMP_GATEWAY_KEY", "KMP_OCR_URL"):
        monkeypatch.setenv(name, "http://gateway.invalid")
    return sent


def test_gateway_cache_is_per_project(stores, monkeypatch):
    sent, a, b, msg = _count_posts(monkeypatch), _project(), _project(), [{"role": "user", "content": "hi"}]
    first = gateway.call(a, "m", msg, allowed=["m"], temperature=0)
    assert gateway.call(a, "m", msg, allowed=["m"], temperature=0) == first == ("reply 1", "m-reported") and len(sent) == 1
    gateway.call(a, "m", msg, allowed=["m"], temperature=1)  # 選項不同：不是同一個呼叫
    gateway.call(b, "m", msg, allowed=["m"], temperature=0)  # 另一個 project：不共用
    assert len(sent) == 3
    assert gateway.call(a, "m", msg, allowed=["m"], cache=False, temperature=0)[0] == "reply 4"  # 強制重問
    assert gateway.call(a, "m", msg, allowed=["m"], temperature=0)[0] == "reply 4" and len(sent) == 4  # 新結果覆寫了快取
    log = [r["cached"] for r in pg().execute("select cached from control.gateway_log where project = %s order by seq", (a,))]
    assert log == [False, True, False, False, True]


def test_ocr_goes_through_gateway(stores, monkeypatch):
    sent, dp = _count_posts(monkeypatch), _project()
    with pytest.raises(PermissionError, match="未宣告"):
        gateway.ocr(dp, "other-engine", b"img", "image/png", allowed=["eng"])
    assert not sent  # 未宣告的引擎：不對外送出
    lines = gateway.ocr(dp, "eng", b"img", "image/png", allowed=["eng"])
    assert lines == gateway.ocr(dp, "eng", b"img", "image/png", allowed=["eng"]) == [{"text": "LCL", "bbox": [0, 0, 1, 1], "confidence": 0.9}]
    assert sent == ["http://gateway.invalid/ocr"]  # 第二次命中快取
    monkeypatch.delenv("KMP_OCR_URL")
    with pytest.raises(RuntimeError, match="KMP_OCR_URL"):
        gateway.ocr(dp, "eng", b"other", "image/png", allowed=["eng"])


def test_table_goes_through_gateway(stores, monkeypatch):
    """ctx.ocr.table 與 ctx.ocr.read 同一套規則：核准清單、紀錄、依（引擎、影像）快取 [D143]。"""
    sent, dp = _count_posts(monkeypatch), _project()
    with pytest.raises(PermissionError, match="未宣告"):
        gateway.table(dp, "other-engine", b"img", "image/png", allowed=["tbl"])
    assert gateway.table(dp, "tbl", b"img", "image/png", allowed=["tbl"]) == gateway.table(dp, "tbl", b"img", "image/png", allowed=["tbl"]) == [{"rows": 1, "cols": 1}]
    assert sent == ["http://gateway.invalid/table"]  # 未宣告的不送出；第二次命中快取
    log = [r["cached"] for r in pg().execute("select cached from control.gateway_log where project = %s and model = 'tbl' order by seq", (dp,))]
    assert log == [False, True]


def test_refresh_bypasses_cache(stores, tmp_path, monkeypatch):
    sent = _count_posts(monkeypatch)
    monkeypatch.setattr(pipeline, "_plugins", {})
    pipeline.install_plugin(_mini(tmp_path, "t.m", "extract", ["core/source@1"], ["x/m@0"],
                                  "ctx.model.call('m', [{'role': 'user', 'content': 'q'}]); ctx.ocr.read('m', b'img', 'image/png'); ctx.ocr.table('m', b'img', 'image/png')"))
    dp = _project()
    sid = pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner="u")
    pipeline.run_unit(dp, "t.m", sid)
    pipeline.run_unit(dp, "t.m", sid)
    assert len(sent) == 3  # 第二次執行全部命中快取
    assert pipeline.run_unit(dp, "t.m", sid, refresh=True)["status"] == "ok" and len(sent) == 6  # 強制重跑：每個呼叫都對外送出
    pipeline.run_unit(dp, "t.m", sid)
    assert len(sent) == 6  # 結果已寫回快取


FIGURE, FIGURE_TYPE, OCR = "core.extract.figure", "core.extract.figure_type", "core.extract.ocr"


@pytest.fixture
def builtin(stores, monkeypatch):
    monkeypatch.setattr(pipeline, "_plugins", {})
    for path in sorted((REPO / "plugins").glob("*/manifest.yaml")):
        pipeline.install_plugin(path.parent)


def _cfg(project, name):
    manifest, _, defaults = pipeline._plugins[name]
    return profile.effective(pipeline._overrides(project), manifest, defaults)[0]


def test_profile_overrides_one_item(builtin):
    dp = _project()
    assert pipeline.set_profile(dp, {FIGURE: {"types": {"chart": {"prompt": "只看趨勢 {context}"}}}}, by="alice") == 1
    cfg, defaults = _cfg(dp, FIGURE), pipeline._plugins[FIGURE][2]
    assert cfg["types"]["chart"] == {"prompt": "只看趨勢 {context}"}
    assert cfg["types"]["table"] == defaults["types"]["table"] and cfg["retries"] == defaults["retries"]  # 其他類型用預設
    assert _cfg(dp, FIGURE_TYPE) == pipeline._plugins[FIGURE_TYPE][2]  # 其他 plugin 用預設
    row = profile.current(dp)
    assert (row["by"], row["changed"]) == ("alice", [f"{FIGURE}.types.chart.prompt"])  # 稽核：誰、哪些項目


def test_profile_rejects_what_must_not_change(builtin):
    dp = _project()
    for overrides, message in [
            ({FIGURE: {"types": {"other": None}}}, "other"),  # 類型清單必須保留 other
            ({FIGURE_TYPE: {"types": {"other": None}}}, "other"),
            ({FIGURE: {"types": {"chart": {"prompt": "{context} {secret}"}}}}, r"secret.*可用的變數.*context"),
            ({FIGURE: {"model": "gpt-x"}}, "不在 manifest 的 models"),
            ({FIGURE: {"output_format": "xml"}}, "config_schema"),  # 輸出格式與檢查不是設定項目
            ({OCR: {"enabled": False}}, "不是選用部件"),
            ({"no.such.plugin": {}}, "未安裝")]:
        with pytest.raises(ValueError, match=message):
            pipeline.set_profile(dp, overrides, by="alice")
    assert profile.current(dp) is None
    assert pipeline.set_profile(dp, {FIGURE: {"enabled": False, "model": "aird-35b"}}, by="alice") == 1  # 選用部件可以關，model 可換成核准的


def test_profile_rollback_and_default_updates(builtin):
    dp = _project()
    v1 = {FIGURE: {"types": {"chart": {"prompt": "一 {context}"}}}}
    pipeline.set_profile(dp, v1, by="alice")
    pipeline.set_profile(dp, {FIGURE: {"types": {"chart": {"prompt": "二 {context}"}}, "nearby": 5}}, by="bob")
    assert pipeline.rollback_profile(dp, 1, by="carol") == 3
    row = profile.current(dp)
    assert row["overrides"] == v1 and row["by"] == "carol" and row["changed"] == [f"{FIGURE}.nearby", f"{FIGURE}.types.chart.prompt"]
    assert pipeline.profile_status(dp) == []

    manifest, run, defaults = pipeline._plugins[FIGURE]  # 平台更新預設：chart 與 table 的提示詞
    updated = profile.merge(defaults, {"types": {"chart": {"prompt": "新 chart {context}"}, "table": {"prompt": "新 table {context}"}}})
    pipeline._plugins[FIGURE] = (manifest, run, updated)
    assert _cfg(dp, FIGURE)["types"]["table"]["prompt"] == "新 table {context}"  # 沒覆蓋的項目跟著新預設
    assert _cfg(dp, FIGURE)["types"]["chart"]["prompt"] == "一 {context}"  # 覆蓋過的維持 project 的版本
    assert pipeline.profile_status(dp) == [f"{FIGURE}.types.chart.prompt"]  # 並列在狀態查詢裡


def test_trial_does_not_change_current_outputs(stores, tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "_plugins", {})
    schema = {"type": "object", "properties": {"word": {"type": "string"}}}
    pipeline.install_plugin(_mini(tmp_path, "t.e", "extract", ["core/source@1"], ["x/e@0"], defaults={"word": "舊"}, config_schema=schema))
    pipeline.install_plugin(_mini(tmp_path, "t.f", "extract", ["core/source@1"], ["x/f@0"], optional=True))
    dp = _project()
    sid = pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner="u")
    _drain(dp)
    key = control.data_project(dp)["key"]
    before = storage.records(key, "extract")
    assert [r["payload"]["text"] for r in before] == ["舊", "w"] and before[0]["version"]["producer"]["cfg"] == profile.digest({"word": "舊"})

    diff = pipeline.trial(dp, {"t.e": {"word": "新"}}, [sid])
    assert list(diff) == ["t.e"] and diff["t.e"]["status"] == "ok"  # 只跑設定有變的
    assert [old for old, _ in diff["t.e"]["changed"]] == [before[0]["id"]] and not diff["t.e"]["added"] and not diff["t.e"]["removed"]
    assert storage.records(key, "extract") == before and pipeline.pending(dp) == [] and profile.current(dp) is None  # 現行輸出、待處理、設定都沒變
    with pytest.raises(ValueError, match="config_schema"):
        pipeline.trial(dp, {"t.e": {"word": 1}}, [sid])

    pipeline.set_profile(dp, {"t.e": {"word": "新"}, "t.f": {"enabled": False}}, by="alice")
    assert pipeline.pending(dp) == [("t.e", sid)]  # 設定的雜湊計入輸入指紋；被關閉的不列入
    _drain(dp)
    assert [r["payload"]["text"] for r in storage.records(key, "extract")] == ["新"]  # 被關閉的部件：既有輸出不再是現行輸出


def test_hybrid_retrieval_uses_the_model_recorded_at_publish(stores, monkeypatch):
    """有 embedding 服務時發佈會建向量索引、查詢走混合檢索；沒有時只用 BM25 [D127]。"""
    sent = []
    def post(url, data, headers):  # 假的 embedding 服務：含「良率」的文字指向同一個方向
        texts = json.loads(data)["texts"]
        sent.extend(texts)
        return {"model": "bge-m3", "vectors": [[1.0, 0.0] if "良率" in t or "yield" in t.lower() else [0.0, 1.0] for t in texts]}
    monkeypatch.setattr(gateway, "_post", post)
    dp, user = _project(), control.create_user(uniq("user"))
    pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner=user)
    _run_all(dp)
    art, ap = f"{dp}/chunks", control.create_access_project(uniq("ap"), [user])
    control.grant(ap, art)

    plain = _publish(dp, art)  # 沒有設定 KMP_EMBED_URL
    assert artifact.resolve(art)["embed_model"] is None and not sent
    assert access.query(user, ap, [art], {"text": "良率", "top_k": 3})["items"] and not sent  # 只用 BM25，不呼叫 embedding

    monkeypatch.setenv("KMP_EMBED_URL", "http://embed.invalid")
    hybrid = _publish(dp, art)
    chunks = len(storage.records(control.data_project(dp)["key"], "compose"))
    assert artifact.resolve(art)["embed_model"] == "bge-m3" and len(sent) == chunks
    got = access.query(user, ap, [art], {"text": "yield 是多少", "top_k": 3})
    assert got["items"] and got["items"][0]["artifact"]["version"] == hybrid and len(sent) == chunks + 1  # 問句也轉成向量
    assert access.query(user, ap, [f"{art}@{plain}"], {"text": "良率", "top_k": 3})["items"] and len(sent) == chunks + 1  # 舊版本沒有向量索引
    artifact.publish(dp, art)
    assert len(sent) == chunks + 1  # 內容沒變：向量來自 project 的快取
    monkeypatch.setenv("KMP_EMBED_MODEL", "other")
    with pytest.raises(RuntimeError, match="bge-m3"):
        gateway.embed(dp, "other", ["x"])  # 服務的 model 與設定不符：明確失敗


# ---- 共用 type、階段內部 type、來源位置（變更 extract-shared-types）----

def _custom(tmp_path, name, stage, ins, outs, code, **extra):
    """臨時的 plugin：`code` 是 run 的內容，可用 D（Draft）、C（Check）、src（指向輸入 r 的 support，來源版本時帶 locator 的其餘欄位）。"""
    d = tmp_path / name.replace(".", "_")
    d.mkdir(exist_ok=True)
    (d / "manifest.yaml").write_text(yaml.safe_dump({"name": name, "version": "1", "stage": stage, "input_types": ins, "output_types": outs,
                                                     "deterministic": True, "models": ["m"], "unit_of_work": "document", **extra}))
    (d / "__init__.py").write_text(
        "from kmp.plugin import Check as C, Draft as D, StageResult\n"
        "def src(r, **locator):\n"
        "    return [{'id': r['id'], 'rev': r['version']['rev']} | ({'locator': locator} if locator else {})]\n"
        "def run(ctx, inputs, prev, cfg):\n" + "".join(f"    {line}\n" for line in code.strip().splitlines()))
    return d


def test_internal_types_stay_inside_their_stage(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "_plugins", {})
    with pytest.raises(ValueError, match="internal_types.*x/c@0"):
        pipeline.install_plugin(_mini(tmp_path, "t.bad", "extract", ["core/source@1"], ["x/a@0"], internal_types=["x/c@0"]))
    pipeline.install_plugin(_mini(tmp_path, "t.a", "extract", ["core/source@1"], ["x/a@0", "pptx/c@0"], internal_types=["pptx/c@0"]))
    pipeline.install_plugin(_mini(tmp_path, "t.b", "extract", ["pptx/c@0"], ["x/b@0"]))  # 同一個階段可以讀
    with pytest.raises(ValueError, match=r"pptx/c@0 是 t\.a 的階段內部 type.*t\.d"):
        pipeline.install_plugin(_mini(tmp_path, "t.d", "densify", ["x/a@0", "pptx/*@0"], ["x/d@0"]))
    assert sorted(pipeline._plugins) == ["t.a", "t.b"]


TEXT = "{'origin': 'native', 'role': 'body', 'text': %r}"


def test_framework_validates_shared_types_and_computes_locators(stores, tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "_plugins", {})
    pipeline.install_plugin(_custom(tmp_path, "t.x", "extract", ["core/source@1"], ["core/node.text@0", "fab/node.recipe@0", "pptx/c@0"], f"""
r = inputs[0]
return StageResult(checks=[C('info', 'excluded_off_canvas', r['id'], '第 3 張投影片：2 個')], outputs=[
    D('core/node.text@0', {TEXT % '甲'}, src(r, page=1, region=[0, 0, .5, .5], anchor='shape:2')),
    D('core/node.text@0', {TEXT % '乙'}, src(r, page=1, region=[.5, .5, 1, 1])),
    D('core/node.text@0', {TEXT % '丙'}, src(r, page=2, kind='slide', region=[0, 0, 1, 1])),
    D('core/node.text@0', {{'origin': 'native', 'role': 'body'}}, src(r, page=1)),               # 沒有 text
    D('core/node.text@0', {{'origin': 'native', 'role': 'body', 'text': '丁', 'page': 4}}, src(r, page=4)),  # 位置寫進了 payload
    D('core/node.text@0', {{'origin': 'model', 'role': 'body', 'text': '戊'}}, src(r, page=1)),  # 沒有呼叫 model
    D('fab/node.recipe@0', {{}}, src(r, page=1)),                                                # 第三方的 type 不驗證
    D('pptx/c@0', {{}}, src(r, page=1))])""", internal_types=["pptx/c@0"]))
    pipeline.install_plugin(_custom(tmp_path, "t.y", "extract", ["core/node.text@0"], ["x/derived@0"],
                                    "return StageResult(outputs=[D('x/derived@0', {'of': r['payload']['text']}, src(r)) for r in inputs[:1]])"))
    pipeline.install_plugin(_custom(tmp_path, "t.z", "densify", ["core/node.*@0", "x/*@0"], ["x/unit@0"], """
return StageResult(outputs=[D('x/unit@0', {'text': 'all'}, [s for r in inputs for s in src(r)]),
                            D('x/unit@0', {'text': 'one'}, [s for r in inputs if r['payload'].get('of') for s in src(r)])])"""))
    dp = _project()
    sid = pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner="u")
    assert pipeline.run_unit(dp, "t.x", sid)["status"] == "ok"  # 不合格的只是不提交；info 不影響狀態
    _drain(dp)
    key = control.data_project(dp)["key"]
    out = storage.records(key, "extract", plugin="t.x")
    assert [(r["type"], r["payload"].get("text")) for r in out] == [
        ("core/node.text@0", "甲"), ("core/node.text@0", "乙"), ("core/node.text@0", "丙"), ("fab/node.recipe@0", None), ("pptx/c@0", None)]
    checks = next(r["checks"] for r in storage.runs(key, "extract") if r["plugin"] == "t.x")
    assert [(c["level"], c["code"]) for c in checks] == [("info", "excluded_off_canvas"), ("error", "payload_schema"),
                                                         ("error", "payload_schema"), ("error", "origin_mismatch")]
    assert checks[0]["detail"] == "第 3 張投影片：2 個" and "text" in checks[1]["detail"]
    assert out[0]["lineage"]["locators"] == [{"source": sid, "page": 1, "region": [0, 0, .5, .5], "anchor": "shape:2"}]

    (derived,) = storage.records(key, "extract", plugin="t.y")  # 衍生的 node：support 指向 node，位置沿用它的
    assert "locator" not in derived["lineage"]["support"][0] and derived["lineage"]["locators"] == out[0]["lineage"]["locators"]
    everything, one = storage.records(key, "densify")
    assert not [i for i in storage.input_ids(key, everything) if storage.get(key, i)["type"].startswith("pptx/")]  # 下游拿不到階段內部 type
    assert everything["lineage"]["locators"] == [{"source": sid, "page": 1},  # 同一頁多個區域：只到頁
                                                 {"source": sid, "page": 2, "kind": "slide", "region": [0, 0, 1, 1]}]
    assert one["lineage"]["locators"] == out[0]["lineage"]["locators"]  # 下游階段同樣可用
    assert artifact.lineage_of(key, one)["sources"] == [{"source": sid, "locator": {"page": 1, "region": [0, 0, .5, .5], "anchor": "shape:2"}}]

    # 位置不計入 id 與指紋：同樣的內容換了位置，指紋不變
    a = pipeline.fingerprint(out[0]["type"], out[0]["payload"], [])
    assert out[0]["version"]["fingerprint"] == a and "page" not in pipeline.canonical(out[0]["payload"])


def test_retained_mark_reaches_the_envelope(stores, tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "_plugins", {})
    pipeline.install_plugin(_custom(tmp_path, "t.n", "extract", ["core/source@1"], ["core/node.text@0"], f"""
r = inputs[0]
return StageResult(outputs=[
    D('core/node.text@0', {TEXT % '蝕刻速率正常'}, src(r, page=1)),
    D('core/node.text@0', {{'origin': 'native', 'role': 'note', 'text': '講者提醒腔體剛保養', 'visibility': 'retained', 'retained_as': 'notes'}},
      src(r, page=5, anchor='notes'))])"""))
    for name in ("densify_basic", "compose_chunks"):
        pipeline.install_plugin(REPO / "plugins" / name)
    dp, user = _project(), control.create_user(uniq("user"))
    pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner=user)
    _run_all(dp)
    art, ap = f"{dp}/chunks", control.create_access_project(uniq("ap"), [user])
    _publish(dp, art)
    control.grant(ap, art)
    items = {i["locators"][0]["page"]: i for text in ("講者提醒腔體剛保養", "蝕刻速率正常")
             for i in access.query(user, ap, [art], {"text": text, "top_k": 5})["items"]}
    assert items[5]["retained"] == ["notes"] and "〔備忘稿〕講者提醒腔體剛保養" in items[5]["content"]["text"]
    assert "retained" not in items[1]  # 一般內容沒有標記


def test_gateway_retries_transient_failures(monkeypatch):
    """逾時與 5xx 重試，4xx 不重試。"""
    import io, urllib.error
    from kmp_platform import gateway
    monkeypatch.setattr(gateway.time, "sleep", lambda s: None)
    def serve(*outcomes):
        left = list(outcomes)
        def urlopen(req, timeout):
            o = left.pop(0)
            if isinstance(o, Exception):
                raise o
            return io.BytesIO(o)
        monkeypatch.setattr(gateway.urllib.request, "urlopen", urlopen)
        return left
    http = lambda code: urllib.error.HTTPError("u", code, "x", {}, None)
    serve(TimeoutError(), http(503), b'{"ok": 1}')
    assert gateway._post("http://x", b"", {}) == {"ok": 1}
    left = serve(http(400), b'{"ok": 1}')
    with pytest.raises(urllib.error.HTTPError):
        gateway._post("http://x", b"", {})
    assert len(left) == 1  # 沒有重試
    serve(TimeoutError(), TimeoutError(), TimeoutError())
    with pytest.raises(TimeoutError):
        gateway._post("http://x", b"", {})


# ---- 輸入清單只存一份、一次發佈內快取上游（D195、D196）----

def test_input_set_is_stored_once_per_run_and_reruns_keep_revs(stores, tmp_path, monkeypatch):
    """lineage 只存輸入清單的雜湊 inputs_fp，清單存一份在 input_sets；輸入集合改變時才產生新的 rev [D87, D195]。"""
    monkeypatch.setattr(pipeline, "_plugins", {})
    pipeline.install_plugin(_mini(tmp_path, "t.p", "extract", ["core/source@1"], ["x/p@0"], unit_of_work="project"))
    dp = _project()
    key = control.data_project(dp)["key"]
    s1 = pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner="u")
    _drain(dp)
    (a,) = storage.records(key, "extract", plugin="t.p")
    assert "inputs" not in a["lineage"] and storage.input_ids(key, a) == [s1]
    assert pg().execute(f"select count(*) as n from dp_{key}.input_sets").fetchone()["n"] == 1

    # 舊的紀錄帶整份清單：讀得到；輸入集合沒變時重跑不產生新的 rev，紀錄原樣保留
    pg().execute(f"""update dp_{key}.records set doc = jsonb_set(doc #- '{{lineage,inputs_fp}}', '{{lineage,inputs}}', %s)
                     where id = %s""", (json.dumps([s1]), a["id"]))
    assert storage.input_ids(key, storage.get(key, a["id"])) == [s1]
    pipeline.run_unit(dp, "t.p", f"p_{key}")
    assert storage.get(key, a["id"])["version"]["rev"] == 1 and storage.get(key, a["id"])["lineage"]["inputs"] == [s1]

    s2 = pipeline.upload(dp, SAMPLES / "sample-02.pptx", classification="C", owner="u")
    _drain(dp)
    out = {r["payload"]["of"]: r for r in storage.records(key, "extract", plugin="t.p")}
    assert out[s1]["id"] == a["id"] and out[s1]["version"]["rev"] == 2  # 輸入集合變了：同一筆換新的 rev
    assert storage.input_ids(key, out[s1]) == storage.input_ids(key, out[s2]) == [s1, s2]
    assert out[s1]["lineage"]["inputs_fp"] == out[s2]["lineage"]["inputs_fp"]  # 同一次執行的輸出共用一列
    pipeline.run_unit(dp, "t.p", f"p_{key}")  # 同樣的輸入再跑一次：不產生新的 rev
    assert storage.get(key, a["id"])["version"]["rev"] == 2
    assert pg().execute(f"select count(*) as n from dp_{key}.input_sets").fetchone()["n"] == 2


def test_publish_reads_each_upstream_record_once_and_items_are_unchanged(stores, monkeypatch):
    """一次發佈內快取上游：每個上游 id 只讀一次；item 與逐筆讀時逐位元組相同 [D109, D196]。"""
    from collections import Counter
    dp = _project()
    pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner="alice")
    _run_all(dp)
    key = control.data_project(dp)["key"]
    chunks = storage.records(key, "compose")
    plain = [artifact.item(dp, key, r) for r in chunks]
    calls, get = Counter(), storage.get
    monkeypatch.setattr(storage, "get", lambda k, rid: calls.update([rid]) or get(k, rid))
    cached = [artifact.item(dp, key, r, get=artifact._cached(key)) for r in chunks]
    assert json.dumps(cached, ensure_ascii=False) == json.dumps(plain, ensure_ascii=False)
    calls.clear()
    artifact.publish_parts(dp, f"{dp}/c", [{"name": "chunks", "type": "retrieval", "composer": "core.compose.chunks"}])
    assert calls and max(calls.values()) == 1


# ---- 處理報告（變更 general-pipeline-formats，design 9.2、8.3）----

TXT_EXTRACT = """
r = inputs[0]
t = ctx.blob.read(r['id']).decode()
if 'boom' in t:
    raise ValueError('boom')
return StageResult(outputs=[D('core/node.text@0', {'origin': 'native', 'role': 'body', 'text': t}, src(r, page=1))])"""
TXT_FACTS = ("return StageResult(outputs=[D('core/unit.fact@0', {'origin': 'program', 'text': r['payload']['text'], 'topic': ''}, src(r)) "
             "for r in inputs])")


@pytest.fixture
def txt_chain(stores, tmp_path, monkeypatch):
    """extract：t.x（只收 txt，內容有 boom 時失敗）→ t.y（讀 t.x 的輸出）。densify：t.f（每筆文字一個事實）。"""
    monkeypatch.setattr(pipeline, "_plugins", {})
    pipeline.install_plugin(_custom(tmp_path, "t.x", "extract", ["core/source@1"], ["core/node.text@0"], TXT_EXTRACT, formats=["txt"]))
    pipeline.install_plugin(_mini(tmp_path, "t.y", "extract", ["core/node.text@0"], ["x/derived@0"]))
    pipeline.install_plugin(_custom(tmp_path, "t.f", "densify", ["core/node.text@0"], ["core/unit.fact@0"], TXT_FACTS))
    return tmp_path


def _upload_texts(dp, tmp_path, files: dict[str, str]) -> dict[str, str]:
    ids = {}
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
        ids[name] = pipeline.upload(dp, tmp_path / name, classification="C", owner="u")
    return ids


def test_report_lists_each_source_with_status(txt_chain):
    """沒有 plugin 認領的來源記 source_unclaimed。Extract 失敗的來源是 failed，列出 dead 的單位。plan() 的回傳值不變。"""
    from kmp_platform import report
    dp = _project()
    ids = _upload_texts(dp, txt_chain, {"a.docx": "沒有 plugin 收 docx", "b.txt": "boom", "c.txt": "EX-07 漏率 1.4 mTorr。"})
    _drain(dp)
    before = pipeline.plan(dp)
    assert before[("t.y", ids["b.txt"])] == "dead"
    rows = {r["filename"]: r for r in report.build(dp)}
    assert pipeline.plan(dp) == before
    assert [rows[n]["status"] for n in ("a.docx", "b.txt", "c.txt")] == ["unclaimed", "failed", "complete"]
    assert rows["a.docx"]["notes"] == [{"level": "warning", "code": "source_unclaimed", "detail": "沒有 plugin 處理副檔名 docx"}]
    assert rows["b.txt"]["dead"] == ["t.y"] and rows["b.txt"]["codes"] == {"ValueError": 1} and rows["b.txt"]["errors"] == ["t.x ValueError：boom"]
    assert (rows["c.txt"]["pages"], rows["c.txt"]["facts"], rows["c.txt"]["checks"]) == (1, 1, {"error": 0, "warning": 0, "info": 0})
    assert [r["source"] for r in report.build(dp)] == list(ids.values())  # 依上傳的順序
    text = report.text(report.build(dp))
    assert "source_unclaimed" in text and "a.docx" in text and "dead：t.y" in text


def test_report_marks_near_duplicates_and_keeps_both(txt_chain):
    """只差一個數字的新舊版本：兩份都處理，報告記 near_duplicate_of 與相似度（design 8.3）。不相干的文件不記。"""
    from kmp_platform import report
    base = ("腔體漏率週報。EX-05 漏率 1.4 mTorr/10 min，EX-06 漏率 2.9 mTorr/10 min，規格 3.0。"
            "EX-05 O-ring 已使用 3 個月，EX-06 已使用 4.5 個月。建議 EX-06 於 W42 更換。")
    dp = _project()
    ids = _upload_texts(dp, txt_chain, {"v1.txt": base, "v2.txt": base.replace("2.9 mTorr", "3.4 mTorr"), "other.txt": "蝕刻速率月報。ET-02 均勻度 3.1%。"})
    _drain(dp)
    rows = {r["filename"]: r for r in report.build(dp)}
    assert {rows[n]["status"] for n in rows} == {"complete"} and rows["v1.txt"]["facts"] == rows["v2.txt"]["facts"] == 1
    (note,) = rows["v2.txt"]["notes"]
    assert (note["level"], note["code"]) == ("info", "near_duplicate_of") and ids["v1.txt"] in note["detail"] and "v1.txt" in note["detail"]
    assert 0.7 <= float(note["detail"].rsplit(" ", 1)[1]) < 1
    assert rows["v1.txt"]["notes"] == rows["other.txt"]["notes"] == []


def test_report_part_is_published_and_read_through_mcp(txt_chain):
    """composer 是 core.platform.report 的部件：發佈時由處理報告產生兩個檔，MCP 讀得到（design 9.4）。
    報告列出全部來源，classification 是來源中最高的一級，不含檔案內容與例外訊息的原文。"""
    from kmp_platform import mcp_server
    dp = _project()
    ids = _upload_texts(dp, txt_chain, {"a.docx": "沒有 plugin 收 docx", "b.txt": "boom"})
    (txt_chain / "c.txt").write_text("EX-07 漏率 1.4 mTorr。", encoding="utf-8")
    ids["c.txt"] = pipeline.upload(dp, txt_chain / "c.txt", classification="B", owner="u")
    _drain(dp)
    name = f"{dp}/report"
    try:
        artifact.publish_parts(dp, name, [{"name": "report", "type": "files", "composer": "core.platform.report"}])
        version = artifact.release(name, artifact.build(name), by=dp)
        assert mcp_server.discover(text=name)["entries"] == [
            {"artifact": name, "version": version, "source_project": dp, "parts": [
                {"name": n, "type": t} for n, t in sorted(({"report": "files"} | artifact.DERIVED).items())]}]
        shape = {p["name"]: p for p in mcp_server.describe(name)["items"][0]["content"]["parts"]}
        assert shape["report"] == {"name": "report", "type": "files", "files": 2} and shape["rag_chunks"]["items"] == 0  # 處理報告不轉成檢索段落
        listed = mcp_server.list_(name, part="report")["items"]
        assert [i["content"]["path"] for i in listed] == ["processing-report.json", "processing-report.md"]
        md = mcp_server.read(name, "processing-report.md", part="report")["items"][0]
        js = mcp_server.read(name, "processing-report.json", part="report")["items"][0]
        for got in (md, js):
            assert got["classification"] == "B" and got["review"] == "auto-passed"
            assert sorted(loc["source"] for loc in got["locators"]) == sorted(ids.values())
            assert "boom" not in got["content"]["text"] and "EX-07" not in got["content"]["text"]  # 沒有例外訊息與檔案內容的原文
        assert all(n in md["content"]["text"] for n in ("a.docx", "b.txt", "c.txt", "source_unclaimed", "t.x ValueError", "dead：t.y"))
        rows = json.loads(js["content"]["text"])
        assert [(r["filename"], r["status"]) for r in rows] == [("a.docx", "unclaimed"), ("b.txt", "failed"), ("c.txt", "complete")]
        assert rows[1]["errors"] == ["t.x ValueError"] and rows[1]["codes"] == {"ValueError": 1}
    finally:
        artifact.drop(name)
        storage.drop_project(control.data_project(dp)["key"])
        pg().execute("delete from control.data_projects where name = %s", (dp,))


def test_show_prints_the_report(txt_chain, capsys, monkeypatch):
    """show 的 project 檢視先印處理報告。單獨執行 show 時沒有載入 plugin，報告註明不判斷 pending 與 dead。"""
    from kmp_platform import show
    dp = _project()
    _upload_texts(dp, txt_chain, {"a.docx": "沒有 plugin 收 docx", "c.txt": "EX-07 漏率 1.4 mTorr。"})
    _drain(dp)
    show.project(dp, None, None, False)
    out = capsys.readouterr().out
    assert "處理報告" in out and "source_unclaimed" in out and "[complete] c.txt" in out
    monkeypatch.setattr(pipeline, "_plugins", {})
    show.project(dp, None, None, False)
    out = capsys.readouterr().out
    assert "source_unclaimed" in out and "沒有載入 plugin" in out
