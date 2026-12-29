"""紀錄 id 用雜湊前 32 碼，內容不同的兩筆不共用 id，舊的 8 碼 id 沿用 [D274]。需要儲存，不呼叫 model。

用假的雜湊強制相撞。FULL：全部的內容都得到同一個雜湊。SHORT：只有前 8 碼相同，後面是真的雜湊。
"""
from types import SimpleNamespace

import pytest

from kmp.plugin import Draft, StageResult
from kmp_platform import control, pipeline, storage
from kmp_platform.config import pg

from .acceptance.helpers import uniq
from .test_platform import stores  # noqa: F401（stores 是 fixture）

REAL = pipeline.record_hash
FULL = lambda *a: "c" * 64
SHORT = lambda *a: "c" * 8 + REAL(*a)[8:]
A, B = {"text": "甲"}, {"text": "乙"}
# 經過 jsonb 往返後寫法或型別會變的值
ODD = {"e20": 1e20, "e23": 1e23, "one": 1.0, "neg0": -0.0, "tiny": 5e-324, "small": 1e-7, "max": 1.7976931348623157e308, "sum": 0.1 + 0.2,
       "big": 2**70, "tuple": (1, (2.0, "x")), "keys": {1: "a", 2.5: "b", 1e20: "c"}, "none": {None: 1}, "bool": {True: False}, "text": "é\u2028\\\"1.0"}


@pytest.fixture
def env(stores, tmp_path, monkeypatch):  # noqa: F811
    out, page = {"r.a": [], "r.b": []}, [1]

    def plugin(name):
        def run(ctx, inputs, prev, cfg):
            src = {"id": inputs[0]["id"], "rev": 1, "locator": {"page": page[0]}}
            return StageResult(outputs=[Draft("x/rec@0", p, [src]) for p in out[name]])
        return run

    def install(name, version="1"):
        pipeline._plugins.pop(name, None)
        pipeline.install({"name": name, "version": version, "stage": "extract", "input_types": ["core/source@1"], "output_types": ["x/rec@0"],
                          "deterministic": True, "models": [], "unit_of_work": "document"}, plugin(name), {})

    monkeypatch.setattr(pipeline, "_plugins", {})
    install("r.a"), install("r.b")
    dp = uniq("recid")
    key = control.create_data_project(dp, catalog_listed=False)
    storage.create_project(key)
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    sid = pipeline.upload(dp, tmp_path / "a.txt", classification="C", owner="u")

    def run(*payloads, name="r.a"):
        out[name] = list(payloads)
        return pipeline.run_unit(dp, name, sid)["status"]

    def legacy(*payloads, name="r.a"):
        """用 D274 之前的 8 碼 id 存一次執行的輸出。"""
        out[name] = list(payloads)
        res = pipeline._execute(dp, name, sid, {}, False)
        for r in res["records"]:
            head, h = r["id"].rsplit("-", 1)
            h, dot, n = h.partition(".")
            r["id"] = f"{head}-{h[:8]}{dot}{n}"
        pipeline._commit(dp, name, sid, res)

    def live(name="r.a"):
        return [(r["id"].rsplit("-", 1)[1], r["payload"]) for r in storage.records(key, "extract", sid, name)]

    rows = lambda: [(r["id"].rsplit("-", 1)[-1], r["rev"], r["doc"]["payload"]) for r in pg().execute(
        f"select id, rev, doc from dp_{key}.records where stage = 'extract' order by seq")]
    checks = lambda name="r.a": storage.run(key, name, sid)["checks"]
    yield SimpleNamespace(dp=dp, key=key, sid=sid, run=run, legacy=legacy, live=live, rows=rows, checks=checks, install=install, page=page)
    storage.drop_project(key)
    pg().execute("delete from control.data_projects where name = %s", (dp,))


def _collided(env, name="r.a"):
    [c] = env.checks(name)
    return (c["level"], c["code"], c["target"]) == ("error", "record_id_collision", f"{env.sid}/n-{'c' * 32}") and "甲" not in str(c) and "乙" not in str(c)


def test_new_ids_have_32_chars(env):
    assert env.run(A, B) == "ok"
    assert [i for i, _ in env.live()] == [REAL("x/rec@0", p, [env.sid])[:32] for p in (A, B)]


def test_collision_inside_one_run_fails_the_unit(env, monkeypatch):
    """同一次執行有兩筆內容不同、id 相同：整個單位失敗，上一次的輸出留著。"""
    assert env.run({"text": "前"}) == "ok"
    before = env.live()
    monkeypatch.setattr(pipeline, "record_hash", FULL)
    assert env.run(A, B) == "failed" and _collided(env)
    assert env.live() == before and len(env.rows()) == 1
    assert pipeline.plan(env.dp)["r.a", env.sid] == "failed"


def test_collision_across_runs_never_writes_a_new_rev(env, monkeypatch):
    """lineage 不同：從前把新內容寫成舊紀錄的 rev 2。"""
    monkeypatch.setattr(pipeline, "record_hash", FULL)
    assert env.run(A) == "ok"
    env.page[0] = 2
    assert env.run(B) == "failed" and _collided(env)
    assert env.live() == [("c" * 32, A)] and env.rows() == [("c" * 32, 1, A)]


def test_collision_with_equal_lineage_is_not_silent(env, monkeypatch):
    """lineage、acl、producer 都相同：從前留下舊內容，狀態是 ok，新內容遺失。"""
    monkeypatch.setattr(pipeline, "record_hash", FULL)
    assert env.run(A) == "ok"
    assert env.run(B) == "failed" and _collided(env)
    assert env.rows() == [("c" * 32, 1, A)]


def test_collision_between_two_plugins_of_a_unit(env, monkeypatch):
    monkeypatch.setattr(pipeline, "record_hash", FULL)
    assert env.run(A) == "ok"
    assert env.run(B, name="r.b") == "failed" and _collided(env, "r.b")
    assert env.live() == [("c" * 32, A)] and env.live("r.b") == [] and len(env.rows()) == 1


def test_8_char_ids_are_reused(env, monkeypatch):
    """內容相同：沿用 8 碼 id 與序號，重跑不寫入新的 rev。新舊兩組 id 一次讀完。"""
    env.legacy(A, B, A, ODD)
    before, asked, latest = env.rows(), [], storage.latest
    a, b, odd = (REAL("x/rec@0", p, [env.sid])[:8] for p in (A, B, ODD))
    assert [i for i, *_ in before] == [a, b, f"{a}.2", odd]
    monkeypatch.setattr(storage, "latest", lambda key, ids: asked.append(ids) or latest(key, ids))
    for _ in range(2):
        assert env.run(A, B, A, ODD) == "ok" and env.rows() == before
    assert [len(ids) for ids in asked] == [8, 8]
    assert env.run(A, B, A, ODD, {"text": "丙"}) == "ok"  # 只有新的內容用 32 碼
    assert env.rows()[:4] == before and [len(i) for i, *_ in env.rows()[4:]] == [32]
    env.install("r.a", "2")  # producer 改變：同一個 8 碼 id 的新 rev
    assert env.run(A) == "ok" and env.rows()[5:] == [(a, 2, A)]


def test_8_char_collision_uses_a_32_char_id(env, monkeypatch):
    """8 碼撞到不同的內容：新內容用 32 碼，舊紀錄不改寫，再跑結果不變。"""
    monkeypatch.setattr(pipeline, "record_hash", SHORT)
    long = lambda p: SHORT("x/rec@0", p, [env.sid])[:32]
    env.legacy(A)
    for _ in range(2):
        assert env.run(B) == "ok"
        assert env.live() == [(long(B), B)] and env.rows() == [("c" * 8, 1, A), (long(B), 1, B)]
    for _ in range(2):  # 兩筆都在：各用各的 id
        assert env.run(B, A) == "ok"
        assert env.live() == [("c" * 8, A), (long(B), B)] and len(env.rows()) == 2
    assert env.run(B, name="r.b") == "ok" and env.rows()[:2] == [("c" * 8, 1, A), (long(B), 1, B)]


def test_old_sequence_that_hid_a_collision(env, monkeypatch):
    """從前不同的內容撞到 8 碼時加了序號（甲、乙.2、乙.3）：每筆仍得到不同的 id，內容不變。"""
    monkeypatch.setattr(pipeline, "record_hash", SHORT)
    env.legacy(A)
    row = storage.records(env.key, "extract", env.sid)[0]
    old = [row | {"id": f"{env.sid}/n-{'c' * 8}{tail}", "payload": p} for tail, p in (("", A), (".2", B), (".3", B))]
    storage.commit(env.key, "extract", "r.a", env.sid, old, "x", "ok", [])
    for _ in range(2):
        assert env.run(A, B, B) == "ok"
        assert sorted(env.live(), key=str) == sorted([("c" * 8, A), (SHORT("x/rec@0", B, [env.sid])[:32], B), ("c" * 8 + ".2", B)], key=str)


def test_equal_content_still_gets_a_sequence(env):
    h = REAL("x/rec@0", A, [env.sid])[:32]
    for _ in range(2):
        assert env.run(A, A, A) == "ok"
        assert env.rows() == [(h, 1, A), (f"{h}.2", 1, A), (f"{h}.3", 1, A)]


def test_jsonb_round_trip_is_not_a_collision(env):
    """PostgreSQL jsonb 會改寫數字、tuple 與鍵。內容相同時，重跑不可以變成失敗。"""
    for _ in range(3):
        assert env.run(ODD, ODD) == "ok" and env.checks() == [] and len(env.rows()) == 2
    stored = env.rows()[0][2]
    assert stored != ODD and type(stored["e20"]) is int  # 樣本確實有被改寫的值


@pytest.mark.parametrize("x, y, same", [
    (1e20, 10**20, True), (1e23, 10**23, True), (1.0, 1, True), (-0.0, 0.0, True), ((1, 2), [1, 2], True), ({1: "a"}, {"1": "a"}, True),
    (1, True, False), (0, False, False), (1, "1", False), (None, "null", False), (2**53, 2**53 + 1, False), (0.1, 0.1 + 1e-17 * 2, False),
    ([1, 2], [2, 1], False), ([1], 1, False), ({}, [], False), ("a", "A", False)])
def test_same_content(x, y, same):
    form = lambda v, ids=("s1", "s2"), t="t@0": pipeline._content(t, {"v": v}, [{"id": i} for i in ids])
    assert (form(x) == form(y)) is same
    assert form(x) == form(x, ("s2", "s1")) and form(x) != form(x, ("s1",)) and form(x) != form(x, t="t@1")
