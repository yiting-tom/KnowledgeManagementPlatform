"""發佈、做加工版本、release 分開 [D235, D236]：資料提供者 release 一個完成的加工版本，取用方才讀得到。需要儲存，未啟動時略過；不呼叫 model。"""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from kmp_platform import access, artifact, control, driver, formats, gateway, mcp_server, storage
from kmp_platform.config import milvus, pg, s3

from .acceptance.helpers import uniq
from .test_platform import stores  # noqa: F401（stores 是 fixture）

REPORT = [{"name": "report", "type": "files", "composer": "core.platform.report"}]  # 由平台產生的部件，不用跑 pipeline


@pytest.fixture
def art(stores):  # noqa: F811
    """一個空的 project 與成品名稱。測完連同成品一起刪掉。"""
    dp = uniq("dp")
    storage.create_project(control.create_data_project(dp, catalog_listed=False))
    yield dp, f"{dp}/report"
    for name in (f"{dp}/report", f"{dp}/chunks"):
        artifact.drop(name)
    storage.drop_project(control.data_project(dp)["key"])
    pg().execute("delete from control.data_projects where name = %s", (dp,))


def _log(name):
    return [(f"{r['version']}-b{r['build']}", r["by"]) for r in pg().execute("select version, build, by from control.artifact_releases where name = %s order by seq", (name,))]


def test_only_released_versions_are_readable(art):
    dp, name = art
    v1 = artifact.publish_parts(dp, name, REPORT)
    assert artifact.parts(name, published=True) is None  # 只有內容版本，還沒有完成的加工版本
    with pytest.raises(ValueError, match="沒有完成的加工版本"):
        artifact.release(name, v1, by="alice")
    b1 = artifact.build(name)
    assert b1 == f"{v1}-b1"
    assert artifact.parts(name) is None and mcp_server.discover(text=name)["entries"] == []
    assert artifact.parts(f"{name}@{v1}") is None and artifact.parts(f"{name}@{b1}") is None
    assert {artifact.parts(ref, published=True)["version"] for ref in (name, f"{name}@{v1}", f"{name}@{b1}")} == {b1}
    messages = []
    for ref in (name, f"{dp}/missing"):  # 還沒有 release 與不存在，訊息相同
        with pytest.raises(ToolError) as exc:
            mcp_server.describe(ref)
        messages.append(str(exc.value).replace(ref, "X"))
    assert messages[0] == messages[1] and "還沒有 release" in messages[0]

    assert artifact.release(name, v1, by="alice") == b1  # 只給內容版本：取它最新完成的加工版本
    assert mcp_server.describe(name)["artifact"]["version"] == b1
    assert mcp_server.list_(name, part="report")["items"][0]["artifact"]["version"] == b1
    v2 = artifact.publish_parts(dp, name, REPORT)
    b2 = artifact.build(name)  # 再發佈一次：取用方留在舊版
    assert v2 != v1 and artifact.parts(name)["version"] == b1 and artifact.parts(f"{name}@{v2}") is None
    assert [e["version"] for e in mcp_server.discover(text=name)["entries"]] == [b1]
    assert artifact.parts(name, published=True)["version"] == b2

    artifact.release(name, b2, by="alice")
    assert artifact.parts(name)["version"] == b2 and artifact.parts(f"{name}@{v1}")["version"] == b1  # 之前 release 過的仍可鎖定
    artifact.release(name, b1, by="bob")  # 退回舊版
    artifact.release(name, v1, by="bob")  # 已經是這個版本：不記
    assert artifact.parts(name)["version"] == b1 and artifact.parts(f"{name}@{b2}")["version"] == b2
    assert _log(name) == [(b1, "alice"), (b2, "alice"), (b1, "bob")]
    for ref in ((name, "2000-01-01.1"), (name, f"{v1}-b9"), (f"{dp}/missing", v1)):
        with pytest.raises(ValueError, match="沒有這個版本"):
            artifact.release(*ref, by="alice")
    assert len(_log(name)) == 3
    artifact.drop(name)
    assert _log(name) == []


# ---- 內容版本與加工版本 [D235]。部件由寫進 records 的合成紀錄組成，向量是假的 ----

PARTS = [{"name": "a_rows", "type": "rdb", "composer": "t.c"}, {"name": "b_first", "type": "retrieval", "composer": "t.c", "label": "one"},
         {"name": "c_second", "type": "retrieval", "composer": "t.c", "label": "two"}, {"name": "d_files", "type": "files", "composer": "t.c"}]


def _records(key, word="文字"):
    recs = [("r1", "core/row@0", {"table": "t", "key": "k1", "values": {"n": 1, "a": word}}),
            ("c1", "core/chunk@0", {"text": f"第一段 {word}", "key": "k1", "part": "one", "refs": [{"part": "a_rows", "key": "k1"}]}),
            ("c2", "core/chunk@0", {"text": f"第二段 {word}", "key": "k2", "part": "two"}),
            ("f1", "core/file@0", {"path": "a.md", "media_type": "text/markdown", "text": f"# {word}\u2028第二行"})]
    storage.commit(key, "compose", "t.c", "u", [
        {"id": f"p_{key}/{word}-{rid}", "type": t, "payload": p, "state": "active", "acl": {"classification": "C"}, "lineage": {"support": [], "locators": []},
         "version": {"rev": 1, "producer": {"plugin": "t.c"}}} for rid, t, p in recs], "fp", "ok", [])


@pytest.fixture
def made(art, monkeypatch):
    """（project, 成品名, key, 送去算向量的文字）。成品有四個部件，還沒有發佈。"""
    dp, name = art
    key, sent = control.data_project(dp)["key"], []

    def post(url, data, headers):
        sent.append(json.loads(data)["texts"][0])
        return {"model": os.environ["KMP_EMBED_MODEL"], "vectors": [[1.0, 0.0]]}
    monkeypatch.setenv("KMP_EMBED_URL", "http://embed.invalid")
    monkeypatch.setenv("KMP_EMBED_MODEL", "m1")
    monkeypatch.setattr(gateway, "_post", post)
    _records(key)
    return dp, name, key, sent


def _locations(key):
    """這個 project 的全部位置與快照，不看登記的紀錄。"""
    return (sorted(c for c in milvus().list_collections() if c.startswith(f"dp_{key}_")),
            sorted(r["nspname"] for r in pg().execute("select nspname from pg_namespace where nspname like %s", (f"dp\\_{key}\\_%",))),
            sorted(o.object_name for p in ("artifacts/", "snapshots/") for o in s3().list_objects(f"dp-{key}", p, recursive=True)))


def _loc(ref):
    return {n: p["location"] for n, p in artifact.parts(ref, published=True)["parts"].items()}


def test_publish_stores_only_a_snapshot_and_build_reads_only_the_snapshot(made):
    dp, name, key, sent = made
    v = artifact.publish_parts(dp, name, PARTS)
    collections, schemas, objects = _locations(key)
    assert not sent and not collections and not schemas and len(objects) == 1 and objects[0].startswith("snapshots/")
    _records(key, "改過")  # 發佈之後 pipeline 的紀錄改變
    b = artifact.release(name, artifact.build(name), by=dp)
    assert b == f"{v}-b1" and len(sent) == 2
    row = mcp_server.select(name, "t")["items"][0]
    assert row["content"]["values"] == {"n": 1, "a": "文字"} and row["artifact"]["version"] == b
    assert mcp_server.read(name, "a.md")["items"][0]["content"]["text"] == "# 文字\u2028第二行"
    hit = mcp_server.search(name, "第一段", part="b_first", mode="hybrid")["items"][0]
    assert hit["content"]["text"] == "第一段 文字" and mcp_server.follow(name, "b_first", item_id=hit["item_id"], to="a_rows")["items"]


def test_bad_data_fails_at_publish(made):
    dp, name, key, _ = made
    for path, value in (("{payload,path}", '"../x"'), ("{payload,asset}", '"assets/' + "0" * 64 + '"')):
        _records(key)
        pg().execute(f"""update dp_{key}.records set doc = jsonb_set({"doc #- '{payload,text}'" if "asset" in path else "doc"}, '{path}', '{value}')
                         where doc->>'type' = 'core/file@0'""")
        with pytest.raises(ValueError, match="path|asset 不存在"):
            artifact.publish_parts(dp, name, PARTS)
        pg().execute(f"delete from dp_{key}.records")
    assert _locations(key) == ([], [], []) and artifact.resolve(name, published=True) is None
    assert not pg().execute("select 1 from control.artifact_versions where name = %s", (name,)).fetchone()


def test_failed_build_continues_from_finished_steps(made, monkeypatch):
    dp, name, key, sent = made
    v = artifact.publish_parts(dp, name, PARTS)
    writes, write = [], formats.write
    monkeypatch.setattr(formats, "write", lambda kind, loc, items, **k: writes.append(loc) or write(kind, loc, items, **k))
    with monkeypatch.context() as m:
        real = gateway.embed
        m.setattr(gateway, "embed", lambda p, model, texts: 1 / 0 if "第二段" in texts[0] else real(p, model, texts))
        with pytest.raises(ZeroDivisionError):
            artifact.build(name)
    assert len(writes) == 2 and artifact.parts(name, published=True) is None and artifact.parts(f"{name}@{v}-b1", published=True) is None
    for ref in (v, f"{v}-b1"):
        with pytest.raises(ValueError, match="沒有完成的加工版本"):
            artifact.release(name, ref, by=dp)

    # 行程中斷留下的半成品：collection 在、沒有資料與登記；檔案在、沒有 index.json
    left = {r["part"]: r["location"] for r in pg().execute(
        "select part, location from control.artifact_build_parts where name = %s and completed_at is null", (name,))}
    assert list(left) == ["c_second"]
    write("retrieval", left["c_second"], [])
    step = artifact._step_key(name, "d_files", "files", None, [artifact.item(dp, key, r) for r in storage.records(key, "compose") if r["type"] == "core/file@0"])
    storage.put_blob(key, f"artifacts/{step[:10]}/junk.md", b"x", "text/markdown")

    b2 = artifact.build(name)
    assert b2 == f"{v}-b2" and len(writes) == 4 and len(set(writes)) == 4  # 編號不重複使用。前兩個部件沿用，不重寫
    artifact.release(name, b2, by=dp)
    assert mcp_server.search(name, "第二段", part="c_second", mode="vector")["items"]
    assert _loc(name)["d_files"] == f"dp-{key}/artifacts/{step[:10]}" and not [o for o in _locations(key)[2] if "junk" in o]
    assert artifact.build(name) == b2 and artifact.build(name, v) == b2 and len(writes) == 4  # 沒有改變：同一個加工版本


def test_new_embedding_model_makes_a_new_build(made, monkeypatch):
    dp, name, key, sent = made
    v = artifact.publish_parts(dp, name, PARTS)
    b1 = artifact.release(name, artifact.build(name), by=dp)
    old = _loc(f"{name}@{b1}")
    monkeypatch.setenv("KMP_EMBED_MODEL", "m2")
    b2 = artifact.build(name)
    new = _loc(name)
    assert b2 == f"{v}-b2" and {n for n in old if old[n] != new[n]} == {"b_first", "c_second"}  # 其他型別的位置沿用
    assert artifact.parts(name)["version"] == artifact.parts(f"{name}@{v}")["version"] == b1 and artifact.parts(f"{name}@{b2}") is None
    assert mcp_server.search(name, "第一段")["items"]  # b1 還讀得到
    assert artifact.release(name, v, by=dp) == b2 and artifact.parts(f"{name}@{v}")["version"] == b2
    assert artifact.parts(name)["parts"]["b_first"]["embed_model"] == "m2" and artifact.parts(name)["parts"]["a_rows"]["embed_model"] is None
    artifact.release(name, b1, by=dp)  # 退回 b1。只給內容版本時是最近一次 release 的那一個
    assert artifact.parts(name)["version"] == artifact.parts(f"{name}@{v}")["version"] == b1 and artifact.parts(f"{name}@{b2}")["version"] == b2

    count = len(sent)
    v2 = artifact.publish_parts(dp, name, PARTS)  # 內容相同的新內容版本：每一步都沿用
    assert artifact.build(name) == f"{v2}-b1" and _loc(name) == new and len(sent) == count
    monkeypatch.setenv("KMP_EMBED_MODEL", "m3")
    with monkeypatch.context() as m:
        m.setattr(gateway, "embed", lambda *a: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            artifact.build(name)
    artifact.drop(name)  # 共用的位置只刪一次。沒有完成的加工版本也刪掉
    assert _locations(key) == ([], [], [])
    for table in ("artifacts", "artifact_versions", "artifact_part_versions", "artifact_builds", "artifact_build_parts", "artifact_releases"):
        assert not pg().execute(f"select 1 from control.{table} where name = %s", (name,)).fetchone(), table


def test_two_concurrent_builds(made, monkeypatch):
    dp, name, key, _ = made
    v = artifact.publish_parts(dp, name, PARTS)
    writes, write = [], formats.write
    monkeypatch.setattr(formats, "write", lambda kind, loc, items, **k: writes.append(loc) or time.sleep(0.1) or write(kind, loc, items, **k))
    with ThreadPoolExecutor(2) as pool:
        assert list(pool.map(artifact.build, [name, name])) == [f"{v}-b1"] * 2  # 第二個等第一個做完，發現沒有改變
    assert len(writes) == 4
    assert not pg().execute("select 1 from pg_locks where locktype = 'advisory' and granted and pid = pg_backend_pid()").fetchone()


def test_version_without_snapshot_cannot_be_built(art):
    dp, name = art[0], f"{art[0]}/chunks"
    b1 = artifact.publish(dp, name)
    assert b1.endswith("-b1") and artifact.parts(name, published=True) is None  # chunk set 不經 MCP 讀
    with pytest.raises(ValueError, match="請重新發佈"):
        artifact.build(name)
    for ref in ((f"{dp}/missing",), (name, "2000-01-01.1")):
        with pytest.raises(ValueError, match="沒有這個已發佈的內容版本"):
            artifact.build(*ref)


def test_query_and_trace_see_only_released_versions(art, monkeypatch):
    dp, name = art[0], f"{art[0]}/chunks"
    user = control.create_user(uniq("user"))
    ap = control.create_access_project(uniq("ap"), [user])
    control.grant(ap, name)
    monkeypatch.setattr(formats, "lineage", lambda collection, item_id: {"records": [{"id": collection}], "sources": []})
    v1 = artifact.publish(dp, name)
    first = artifact.resolve(name, published=True)["collection"]
    assert access.query(user, ap, [name], {})["status"] == access.query(user, ap, [f"{name}@{v1}"], {})["status"] == "not_found"
    assert access.trace(user, ap, "x") == {"records": [], "sources": []}
    artifact.release(name, v1, by=dp)
    artifact.publish(dp, name)
    assert access.query(user, ap, [name], {})["status"] == "ok"
    assert access.trace(user, ap, "x")["records"] == [{"id": first}]  # 看不到還沒有 release 的第二版
    v3 = driver.Platform().publish(dp, name)  # 驗收測試的 publish：發佈並讓取用方讀得到
    assert artifact.resolve(name)["version"] == v3 and _log(name) == [(v1, dp), (v3, dp)]


def test_version_numbers_are_not_reused(art, monkeypatch):
    dp, name = art
    number = lambda v: int(v.rsplit(".", 1)[1])
    with monkeypatch.context() as m:
        m.setattr(storage, "put_blob", lambda *a, **k: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            artifact.publish_parts(dp, name, REPORT)  # 第一次發佈就失敗：成品的列已建立，沒有版本
    assert artifact.resolve(name, published=True) is None and artifact.parts(name) is None and artifact.catalog() is not None
    v2 = artifact.publish_parts(dp, name, REPORT)
    v3 = artifact.publish_parts(dp, name, REPORT)
    for table in ("artifact_part_versions", "artifact_versions"):
        pg().execute(f"delete from control.{table} where name = %s and version = %s", (name, v3))
    assert [number(v) for v in (v2, v3, artifact.publish_parts(dp, name, REPORT))] == [2, 3, 4]


def test_migration_backfills_once():
    """舊形狀的表：之前發佈的版本都記成 release 過，只做一次。在暫時的 schema 內執行並還原，不碰 control。"""
    try:
        pg()
    except Exception as exc:
        pytest.skip(f"儲存未啟動（docker compose -f deploy/compose.yaml up -d）：{type(exc).__name__}")
    tmp = uniq("migrate").replace("-", "_")
    ddl = control.DDL.replace("control", tmp)
    with pg().transaction(force_rollback=True):
        pg().execute(f"""create schema {tmp};
            create table {tmp}.artifacts (name text primary key, project text not null, current text);
            create table {tmp}.artifact_versions (name text not null, version text not null, collection text not null,
              at timestamptz not null default now(), primary key (name, version));
            insert into {tmp}.artifacts values ('p/a', 'p', '2026-12-02.7'), ('p/b', 'p', 'odd');
            create table {tmp}.artifact_part_versions (name text not null, version text not null, part text not null, type text not null,
              location text not null, composer text not null, label text, primary key (name, version, part));
            insert into {tmp}.artifact_part_versions values ('p/b', 'odd', 'x', 'files', 'loc', 'c', null);
            insert into {tmp}.artifact_versions values ('p/a', '2026-12-02.7', 'c2', '2026-12-02'), ('p/a', '2026-12-01.1', 'c1', '2026-12-01'),
              ('p/b', 'odd', 'c3', '2026-12-03')""")
        state = lambda: (list(pg().execute(f"select name, current, released, last_version from {tmp}.artifacts order by name")),
                         list(pg().execute(f"select name, version, by, at::date::text as at from {tmp}.artifact_releases order by seq")),
                         [tuple(r.values()) for r in pg().execute(f"select name, version, build, completed_at is not null from {tmp}.artifact_builds order by 1, 2")],
                         [tuple(r.values()) for r in pg().execute(f"select name, version, build, part, type, location, step_key from {tmp}.artifact_build_parts")],
                         [r["build"] for t, c in (("artifacts", "released_build"), ("artifact_releases", "build"))
                          for r in pg().execute(f"select {c} as build from {tmp}.{t}")])
        pg().execute(ddl)
        assert state() == ([{"name": "p/a", "current": "2026-12-02.7", "released": "2026-12-02.7", "last_version": 7},
                            {"name": "p/b", "current": "odd", "released": "odd", "last_version": 1}],
                           [{"name": n, "version": v, "by": "migration", "at": at} for n, v, at in (
                               ("p/a", "2026-12-01.1", "2026-12-01"), ("p/a", "2026-12-02.7", "2026-12-02"), ("p/b", "odd", "2026-12-03"))],
                           [("p/a", "2026-12-01.1", 1, True), ("p/a", "2026-12-02.7", 1, True), ("p/b", "odd", 1, True)],
                           [("p/b", "odd", 1, "x", "files", "loc", None)], [1] * 5)  # 既有的版本都是完成的第 1 個加工版本
        pg().execute(f"""insert into {tmp}.artifact_versions values ('p/a', '2026-12-04.8', 'c4');
                         update {tmp}.artifacts set current = '2026-12-04.8' where name = 'p/a'""")
        before = state()
        pg().execute(f"insert into {tmp}.artifact_part_versions values ('p/a', '2026-12-04.8', 'x', 'files', 'l', 'c', null, null)")  # 舊的行程照舊寫得進去
        pg().execute(ddl)  # 之後的 init 不會再 release 任何版本，也不會再補加工版本
        assert state() == before and before[0][0]["released"] == "2026-12-02.7"
    assert not pg().execute("select 1 from pg_namespace where nspname = %s", (tmp,)).fetchone()
