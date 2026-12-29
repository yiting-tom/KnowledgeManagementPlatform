"""MCP 的回應用 files 附上來源的檔名 [D284]。需要儲存，未啟動時略過；不呼叫 model。"""
import json

import pytest

from kmp_platform import artifact, formats, mcp_server, storage

from .test_platform import stores  # noqa: F401（fixture）
from .test_release import REPORT, art, made  # noqa: F401（art、made 是 fixture）
from .test_trace import PARTS, _release


@pytest.fixture
def linked(made):  # noqa: F811
    """（project, 成品名, 代號 -> id）。檔案來自 s2，其他來自 s1。"""
    dp, name, key, _ = made
    recs = {"row": ("core/row@0", {"table": "t", "key": "k1", "values": {"n": 1, "word": "獨特列"}, "refs": [{"part": "t_graph", "key": "pump:A"}]}, "s1"),
            "text": ("core/chunk@0", {"text": "獨特段落"}, "s1"),
            "file": ("core/file@0", {"path": "a.md", "media_type": "text/markdown", "text": "# 獨特 檔"}, "s2"),
            "a": ("core/graph.node@0", {"key": "pump:A", "kind": "pump", "props": {}}, "s1")}
    ids = {n: f"p_{key}/{n}" for n in ("s1", "s2", *recs)}
    record = lambda n, t, p, locs, plugin: {
        "id": ids[n], "type": t, "payload": p, "state": "active", "acl": {"classification": "C"}, "lineage": {"support": [], "locators": locs},
        "version": {"rev": 1, "producer": {"plugin": plugin}}}
    storage.commit(key, "acquire", "t.a", "u", [record(s, "core/source@1", {"filename": f"{s}.pdf"}, [], "t.a") for s in ("s1", "s2")], "fp", "ok", [])
    storage.commit(key, "compose", "t.x", "u", [record(n, t, p, [{"source": ids[s], "page": 1, "kind": "page"}], "t.x")
                                                for n, (t, p, s) in recs.items()], "fp", "ok", [])
    return dp, name, ids


def test_files_names_the_sources_of_the_items(linked, monkeypatch):
    dp, name, ids = linked
    _release(dp, name)
    s1, s2, m = {ids["s1"]: "s1.pdf"}, {ids["s2"]: "s2.pdf"}, mcp_server
    row = m.select(name, "t")["items"][0]["item_id"]
    for want, results in (
            (s1, [m.select(name, "t"), m.match(name, kind="pump"), m.traverse(name, "pump:A"), m.search(name, "獨特", part="t_text"),
                  m.follow(name, "t_rows", item_id=row, to="t_graph"), m.follow(name, "t_rows", key="k1")]),
            (s2, [m.list_(name, part="t_files"), m.read(name, "a.md", part="t_files")]),
            (s1 | s2, [m.search(name, "獨特", mode="keyword")])):
        assert all(r["files"] == want and "files_count" not in r for r in results)
    # 沒有位置的回應不加。trace 的來源已經有檔名
    for res in (m.discover(text=name), m.describe(name), m.select(name, "t", aggregate=[{"fn": "count", "as": "n"}]), m.traverse(name, "no-such"), m.trace(name, row)):
        assert "files" not in res
    # 處理報告的位置列出全部來源，撤回的來源不能出現
    assert m.read(name, "processing-report.md", part="report")["files"] == s1 | s2
    monkeypatch.setattr(m, "HIDDEN", (ids["s1"],))
    assert m.read(name, "processing-report.md", part="report")["files"] == s2
    monkeypatch.setattr(m, "HIDDEN", ("processing-report.json",))  # 報告撤回：之前的快取不能用
    assert "files" not in m.select(name, "t")
    monkeypatch.setattr(m, "HIDDEN", ())
    monkeypatch.setattr(formats, "read_file", lambda *a: pytest.fail("又讀了一次報告"))
    assert m.select(name, "t")["files"] == s1


def test_files_are_capped_at_50(monkeypatch):
    names = {f"s{n}": f"{n}.pdf" for n in range(51)}
    monkeypatch.setattr(artifact, "_filenames", lambda found, hidden: names)
    items = [{"locators": [{"source": s}]} for s in (*names, "s0", "unknown")]  # 重複的與沒有檔名的來源不算
    got = mcp_server._files({}, items)
    assert got == {"files": {f"s{n}": f"{n}.pdf" for n in range(50)}, "files_count": 51}
    assert "files_count" not in mcp_server._files({}, items[:50])


def test_missing_filenames_and_versions(linked, monkeypatch):
    dp, name, ids = linked
    old = _release(dp, name)
    items, rows = artifact.report.items, [{"source": ids["s1"], "filename": "新.pdf"}]  # 新版的報告：s1 改名，缺 s2
    monkeypatch.setattr(artifact.report, "items", lambda *a: [
        i | {"payload": i["payload"] | {"text": json.dumps(rows, ensure_ascii=False)}} if i["rid"].endswith(".json") else i for i in items(*a)])
    new = _release(dp, name)
    find = lambda ref: mcp_server.search(ref, "獨特", mode="keyword")["files"]
    for _ in range(2):  # 第二次讀快取
        assert find(name) == find(f"{name}@{new}") == {ids["s1"]: "新.pdf"}
        assert find(f"{name}@{old}") == {ids["s1"]: "s1.pdf", ids["s2"]: "s2.pdf"}
    res = mcp_server.read(name, "a.md", part="t_files")  # 報告沒有這個來源
    assert res["items"] and "files" not in res
    _release(dp, name, PARTS)  # 沒有報告部件
    res = mcp_server.select(name, "t")
    assert res["items"] and "files" not in res
