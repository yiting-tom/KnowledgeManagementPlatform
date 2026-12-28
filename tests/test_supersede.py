"""新版文件取代舊版 [D250–D252]：新版處理成功後舊版才停用，publish 不會含兩版。需要儲存，不呼叫 model。

文件是合成的 txt，一行一筆紀錄。plugin 是這個檔裡的函式：extract 一行一筆，facts 是選用的，都在 document 層。
topics（Cluster）沿用上一次的群，all 與 tables（Compose）是 project 層。內容以 `!` 開頭的檔讓名稱在 BROKEN 的 plugin 失敗。
"""
import json
import threading
from types import SimpleNamespace

import pytest

from kmp.plugin import Check, Draft, StageResult
from kmp_platform import artifact, control, pipeline, report, services, storage
from kmp_platform.config import pg
from samples.pipeline import run as runner

from .acceptance.helpers import REPO, uniq
from .test_platform import stores  # noqa: F401（stores 是 fixture）

PARTS = [{"name": "all", "type": "retrieval", "composer": "s.all"}, {"name": "tables", "type": "retrieval", "composer": "s.tables"}]
sup = lambda r: {"id": r["id"], "rev": r["version"]["rev"]}


@pytest.fixture
def env(stores, tmp_path, monkeypatch):
    broken, down, poison, checks = set(), set(), set(), {}  # poison：內容以 # 開頭的檔讓這些 plugin 的服務當掉。checks：{plugin: [(level, code)]}，遇到以 ? 開頭的內容時回報

    def guard(name, inputs):
        if name in down or name in poison and any(r["payload"].get("text", "").startswith("#") for r in inputs):
            raise services.ServiceUnavailable(name, "timeout")
        if name in broken and any(r["payload"].get("text", "").startswith("!") for r in inputs):
            raise RuntimeError("boom")

    def noted(name, inputs):
        hit = any(r["payload"].get("text", "").startswith("?") for r in inputs)
        return [Check(level, code, "x", "機密原文") for level, code in checks.get(name, []) if hit]

    def extract(ctx, inputs, prev, cfg):
        lines = [ln for ln in ctx.blob.read(inputs[0]["id"]).decode().split("\n") if ln]
        guard("s.extract", [{"payload": {"text": ln}} for ln in lines])
        return StageResult(outputs=[Draft("x/line@0", {"text": ln}, [sup(inputs[0]) | {"locator": {"page": n}}]) for n, ln in enumerate(lines, 1)])

    def copy(name, type_, keep=lambda t: True):
        def run(ctx, inputs, prev, cfg):
            guard(name, inputs)
            return StageResult(outputs=[Draft(type_, {"text": r["payload"]["text"]}, [sup(r)]) for r in inputs if keep(r["payload"]["text"])],
                               checks=noted(name, inputs))
        return run

    def topics(ctx, inputs, prev, cfg):  # 和 core.cluster.topics 一樣：從上一次的群沿用還在的成員
        guard("s.topics", inputs)
        ids = {r["id"]: r for r in inputs}
        kept = [m for r in prev for m in r["payload"]["members"] if m in ids]
        members = kept + [i for i in ids if i not in kept]
        return StageResult(outputs=[Draft("x/topic@0", {"text": "群", "members": members}, [sup(ids[m]) for m in members])])

    monkeypatch.setattr(pipeline, "_plugins", {})
    add = lambda name, stage, ins, outs, run, unit="document", **kw: pipeline.install(
        {"name": name, "version": "1", "stage": stage, "input_types": ins, "output_types": outs, "deterministic": True, "models": [],
         "unit_of_work": unit, **kw}, run, {})
    add("s.extract", "extract", ["core/source@1"], ["x/line@0"], extract, formats=["txt", "md"])
    add("s.units", "densify", ["x/line@0"], ["x/unit@0"], copy("s.units", "x/unit@0"))
    add("s.facts", "densify", ["x/line@0"], ["x/fact@0"], copy("s.facts", "x/fact@0"), optional=True)
    add("s.tab", "densify", ["x/line@0"], ["x/tab@0"], copy("s.tab", "x/tab@0", lambda t: "|" in t))
    add("s.topics", "cluster", ["x/unit@0"], ["x/topic@0"], topics, "project", optional=True)
    add("s.all", "compose", ["x/unit@0", "x/topic@0"], ["core/chunk@0"], copy("s.all", "core/chunk@0"), "project")
    add("s.tables", "compose", ["x/tab@0"], ["core/chunk@0"], copy("s.tables", "core/chunk@0"), "project", optional=True)
    dp = uniq("supersede")
    key = control.create_data_project(dp, catalog_listed=False)
    storage.create_project(key)

    def put(name, text, **kw):
        (tmp_path / name).write_text(text, encoding="utf-8")
        return pipeline.upload(dp, tmp_path / name, classification="C", owner="u", **kw)

    def step():
        """執行一個單位。沒有可以執行的時回傳 None。"""
        todo = [k for k, s in pipeline.plan(dp).items() if s == "pending"]
        return todo and (todo[0], pipeline.run_unit(dp, *todo[0]))

    def drain():
        while step():
            pass

    def text(plugin="s.all"):
        """Compose 現行輸出的文字，不含群。"""
        return sorted(r["payload"]["text"] for r in storage.records(key, "compose", plugin=plugin) if r["payload"]["text"] != "群")

    def published():
        """發佈，回傳內容快照的文字。"""
        version = artifact.publish_parts(dp, f"{dp}/a", PARTS)
        snap = pg().execute("select snapshot from control.artifact_versions where name = %s and version = %s", (f"{dp}/a", version)).fetchone()["snapshot"]
        return sorted(t for ln in storage.get_blob(key, snap).splitlines() if (t := json.loads(ln)["payload"]["text"]) != "群")
    state = lambda sid: storage.get(key, sid)["state"]
    yield SimpleNamespace(dp=dp, key=key, put=put, step=step, drain=drain, text=text, published=published, state=state, broken=broken, down=down, poison=poison, checks=checks, tmp=tmp_path)
    artifact.drop(f"{dp}/a")
    storage.drop_project(key)
    pg().execute("delete from control.data_projects where name = %s", (dp,))


def _bump(name, version="2"):
    manifest, run, defaults = pipeline._plugins[name]
    pipeline._plugins[name] = (manifest | {"version": version}, run, defaults)


# ---- 切換 ----

def test_publish_never_mixes_versions_at_any_step(env):
    """逐步執行 v2。每一步之後都試著發佈：只會是整份 v1、整份 v2，或明確拒絕。拒絕時已發佈的版本不變。"""
    env.put("other.txt", "其他文件")
    v1 = env.put("a.txt", "甲一\n表一|1")
    env.drain()
    old = env.published()
    assert old == sorted(["甲一", "表一|1", "表一|1", "其他文件"])
    v2 = env.put("a.txt", "甲二\n表二|2", supersedes=v1)
    new, seen = sorted(["甲二", "表二|2", "表二|2", "其他文件"]), []
    while True:
        try:
            seen.append("old" if (got := env.published()) == old else "new" if got == new else got)
        except pipeline.VersionConflict as exc:
            assert v1 in str(exc) and env.state(v1) == "stale"
            seen.append("refused")
        if not env.step():
            break
    assert list(dict.fromkeys(seen)) == ["old", "refused", "new"], seen
    assert (env.state(v1), env.state(v2)) == ("stale", "active") and pipeline.pending(env.dp) == []
    assert storage.get_blob(env.key, f"sources/{v1}").decode() == "甲一\n表一|1"  # 舊版的副本保留
    assert not [r for r in storage.records(env.key, "cluster") for m in r["payload"]["members"] if m.startswith(v1)]  # 沿用的群沒有舊版的成員


def test_old_stays_while_new_is_waiting(env):
    """新版還在處理時，其他文件的更新照常，project 層仍讀舊版，讀不到新版。"""
    v1 = env.put("a.txt", "甲一")
    env.drain()
    env.broken.add("s.extract")
    v2 = env.put("a.txt", "!甲二", supersedes=v1)
    env.put("b.txt", "乙一")
    env.drain()
    assert env.published() == ["乙一", "甲一"] and env.state(v1) == "active" and pipeline.inactive(env.key) == {v2}


@pytest.mark.parametrize("plugin", ["s.extract", "s.units", "s.facts"])  # 必要的、後面階段的、選用的
def test_failed_document_plugin_keeps_old_version(env, plugin):
    v1 = env.put("a.txt", "甲一")
    env.drain()
    env.broken.add(plugin)
    v2 = env.put("a.txt", "好的\n!甲二", supersedes=v1)
    env.drain()
    assert env.state(v1) == "active" and env.published() == ["甲一"]
    row = next(r for r in report.build(env.dp) if r["source"] == v2)
    assert row["status"] in ("failed", "partial") and v1 in next(n["detail"] for n in row["notes"] if n["code"] == "supersede_waiting")
    env.broken.clear()
    _bump(plugin)  # 修好 plugin 並升版：重跑成功後切換
    env.drain()
    assert env.state(v1) == "stale" and env.published() == ["!甲二", "好的"]


def test_turning_off_the_failed_optional_plugin_switches(env):
    """選用的 plugin 一直失敗時，關掉它就會切換。這時沒有新的提交，所以切換要在 plan 做。"""
    v1 = env.put("a.txt", "甲一")
    env.drain()
    env.broken.add("s.facts")
    env.put("a.txt", "!甲二", supersedes=v1)
    env.drain()
    assert env.state(v1) == "active"
    pipeline.set_profile(env.dp, {"s.facts": {"enabled": False}}, by="u")
    env.drain()
    assert env.state(v1) == "stale" and env.published() == ["!甲二"]


def test_new_version_without_output_does_not_replace(env):
    """新版沒有任何輸出（空的檔、沒有 plugin 認得的格式）：全部 ok 也不切換，否則兩版都沒有。"""
    v1 = env.put("a.txt", "甲一")
    env.drain()
    v2 = env.put("a.txt", "\n", supersedes=v1)
    env.drain()
    assert env.state(v1) == "active" and env.published() == ["甲一"]
    env.put("a.docx", "甲三", supersedes=v2)
    env.drain()
    assert env.state(v1) == "active" and env.published() == ["甲一"]


def test_unavailable_service_retries_then_switches(env):
    v1 = env.put("a.txt", "甲一")
    env.drain()
    env.down.add("s.units")
    env.put("a.txt", "甲二", supersedes=v1)
    with pytest.raises(services.ServiceUnavailable):
        env.drain()
    assert env.state(v1) == "active" and env.published() == ["甲一"]
    env.down.clear()
    env.drain()
    assert env.state(v1) == "stale" and env.published() == ["甲二"]


def test_interrupted_between_commit_and_switch(env, monkeypatch):
    """最後一個 document 層的單位提交後程式中斷：重新執行時接著切換。切換寫到一半中斷時全部不算，兩版不會並存。"""
    v1 = env.put("a.txt", "甲一")
    env.drain()
    v2 = env.put("a.txt", "甲二", supersedes=v1)
    v3 = env.put("a.txt", "甲三", supersedes=v2)
    for name in ("s.extract", "s.units", "s.facts", "s.tab"):  # 不經過 plan，所以沒有切換
        pipeline.run_unit(env.dp, name, v3)
    assert env.state(v1) == "active" and env.published() == ["甲一"]
    real, calls = storage.commit, []

    def once(*args, **kw):
        if calls:
            raise KeyboardInterrupt
        calls.append(args)
        real(*args, **kw)
    with monkeypatch.context() as m:
        m.setattr(storage, "commit", once)
        with pytest.raises(KeyboardInterrupt):
            pipeline.plan(env.dp)
    assert (env.state(v1), env.state(v2)) == ("active", "active") and pipeline.inactive(env.key) == {v2, v3}
    env.drain()
    assert env.state(v1) == "stale" and env.published() == ["甲三"]


def test_failed_project_plugin_after_switch_refuses_to_publish(env):
    """切換後 Cluster（選用）失敗：它上一次的群仍指到舊版。發佈明確拒絕，不會放出指向舊版的主題。"""
    v1 = env.put("a.txt", "甲一")
    env.drain()
    env.published()
    env.broken.add("s.topics")
    env.put("a.txt", "!甲二", supersedes=v1)
    env.drain()
    assert env.state(v1) == "stale"
    with pytest.raises(pipeline.VersionConflict, match=v1):
        env.published()
    assert pg().execute("select count(*) as n from control.artifact_versions where name = %s", (f"{env.dp}/a",)).fetchone()["n"] == 1  # 只有切換前發佈的那一版
    env.broken.clear()
    _bump("s.topics")
    env.drain()
    assert env.published() == ["!甲二"]


def test_output_is_cleared_when_new_version_has_no_input_for_a_compose(env):
    """新版沒有表格：表格的 Compose 沒有輸入，舊版的表格仍要清掉。"""
    v1 = env.put("a.txt", "甲一\n表一|1")
    env.drain()
    assert env.text("s.tables") == ["表一|1"]
    env.put("a.txt", "甲二", supersedes=v1)
    env.drain()
    assert env.text("s.tables") == [] and env.published() == ["甲二"]


def test_replaced_version_never_comes_back(env):
    """切換後新版因為 plugin 升版而重跑，還失敗了：舊版仍是停用。新版上一次的輸出照舊有效。"""
    v1 = env.put("a.txt", "甲一")
    env.drain()
    env.put("a.txt", "!甲二", supersedes=v1)
    env.drain()
    env.broken.add("s.extract")
    _bump("s.extract")
    assert not [u for _, u in pipeline.pending(env.dp) if u == v1]
    env.drain()
    assert env.state(v1) == "stale" and env.published() == ["!甲二"]


# ---- error 級的 check 與人工接受 ----

def _waiting(env, sid):
    return next(n["detail"] for r in report.build(env.dp) if r["source"] == sid for n in r["notes"] if n["code"] == "supersede_waiting")


@pytest.mark.parametrize("level, switched", [("error", False), ("warning", True), ("info", True)])
def test_only_error_checks_block_the_switch(env, level, switched):
    env.checks["s.units"] = [(level, "figure_not_seen")]
    env.put("other.txt", "?別的文件")  # 別的文件的 error 不算
    v1 = env.put("a.txt", "?甲一")  # 舊版自己的 error 也不算
    env.drain()
    env.checks["s.units"] *= 2
    v2 = env.put("a.txt", "?甲二", supersedes=v1)
    env.drain()
    assert env.published() == ["?別的文件", "?甲二" if switched else "?甲一"] and env.state(v1) == ("stale" if switched else "active")
    if not switched:
        why = _waiting(env, v2)
        assert "s.units 有 error（figure_not_seen 2）" in why and f"accept {v2}" in why and f"remove {v2}" in why and "機密原文" not in why
        assert "supersede_waiting" not in json.dumps(report.items(env.dp, env.key), ensure_ascii=False)


def test_project_layer_errors_do_not_block(env):
    env.checks["s.all"] = [("error", "x")]
    v1 = env.put("a.txt", "?甲一")
    env.put("a.txt", "?甲二", supersedes=v1)
    env.drain()
    assert env.state(v1) == "stale"


def test_accept_lets_errors_and_optional_failures_through(env):
    v1 = env.put("a.txt", "甲一")
    env.drain()
    env.checks["s.units"] = [("error", "figure_not_seen")]
    env.broken.add("s.facts")
    v2 = env.put("a.txt", "?甲二\n!表", supersedes=v1)
    env.drain()
    assert env.state(v1) == "active"
    assert sorted(pipeline.accept(env.dp, v2)) == ["s.facts 失敗（RuntimeError 1）", "s.units 有 error（figure_not_seen 1）"]
    assert env.state(v1) == "stale"  # 立刻切換
    [note] = next(r["checks"] for r in storage.runs(env.key, "acquire") if r["unit"] == v1)
    assert (note["code"], note["target"]) == ("supersede_accepted", v2) and "figure_not_seen" in note["detail"]
    env.drain()
    assert env.published() == ["!表", "?甲二"]
    with pytest.raises(pipeline.VersionConflict, match="不是等待"):
        pipeline.accept(env.dp, v2)  # 已經切換


def test_accept_refuses_what_a_person_cannot_judge(env):
    v1 = env.put("a.txt", "甲一")
    env.drain()
    v2 = env.put("a.txt", "!甲二", supersedes=v1)
    for sid in (v1, "v_000000000000"):  # 有效的來源、不存在的來源
        with pytest.raises(pipeline.VersionConflict, match="不是等待"):
            pipeline.accept(env.dp, sid)
    with pytest.raises(pipeline.VersionConflict, match="s.extract 還沒處理完"):
        pipeline.accept(env.dp, v2)
    env.broken.add("s.units")
    env.drain()
    with pytest.raises(pipeline.VersionConflict, match="s.units 失敗"):
        pipeline.accept(env.dp, v2)
    assert "accept" not in _waiting(env, v2)  # 不能接受時不建議這個命令
    v3 = env.put("a.txt", "\n", supersedes=v2)
    env.drain()
    with pytest.raises(pipeline.VersionConflict, match="densify 階段沒有輸出"):
        pipeline.accept(env.dp, v3)
    assert env.state(v1) == "active" and env.published() == ["甲一"]


def test_accept_without_plugins_and_before_plan(env, monkeypatch):
    """沒有載入 plugin 時不能判斷，拒絕。已經處理成功、只是還沒呼叫 plan 的新版可以接受。"""
    v1 = env.put("a.txt", "甲一")
    env.drain()
    v2 = env.put("a.txt", "甲二", supersedes=v1)
    for name in ("s.extract", "s.units", "s.facts", "s.tab"):
        pipeline.run_unit(env.dp, name, v2)
    with monkeypatch.context() as m:
        m.setattr(pipeline, "_plugins", {})
        with pytest.raises(pipeline.VersionConflict, match="沒有載入 plugin"):
            pipeline.accept(env.dp, v2)
        assert "沒有載入 plugin" in _waiting(env, v2)  # show 沒有載入 plugin 時也印得出報告
    assert pipeline.accept(env.dp, v2) == [] and env.state(v1) == "stale"


def test_error_after_the_switch_does_not_bring_the_old_version_back(env):
    v1 = env.put("a.txt", "甲一")
    env.put("a.txt", "?甲二", supersedes=v1)
    env.drain()
    env.checks["s.units"] = [("error", "figure_not_seen")]
    _bump("s.units")
    env.drain()
    assert env.state(v1) == "stale" and env.published() == ["?甲二"]


def test_restore_follows_the_error_rule(env):
    v1 = env.put("a.txt", "?甲一")
    v2 = env.put("a.txt", "甲二", supersedes=v1)
    env.drain()
    env.checks["s.units"] = [("error", "figure_not_seen")]
    v3 = pipeline.restore(env.dp, v1)
    env.drain()
    assert env.published() == ["甲二"] and env.state(v2) == "active"
    pipeline.accept(env.dp, v3)
    env.drain()
    assert env.published() == ["?甲一"]


# ---- 連續改版與宣告 ----

@pytest.mark.parametrize("bad, expected", [(None, "甲三"), ("v2", "甲三"), ("v3", "甲二")])
def test_third_version_uploaded_before_second_is_done(env, bad, expected):
    """v2 還沒處理完就上傳 v3。v3 成功：v1、v2 都停用。v2 失敗不影響 v3。v3 失敗：v2 仍取代 v1。"""
    v1 = env.put("a.txt", "甲一")
    env.drain()
    env.broken.add("s.extract")
    mark = lambda v: "!" if bad == v else ""
    v2 = env.put("a.txt", mark("v2") + "甲二", supersedes=v1)
    v3 = env.put("a.txt", mark("v3") + "甲三", supersedes=v2)
    env.drain()
    assert env.published() == [expected] and env.state(v1) == "stale"
    assert env.state(v2) == ("active" if bad == "v3" else "stale") and env.state(v3) == "active"


def test_one_version_has_one_successor(env):
    v1 = env.put("a.txt", "甲一")
    v2 = env.put("a.txt", "甲二", supersedes=v1)
    with pytest.raises(pipeline.VersionConflict, match=f"已經有新版 {v2}.*取代 {v2}"):
        env.put("b.txt", "乙", supersedes=v1)  # v2 還沒處理
    env.drain()
    with pytest.raises(pipeline.VersionConflict, match=f"已經有新版 {v2}"):
        env.put("b.txt", "乙", supersedes=v1)  # v1 已停用
    other = uniq("supersede")
    storage.create_project(okey := control.create_data_project(other, catalog_listed=False))
    try:
        for source in (v2, "v_000000000000"):  # 屬於其他 project、不存在
            with pytest.raises(pipeline.VersionConflict, match="沒有來源"):
                pipeline.upload(other, env.tmp / "b.txt", classification="C", owner="u", supersedes=source)
        assert storage.records(okey, "acquire") == []
    finally:
        storage.drop_project(okey)
        pg().execute("delete from control.data_projects where name = %s", (other,))


def test_concurrent_uploads_cannot_replace_the_same_version(env):
    v1 = env.put("a.txt", "甲一")
    out, start = [], threading.Barrier(4)
    for i in range(4):
        (env.tmp / f"n{i}.txt").write_text(f"新 {i}", encoding="utf-8")

    def go(i):
        start.wait()
        try:
            out.append(pipeline.upload(env.dp, env.tmp / f"n{i}.txt", classification="C", owner="u", supersedes=v1))
        except pipeline.VersionConflict:
            out.append(None)
    threads = [threading.Thread(target=go, args=(i,)) for i in range(4)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert len(out) == 4 and sum(x is not None for x in out) == 1


def test_same_name_needs_a_choice(env):
    v1 = env.put("a.txt", "甲一")
    with pytest.raises(pipeline.VersionConflict, match=f"{v1}.*supersedes.*keep_both"):
        env.put("a.txt", "甲二")
    assert len(storage.records(env.key, "acquire")) == 1  # 沒有留下來源
    env.put("a.txt", "甲一")  # 內容相同：沒有要選的事
    env.put("a.txt", "甲二", keep_both=True)
    env.drain()
    assert env.published() == ["甲一", "甲一", "甲二"] and pipeline.inactive(env.key) == set()


def test_renamed_and_other_format(env):
    """改名、換格式的新版要指定取代哪一份。之後用舊檔名上傳時，仍認得是同一份文件。"""
    v1 = env.put("a.txt", "甲一")
    v2 = env.put("b.md", "甲二", supersedes=v1)
    env.drain()
    assert env.published() == ["甲二"]
    with pytest.raises(pipeline.VersionConflict, match=v2):
        env.put("a.txt", "甲三")


# ---- 還原 ----

def test_restore_follows_the_same_rule(env):
    v1 = env.put("a.txt", "甲一")
    env.drain()
    v2 = env.put("a.txt", "甲二", supersedes=v1)
    env.drain()
    env.down.add("s.units")
    v3 = pipeline.restore(env.dp, v1)
    with pytest.raises(services.ServiceUnavailable):
        env.drain()
    assert env.published() == ["甲二"]  # 還沒處理成功：仍是 v2
    env.down.clear()
    env.drain()
    assert env.published() == ["甲一"] and (env.state(v1), env.state(v2), env.state(v3)) == ("stale", "stale", "active")
    assert storage.get(env.key, v3)["acl"]["classification"] == "C"
    env.put("a.txt", "甲四", supersedes=v3)  # 還原後再取代
    env.drain()
    assert env.published() == ["甲四"]
    pipeline.restore(env.dp, v2)
    env.drain()
    assert env.published() == ["甲二"]
    latest = next(r["id"] for r in pipeline.same_name(env.dp, "a.txt"))
    for source in (latest, "v_000000000000"):
        with pytest.raises(pipeline.VersionConflict, match="沒有被取代或移除的來源"):
            pipeline.restore(env.dp, source)


def test_restore_cancels_a_waiting_version(env):
    """v2 失敗時還原 v1：v2 不再有機會取代。"""
    v1 = env.put("a.txt", "甲一")
    env.drain()
    env.broken.add("s.extract")
    v2 = env.put("a.txt", "!甲二", supersedes=v1)
    env.drain()
    pipeline.restore(env.dp, v1)
    env.drain()
    env.broken.clear()
    _bump("s.extract")
    env.drain()
    assert env.published() == ["甲一"] and env.state(v2) == "stale"


# ---- 沒有取代時不變、報告、chunk set、字典、run.py ----

def test_nothing_changes_without_supersedes(env, monkeypatch):
    """沒有任何取代時：輸入指紋與不套用這條規則時相同，沒有切換的寫入，不重跑，來源仍是 rev 1。"""
    env.put("b.txt", "乙一")
    env.drain()
    assert not [r for r in storage.runs(env.key, "compose") if r["plugin"] == "s.tables"]  # 沒有輸入也沒有舊輸出的 Compose 不執行
    env.put("a.txt", "甲一\n表|1")
    env.drain()
    fps = lambda: {(r["plugin"], r["unit"]): r["input_fp"] for st in pipeline.STAGES[1:] for r in storage.runs(env.key, st)}
    before = fps()
    for (name, unit), fp in before.items():
        manifest = pipeline._plugins[name][0]
        with monkeypatch.context() as m:
            m.setattr(pipeline, "inactive", lambda key: set())
            assert fp == pipeline._input_fp(manifest, {}, pipeline._inputs(env.key, manifest, unit))
    monkeypatch.setattr(storage, "commit", lambda *a, **k: pytest.fail("不該寫入"))
    assert set(pipeline.plan(env.dp).values()) == {"ok"} and fps() == before
    assert not pipeline._switch(env.key, pipeline._plan(env.dp, None))  # 沒有換，plan 不用算第二次
    assert {r["version"]["rev"] for r in storage.records(env.key, "acquire")} == {1}


def test_report_part_lists_only_effective_sources(env):
    v1 = env.put("a.txt", "甲一")
    env.drain()
    v2 = env.put("a.txt", "甲二", supersedes=v1)
    part = lambda: report.items(env.dp, env.key)
    assert {l["source"] for l in part()[0]["locators"]} == {v1} and v2 not in part()[1]["payload"]["text"]
    env.drain()
    assert {l["source"] for l in part()[0]["locators"]} == {v2} and v1 not in part()[1]["payload"]["text"]


def _cluster_checks(env, make, **manifest):
    """讓 s.topics 對文字以 ? 開頭的單元多回報 make(單元 id) 的 check。"""
    old, run, defaults = pipeline._plugins["s.topics"]

    def noisy(ctx, inputs, prev, cfg):
        res = run(ctx, inputs, prev, cfg)
        res.checks += [c for r in inputs if r["payload"]["text"].startswith("?") for c in make(r["id"])]
        return res
    pipeline._plugins["s.topics"] = (old | {"version": "noisy"} | manifest, noisy, defaults)


def _notes(env):
    return {r["source"]: [n for n in r["notes"] if n["code"] != "near_duplicate_of"] for r in report.build(env.dp)}


def test_cluster_warnings_are_listed_on_the_file_they_belong_to(env):
    """Cluster 對單元回報的 warning 與 error 列在那個檔的 notes：依代碼合計，不含 check 的 detail。檔的狀態與 check 的數量不變。"""
    a, b, c = env.put("a.txt", "?甲\n?乙\n丙"), env.put("b.txt", "?丁"), env.put("c.txt", "戊")
    env.drain()
    before = report.build(env.dp)
    assert [r["notes"] for r in before] == [[], [], []]
    _cluster_checks(env, lambda i: [Check("warning", "lost", i, "機密原文"), Check("warning", "lost", i, "同一個單元只算一次"), Check("error", "odd", i, "機密原文"),
                                    Check("info", "fine", i), Check("warning", "whole", "cluster", "機密原文"), Check("warning", "whole", f"p_{env.key}")],
                    check_notes={"lost": "還沒有分類"})
    env.drain()
    rows = report.build(env.dp)
    note = lambda level, code, n, why: {"level": level, "code": code, "detail": f"這個檔有 {n} 筆內容：{why}（s.topics）"}
    unknown = "分群時有這個問題，意義見 plugin 的說明"
    assert _notes(env) == {a: [note("error", "odd", 2, unknown), note("warning", "lost", 2, "還沒有分類")],
                           b: [note("error", "odd", 1, unknown), note("warning", "lost", 1, "還沒有分類")], c: []}
    assert [r | {"notes": []} for r in rows] == before and {r["status"] for r in rows} == {"complete"}  # 其他欄位都不變
    published = "".join(i["payload"]["text"] for i in report.items(env.dp, env.key))
    assert "機密原文" not in published and "whole" not in published and "這個檔有 2 筆內容：還沒有分類" in published
    _bump("s.topics", "fixed")
    manifest, _, defaults = pipeline._plugins["s.topics"]
    pipeline._plugins["s.topics"] = (manifest, lambda ctx, inputs, prev, cfg: StageResult(), defaults)  # 重跑成功，沒有 warning
    env.drain()
    assert report.build(env.dp) == before


def test_cluster_warnings_do_not_block_or_follow_a_replacement(env):
    """Cluster 的 warning 與 error 不擋新版取代舊版。舊版、等待中的新版與已移除的來源都不顯示別人的 warning。"""
    v1 = env.put("a.txt", "?甲一")
    _cluster_checks(env, lambda i: [Check("warning", "lost", i), Check("error", "odd", i)])
    env.drain()
    assert [n["code"] for n in _notes(env)[v1]] == ["odd", "lost"]
    v2 = env.put("a.txt", "甲二", supersedes=v1)
    seen = []
    while env.step():
        states = pipeline.plan(env.dp)
        if env.state(v1) == "active":
            assert all("s.topics" not in w for w in sum(pipeline.obstacles(env.key, v2, states), []))
        seen.append({n["code"] for n in _notes(env)[v2]} - {"supersede_waiting"})
    assert env.state(v1) == "stale" and not any(seen) and _notes(env) == {v2: []}
    v3 = env.put("a.txt", "?甲三", supersedes=v2)  # 有 warning 的新版也照樣生效
    env.drain()
    assert env.state(v2) == "stale" and [n["code"] for n in _notes(env)[v3]] == ["odd", "lost"] and env.published() == ["?甲三"]
    other = env.put("b.txt", "乙")
    env.drain()
    pipeline.remove(env.dp, v3)
    assert _notes(env) == {other: []}  # Cluster 還沒重跑時也不顯示
    env.drain()
    assert _notes(env) == {other: []}


def test_chunk_set_refuses_replaced_content(stores, monkeypatch, tmp_path):
    """<project>/chunks 的一步發佈也檢查。"""
    from .acceptance.helpers import SAMPLES
    dp = uniq("supersede")
    key = control.create_data_project(dp, catalog_listed=False)
    storage.create_project(key)
    try:
        v1 = pipeline.upload(dp, SAMPLES / "sample-01.pptx", classification="C", owner="u")
        drain = lambda skip: [pipeline.run_unit(dp, *k) for _ in range(9) for k in [next((k for k, s in pipeline.plan(dp).items()
                                                                                       if s == "pending" and k[0] != skip), None)] if k]
        drain(None)
        pipeline.upload(dp, SAMPLES / "sample-02.pptx", classification="C", owner="u", supersedes=v1)
        drain("core.compose.chunks")
        with pytest.raises(pipeline.VersionConflict, match=v1):
            artifact.publish(dp, f"{dp}/chunks")
    finally:
        storage.drop_project(key)
        pg().execute("delete from control.data_projects where name = %s", (dp,))


def test_dictionary_uses_the_same_rule(stores, monkeypatch, tmp_path):
    """字典的詞條表改版：真的 Extract、Densify 與 core.compose.dictionary。兩版的 concept 代號相同，並存時 Compose 會拒絕。"""
    from pptx import Presentation
    from pptx.util import Inches
    monkeypatch.setattr(pipeline, "_plugins", {})
    for name in ("extract_pptx", "densify_basic", "compose_dictionary"):
        pipeline.install_plugin(REPO / "plugins" / name)

    def deck(name, aliases):
        prs = Presentation()
        for rows in ([["concept", "label", "label_en", "category"], ["c:pm", "預防保養", "", "activity"]],
                     [["concept", "text", "lang", "kind", "primary"], *(["c:pm", a, "zh", "synonym", ""] for a in aliases)]):
            t = prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_table(len(rows), len(rows[0]), Inches(1), Inches(1), Inches(8), Inches(2)).table
            for i, row in enumerate(rows):
                for j, value in enumerate(row):
                    t.cell(i, j).text = value
        prs.save(tmp_path / name)
        return tmp_path / name
    dp = uniq("supersede")
    key = control.create_data_project(dp, catalog_listed=False)
    storage.create_project(key)

    def aliases():
        while todo := [k for k, s in pipeline.plan(dp).items() if s == "pending"]:
            assert pipeline.run_unit(dp, *todo[0])["status"] == "ok"
        return {r["payload"]["values"]["text"] for r in storage.records(key, "compose") if r["type"] == "core/row@0"}
    try:
        v1 = pipeline.upload(dp, deck("dict.pptx", ["保養", "舊稱"]), classification="C", owner="u")
        assert aliases() == {"預防保養", "保養", "舊稱"}
        pipeline.upload(dp, deck("dict.pptx", ["保養", "新稱"]), classification="C", owner="u", supersedes=v1)
        assert aliases() == {"預防保養", "保養", "新稱"}
        now = pipeline.restore(dp, v1)
        assert aliases() == {"預防保養", "保養", "舊稱"}
        pipeline.remove(dp, now)  # 字典來源也能移除 [D254]
        assert aliases() == set()
        pipeline.restore(dp, now)
        assert aliases() == {"預防保養", "保養", "舊稱"}
    finally:
        storage.drop_project(key)
        pg().execute("delete from control.data_projects where name = %s", (dp,))


def test_run_py_asks_replaces_keeps_and_restores(stores, monkeypatch, tmp_path, capsys):
    """run.py：同名時要選。--replace、--replace=來源id、--keep-both 與 restore。"""
    monkeypatch.setattr(pipeline, "_plugins", {})
    monkeypatch.setattr(runner, "PLUGINS", ["extract_text", "densify_basic"])
    monkeypatch.setattr(runner, "artifacts", lambda project: {})
    monkeypatch.setattr(runner, "missing_services", lambda paths: [])
    dp = uniq("supersede")

    def put(name, text):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
        return tmp_path / name
    status = lambda: [(s, f) for _, s, f, _ in runner.sources(dp)]
    build = lambda *paths, **kw: runner.cli_build(list(paths), project=dp, profile={}, **kw)
    try:
        assert build(put("a.md", "# 一\n\n第一版。\n")) == 0
        v1 = runner.sources(dp)[0][0]
        new = put("a.md", "# 一\n\n第二版。\n")
        capsys.readouterr()
        assert build(put("b.md", "# 二\n\n其他。\n"), new) == 1  # 沒有選：整批都不上傳
        out = capsys.readouterr().out
        assert v1 in out and "--replace" in out and "--keep-both" in out and len(status()) == 1
        assert build(put("x/c.md", "# 三\n\n甲。\n"), put("y/c.md", "# 三\n\n乙。\n")) == 1  # 同一批內同名
        assert "這一批的另一個檔" in capsys.readouterr().out and len(status()) == 1
        assert build(tmp_path / "b.md", new, replace=True) == 0
        assert "b.md 沒有同名的檔" in capsys.readouterr().out
        assert sorted(status()) == sorted([("已被取代", "a.md"), ("有效", "b.md"), ("有效", "a.md")])
        assert build(new, replace=True) == 0 and len(status()) == 3  # 內容相同：不上傳
        v2 = next(i for i, s, f, _ in runner.sources(dp) if (s, f) == ("有效", "a.md"))
        assert build(put("d.md", "# 一\n\n改名的第三版。\n"), replace=v2) == 0
        assert sorted(f for s, f in status() if s == "有效") == ["b.md", "d.md"]
        assert build(put("b.md", "# 二\n\n另一份。\n"), keep_both=True) == 0
        assert build(put("b.md", "# 二\n\n第三份。\n"), replace=True) == 1  # 兩份同名都有效：要指定
        assert "--replace=來源id" in capsys.readouterr().out
        v3 = next(i for i, s, f, _ in runner.sources(dp) if f == "d.md")
        assert build(put("e.md", "戊\n"), put("f.md", "己\n"), replace=v3) == 1  # 指定來源時只能給一個檔
        assert "只能給一個檔" in capsys.readouterr().out and "e.md" not in [f for _, f in status()]
        v4 = pipeline.restore(dp, v1)
        assert ("等待取代舊版", "a.md") in status()
        capsys.readouterr()
        real = pipeline.obstacles
        with monkeypatch.context() as m:  # 新版有 error：build 結束時明確說還沒生效，並寫出命令
            m.setattr(pipeline, "obstacles", lambda *a: ([], ["p 有 error（x 1）"]) if a[1] == v4 else real(*a))
            assert build() == 0
        out = capsys.readouterr().out
        assert "這些新版還沒有生效" in out and f"run.py accept {v4}" in out.split("這些新版還沒有生效")[1]
        assert build() == 0
        assert sorted(f for s, f in status() if s == "有效") == ["a.md", "b.md", "b.md"] and "還沒有生效" not in capsys.readouterr().out
    finally:
        runner.clean(dp)


def test_failed_assignment_shows_in_the_report_and_the_artifact(stores, monkeypatch, tmp_path):
    """預設 pipeline 的真 plugin（model 是假的）：歸類失敗的事實照樣發佈，報告在它的檔寫出筆數。下次歸類成功時消失。"""
    import re
    from kmp_platform import gateway
    from .test_extract_text import facts_answer
    bad = [True]

    def fake(project, model, messages, *, allowed, cache=True, **options):
        p = messages[0]["content"][0]["text"]
        if '"assign"' in p:
            units = re.findall(r"^(u\d+) (.*)$", p, re.M)
            answer = {"assign": [{"unit": u, "topic": "t99" if bad[0] and "公升" in t else "t1"} for u, t in units]}
        elif '"topics"' in p:
            answer = {"topics": [{"label": "設備保養", "note": ""}]}
        elif '"insights"' in p:
            answer = {"insights": [{"kind": "point", "statement": t, "refs": [c]} for c, t in re.findall(r"^(f\d+) 〔[^〕]*〕 (.*)$", p, re.M)], "dropped": []}
        else:
            return facts_answer(p), model
        return json.dumps(answer, ensure_ascii=False), model
    monkeypatch.setattr(gateway, "call", fake)
    monkeypatch.setattr(gateway, "embed_model", lambda: None)
    monkeypatch.setattr(pipeline, "_plugins", {})
    monkeypatch.setattr(runner, "artifacts", lambda project: {})
    dp = uniq("supersede")

    def put(name, text):
        (tmp_path / name).write_text(text, encoding="utf-8")
        return tmp_path / name
    try:
        built = runner.build([put("a.md", "流量低於每分鐘 12 公升時關閉電源。\n\n濾網每 3 個月更換一次。\n"), put("b.md", "管路每 5 個月清洗一次。\n")], project=dp, profile={})
        rows = {r["filename"]: r for r in built["report"]}
        [note] = rows["a.md"]["notes"]
        assert (note["level"], note["code"], rows["a.md"]["status"], rows["b.md"]["notes"]) == ("warning", "unit_not_grouped", "complete", [])
        assert note["detail"].startswith("這個檔有 1 筆內容：歸類失敗") and "「其他內容」" in note["detail"] and "照樣發佈" in note["detail"]
        key = control.data_project(dp)["key"]
        assert note["detail"] in report.items(dp, key)[0]["payload"]["text"]
        assert any("12 公升" in r["payload"]["text"] for r in storage.records(key, "compose") if r["payload"].get("part") == "evidence")
        bad[0] = False
        rows = runner.build([put("c.md", "接頭每 7 個月檢查一次。\n")], project=dp, profile={})["report"]
        assert len(rows) == 3 and not any(r["notes"] for r in rows)
    finally:
        runner.clean(dp)


def test_default_pipeline_drops_the_replaced_topics_and_insights(stores, monkeypatch, tmp_path):
    """預設 pipeline 的真 plugin（model 是假的）：增量分群沿用其他文件的群，群、知識與依據都不再指到舊版。"""
    import re
    from kmp_platform import gateway
    from .test_extract_text import facts_answer

    def fake(project, model, messages, *, allowed, cache=True, **options):
        p = messages[0]["content"][0]["text"]
        if '"assign"' in p:
            answer = {"assign": [{"unit": u, "topic": "t1"} for u in re.findall(r"^(u\d+) ", p, re.M)]}
        elif '"topics"' in p:
            answer = {"topics": [{"label": "冷卻水保養", "note": "流量與濾網"}]}
        elif '"insights"' in p:
            answer = {"insights": [{"kind": "point", "statement": t, "refs": [c]} for c, t in re.findall(r"^(f\d+) 〔[^〕]*〕 (.*)$", p, re.M)], "dropped": []}
        else:
            return facts_answer(p), model
        return json.dumps(answer, ensure_ascii=False), model
    monkeypatch.setattr(gateway, "call", fake)
    monkeypatch.setattr(gateway, "embed_model", lambda: None)
    monkeypatch.setattr(pipeline, "_plugins", {})
    monkeypatch.setattr(runner, "artifacts", lambda project: {})
    dp = uniq("supersede")

    def put(name, text):
        (tmp_path / name).write_text(text, encoding="utf-8")
        return tmp_path / name

    def seen():
        key = control.data_project(dp)["key"]
        recs = [r for st in ("cluster", "synthesize", "compose") for r in storage.records(key, st)]
        assert {r["version"]["producer"]["plugin"] for r in recs} >= {"core.cluster.topics", "core.synthesize.topics", "core.compose.knowledge"}
        return pipeline.cited(recs), json.dumps([r["payload"] for r in recs], ensure_ascii=False)
    try:
        runner.build([put("a.md", "# 冷卻水\n\n流量低於每分鐘 12 公升時關閉電源。\n\n濾網每 3 個月更換一次。\n"),
                      put("b.md", "# 管路\n\n管路每 5 個月清洗一次。\n\n接頭每 7 個月檢查一次。\n")], project=dp, profile={})
        ids = {f: i for i, _, f, _ in runner.sources(dp)}
        assert seen()[0] == set(ids.values())
        runner.build([put("a.md", "# 冷卻水\n\n流量低於每分鐘 15 公升時關閉電源。\n\n濾網每 4 個月更換一次。\n")], project=dp, profile={}, replace=True)
        now = {i for i, s, _, _ in runner.sources(dp) if s == "有效"}
        got, text = seen()
        assert got == now and ids["a.md"] not in now and ids["b.md"] in now
        assert "15 公升" in text and "7 個月" in text and "12 公升" not in text and "3 個月" not in text and ids["a.md"] not in text
    finally:
        runner.clean(dp)


@pytest.mark.parametrize("lost, switched", [
    (["Particle 集中在 7–9 點鐘方向 edge"], True),                                                       # 頁上只有這一句
    (["Particle 集中在 7–9 點鐘方向 edge", "良率為 88.5%"], True),                                        # model 只漏掉一句
    (["Particle 集中在 7–9 點鐘方向 edge", "Tool down time 共 7.5 hr，已更換 O-ring"], False)])           # 整頁失敗：仍要人看
def test_text_the_model_lost_is_published_and_does_not_block_the_new_version(stores, monkeypatch, tmp_path, lost, switched):
    """預設 pipeline 的真 plugin（model 是假的）：model 漏掉的正文由程式補上原文，新版取代舊版 [D265]。
    補上的事實進入主題與知識。同樣的輸入再跑一次、再加入一份文件，都不會多出重複的事實。"""
    import re
    from kmp_platform import formats, gateway
    from .test_extract_text import facts_answer
    written = {}

    def fake(project, model, messages, *, allowed, cache=True, **options):
        p = messages[0]["content"][0]["text"]
        if '"assign"' in p:
            answer = {"assign": [{"unit": u, "topic": "t1"} for u in re.findall(r"^(u\d+) ", p, re.M)]}
        elif '"topics"' in p:
            answer = {"topics": [{"label": "缺陷分析", "note": ""}]}
        elif '"insights"' in p:
            answer = {"insights": [{"kind": "point", "statement": t, "refs": [c]} for c, t in re.findall(r"^(f\d+) 〔[^〕]*〕 (.*)$", p, re.M)], "dropped": []}
        else:  # 兩次都不交代這些正文
            answer = json.loads(facts_answer(p))
            answer["facts"] = [f for f in answer["facts"] if "Particle" not in f["text"] and "Tool down" not in f["text"]]
            if not any(t for t in lost if "良率" in t) and "Particle" in p:
                answer["facts"] = []
        return json.dumps(answer, ensure_ascii=False), model
    real = formats.write
    monkeypatch.setattr(formats, "write", lambda kind, loc, items, **kw: (written.update({loc: items}), real(kind, loc, items, **kw))[1])
    monkeypatch.setattr(gateway, "call", fake)
    monkeypatch.setattr(gateway, "embed_model", lambda: None)
    monkeypatch.setattr(pipeline, "_plugins", {})
    dp = uniq("supersede")

    def build(files, **kw):
        for name, text in files.items():
            (tmp_path / name).write_text(text, encoding="utf-8")
        res = runner.build([tmp_path / name for name in files], project=dp, profile={}, **kw)
        parts = {n: json.dumps(written[p["location"]], ensure_ascii=False) for n, p in artifact.parts(f"{dp}/knowledge", published=True)["parts"].items()}
        return {r["filename"]: r for r in res["report"] if r["status"] != "skipped_duplicate"}, parts

    def facts():
        return [r for r in storage.records(control.data_project(dp)["key"], "densify", plugin="core.densify.facts") if lost[0] in r["payload"]["text"]]
    try:
        build({"a.md": "# 週報\n\n舊版的漏率為 5 mTorr。\n"})
        old = runner.sources(dp)[0][0]
        _, parts = build({"a.md": "# 週報\n\n" + "\n\n".join(lost) + "\n"}, replace=True)
        new = next(i for i, *_ in runner.sources(dp) if i != old)
        row = next(r for r in report.build(dp) if r["source"] == new)
        [filled] = facts()
        assert (filled["payload"]["origin"], filled["payload"]["text"]) == ("program", f"週報：{lost[0]}")
        [node] = [r for r in storage.records(control.data_project(dp)["key"], "extract", new) if r["payload"].get("text") == lost[0]]
        assert [s["id"] for s in filled["lineage"]["support"]] == [node["id"]]
        checks = [c for r in storage.runs(control.data_project(dp)["key"], "densify") if r["unit"] == new for c in r["checks"]]
        assert [c["code"] for c in checks if c["target"] == node["id"]] == ["fact_content_lost"]  # 框架不再重複報 input_unaccounted
        assert row["codes"]["fact_content_lost"] == len([t for t in lost if "良率" not in t])
        assert row["status"] == ("complete" if switched else "partial") and storage.get(control.data_project(dp)["key"], old)["state"] == ("stale" if switched else "active")
        assert all((lost[0] in parts[n]) == switched and ("舊版" in parts[n]) != switched for n in ("evidence", "insights", "rag_chunks"))
        if not switched:
            assert "no_fact" in row["codes"] and "fact_content_lost" not in "".join(row["errors"])
            return
        key = control.data_project(dp)["key"]
        for again in ({}, {"b.md": "# 月報\n\n管路每 5 個月清洗一次。\n"}):
            build(again)
            assert [r["id"] for r in facts()] == [filled["id"]]
            [rel] = [r for r in storage.records(key, "cluster") if filled["id"] in r["payload"]["members"]]
            assert rel["payload"]["members"].count(filled["id"]) == 1
            said = [r for r in storage.records(key, "synthesize") if lost[0] in r["payload"]["statement"]]
            assert [[s["id"] for s in r["lineage"]["support"]] for r in said] == [[filled["id"]]]
    finally:
        runner.clean(dp)


@pytest.mark.parametrize("op, mode", [("replace", "summary"), ("remove", "summary"), ("restore", "summary"),
                                      ("replace", "no_summary"), ("replace", "fails")])  # mode：有 summary、只有 point、改版後 Synthesize 失敗
def test_no_part_keeps_words_of_the_old_file(stores, monkeypatch, tmp_path, op, mode):
    """預設 pipeline 的真 plugin（model 是假的）：主題的名稱與 note 抄了舊文件的數值與說法。
    取代、移除、還原之後，每個部件的全部文字與送給 model 的提示都沒有它們 [D260]。"""
    import re
    from kmp_platform import formats, gateway
    from .test_extract_text import facts_answer
    old, new, stay = "流量的門檻是 87.65 公升，由值班長核准。\n", "流量的門檻是 91.23 公升，由系統核准。\n", "管路每 5 個月清洗一次。\n\n接頭每 7 個月檢查一次。\n"
    broken, written, asked = [False], {}, []

    def fake(project, model, messages, *, allowed, cache=True, **options):
        p = messages[0]["content"][0]["text"]
        asked.append(p)
        if '"assign"' in p:
            answer = {"assign": [{"unit": u, "topic": "t1" if "t1 " in p else None} for u in re.findall(r"^(u\d+) ", p, re.M)]}
        elif '"topics"' in p:  # 提示裡有舊數值時，名稱與 note 都抄它
            answer = {"topics": [{"label": "流量 87.65 公升追蹤", "note": "流量的門檻 87.65 公升，由值班長核准"} if "87.65" in p else {"label": "冷卻水保養", "note": ""}]}
        elif '"insights"' in p:
            if broken[0]:
                raise ValueError("boom")
            facts = re.findall(r"^(f\d+) 〔[^〕]*〕 (.*)$", p, re.M)
            answer = {"insights": [{"kind": "point", "statement": t, "refs": [c]} for c, t in facts], "dropped": []}
            if mode != "no_summary":  # summary 照抄提示裡主題的文字，去掉數字，所以程式核對擋不下它
                topic = re.sub(r"[\d.]+", "", re.search(r"^\s*主題：(.*)$", p, re.M)[1])
                answer["insights"].append({"kind": "summary", "statement": f"整理{topic}", "refs": [c for c, _ in facts]})
        else:
            return facts_answer(p), model
        return json.dumps(answer, ensure_ascii=False), model
    real = formats.write
    monkeypatch.setattr(formats, "write", lambda kind, loc, items, **kw: (written.update({loc: items}), real(kind, loc, items, **kw))[1])
    monkeypatch.setattr(gateway, "call", fake)
    monkeypatch.setattr(gateway, "embed_model", lambda: None)
    monkeypatch.setattr(pipeline, "_plugins", {})
    dp = uniq("supersede")

    def build(files=None, **kw):
        for name, text in (files or {}).items():
            (tmp_path / name).write_text(text, encoding="utf-8")
        res = runner.build([tmp_path / name for name in files or {}], project=dp, profile={}, **kw)
        return res, {n: written[p["location"]] for n, p in artifact.parts(f"{dp}/knowledge", published=True)["parts"].items()}
    dump = lambda x: json.dumps(x, ensure_ascii=False)
    source = lambda state: next(i for i, s, f, _ in runner.sources(dp) if (s, f) == (state, "a.md"))
    try:
        if op == "restore":
            build({"a.md": new})
            build({"a.md": old}, replace=True)
            _, parts = build({"b.md": stay})
        else:
            _, parts = build({"a.md": old, "b.md": stay})
        assert all("87.65" in dump(parts[n]) for n in ("insights", "evidence", "okf_bundle", "rag_chunks"))
        [rel] = storage.records(control.data_project(dp)["key"], "cluster")
        assert "87.65" in rel["payload"]["note"] and "87.65" in rel["payload"]["label"] and "87.65" in dump(parts["topics"])
        asked.clear()
        broken[0] = mode == "fails"
        gone = source("有效")
        if op == "replace":
            res, parts = build({"a.md": new}, replace=True)
        else:
            pipeline.remove(dp, gone) if op == "remove" else pipeline.restore(dp, source("已被取代"))
            res, parts = build()
        assert parts.keys() == {"topics", "insights", "evidence", "sheets", "sheet_cards", "report"} | artifact.DERIVED.keys()
        for name, items in parts.items():
            assert not [w for w in ("87.65", "值班長", gone) if w in dump(items)], name
        assert any('"topics"' in p for p in asked) and not [w for w in ("87.65", "值班長") if w in dump(asked)]
        [topic] = parts["topics"]
        assert topic["payload"]["props"].get("description") == ("整理冷卻水保養（模型綜合，未經審核）" if mode == "summary" else None)
        assert "7 個月" in dump(parts["evidence"]) and ("91.23" in dump(parts["evidence"])) == (op != "remove")
        assert [f.split(":")[0] for f in res["failed"]] == (["core.synthesize.topics"] if mode == "fails" else [])
    finally:
        runner.clean(dp)
