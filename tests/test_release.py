"""發佈、做加工版本、release 分開 [D235, D236]：資料提供者 release 一個完成的加工版本，取用方才讀得到。需要儲存，未啟動時略過；不呼叫 model。"""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from kmp_platform import access, artifact, control, driver, formats, gateway, mcp_server, storage
from kmp_platform.config import milvus, pg, s3

from .acceptance.helpers import uniq
from .test_okf_any_gen import Gen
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

    def post(url, data, headers, timeout=None):
        texts = json.loads(data)["texts"]
        sent.extend(texts)
        return {"model": os.environ["KMP_EMBED_MODEL"], "vectors": [[1.0, 0.0]] * len(texts)}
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
    assert b == f"{v}-b1" and len(sent) == 5 and all(t.startswith("〔") for t in sent)  # 只送 rag_chunks 的段落：表、列、兩段、檔案
    row = mcp_server.select(name, "t")["items"][0]
    assert row["content"]["values"] == {"n": 1, "a": "文字"} and row["artifact"]["version"] == b
    assert mcp_server.read(name, "a.md")["items"][0]["content"]["text"] == "# 文字\u2028第二行"
    hit = mcp_server.search(name, "第一段", part="b_first")["items"][0]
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
    formats_write = lambda kind, loc, items, **k: writes.append(loc) or write(kind, loc, items, **k)
    monkeypatch.setattr(formats, "write", formats_write)
    with monkeypatch.context() as m:
        m.setattr(formats, "write", lambda kind, loc, items, **k: 1 / 0 if len(writes) == 2 else formats_write(kind, loc, items, **k))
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

    with monkeypatch.context() as m:  # 算向量時失敗：只有 rag_chunks 沒有寫完
        real = gateway.embed
        m.setattr(gateway, "embed", lambda p, model, texts: 1 / 0 if any("第二段" in t for t in texts) else real(p, model, texts))
        with pytest.raises(ZeroDivisionError):
            artifact.build(name)
    assert len(writes) == 7
    b3 = artifact.build(name)
    assert b3 == f"{v}-b3" and len(writes) == 8 and len(set(writes)) == 8  # 編號不重複使用。寫完的部件沿用，不重寫
    artifact.release(name, b3, by=dp)
    assert mcp_server.search(name, "第二段", mode="vector")["items"]
    assert _loc(name)["d_files"] == f"dp-{key}/artifacts/{step[:10]}" and not [o for o in _locations(key)[2] if "junk" in o]
    assert artifact.build(name) == b3 and artifact.build(name, v) == b3 and len(writes) == 8  # 沒有改變：同一個加工版本


def test_new_embedding_model_makes_a_new_build(made, monkeypatch):
    dp, name, key, sent = made
    v = artifact.publish_parts(dp, name, PARTS)
    b1 = artifact.release(name, artifact.build(name), by=dp)
    old = _loc(f"{name}@{b1}")
    monkeypatch.setenv("KMP_EMBED_MODEL", "m2")
    b2 = artifact.build(name)
    new = _loc(name)
    assert b2 == f"{v}-b2" and {n for n in old if old[n] != new[n]} == {"rag_chunks"}  # 其他部件的位置沿用
    assert artifact.parts(name)["version"] == artifact.parts(f"{name}@{v}")["version"] == b1 and artifact.parts(f"{name}@{b2}") is None
    assert mcp_server.search(name, "第一段")["items"]  # b1 還讀得到
    assert artifact.release(name, v, by=dp) == b2 and artifact.parts(f"{name}@{v}")["version"] == b2
    assert {n: p["embed_model"] for n, p in artifact.parts(name)["parts"].items() if p["embed_model"]} == {"rag_chunks": "m2"}  # 只有它有向量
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
    assert len(writes) == 8
    assert not pg().execute("select 1 from pg_locks where locktype = 'advisory' and granted and pid = pg_backend_pid()").fetchone()


# ---- 平台部件 [D237]：加工時從快照做出 OKF 與檢索段落 ----

def test_build_adds_okf_and_segments(made):
    """經 MCP 讀 okf_bundle、走 okf_links、查 okf_catalog、搜尋 rag_chunks。refs 從平台部件走得到第一階段的部件。"""
    dp, name, key, _ = made
    v = artifact.publish_parts(dp, name, PARTS)
    artifact.release(name, artifact.build(name), by=dp)
    types = {p["name"]: p["type"] for p in mcp_server.discover(text=name)["entries"][0]["parts"]}
    assert types == {p["name"]: p["type"] for p in PARTS} | artifact.DERIVED
    root = mcp_server.read(name, "index.md", part="okf_bundle")["items"][0]["content"]["text"]
    assert root.startswith("---\nokf_version:") and "(a_rows/index.md)" in root
    node = mcp_server.match(name, part="okf_links")["items"][0]
    page = mcp_server.follow(name, "okf_links", item_id=node["item_id"], to="okf_bundle")["items"][0]
    assert page["artifact"]["part"] == "okf_bundle" and page["content"]["path"] == node["content"]["props"]["path"]
    assert mcp_server.select(name, "concepts", part="okf_catalog")["items"]

    for mode in ("keyword", "vector", "hybrid"):  # 不給 part：只查 rag_chunks
        hits = mcp_server.search(name, "第一段", mode=mode)["items"]
        assert hits and {h["artifact"]["part"] for h in hits} == {"rag_chunks"}, mode
    hit = mcp_server.search(name, "第一段", mode="keyword")["items"][0]  # 假向量都相同，用關鍵字才有名次
    assert hit["content"]["src"]["part"] == "b_first" and "第一段 文字" in hit["content"]["text"]
    (origin,) = mcp_server.follow(name, "rag_chunks", item_id=hit["item_id"], to="b_first")["items"]
    assert origin["artifact"]["part"] == "b_first" and origin["item_id"].endswith("-c1")
    for mode in ("vector", "hybrid"):
        with pytest.raises(ToolError, match="b_first 沒有建向量"):
            mcp_server.search(name, "第一段", part="b_first", mode=mode)
    assert artifact.notes(name) == []


def _graph(key, nodes):
    """另一個 Compose 的節點紀錄：(代號, key)。"""
    storage.commit(key, "compose", "t.g", "u", [
        {"id": f"p_{key}/{n}", "type": "core/graph.node@0", "payload": {"key": k, "kind": "pump", "props": {"code": n}}, "state": "active",
         "acl": {"classification": "C"}, "lineage": {"support": [], "locators": []}, "version": {"rev": 1, "producer": {"plugin": "t.g"}}}
        for n, k in nodes], "fp", "ok", [])


def _error(fn, *args, **kwargs):
    with pytest.raises(ToolError) as exc:
        fn(*args, **kwargs)
    return str(exc.value)


def test_mcp_errors_and_hints_name_the_next_step(made, monkeypatch):
    """選錯部件或寫錯 key 時，agent 看完回應就知道下一步 [D275]。"""
    dp, name, key, _ = made
    _graph(key, [("PX-101", "pump:PX-101"), ("PX-102", "pump:PX-102")])
    v = artifact.publish_parts(dp, name, [*PARTS, {"name": "relations", "type": "graph", "composer": "t.g"}])
    artifact.release(name, artifact.build(name), by=dp)
    wrong = {"graph": (mcp_server.match, (name, "a_rows"), "relations。平台產生的：okf_links。"),
             "rdb": (mcp_server.select, (name, "t", "relations"), "a_rows。平台產生的：okf_catalog。"),
             "files": (mcp_server.list_, (name, "relations"), "d_files。平台產生的：okf_bundle。"),
             "retrieval": (mcp_server.search, (name, "x", "relations"), "b_first、c_second。平台產生的：rag_chunks。")}
    for kind, (tool, args, listing) in wrong.items():  # 四種型別都列出該用的部件，平台產生的分開標示
        assert _error(tool, *args).endswith(f"這個工具只用於 {kind}。{kind} 型別的部件：{listing}"), kind
    assert "型別是 rdb，要用 select。" in _error(mcp_server.match, name, "a_rows")
    assert "沒有部件 graph。graph 型別的部件：relations。" in _error(mcp_server.match, name, "graph")
    assert "全部部件：a_rows（rdb）、b_first（retrieval）" in _error(mcp_server.describe, name, "nope")
    assert "請用 discover" in _error(mcp_server.match, f"{dp}/missing")
    half = name[1:-1]  # 名稱只寫一部分：列出 discover 會列的成品 [D285]
    unreleased = f"{name}-unreleased"
    artifact.publish_parts(dp, unreleased, PARTS)
    try:
        assert _error(mcp_server.match, half) == f"not_found: 沒有這個成品，或還沒有 release：{half}。名稱含這段文字的成品：{name}"
        assert _error(mcp_server.match, unreleased).endswith("。請用 discover 查名稱")
    finally:
        artifact.drop(unreleased)
    assert _error(mcp_server.match, f"{half}@1").endswith(f"成品：{name}") and _error(mcp_server.match, "").endswith("。請用 discover 查名稱")
    assert len(_error(mcp_server.match, "長" * 5000)) < 200
    with monkeypatch.context() as m:
        m.setattr(artifact, "catalog", lambda: [{"artifact": f"zz-{n}", "parts": []} for n in range(7)])
        assert _error(mcp_server.match, "zz").endswith("成品：zz-0、zz-1、zz-2、zz-3、zz-4，另有 2 個")
    assert "這個表的欄：" in (bad := _error(mcp_server.select, name, "t", "a_rows", columns=["不是欄"])) and bad.startswith("bad_request: 沒有這個欄：不是欄。")

    assert mcp_server.match(name)["items"][0]["artifact"]["part"] == "relations"  # 不給 part：提供者的圖
    got = mcp_server.traverse(name, "px-101")
    assert got["status"] == "ok" and got["items"] == [] and "pump:PX-101" in got["hint"]
    assert "hint" not in mcp_server.traverse(name, "pump:PX-101") and "大小寫" in mcp_server.match(name, props={"code": "px-101"})["hint"]
    monkeypatch.setattr(mcp_server, "HIDDEN", (f"p_{key}/PX-101",))
    gone, never = mcp_server.traverse(name, "pump:PX-101"), mcp_server.traverse(name, "pump:PX-777")
    assert gone["hint"].replace("PX-101", "PX-777") == never["hint"] and "相近" not in gone["hint"]
    (kind,) = mcp_server.describe(name, "relations")["items"][0]["content"]["parts"][0]["node_kinds"]
    assert kind["example_key"] == "pump:PX-102"
    monkeypatch.setattr(mcp_server, "HIDDEN", ())

    v2 = artifact.publish_parts(dp, name, PARTS)  # 只有平台產生的圖
    assert v2 != v and artifact.release(name, artifact.build(name), by=dp)
    assert "graph 型別的部件：提供者沒有。平台產生的：okf_links。" in _error(mcp_server.match, name, "a_rows")
    with monkeypatch.context() as m:  # 完全沒有圖：階段 3b 之前的加工版本
        m.setattr(artifact, "DERIVED", {})
        m.setattr(artifact, "_derive", lambda *a: ({}, []))
        artifact.publish_parts(dp, name, PARTS)
        artifact.release(name, artifact.build(name), by=dp)
    for args in ((name,), (name, "a_rows"), (name, "nope")):
        assert _error(mcp_server.match, *args).endswith(
            "這份成品沒有 graph 型別的部件。全部部件：a_rows（rdb）、b_first（retrieval）、c_second（retrieval）、d_files（files）。"), args
    assert "請指定 part。retrieval 型別的部件：b_first、c_second。" in _error(mcp_server._open, name, None, "retrieval")


def test_reserved_part_names_are_rejected(made):
    dp, name, key, _ = made
    for bad in ("okf_bundle", "okf_x", "rag_chunks", "rag_"):
        with pytest.raises(ValueError, match="保留給平台.*請改名"):
            artifact.publish_parts(dp, name, [PARTS[0] | {"name": bad}])
    assert _locations(key) == ([], [], [])


def test_new_conversion_rules_redo_only_their_parts(made, monkeypatch):
    dp, name, _, sent = made
    v = artifact.publish_parts(dp, name, PARTS)
    artifact.build(name)
    old, count = _loc(name), len(sent)
    monkeypatch.setattr(artifact.okf_any, "VERSION", "test")
    assert artifact.build(name) == f"{v}-b2"
    new = _loc(name)
    assert {n for n in old if old[n] != new[n]} == {"okf_bundle", "okf_links", "okf_catalog"} and len(sent) == count


def test_builds_without_platform_parts_stay_readable(made, monkeypatch):
    """階段 3b 之前的加工版本沒有平台部件，第一階段的 retrieval 部件有向量。取用方照舊讀得到。再 build 一次才有平台部件。"""
    dp, name, _, _ = made
    artifact.publish_parts(dp, name, PARTS[:3])
    with monkeypatch.context() as m:
        m.setattr(artifact, "DERIVED", {})
        m.setattr(artifact, "_derive", lambda *a: ({}, []))
        b1 = artifact.release(name, artifact.build(name), by=dp)
    assert set(artifact.parts(name)["parts"]) == {"a_rows", "b_first", "c_second"} and artifact.notes(name) == []
    assert {h["artifact"]["part"] for h in mcp_server.search(name, "文字")["items"]} == {"b_first", "c_second"}  # 沒有 rag_chunks：查全部檢索部件
    assert mcp_server.select(name, "t")["items"]
    with pytest.raises(ToolError, match="沒有部件 okf_bundle"):
        mcp_server.read(name, "index.md", part="okf_bundle")
    b2 = artifact.build(name)
    assert b2 != b1 and artifact.release(name, b2, by=dp) and mcp_server.read(name, "index.md", part="okf_bundle")["items"]
    assert set(artifact.parts(f"{name}@{b1}")["parts"]) == {"a_rows", "b_first", "c_second"}


def _it(rid, type_, payload, classification="C", **over):
    """一筆第一階段的 item（內容快照的形狀）。"""
    loc = {"source": f"src-{rid}", "page": 1, "kind": "page"}
    up = [{"id": rid, "type": type_, "rev": 1}, {"id": f"up-{rid}", "type": "core/unit.page@0", "rev": 1}]
    return {"rid": rid, "type": type_, "payload": payload, "classification": classification, "source_project": "p", "review": "auto-passed",
            "state": "active", "locators": [loc], "lineage": {"records": up, "sources": [{"source": loc["source"], "locator": {"page": 1, "kind": "page"}}]},
            "lineage_ids": [rid, f"up-{rid}", loc["source"]]} | over


def _derived(declared, items):
    return artifact._derive("p", "k", "p/a", [{"part": n, "type": t, "label": None} for n, t in declared.items()], items)


def test_platform_items_take_the_strictest_of_their_sources():
    chunk = lambda n, **over: _it(f"c{n}", "core/chunk@0", {"text": f"段落 {n}", "refs": [{"part": "g", "key": "k"}]}, **over)
    items = {"g": [_it("n1", "core/graph.node@0", {"key": "k", "kind": "tool", "props": {}}, "property")],
             "c": [chunk(1, classification="B", review="flagged"), chunk(2, state="stale", retained=["x"], review="human-reviewed")]}
    made, _ = _derived({"g": "graph", "c": "retrieval"}, items)
    page = next(i for i in made["okf_bundle"] if i["payload"]["path"].startswith("g/tool/k"))  # 兩段併進目標頁：一頁來自三筆
    assert (page["classification"], page["review"], page["state"], page["retained"]) == ("B", "flagged", "stale", ["x"])
    assert {l["source"] for l in page["locators"]} == {"src-n1", "src-c1", "src-c2"} and set(page["lineage_ids"]) >= {page["rid"], "n1", "up-c1", "src-c2"}
    assert {s["source"] for s in page["lineage"]["sources"]} == {"src-n1", "src-c1", "src-c2"}
    for seg in made["rag_chunks"]:
        src = {"n1": "property", "c1": "B", "c2": "C"}
        assert seg["classification"] == min((src[r["id"]] for r in seg["lineage"]["records"] if r["id"] in src), key=artifact.CLASSIFICATION_ORDER.index)


def test_platform_items_never_leak_a_stricter_source():
    """隨機的合法成品：A 級紀錄的每個欄位值帶一個記號。記號出現在哪一個平台項目，那個項目就是 A 級，而且 lineage 有那筆紀錄。
    同時檢查：合寫入規則、refs 成立、輸入順序不影響結果、每一筆有 lineage 與 locators。
    ponytail: 圖的鍵與 kind 不帶記號。連結的路徑含目標頁的 kind 與鍵，連結的那一頁不因此提高分級。"""
    types, marked = {"g": "graph", "t": "rdb", "f": "files", "p": "retrieval"}, 0
    for seed in range(60):
        records, conv = Gen(seed).build()
        items, secrets = {n: [] for n in types}, {}
        for n, r in enumerate(x for x in records if x["state"] == "active" and x["version"]["producer"]["plugin"] == "gen.compose.a"):
            part = next((p for p, t in types.items() if r["type"] in formats.TYPES[t]), None)
            if not part:
                continue
            payload = {k: v for k, v in r["payload"].items() if k not in ("part", "refs")}
            secret = n % 7 == 3
            if secret:
                mark = f"zq{seed}q{n}qz"
                secrets[mark] = r["id"]
                if "props" in payload:
                    payload["props"] = payload["props"] | {"title": mark, "name": mark, "idShort": mark}
                if "values" in payload:
                    payload |= {"values": payload["values"] | {mark: mark}, "labels": payload.get("labels", {}) | {mark: f"{mark} 名"}}
                if "text" in payload:
                    payload["text"] = f'---\ntype: "x"\ntitle: "{mark}"\n---\n\n# {mark}\n' if payload.get("path", "").endswith(".md") else f"{mark} {payload['text'][:500]}"
            items[part].append(_it(r["id"], r["type"], payload, "A" if secret else "C"))
        made, notes = _derived(types, items)
        for part, kind in artifact.DERIVED.items():
            formats._check(kind, made[part])
            for it in made[part]:
                assert it["locators"] and it["lineage"]["sources"] and len(it["lineage"]["records"]) > 1, (seed, part, it["rid"])
                text = json.dumps(it["payload"], ensure_ascii=False)
                for mark in (m for m in secrets if m in text):
                    marked += 1
                    assert it["classification"] == "A" and secrets[mark] in it["lineage_ids"], (seed, part, mark, it["payload"])
        kinds = types | artifact.DERIVED
        assert artifact._bad_refs(kinds, {n: [(i["rid"], i["payload"]) for i in (items | made)[n]] for n in kinds}) == [], seed
        again, _ = _derived(types, {n: its[::-1] for n, its in items.items()})
        assert again == made, seed
    assert marked > 1000


def test_what_is_not_converted_is_reported(monkeypatch):
    """列數超過 ROWS_MAX 的表只切一段欄位說明。沒有切段的列記在說明，OKF 的表頁照樣有全部的列。"""
    monkeypatch.setattr(artifact, "ROWS_MAX", 3)
    rows = lambda t, n: [_it(f"{t}{i}", "core/row@0", {"table": t, "key": f"{t}/{i}", "values": {"n": i}}) for i in range(n)]
    made, notes = _derived({"r": "rdb"}, {"r": rows("big", 4) + rows("small", 3)})
    assert len([c for c in made["rag_chunks"] if c["payload"]["src"]["table"] == "small"]) == 4  # 欄位說明加三列
    (only,) = [c for c in made["rag_chunks"] if c["payload"]["src"]["table"] == "big"]
    assert "共 4 列" in only["payload"]["text"] and "select" in only["payload"]["text"]
    assert len(notes) == 1 and "表 big 有 4 列，超過 3 列，不逐列切段" in notes[0]
    page = next(f["payload"]["text"] for f in made["okf_bundle"] if f["payload"]["path"] == "r/big.md")
    assert all(f"big/{i}" in page for i in range(4))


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


def _shape(schema):
    """schema 內每張表的欄位（順序、型別、可否為 null、預設值）與限制。"""
    q = lambda sql: [str(tuple(r.values())).replace(schema, "S") for r in pg().execute(sql, (schema,))]
    return q("""select table_name, ordinal_position, column_name, data_type, is_nullable, column_default from information_schema.columns
                where table_schema = %s order by 1, 2"""), q("""select conrelid::regclass::text, conname, pg_get_constraintdef(oid) from pg_constraint
                where connamespace = %s::regnamespace order by 1, 2""")


def test_init_does_not_wait_for_readers(stores, monkeypatch):  # noqa: F811
    """結構已是最新時，init 不拿 ACCESS EXCLUSIVE 鎖：另一個交易讀過全部的表而且還沒結束，init 照樣做得完。
    在暫時的 schema 執行，不鎖 control。init 的排隊鎖也跟著改名，不受其他行程的 init 影響。"""
    tmp = uniq("locks").replace("-", "_")
    monkeypatch.setattr(control, "DDL", control.DDL.replace("control", tmp))
    try:
        control.init()
        tables = [r["tablename"] for r in pg().execute("select tablename from pg_tables where schemaname = %s", (tmp,))]
        assert {"gateway_log", "artifact_versions", "artifact_part_versions", "artifact_builds"} <= set(tables)
        with psycopg.connect(pg().info.dsn, password=pg().info.password) as reader:  # 離開時結束交易
            for t in tables:
                reader.execute(f"select 1 from {tmp}.{t} limit 1")
            pg().execute("set lock_timeout = '2s'")
            control.init()
    finally:
        pg().execute("reset lock_timeout")
        pg().execute(f"drop schema if exists {tmp} cascade")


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
        fresh = f"{tmp}_new"
        pg().execute(control.DDL.replace("control", fresh))
        assert _shape(tmp) == _shape(fresh)  # 從舊結構升級與從空的開始，最後的結構相同
    assert not pg().execute("select 1 from pg_namespace where nspname = %s", (tmp,)).fetchone()


def test_empty_graph_is_published_with_a_warning(made, recwarn):
    """提供者的圖部件沒有節點：發佈與加工成功，並有警告。有節點或沒有圖部件時沒有警告 [D277]。"""
    dp, name, key, _ = made
    empty = lambda: [str(w.message) for w in recwarn if "圖是空的" in str(w.message)]
    artifact.publish_parts(dp, name, PARTS)  # 沒有提供者的圖。平台的 okf_links 不檢查
    assert artifact.build(name) and artifact.notes(name) == [] and empty() == []
    _graph(key, [("PX-101", "pump:PX-101")])
    parts = [*PARTS, {"name": "relations", "type": "graph", "composer": "t.g"}]
    artifact.publish_parts(dp, name, parts)
    assert artifact.build(name) and artifact.notes(name) == [] and empty() == []

    parts[-1] |= {"label": "typo"}  # label 寫錯：選不到任何紀錄
    v = artifact.publish_parts(dp, name, parts)
    b = artifact.release(name, artifact.build(name), by=dp)
    (note,) = artifact.notes(f"{name}@{b}")
    assert b == f"{v}-b1" and empty() == [f"{note}（{name}@{v}）"]
    assert all(w in note for w in ("警告", "部件 relations", "composer 是 t.g", "label 是 typo", "沒有輸入", "寫錯"))
    assert mcp_server.match(name)["items"] == [] and artifact.build(name) == b and artifact.notes(name) == [note]


def test_edges_without_nodes_are_rejected(made):
    """有邊而沒有節點不是空的圖：整次拒絕，不留下版本 [D277]。"""
    dp, name, key, _ = made
    storage.commit(key, "compose", "t.g", "u", [
        {"id": f"p_{key}/e1", "type": "core/graph.edge@0", "payload": {"from": "a", "to": "b", "kind": "k"}, "state": "active",
         "acl": {"classification": "C"}, "lineage": {"support": [], "locators": []}, "version": {"rev": 1, "producer": {"plugin": "t.g"}}}], "fp", "ok", [])
    with pytest.raises(ValueError, match="懸空的邊"):
        artifact.publish_parts(dp, name, [*PARTS, {"name": "relations", "type": "graph", "composer": "t.g"}])
    assert artifact.resolve(name, published=True) is None
