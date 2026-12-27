"""服務斷線的單位一直待處理，補完之前不能發佈 [D253]。需要儲存，不呼叫 model。

plugin 與 env 沿用 test_supersede。s.topics 是選用的 Cluster，s.all 讀它的輸出。s.facts 是選用的，沒有 plugin 讀它的輸出。
"""
import pytest

from kmp_platform import artifact, pipeline, report, services, storage
from kmp_platform.config import pg

from .test_platform import stores  # noqa: F401
from .test_supersede import PARTS, _bump, env  # noqa: F401（env 是 fixture）

ALL = PARTS[:1]


def _run(env):
    return [r for _, done, _ in pipeline.run_rounds(env.dp) for r in done]


def _versions(env):
    return pg().execute("select count(*) as n from control.artifact_versions where name = %s", (f"{env.dp}/a",)).fetchone()["n"]


def _row(env, plugin, unit):
    return storage.run(env.key, plugin, unit)


def test_outage_never_becomes_failed_and_blocks_publish(env):  # noqa: F811
    """斷線 5 次仍是待處理。發佈拒絕並說明服務、單位數、檔案、補跑的方法。舊的版本不變。補完後含新的內容。"""
    env.put("a.txt", "甲一")
    env.drain()
    assert env.published() == ["甲一"]
    b = env.put("b.txt", "乙一")
    env.down.add("s.units")
    for n in range(1, 6):
        with pytest.raises(services.OutagePending):
            _run(env)
        row = _row(env, "s.units", b)
        assert (row["status"], row["checks"][0]["count"], pipeline.plan(env.dp)["s.units", b]) == ("unavailable", n, "pending")
        with pytest.raises(services.OutagePending) as exc:
            env.published()
    said = str(exc.value)
    assert all(t in said for t in (f"{env.dp}/a 沒有發佈，已發佈的版本不變", "服務 s.units 斷線：1 個單位", "檔案：b.txt", "補跑：", "用修好的檔取代它"))
    assert "a.txt" not in said and _versions(env) == 1
    env.down.clear()
    _run(env)
    assert env.published() == ["乙一", "甲一"] and pipeline.unfinished(env.dp) == []


def test_publish_waits_until_downstream_used_the_recovered_content(env):  # noqa: F811
    """斷線的單位補好了、下游還沒重做：這時的內容仍缺那一份，每一步都拒絕，直到 Compose 重做。之後的新文件不受影響。"""
    env.put("a.txt", "甲一")
    env.drain()
    b = env.put("b.txt", "乙一")
    pipeline.run_unit(env.dp, "s.extract", b)
    env.down.add("s.units")
    with pytest.raises(services.ServiceUnavailable):
        pipeline.run_unit(env.dp, "s.units", b)
    env.down.clear()
    assert pipeline.run_unit(env.dp, "s.units", b)["status"] == "ok"
    seen = []
    while True:
        try:
            seen.append(env.published())
        except services.OutagePending as exc:
            assert "下游單位還沒重做" in str(exc) and "同一份檔案每次" not in str(exc)
            seen.append("refused")
        if not env.step():
            break
    assert seen[0] == "refused" and seen[-1] == ["乙一", "甲一"] and ["甲一"] not in seen
    env.put("c.txt", "丙一")  # 一般的新文件還在處理：和之前一樣可以發佈
    assert env.published() == ["乙一", "甲一"]
    env.step()
    assert env.published() == ["乙一", "甲一"]


def test_downstream_that_read_before_the_recovery_is_not_done(env):  # noqa: F811
    """Compose 在補好之前讀輸入、在補好之後才提交（Dagster 同時執行）：仍算沒有重做。"""
    env.put("a.txt", "甲一")
    env.drain()
    env.down.add("s.topics")
    env.put("b.txt", "乙一")
    [pipeline.run_unit(env.dp, *k) for _ in range(4) for k in [next(k for k, s in pipeline.plan(env.dp).items() if s == "pending")]]
    unit = f"p_{env.key}"
    with pytest.raises(services.ServiceUnavailable):
        pipeline.run_unit(env.dp, "s.topics", unit)
    late = pipeline._execute(env.dp, "s.all", unit, {}, False)  # 選用的 plugin 斷線不擋下游執行，但內容不完整
    env.down.clear()
    pipeline.run_unit(env.dp, "s.topics", unit)
    pipeline._commit(env.dp, "s.all", unit, late)
    with pytest.raises(services.OutagePending, match="還沒重做"):
        env.published()
    env.drain()
    assert env.published() == ["乙一", "甲一"]


def test_optional_plugin_outage_blocks_until_turned_off(env):  # noqa: F811
    env.put("a.txt", "甲一")
    env.down.add("s.topics")
    with pytest.raises(services.OutagePending):
        _run(env)
    assert not storage.runs(env.key, "compose")  # run_rounds 不以不完整的輸入跑 project 層
    pipeline.run_unit(env.dp, "s.all", f"p_{env.key}")  # Dagster 會照跑下游：讀不到主題
    with pytest.raises(services.OutagePending, match=r"關閉選用的 plugin（s.topics）"):
        env.published()
    pipeline.set_profile(env.dp, {"s.topics": {"enabled": False}}, by="u")
    _run(env)
    assert env.published() == ["甲一"]


def test_only_what_affects_the_artifact_blocks(env):  # noqa: F811
    """s.facts 的輸出沒有人讀：不擋。s.tab 是必要的：它沒完成時 Compose 不執行，所以只發佈 all 也要擋。處理報告列出全部的狀態，也要擋。"""
    env.put("a.txt", "甲一")
    env.drain()
    env.down.add("s.facts")
    _bump("s.facts")
    with pytest.raises(services.ServiceUnavailable):
        env.drain()
    assert env.published() == ["甲一"]
    with pytest.raises(services.OutagePending, match="s.facts"):
        artifact.publish_parts(env.dp, f"{env.dp}/a", [*ALL, {"name": "report", "type": "files", "composer": report.COMPOSER}])
    env.down.symmetric_difference_update({"s.facts", "s.tab"})
    env.drain()
    env.put("b.txt", "乙一")
    with pytest.raises(services.OutagePending):
        _run(env)
    with pytest.raises(services.OutagePending, match="s.tab"):
        artifact.publish_parts(env.dp, f"{env.dp}/a", ALL)


def test_waiting_new_version_does_not_block(env):  # noqa: F811
    """新版斷線：舊版照常服務。同時上傳的其他文件照常進入內容，不必等新版。"""
    v1 = env.put("a.txt", "甲一")
    env.drain()
    env.poison.add("s.units")
    v2 = env.put("a.txt", "#甲二", supersedes=v1)
    env.put("b.txt", "乙一")
    _run(env)
    assert _row(env, "s.units", v2)["status"] == "unavailable" and pipeline.plan(env.dp)["s.units", v2] == "pending"
    assert env.published() == ["乙一", "甲一"] and env.state(v1) == "active"
    env.poison.clear()
    _run(env)
    assert env.published() == ["#甲二", "乙一"] and env.state(v1) == "stale"


def test_file_that_always_crashes_the_service_can_be_replaced(env):  # noqa: F811
    """一份檔案每次都讓服務當掉：其他文件照常處理 document 層。用修好的檔取代後就能發佈，不必先補好舊檔。"""
    env.poison.add("s.units")
    v1 = env.put("a.txt", "#壞檔")
    env.put("b.txt", "乙一")
    with pytest.raises(services.OutagePending):
        _run(env)
    assert [r["unit"] for r in storage.runs(env.key, "densify") if r["status"] == "ok" and r["unit"] != v1] and not storage.runs(env.key, "compose")
    with pytest.raises(services.OutagePending, match="檔案：a.txt"):
        env.published()
    env.put("a.txt", "修好", supersedes=v1)
    _run(env)
    assert env.state(v1) == "stale" and _row(env, "s.units", v1)["status"] == "unavailable"
    assert env.published() == ["乙一", "修好"]


def test_old_failed_outage_is_pending_again(env):  # noqa: F811
    """之前的規則滿 3 次記成 failed：當作待處理，補跑後正常。其他原因的 failed 不變。"""
    a = env.put("a.txt", "甲一")
    env.drain()
    row = _row(env, "s.units", a)
    old = lambda code: storage.mark_run(env.key, "densify", "s.units", a, row["input_fp"], "failed",
                                        [{"level": "error", "code": code, "target": a, "detail": "URLError"}])
    old("ValueError")
    assert pipeline.plan(env.dp)["s.units", a] == "failed" and pipeline.unfinished(env.dp) == []
    old("ServiceUnavailable")
    assert pipeline.plan(env.dp)["s.units", a] == "pending"
    with pytest.raises(services.OutagePending, match="s.units 使用的服務"):
        env.published()
    _run(env)
    assert env.published() == ["甲一"]


def test_same_named_plugin_error_is_a_plain_failure(env):  # noqa: F811
    """plugin 自己丟出同名的例外：記為失敗，不會被當成斷線而一直重跑。"""
    class ServiceUnavailable(Exception):
        pass

    def boom(*args):
        raise ServiceUnavailable
    manifest, _, defaults = pipeline._plugins["s.units"]
    pipeline._plugins["s.units"] = (manifest, boom, defaults)
    a = env.put("a.txt", "甲一")
    assert [r["status"] for r in _run(env) if r["plugin"] == "s.units"] == ["failed"]
    assert pipeline.plan(env.dp)["s.units", a] == "failed" and pipeline.unfinished(env.dp) == []


def test_units_no_longer_needed_do_not_block(env):  # noqa: F811
    """斷線之後輸入變成空的、上游改成失敗、plugin 不再安裝：都不再擋。"""
    a = env.put("a.txt", "甲一")
    env.put("b.txt", "乙一")
    env.poison.add("s.units")
    env.drain()
    env.down.add("s.units")
    _bump("s.units")
    with pytest.raises(services.OutagePending):
        _run(env)
    manifest, _, defaults = pipeline._plugins["s.units"]
    manifest["formats"] = ["md"]  # 不再處理 txt：沒有輸入，不呼叫服務就完成
    _run(env)
    assert _row(env, "s.units", a)["status"] == "ok" and pipeline.unfinished(env.dp) == []

    del manifest["formats"]
    with pytest.raises(services.OutagePending):
        _run(env)
    env.broken.add("s.extract")
    extract = pipeline._plugins["s.extract"]
    pipeline._plugins["s.extract"] = (extract[0] | {"version": "9"}, lambda *args: 1 / 0, {})
    _run(env)
    assert _row(env, "s.units", a)["status"] == "unavailable" and pipeline.unfinished(env.dp) == []  # 上游失敗：由處理報告列出

    pipeline._plugins["s.extract"] = extract
    env.down.symmetric_difference_update({"s.units", "s.facts"})
    _bump("s.facts")
    with pytest.raises(services.OutagePending):
        _run(env)
    pipeline._plugins.pop("s.facts")
    _run(env)
    assert _row(env, "s.facts", a)["status"] == "unavailable" and pipeline.unfinished(env.dp) == []


def test_process_without_plugins_still_refuses(env):  # noqa: F811
    """發佈的行程沒有載入 plugin：判斷不了上游，有效來源的斷線都算。"""
    env.put("a.txt", "甲一")
    env.down.add("s.facts")
    with pytest.raises(services.OutagePending):
        _run(env)
    pipeline._plugins.clear()
    with pytest.raises(services.OutagePending, match="檔案：a.txt"):
        env.published()


def test_chunk_set_refuses_too(env):  # noqa: F811
    """<project>/chunks 的一步發佈也經過同一個檢查。"""
    pipeline.install({"name": "core.compose.chunks", "version": "1", "stage": "compose", "input_types": ["x/unit@0"], "output_types": ["core/chunk@0"],
                      "deterministic": True, "models": [], "unit_of_work": "project"}, pipeline._plugins["s.all"][1], {})
    env.put("a.txt", "甲一")
    env.down.add("s.units")
    with pytest.raises(services.OutagePending):
        _run(env)
    with pytest.raises(services.OutagePending, match="chunks 沒有發佈"):
        artifact.publish(env.dp, f"{env.dp}/chunks")


def test_framework_error_is_not_hidden_by_an_outage(env, monkeypatch):  # noqa: F811
    """同一輪有斷線也有框架的錯誤：丟出框架的錯誤，不會當成斷線而繼續。"""
    a, b = env.put("a.txt", "甲一"), env.put("b.txt", "乙一")
    real = pipeline._execute

    def execute(project, name, unit, *args):
        if unit == b:
            raise OSError("儲存連不上")
        env.down.add("s.extract")
        return real(project, name, unit, *args)
    monkeypatch.setattr(pipeline, "_execute", execute)
    with pytest.raises(OSError):
        pipeline.run_units(env.dp, [("s.extract", a), ("s.extract", b)])
