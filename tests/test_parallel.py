"""同時執行多個處理單位 [D151]：相依順序、錯誤隔離、輸出與逐一執行逐筆相同。需要 deploy/compose.yaml 的儲存；不呼叫 model。"""
import time

import pytest

from kmp_platform import control, gateway, pipeline, storage
from kmp_platform.config import pg

from .acceptance.helpers import uniq

PLUGIN = """
import time
from kmp.plugin import Draft, StageResult

def run(ctx, inputs, prev, cfg):
    time.sleep(0.3)
    if any(ctx.blob.read(r["id"]) == b"bad" for r in inputs if r["type"] == "core/source@1"):
        raise ValueError("壞掉的文件")
    support = [{{"id": r["id"], "rev": r["version"]["rev"]}} for r in inputs]
    return StageResult(outputs=[Draft("{out}", {{"seen": [r["id"] for r in inputs]}}, support)])
"""


@pytest.fixture
def stores(monkeypatch, tmp_path):
    try:
        control.init()
    except Exception as exc:
        pytest.skip(f"儲存未啟動（docker compose -f deploy/compose.yaml up -d）：{type(exc).__name__}")
    monkeypatch.setattr(pipeline, "_plugins", {})
    # a、c 讀來源（同一輪），b 讀 a 的輸出（下一輪）
    for name, inp, out in (("a", "core/source@1", "test/a@0"), ("b", "test/a@0", "test/b@0"), ("c", "core/source@1", "test/c@0")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "manifest.yaml").write_text(
            f'name: t.{name}\nversion: "1"\nstage: extract\ninput_types: ["{inp}"]\noutput_types: ["{out}"]\n'
            "deterministic: true\nmodels: []\nunit_of_work: document\n", encoding="utf-8")
        (tmp_path / name / "__init__.py").write_text(PLUGIN.format(out=out), encoding="utf-8")
        pipeline.install_plugin(tmp_path / name)


def _project(tmp_path, contents):
    name = uniq("dp-par")
    storage.create_project(control.create_data_project(name, catalog_listed=False))
    for i, data in enumerate(contents):
        (tmp_path / f"d{i}.bin").write_bytes(data)
        pipeline.upload(name, tmp_path / f"d{i}.bin", classification="C", owner="u")
    return name


def _rounds(project, run):
    """與 driver.run_pipeline 相同的迴圈：每輪只跑 pending。回傳每輪的（項目, 秒數）。"""
    out = []
    while todo := [k for k, st in pipeline.plan(project).items() if st == "pending"]:
        t = time.time()
        run(project, todo)
        out.append((todo, time.time() - t))
    return out


def _dump(project):
    key = control.data_project(project)["key"]
    recs = [{**r, "version": {k: v for k, v in r["version"].items() if k != "at"}} for r in storage.records(key, "extract")]
    return recs, sorted((r["plugin"], r["unit"], r["status"], r["input_fp"], str(r["checks"])) for r in storage.runs(key, "extract"))


def test_parallel_matches_sequential(stores, tmp_path):
    dp = _project(tmp_path, [b"one", b"two", b"three", b"four"])
    sequential = _rounds(dp, lambda p, todo: [pipeline.run_unit(p, *k) for k in todo])
    before = _dump(dp)
    key = control.data_project(dp)["key"]
    pg().execute(f"delete from dp_{key}.records where stage = 'extract'; delete from dp_{key}.runs where stage = 'extract'")
    parallel = _rounds(dp, lambda p, todo: pipeline.run_units(p, todo, workers=8))
    assert [t for t, _ in parallel] == [t for t, _ in sequential]  # 同樣的輪次：b 等 a 提交後才執行
    assert {n for n, _ in parallel[0][0]} == {"t.a", "t.c"} and {n for n, _ in parallel[1][0]} == {"t.b"}
    assert _dump(dp) == before  # record（id、payload、lineage、產生順序）與 checks 逐筆相同
    assert parallel[0][1] < 0.3 * len(parallel[0][0]) / 2  # 8 個單位同時執行，不是 8 × 0.3 秒
    assert all(len(r["payload"]["seen"]) == 1 for r in before[0] if r["type"] == "test/b@0")  # b 讀到 a 的輸出


def test_failed_unit_does_not_lose_others(stores, tmp_path):
    dp = _project(tmp_path, [b"one", b"bad", b"three"])
    bad = [r["id"] for r in storage.records(control.data_project(dp)["key"], "acquire") if r["payload"]["filename"] == "d1.bin"][0]
    done = pipeline.run_units(dp, [k for k, st in pipeline.plan(dp).items() if st == "pending"], workers=4)
    assert {(r["plugin"], r["unit"]) for r in done if r["status"] != "ok"} == {("t.a", bad), ("t.c", bad)}
    assert sum(r["status"] == "ok" for r in done) == 4
    runs = {(r["plugin"], r["unit"]): r for r in storage.runs(control.data_project(dp)["key"], "extract")}
    assert runs["t.a", bad]["checks"][0] | {"detail": ""} == {"level": "error", "code": "ValueError", "target": bad, "detail": ""}
    assert len(storage.records(control.data_project(dp)["key"], "extract")) == 4  # 其他單位的輸出都已提交


def test_framework_error_names_unit_after_others_commit(stores, tmp_path, monkeypatch):
    dp = _project(tmp_path, [b"one", b"two"])
    todo = [k for k, st in pipeline.plan(dp).items() if st == "pending"]
    execute = pipeline._execute

    def flaky(project, name, unit, *args):
        if (name, unit) == todo[0]:
            raise ConnectionError("儲存連不上")
        return execute(project, name, unit, *args)
    monkeypatch.setattr(pipeline, "_execute", flaky)
    with pytest.raises(ConnectionError) as exc:
        pipeline.run_units(dp, todo, workers=4)
    assert f"{todo[0][0]}:{todo[0][1]}" in "".join(exc.value.__notes__)
    assert len(storage.runs(control.data_project(dp)["key"], "extract")) == len(todo) - 1  # 其餘單位都已提交


MAPPER = """
import time
from kmp.plugin import Draft, StageResult

def run(ctx, inputs, prev, cfg):
    slow = lambda x: time.sleep(0.2) or x * 2
    t = time.time()
    got = ctx.map(slow, range(8))
    fast = time.time() - t < 0.2 * 8 / 2  # 預設並行度 4：約 0.4 秒，不是 1.6 秒
    nested = ctx.map(lambda x: ctx.map(slow, [x, x + 1]), [1, 2])  # 巢狀呼叫不會卡住
    ctx.map(lambda e: ctx.ocr.read(e, b"", "image/png"), ["e1", "e2"])  # e1 較慢、較晚完成
    if cfg.get("boom"):
        ctx.map(lambda x: 1 / x, [1, 0, 2])
    support = [{"id": r["id"], "rev": r["version"]["rev"]} for r in inputs]
    return StageResult(outputs=[Draft("test/m@0", {"got": got, "nested": nested, "fast": fast}, support)])
"""


def test_ctx_map_keeps_order_and_runs_concurrently(stores, tmp_path, monkeypatch):
    monkeypatch.setattr(gateway, "ocr", lambda project, engine, *a, **k: time.sleep(0.3 if engine == "e1" else 0) or [])
    (tmp_path / "m").mkdir()
    (tmp_path / "m" / "manifest.yaml").write_text('name: t.m\nversion: "1"\nstage: extract\ninput_types: ["core/source@1"]\n'
                                                  'output_types: ["test/m@0"]\ndeterministic: true\nmodels: [e1, e2]\nunit_of_work: document\n'
                                                  'optional: true\nconfig_schema: {type: object, properties: {boom: {type: boolean}}}\n', encoding="utf-8")
    (tmp_path / "m" / "__init__.py").write_text(MAPPER, encoding="utf-8")
    pipeline.install_plugin(tmp_path / "m")
    dp = _project(tmp_path, [b"one"])
    unit = next(u for p, u in pipeline.plan(dp) if p == "t.m")
    assert pipeline.run_unit(dp, "t.m", unit)["status"] == "ok"
    rec = storage.records(control.data_project(dp)["key"], "extract", unit, "t.m")[0]
    out = rec["payload"]
    assert rec["version"]["producer"]["model"] == "e2"  # 依項目順序記下的最後一個，不是最後完成的
    assert out == {"got": [0, 2, 4, 6, 8, 10, 12, 14], "nested": [[2, 4], [4, 6]], "fast": True}
    res = pipeline._execute(dp, "t.m", unit, {"t.m": {"boom": True}}, False)  # 任一項丟出例外：整個單位失敗
    assert res["status"] == "failed" and res["checks"][0]["code"] == "ZeroDivisionError"


def test_outbound_calls_are_capped(stores, tmp_path, monkeypatch):
    (tmp_path / "o").mkdir()
    (tmp_path / "o" / "manifest.yaml").write_text('name: t.o\nversion: "1"\nstage: extract\ninput_types: ["core/source@1"]\n'
                                                  'output_types: ["test/o@0"]\ndeterministic: true\nmodels: [e]\nunit_of_work: document\n', encoding="utf-8")
    (tmp_path / "o" / "__init__.py").write_text(
        "from kmp.plugin import Draft, StageResult\n"
        "def run(ctx, inputs, prev, cfg):\n"
        "    n = len(ctx.map(lambda i: ctx.ocr.read('e', bytes([i]), 'image/png'), range(10)))\n"
        "    return StageResult(outputs=[Draft('test/o@0', {'n': n}, [{'id': r['id'], 'rev': 1} for r in inputs])])\n", encoding="utf-8")
    pipeline.install_plugin(tmp_path / "o")
    now, peak, lock = [0], [0], __import__("threading").Lock()

    def ocr(*args, **kwargs):
        with lock:
            now[0] += 1
            peak[0] = max(peak[0], now[0])
        time.sleep(0.05)
        with lock:
            now[0] -= 1
        return []
    monkeypatch.setattr(gateway, "ocr", ocr)
    dp = _project(tmp_path, [b"one", b"two"])
    todo = [k for k in pipeline.plan(dp) if k[0] == "t.o"]
    assert [r["status"] for r in pipeline.run_units(dp, todo, workers=8)] == ["ok", "ok"]
    assert peak[0] == pipeline.WORKERS  # 兩個單位各 10 張，同時進行中的呼叫不超過上限，且確實用滿
