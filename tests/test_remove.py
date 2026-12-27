"""移除一份來源：停用，不刪除 [D254]。需要儲存，不呼叫 model。plugin 與 env 沿用 test_supersede。"""
import runpy
import sys

import pytest

from kmp_platform import artifact, control, pipeline, report, services, storage
from kmp_platform.config import pg
from samples.pipeline import run as runner

from .test_outage import _run
from .test_platform import stores  # noqa: F401
from .test_supersede import env  # noqa: F401（env 是 fixture）


def _files(env):
    return {(f, s) for _, s, f, _ in runner.sources(env.dp)}


def test_removed_content_leaves_before_the_next_publish(env):  # noqa: F811
    """移除後每一步都試著發佈：只會是拒絕，或沒有它的內容。檔案的副本與已發佈的版本不變。"""
    a, b = env.put("a.txt", "甲一\n表一|1"), env.put("b.txt", "乙一")
    env.drain()
    env.published()
    snaps = lambda: [storage.get_blob(env.key, r["snapshot"]) for r in pg().execute(
        "select snapshot from control.artifact_versions where name = %s order by at", (f"{env.dp}/a",))]
    before = snaps()
    assert pipeline.remove(env.dp, a) is None
    seen = []
    while True:
        try:
            seen.append(env.published())
        except pipeline.VersionConflict as exc:
            assert a in str(exc) and "取代或移除" in str(exc)
            seen.append("refused")
        if not env.step():
            break
    assert seen[0] == "refused" and [s for s in seen if s != "refused"] and all(s in ("refused", ["乙一"]) for s in seen)
    assert snaps()[:1] == before and "甲一" in before[0].decode()  # 已發佈的版本不變
    assert storage.get_blob(env.key, f"sources/{a}").decode() == "甲一\n表一|1" and storage.records(env.key, "densify", a)  # 沒有刪除
    assert _files(env) == {("a.txt", "已移除"), ("b.txt", "有效")} and [r["source"] for r in report.build(env.dp)] == [b]
    assert a not in report.items(env.dp, env.key)[1]["payload"]["text"]
    [note] = next(r["checks"] for r in storage.runs(env.key, "acquire") if r["unit"] == a)
    assert (note["level"], note["code"]) == ("info", "source_removed")


def test_removing_the_file_that_crashes_a_service_unblocks_the_project(env):  # noqa: F811
    env.poison.add("s.units")
    bad = env.put("bad.txt", "#壞檔")
    env.put("b.txt", "乙一")
    with pytest.raises(services.OutagePending) as exc:
        _run(env)
    assert "run.py remove" in str(exc.value) and "只停用，不刪除" in str(exc.value)
    pipeline.remove(env.dp, bad)
    assert pipeline.unfinished(env.dp) == []
    _run(env)
    assert env.published() == ["乙一"] and storage.run(env.key, "s.units", bad)["status"] == "unavailable"


def test_recovered_mark_of_a_removed_source_does_not_block(env):  # noqa: F811
    env.put("a.txt", "甲一")
    env.drain()
    b = env.put("b.txt", "乙一")
    env.down.add("s.units")
    with pytest.raises(services.OutagePending):
        _run(env)
    env.down.clear()
    pipeline.run_unit(env.dp, "s.units", b)
    assert pipeline.unfinished(env.dp)  # 下游還沒用補好的內容重做
    pipeline.remove(env.dp, b)
    assert pipeline.unfinished(env.dp) == [] and env.published() == ["甲一"]


def test_removing_a_waiting_version_keeps_the_old_one(env):  # noqa: F811
    """舊版維持有效，不用重做。舊版又是最後一版：可以再取代、同名仍要選、可以還原被移除的那一版。"""
    v1 = env.put("a.txt", "甲一")
    env.drain()
    env.broken.add("s.extract")
    v2 = env.put("a.txt", "!甲二", supersedes=v1)
    env.drain()
    assert f"run.py remove {v2}" in next(n["detail"] for r in report.build(env.dp) if r["source"] == v2 for n in r["notes"])
    assert pipeline.remove(env.dp, v2) == v1
    assert set(pipeline.plan(env.dp).values()) == {"ok"} and env.published() == ["甲一"]
    assert _files(env) == {("a.txt", "有效"), ("a.txt", "已移除")}
    with pytest.raises(pipeline.VersionConflict, match="不是等待"):
        pipeline.accept(env.dp, v2)
    with pytest.raises(pipeline.VersionConflict, match=v1):
        env.put("a.txt", "甲三")
    with pytest.raises(pipeline.VersionConflict, match=f"{v2} 已移除.*取代 {v1}"):
        env.put("a.txt", "甲三", supersedes=v2)
    v3 = env.put("a.txt", "甲三", supersedes=v1)
    env.drain()
    assert env.published() == ["甲三"] and env.state(v1) == "stale"
    env.broken.clear()
    v4 = pipeline.restore(env.dp, v2)
    assert storage.get(env.key, v4)["payload"]["supersedes"] == v3
    env.drain()
    assert env.published() == ["!甲二"] and env.state(v3) == "stale"


def test_only_the_last_version_can_be_removed(env):  # noqa: F811
    """有新版在等待的舊版、中間的版本、已被取代的、重複移除、不存在的：說明原因，不改變任何東西。"""
    v1 = env.put("a.txt", "甲一")
    env.drain()
    v2 = env.put("a.txt", "甲二", supersedes=v1)
    v3 = env.put("a.txt", "甲三", supersedes=v2)
    for sid in (v1, v2):
        with pytest.raises(pipeline.VersionConflict, match=f"有新版 {v3}.*先移除 {v3}"):
            pipeline.remove(env.dp, sid)
    with pytest.raises(pipeline.VersionConflict, match="沒有來源"):
        pipeline.remove(env.dp, "v_000000000000")
    assert pipeline.remove(env.dp, v3) == v1  # v2 還在等待，v1 有效
    env.drain()
    assert env.published() == ["甲二"]
    with pytest.raises(pipeline.VersionConflict, match=f"已經被取代.*現在的版本是 {v2}"):
        pipeline.remove(env.dp, v1)
    with pytest.raises(pipeline.VersionConflict, match=f"之前已移除.*現在的版本是 {v2}"):
        pipeline.remove(env.dp, v3)
    assert pipeline.remove(env.dp, v2) is None
    with pytest.raises(pipeline.VersionConflict, match="之前已移除.*沒有有效的版本"):
        pipeline.remove(env.dp, v2)
    env.drain()
    assert env.published() == [] and {env.state(v) for v in (v1, v2, v3)} == {"stale"}  # 舊版不會自己回來


def test_remove_the_last_source_and_restore(env):  # noqa: F811
    a = env.put("a.txt", "甲一\n表一|1")
    env.drain()
    pipeline.remove(env.dp, a)
    env.drain()
    assert env.published() == [] and pipeline.pending(env.dp) == [] and not storage.records(env.key, "cluster")
    assert artifact.build(f"{env.dp}/a").endswith("-b1") and len(report.items(env.dp, env.key)) == 2
    new = pipeline.restore(env.dp, a)  # 沒有舊版要等：立刻是有效的來源
    assert pipeline.inactive(env.key) == {a}
    env.drain()
    assert env.published() == ["甲一", "表一|1", "表一|1"]
    with pytest.raises(pipeline.VersionConflict, match=f"已移除.*取代 {new}"):  # 仍是同一份文件：不能再接一份
        env.put("a.txt", "甲二", supersedes=a)


def test_upload_after_remove(env):  # noqa: F811
    """移除後同名、同內容的檔都當成新文件，不用選。這時還原舊的一份會讓兩份並存，所以拒絕。"""
    a = env.put("a.txt", "甲一")
    env.drain()
    pipeline.remove(env.dp, a)
    same = env.put("a.txt", "甲一")
    env.drain()
    assert env.published() == ["甲一"]
    pipeline.remove(env.dp, same)
    b = env.put("a.txt", "甲二")
    env.drain()
    assert env.published() == ["甲二"]
    with pytest.raises(pipeline.VersionConflict, match=f"同名的來源 {b}"):
        pipeline.restore(env.dp, a)
    pipeline.remove(env.dp, b)
    pipeline.restore(env.dp, a)
    env.drain()
    assert env.published() == ["甲一"]
    c = env.put("c.txt", "丙一")
    pipeline.remove(env.dp, c)
    env.put("c-修好.txt", "丙二", supersedes=c)  # 指定取代已移除的來源：是同一份文件，立刻生效
    env.drain()
    assert env.published() == ["丙二", "甲一"]


def test_remove_while_units_are_running(env):  # noqa: F811
    """移除時正在執行的單位之後才提交：發佈仍拒絕，重做後沒有它的內容。已排定的 document 單位照常結束，不影響內容。"""
    env.put("a.txt", "甲一")
    env.drain()
    b = env.put("b.txt", "乙一")
    env.drain()
    _, late = pipeline._execute(env.dp, "s.units", b, {}, False), pipeline._execute(env.dp, "s.all", f"p_{env.key}", {}, False)
    pipeline.remove(env.dp, b)
    pipeline._commit(env.dp, "s.units", b, _)
    pipeline._commit(env.dp, "s.all", f"p_{env.key}", late)
    with pytest.raises(pipeline.VersionConflict, match=b):
        env.published()
    assert pipeline.run_unit(env.dp, "s.extract", b)["status"] == "ok" and ("s.extract", b) not in pipeline.plan(env.dp)
    env.drain()
    assert env.published() == ["甲一"]


def test_remove_during_the_switch_never_loses_both_versions(env, monkeypatch):  # noqa: F811
    """平台判斷新版可以切換之後、停用舊版之前，人移除了新版：舊版仍有效。"""
    v1 = env.put("a.txt", "甲一")
    env.drain()
    v2 = env.put("a.txt", "甲二", supersedes=v1)
    for name in ("s.extract", "s.units", "s.facts", "s.tab"):
        pipeline.run_unit(env.dp, name, v2)
    real = pipeline.obstacles

    def obstacles(*args):
        out = real(*args)
        assert out == ([], [])
        pipeline.remove(env.dp, v2)
        return out
    with monkeypatch.context() as m:
        m.setattr(pipeline, "obstacles", obstacles)
        pipeline.plan(env.dp)
    assert (env.state(v1), env.state(v2)) == ("active", "stale") and env.published() == ["甲一"]


def test_dagster_redoes_the_same_input_after_a_remove(env, monkeypatch):  # noqa: F811
    """移除後的輸入和上傳之前相同，指紋也相同。run key 仍要不同，否則 Dagster 去重後不會重做。"""
    import kmp_dagster
    seen, ran = set(), []

    def sensor():  # 模擬 Dagster：同一個 run key 只執行一次
        while new := [r for r in kmp_dagster.run_requests([env.dp])[0] if r.run_key not in seen]:
            for r in new:
                seen.add(r.run_key)
                name = r.asset_selection[0].path[1].replace("_", ".", 1)
                ran.append(name)
                pipeline.run_unit(env.dp, name, r.partition_key.rsplit("/", 1)[1])
    env.put("a.txt", "甲一")
    sensor()
    assert env.published() == ["甲一"]
    b = env.put("b.txt", "乙一")
    sensor()
    assert env.published() == ["乙一", "甲一"]
    ran.clear()
    pipeline.remove(env.dp, b)
    sensor()
    assert env.published() == ["甲一"] and set(ran) == {"s.topics", "s.all"} and pipeline.pending(env.dp) == []


def test_run_py_remove(env, monkeypatch, capsys):  # noqa: F811
    v1 = env.put("a.txt", "甲一")
    env.drain()
    v2 = env.put("a.txt", "甲二", supersedes=v1)

    def cli(*args):
        monkeypatch.setenv("KMP_PROJECT", env.dp)
        monkeypatch.setattr(sys, "argv", ["run.py", *args])
        with pytest.raises(SystemExit) as exc:
            runpy.run_path(str(runner.REPO / "samples" / "pipeline" / "run.py"), run_name="__main__")
        return exc.value.code, capsys.readouterr().out
    code, out = cli("remove", v2)
    assert not code and "只停用，不刪除" in out and f"舊版 {v1} 維持有效" in out and f"restore {v2}" in out
    code, out = cli("remove", v1)
    assert not code and "release 新的版本才改變" in out
    assert "已移除" in cli("sources")[1] and "之前已移除" in cli("remove", v1)[0] and "用法" in cli("remove")[0]
