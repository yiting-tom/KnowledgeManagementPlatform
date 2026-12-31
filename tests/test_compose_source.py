"""Project 層的 plugin 直接讀上傳的檔 [D295]：提供者已有自己的 pipeline，只寫一支 Compose 讀它輸出的 JSON。需要儲存，不呼叫 model。

env 來自 test_supersede：平台同時裝了 Extract、Densify、Cluster、Compose 的 plugin，它們只處理 txt 與 md。
"""
import json

import pytest

import kmp_service
from kmp.plugin import Check, Draft, StageResult
from kmp_dagster import ACQUIRE, _upstream
from kmp_platform import artifact, control, pipeline, report, services, storage
from kmp_platform.config import pg

from .acceptance.helpers import REPO, uniq
from .test_platform import stores  # noqa: F401（stores 是 fixture）
from .test_services import _serve
from .test_supersede import env  # noqa: F401（env 是 fixture）

NAME = "g.graph"
MANIFEST = {"name": NAME, "version": "1", "stage": "compose", "input_types": ["core/source@1"], "output_types": ["core/graph.node@0"],
            "deterministic": True, "models": [], "unit_of_work": "project", "formats": ["json"]}
CODE = """
import json
from kmp.plugin import Draft, StageResult

def run(ctx, inputs, prev, cfg):
    return StageResult(outputs=[
        Draft("core/graph.node@0", {"key": n, "kind": "機台", "props": {}}, [{"id": r["id"], "rev": r["version"]["rev"], "locator": {"page": 1, "kind": "document"}}])
        for r in inputs for n in json.loads(ctx.blob.read(r["id"]))["nodes"]])
"""
graph = lambda *nodes: json.dumps({"nodes": nodes})


def _install(locator={"page": 1, "kind": "document"}, **over):
    def run(ctx, inputs, prev, cfg):
        assert {r["type"] for r in inputs} <= {"core/source@1", "x/unit@0"}
        return StageResult(outputs=[Draft("core/graph.node@0", {"key": n, "kind": "機台", "props": {}},
                                          [{"id": r["id"], "rev": r["version"]["rev"]} | ({"locator": locator} if locator else {})])
                                    for r in inputs if r["type"] == "core/source@1" for n in json.loads(ctx.blob.read(r["id"]))["nodes"]])
    pipeline.install({k: v for k, v in (MANIFEST | over).items() if v is not None}, run, {})


def _service(env, tmp_path, code=CODE):  # noqa: F811
    d = tmp_path / "svc"
    d.mkdir()
    name = f"{uniq('g')}.graph"
    (d / "manifest.yaml").write_text(json.dumps(MANIFEST | {"name": name}), encoding="utf-8")
    (d / "__init__.py").write_text(code, encoding="utf-8")
    server, url = _serve(kmp_service.app(d))
    services.register_service(url, project=env.dp, by="t")
    return name, server


@pytest.fixture(params=["builtin", "service"])
def composer(env, tmp_path, request):  # noqa: F811
    if request.param == "builtin":
        _install()
        yield NAME
        return
    name, server = _service(env, tmp_path)
    yield name
    server.shutdown()
    server.server_close()
    services.remove_service(name, by="t")


def keys(env, name=NAME):  # noqa: F811
    return sorted(r["payload"]["key"] for r in storage.records(env.key, "compose", plugin=name))


def publish(env, name=NAME):  # noqa: F811
    version = artifact.publish_parts(env.dp, f"{env.dp}/a", [{"name": "graph", "type": "graph", "composer": name}])
    snap = pg().execute("select snapshot from control.artifact_versions where name = %s and version = %s", (f"{env.dp}/a", version)).fetchone()["snapshot"]
    return sorted(json.loads(ln)["payload"]["key"] for ln in storage.get_blob(env.key, snap).splitlines())


row = lambda env, sid: next(r for r in report.build(env.dp) if r["source"] == sid)  # noqa: F811


def test_reads_the_source_replaces_it_and_clears_it(env, composer):  # noqa: F811
    """裝了 Extract、Densify 時讀得到來源。新版換掉舊版，移除後清掉。其他檔照常走內建 pipeline。"""
    env.put("a.md", "甲一")
    v1 = env.put("g.json", graph("EX-07", "EX-08"))
    env.drain()
    assert keys(env, composer) == ["EX-07", "EX-08"] and env.text() == ["甲一"]
    assert {i for r in storage.records(env.key, "compose", plugin=composer) for i in storage.input_ids(env.key, r)} == {v1}  # 沒有 a.md
    assert publish(env, composer) == ["EX-07", "EX-08"]
    assert row(env, v1)["status"] == "complete" and composer in row(env, v1)["notes"][0]["detail"]

    v2 = env.put("g.json", graph("EX-09"), supersedes=v1)
    env.drain()
    assert (env.state(v1), env.state(v2)) == ("stale", "active") and keys(env, composer) == publish(env, composer) == ["EX-09"]

    pipeline.remove(env.dp, v2)
    with pytest.raises(pipeline.VersionConflict):  # 還沒重跑
        publish(env, composer)
    env.drain()
    assert keys(env, composer) == [] and env.text() == ["甲一"]


def test_broken_new_version_blocks_publish_until_restored(env, composer):  # noqa: F811
    v1 = env.put("g.json", graph("EX-07"))
    env.drain()
    publish(env, composer)
    current = lambda: pg().execute("select current from control.artifacts where name = %s", (f"{env.dp}/a",)).fetchone()["current"]
    before = current()
    v2 = env.put("g.json", "{壞掉", supersedes=v1)
    env.drain()
    assert env.state(v1) == "stale" and keys(env, composer) == ["EX-07"]  # 沒有 document 層可以先檢查，所以已經換版。舊輸出留著
    with pytest.raises(pipeline.VersionConflict, match=f"失敗的 plugin：{composer}（JSONDecodeError"):
        publish(env, composer)
    assert current() == before
    bad = row(env, v2)
    assert bad["status"] == "failed" and "JSONDecodeError" in bad["notes"][0]["detail"]
    v3 = pipeline.restore(env.dp, v1)
    env.drain()
    assert (env.state(v2), env.state(v3)) == ("stale", "active") and publish(env, composer) == ["EX-07"]


def test_formats_filter_only_the_sources(env):  # noqa: F811
    env.put("a.md", "甲一")
    j = env.put("g.JSON", graph("EX-07"))
    env.drain()
    view = lambda **m: sorted((r["type"], r["payload"].get("filename")) for r in pipeline._raw_inputs(env.key, MANIFEST | m, f"p_{env.key}"))
    assert view() == [("core/source@1", "g.JSON")]
    assert view(formats=None) == [("core/source@1", "a.md"), ("core/source@1", "g.JSON")]
    assert view(input_types=["core/source@1", "x/unit@0"]) == [("core/source@1", "g.JSON"), ("x/unit@0", None)]  # 其他 type 不過濾
    assert view(input_types=["x/unit@0"]) == [("x/unit@0", None)]
    assert "core/source@1" not in {t for t, _ in view(input_types=["*"], formats=None)}  # 萬用字元不算宣告：以前讀不到的，升級後也讀不到
    assert view(stage="cluster") == [("core/source@1", "g.JSON")]
    pipeline.remove(env.dp, j)
    assert view() == []


def test_other_plugins_keep_their_inputs_and_fingerprints(env):  # noqa: F811
    env.put("a.md", "甲一")
    env.put("g.json", graph("EX-07"))
    env.drain()
    before = {k: r["input_fp"] for stage in pipeline.STAGES[1:] for r in storage.runs(env.key, stage) for k in [(r["plugin"], r["unit"])]}
    assert ("s.all", f"p_{env.key}") in before and not any(p != "s.all" and u.startswith("p_") for p, u in before if p != "s.topics")
    _install()
    assert {k for k, s in pipeline.plan(env.dp).items() if s != "ok"} == {(NAME, f"p_{env.key}")}  # 只有新的 plugin 要執行
    for (name, unit), fp in before.items():
        m = pipeline._plugins[name][0]
        assert fp == pipeline._input_fp(m, {}, pipeline._raw_inputs(env.key, m, unit))
    assert _upstream(NAME) == [ACQUIRE] and ACQUIRE not in _upstream("s.all")  # Dagster 的上游圖


@pytest.mark.parametrize("case", ["no_reader", "other_format", "turned_off", "claimed"])
def test_new_version_that_nobody_reads_never_replaces(env, case):  # noqa: F811
    """沒有 plugin 讀得到、直接讀它的 plugin 已關閉，或有 document 層 plugin 處理卻沒有結果：舊版維持有效，人也不能接受。"""
    if case != "no_reader":
        _install(optional=True, formats=["json"] if case != "claimed" else ["json", "txt"])
    first, name = ("g.json", "g.bin") if case == "other_format" else ("g.json", "g.txt") if case == "claimed" else ("g.json", "g.json")
    v1 = env.put(first, graph("EX-07"))
    env.drain()
    if case == "turned_off":
        pipeline.set_profile(env.dp, {NAME: {"enabled": False}}, by="t")
    if case == "claimed":
        env.broken.add("s.extract")
        env.put(name, "!壞", supersedes=v1)
    else:
        env.put(name, graph("EX-08"), supersedes=v1)
    env.drain()
    v2 = next(i for i in pipeline._sources(env.key) if i != v1)
    assert env.state(v1) == "active"
    with pytest.raises(pipeline.VersionConflict, match="還不能接受"):
        pipeline.accept(env.dp, v2)
    assert keys(env) == ([] if case in ("no_reader", "turned_off") else ["EX-07"])


def test_support_without_a_locator_is_still_protected(env):  # noqa: F811
    """依據只寫來源的 id、沒有寫位置時，換版與移除的保護照樣有效。"""
    _install(locator=None)
    v1 = env.put("g.json", graph("EX-07"))
    env.drain()
    env.put("g.json", "{壞掉", supersedes=v1)
    env.drain()
    with pytest.raises(pipeline.VersionConflict):
        publish(env)
    v3 = pipeline.restore(env.dp, v1)
    env.drain()
    pipeline.remove(env.dp, v3)
    env.drain()
    assert keys(env) == []


def test_service_locator_without_a_page_only_fails_that_unit(env, tmp_path):  # noqa: F811
    """位置少了 page 時，那個單位失敗，其他 plugin 照常。不會中斷整輪執行。"""
    name, server = _service(env, tmp_path, CODE.replace('"page": 1, ', ""))
    try:
        env.put("a.md", "甲一")
        v1 = env.put("g.json", graph("EX-07"))
        env.drain()
        assert env.text() == ["甲一"] and f"{name} bad_response" in row(env, v1)["notes"][0]["detail"]
    finally:
        server.shutdown()
        server.server_close()
        services.remove_service(name, by="t")


def test_error_check_of_the_direct_reader_shows_in_the_report(env):  # noqa: F811
    """plugin 自己略過壞的檔時，執行是成功的。處理報告仍要看得到。"""
    pipeline.install(MANIFEST, lambda ctx, inputs, prev, cfg: StageResult(checks=[Check("error", "bad_graph", inputs[0]["id"], "機密原文")]), {})
    v1 = env.put("g.json", "{壞掉")
    env.drain()
    got = row(env, v1)
    assert got["status"] == "partial" and f"{NAME} bad_graph" in got["notes"][0]["detail"] and "機密" not in json.dumps(got, ensure_ascii=False)


@pytest.fixture
def aas(env):  # noqa: F811
    """真的 core.extract.aas 與 core.densify.basic，加上直接讀 JSON 的 Compose。"""
    pipeline._plugins.clear()
    for n in ("extract_aas", "densify_basic", "compose_sheets"):
        pipeline.install_plugin(REPO / "plugins" / n)
    _install()
    return env


def test_turning_off_aas_lets_the_json_through(aas):
    """沒有關閉 AAS 時，它拒收別的 JSON：第一版讀得到，但報告是 failed，新版不能取代舊版。關閉後就正常。"""
    v1 = aas.put("g.json", graph("EX-07"))
    aas.drain()
    v2 = aas.put("g.json", graph("EX-08"), supersedes=v1)
    aas.drain()
    assert row(aas, v1)["status"] == row(aas, v2)["status"] == "failed" and row(aas, v1)["codes"] == {"json_not_aas": 1}
    assert aas.state(v1) == "active" and keys(aas) == ["EX-07"]
    with pytest.raises(pipeline.VersionConflict, match="沒有輸出"):
        pipeline.accept(aas.dp, v2)
    pipeline.set_profile(aas.dp, {"core.extract.aas": {"enabled": False}}, by="t")
    aas.drain()
    assert aas.state(v1) == "stale" and keys(aas) == ["EX-08"] and row(aas, v2)["status"] == "complete"


def test_optional_aas_still_protects_its_users(aas):
    """AAS 是選用的，失敗時仍看得到，壞的新版仍不能取代好的舊版，人也不能接受。"""
    del pipeline._plugins[NAME]
    good = (REPO / "samples" / "aas" / "pump-line.json").read_text(encoding="utf-8")
    v1 = aas.put("p.json", good)
    aas.drain()
    rows = storage.records(aas.key, "compose", plugin="core.compose.sheets")
    v2 = aas.put("p.json", good[:-20], supersedes=v1)
    aas.drain()
    assert rows and storage.records(aas.key, "compose", plugin="core.compose.sheets") == rows and aas.state(v1) == "active"
    assert row(aas, v2)["status"] == "failed" and row(aas, v2)["errors"] and row(aas, v1)["status"] == "complete"
    with pytest.raises(pipeline.VersionConflict, match="沒有輸出"):
        pipeline.accept(aas.dp, v2)
