"""kmp_platform.formats：四種部件型別在「一個位置」上的寫入、固定查法、刪除。

對 deploy/compose.yaml 的三個真服務執行，未啟動時略過。資料全部合成；位置名稱帶 test_ 與隨機字尾，測完刪掉。
"""
import hashlib
import json
import re
import threading
import time
import uuid

import pytest

from kmp_platform import control, formats
from kmp_platform.config import milvus, pg, s3

SRC_A, SRC_B = "v_test0000000a", "v_test0000000b"  # 兩份合成的來源版本


def item(rid, type_, payload, *sources, upstream=()):
    """合成一筆 item：必備欄位照 artifact.item 的形狀。"""
    ids = [rid, *upstream, *sources]
    return {"rid": rid, "type": type_, "payload": payload, "classification": "C", "source_project": "test-dp",
            "review": "auto-passed", "state": "active", "locators": [{"source": s, "page": 1} for s in sources],
            "lineage": {"records": [{"id": i, "type": "t", "rev": 1} for i in (rid, *upstream)],
                        "sources": [{"source": s, "locator": {"page": 1}} for s in sources]}, "lineage_ids": ids}


@pytest.fixture
def loc():
    """回傳 loc(kind) -> 新位置名稱；測試結束時刪掉建過的位置。"""
    try:
        control.init()
        s3().bucket_exists("kmp-test")
        milvus().list_collections()
    except Exception as exc:
        pytest.skip(f"儲存未啟動（docker compose -f deploy/compose.yaml up -d）：{type(exc).__name__}")
    made = []

    def new(kind):
        name = f"test_fmt_{uuid.uuid4().hex[:10]}"
        if kind == "files":
            bucket = f"test-fmt-{uuid.uuid4().hex[:8]}"
            s3().make_bucket(bucket)
            name = f"{bucket}/artifacts/{name}"
        made.append((kind, name))
        return name
    yield new
    for kind, name in made:
        if formats.exists(kind, name):
            formats.drop(kind, name)
        if kind == "files":
            bucket = name.split("/")[0]
            for obj in s3().list_objects(bucket, recursive=True):
                s3().remove_object(bucket, obj.object_name)
            s3().remove_bucket(bucket)


def rids(result):
    return sorted(i["item_id"] for i in result["items"])


# ---- 檢索索引（Milvus）----

def test_retrieval_crud(loc):
    where = loc("retrieval")
    items = [item("p/a-1", "core/chunk@0", {"text": "機台 T-01 良率下降", "key": "c1"}, SRC_A),
             item("p/a-2", "core/chunk@0", {"text": "機台 T-02 良率上升", "refs": [{"part": "entities", "key": "tool:T-02"}]}, SRC_B),
             item("p/a-3", "core/chunk@0", {"text": "零件 P-9 是墊片"}, SRC_A, SRC_B)]
    assert formats.write("retrieval", where, items, dense=[[1.0, 0.0], [0.0, 1.0], [0.6, 0.8]]) == 3
    with pytest.raises(ValueError, match="位置已存在"):  # 沒有就地修改：同一位置不能再寫
        formats.write("retrieval", where, items)

    got = formats.search(where, "良率", (), top_k=5)["items"]
    assert {i["item_id"] for i in got} == {"p/a-1", "p/a-2"} and all("score" in i for i in got)
    assert got[0]["content"]["text"] and got[0]["source_project"] == "test-dp"
    assert rids(formats.search(where, "良率", {SRC_B})) == ["p/a-1"]  # 撤回 B：依據 B 的看不到，其餘照舊
    hybrid = formats.search(where, "良率", {SRC_B}, top_k=5, vector=[0.0, 1.0])  # 混合檢索也套用過濾
    assert rids(hybrid) == ["p/a-1"]
    assert formats.get("retrieval", where, "c1", ())["items"][0]["content"] == {"text": "機台 T-01 良率下降", "key": "c1"}
    assert formats.get("retrieval", where, "c1", {SRC_A})["items"] == []
    assert formats.search(where, "T-02", ())["items"][0]["content"]["refs"] == [{"part": "entities", "key": "tool:T-02"}]  # 原樣回傳
    assert formats.describe("retrieval", where, ()) == {"items": 3, "keys": ["key", "refs"]}
    assert formats.describe("retrieval", where, {SRC_A})["items"] == 1
    with pytest.raises(ValueError, match="top_k"):
        formats.search(where, "良率", (), top_k=51)

    assert formats.erase("retrieval", where, [SRC_B]) == 2
    assert rids(formats.search(where, "良率 墊片", ())) == ["p/a-1"]
    formats.drop("retrieval", where)
    assert not formats.exists("retrieval", where)


def test_retrieval_rejects_invalid_and_leaves_nothing(loc):
    where = loc("retrieval")
    good = item("p/a-1", "core/chunk@0", {"text": "x"}, SRC_A)
    for bad in (item("p/a-2", "core/chunk@0", {"unit": "page"}, SRC_A),           # 缺 text
                item("p/a-2", "core/chunk@0", {"text": "x", "page": 3}, SRC_A),   # 位置鍵
                item("p/a-2", "core/chunk@0", {"text": "x", "refs": "entities"}, SRC_A),  # refs 不是陣列
                item("p/a-2", "core/chunk@0", {"text": "x", "refs": [{"part": "Bad Part", "key": "k"}]}, SRC_A),
                item("p/a-2", "core/row@0", {"table": "t", "values": {}}, SRC_A),  # 型別不屬於檢索索引
                good | {"lineage_ids": [SRC_A]}):                                 # lineage_ids 不含 rid
        with pytest.raises(ValueError):
            formats.write("retrieval", where, [good, bad] if bad["rid"] != "p/a-1" else [bad])
        assert not formats.exists("retrieval", where)
    with pytest.raises(ValueError, match="rid 重複"):
        formats.write("retrieval", where, [good, good])
    with pytest.raises(ValueError, match="位置名稱"):
        formats.write("retrieval", "Bad-Name; drop", [good])


def _schema(where):
    return pg().execute("select 1 from pg_namespace where nspname = %s", (where,)).fetchone() is not None


def test_retrieval_large_lineage(loc):
    """上游很多的一筆：lineage 不放進 Milvus 的 meta（上限 65,536 位元組），trace 讀得回原樣 [D194]。
    D194 之前，這筆的 meta 是 226,231 位元組，Milvus 拒絕整次寫入。"""
    where = loc("retrieval")
    big = item("p/big", "core/chunk@0", {"text": "上游很多的一頁"}, *[f"v_src{i:04d}" for i in range(2000)],
               upstream=[f"up-{i:05d}" for i in range(2000)])
    small = item("p/small", "core/chunk@0", {"text": "上游很少的一頁"}, SRC_A)
    assert formats._size({"envelope": formats._envelope(big, big["payload"]), "lineage": big["lineage"]}) > formats.META_MAX
    assert formats.write("retrieval", where, [big, small]) == 2
    assert formats.lineage(where, "p/big") == big["lineage"] and formats.lineage(where, "p/small") == small["lineage"]
    assert formats.lineage(where, "p/none") is None
    assert rids(formats.search(where, "上游", ())) == ["p/big", "p/small"]
    assert formats.erase("retrieval", where, ["up-00007"]) == 1  # 撤回過濾與刪除照舊依 lineage_ids
    assert formats.lineage(where, "p/big") is None and formats.lineage(where, "p/small") == small["lineage"]
    assert pg().execute(f'select count(*) as n from "{where}".lineage').fetchone()["n"] == 1
    formats.drop("retrieval", where)
    assert not formats.exists("retrieval", where) and not _schema(where)


def test_retrieval_old_format_lineage_in_meta(loc, monkeypatch):
    """D194 之前建的 collection：lineage 在 meta，沒有同名 schema。讀取、刪除、清除照舊。"""
    where = loc("retrieval")
    it = item("p/old", "core/chunk@0", {"text": "舊格式"}, SRC_A)
    monkeypatch.setattr(formats, "_meta", lambda i: {"envelope": formats._envelope(i, i["payload"]), "lineage": i["lineage"]})
    formats.write("retrieval", where, [it])
    pg().execute(f'drop schema "{where}" cascade')
    assert formats.lineage(where, "p/old") == it["lineage"]
    assert formats.erase("retrieval", where, [SRC_A]) == 1
    formats.drop("retrieval", where)
    assert not formats.exists("retrieval", where)


def test_retrieval_size_limits(loc):
    """一筆 entity 的上限在寫入前由平台擋下：錯誤說出哪一筆、哪個上限、實際大小，且不留下位置 [D194]。"""
    where = loc("retrieval")
    base = item("p/m", "core/chunk@0", {"text": ""}, SRC_A)
    pad = formats.META_MAX - formats._size(formats._meta(base))
    fits = base | {"payload": {"text": "x" * pad}}
    over = base | {"payload": {"text": "x" * (pad + 1)}}
    assert formats._size(formats._meta(fits)) == formats.META_MAX
    many = [f"up-{i:05d}" for i in range(formats.LINEAGE_MAX - 2)]
    cases = [(over, f"第 0 筆（p/m）的 meta（整個 payload 與 locators）是 {formats.META_MAX + 1} 位元組，超過 Milvus JSON 欄位上限 {formats.META_MAX}"),
             (item("p/l", "core/chunk@0", {"text": "x"}, SRC_A, upstream=[*many, "up-x"]),
              f"第 0 筆（p/l）的 lineage_ids 有 {formats.LINEAGE_MAX + 1} 個，超過上限 {formats.LINEAGE_MAX}"),
             (item("p/k", "core/chunk@0", {"text": "x", "key": "長" * 171}, SRC_A), "第 0 筆（p/k）的 key 是 513 位元組，超過上限 512"),
             (item("p/" + "r" * 511, "core/chunk@0", {"text": "x"}, SRC_A), "的 rid 是 513 位元組"),
             (item("p/i", "core/chunk@0", {"text": "x"}, "v_" + "s" * 511), "的 lineage_ids 的元素 是 513 位元組")]
    for bad, message in cases:
        with pytest.raises(ValueError, match=re.escape(message)):
            formats.write("retrieval", where, [bad])
        assert not formats.exists("retrieval", where) and not _schema(where)
    ok = [fits, item("p/l", "core/chunk@0", {"text": "x"}, SRC_A, upstream=many),
          item("p/k", "core/chunk@0", {"text": "x", "key": "x" * 512}, SRC_A)]
    assert [len(i["lineage_ids"]) for i in ok][1] == formats.LINEAGE_MAX
    assert formats.write("retrieval", where, ok) == 3  # 剛好在上限內
    assert formats.get("retrieval", where, "x" * 512, ())["items"][0]["item_id"] == "p/k"


def test_retrieval_larger_than_one_message(loc, monkeypatch):
    """全部的列超過 Milvus 一則訊息的上限（64 MiB）時，分批寫入。中途失敗時不留下位置，重試不重複 [D286]。"""
    where, n = loc("retrieval"), 1100
    items = [item(f"p/v-{i}", "core/chunk@0", {"text": f"段落 {i}", "key": f"c{i}"}, SRC_A) for i in range(n)]
    dense = [[1 / 128] * 16384] * n  # 一列 64 KiB，共約 69 MiB
    calls, insert = [], milvus().insert

    def second_fails(where, rows, **k):
        calls.append(len(rows))
        if len(calls) == 2:
            raise RuntimeError("第二批失敗")
        return insert(where, rows, **k)
    with monkeypatch.context() as m:
        m.setattr(milvus(), "insert", second_fails)
        with pytest.raises(RuntimeError, match="第二批失敗"):
            formats.write("retrieval", where, items, dense=dense)
    assert not formats.exists("retrieval", where) and not _schema(where)
    assert formats.write("retrieval", where, items, dense=dense) == n
    assert milvus().query(where, filter="", output_fields=["count(*)"])[0]["count(*)"] == n  # 筆數相同，沒有重複
    assert formats.get("retrieval", where, f"c{n - 1}", ())["items"][0]["item_id"] == f"p/v-{n - 1}"


def test_insert_batches_keep_order_and_limit():
    rows = [{"id": str(i), "text": "長" * (i % 7) * 100, "meta": {}, "lineage_ids": [str(i)], "key": None, "dense": [0.5] * 64} for i in range(200)]
    rows[50]["text"] = "長" * 5000  # 一列就超過上限：自己一批
    got = list(formats._batches(rows, 10_000))
    assert [r for b in got for r in b] == rows and [rows[50]] in got
    assert all(len(b) == 1 or sum(formats._row_size(r) for r in b) <= 10_000 for b in got) and len(got) < 100
    assert list(formats._batches([])) == []


# ---- 表格（PostgreSQL）----

def _rows():
    return [item("p/a-r1", "core/row@0", {"table": "tools", "key": "T-01", "values": {"tool_id": "T-01", "model": "DEMO-X", "since": 2021, "area": "A"}}, SRC_A),
            item("p/a-r2", "core/row@0", {"table": "tools", "key": "T-02", "values": {"tool_id": "T-02", "model": "DEMO-Y", "since": 2022, "area": "A"}}, SRC_A),
            item("p/a-r3", "core/row@0", {"table": "tools", "key": "T-03", "values": {"tool_id": "T-03", "model": "DEMO-X", "since": 2023, "area": "B",
                                                                                         "extra": {"note": "x"}}}, SRC_B),
            item("p/a-r4", "core/row@0", {"table": "parts", "values": {"part_id": "P-9", "key": "也可以是欄名"},
                                          "refs": [{"part": "entities", "key": "part:P-9"}]}, SRC_B)]


def test_rdb_crud(loc):
    where = loc("rdb")
    assert formats.write("rdb", where, _rows()) == 4
    assert {r["data_type"] for r in pg().execute("select data_type from information_schema.columns where table_schema = %s "
                                                 "and table_name = 't_tools' and column_name = 'since'", (where,))} == {"bigint"}
    got = formats.select(where, {"table": "tools", "columns": ["tool_id", "since"]}, ())
    assert [i["content"] for i in got["items"]] == [{"table": "tools", "values": {"tool_id": f"T-0{n}", "since": 2020 + n}} for n in (1, 2, 3)]
    assert got["items"][0]["key"] == "T-01" and got["items"][0]["refs"] == []
    assert formats.select(where, {"table": "parts"}, ())["items"][0]["content"]["values"] == {"part_id": "P-9", "key": "也可以是欄名"}
    assert formats.select(where, {"table": "parts"}, ())["items"][0]["refs"] == [{"part": "entities", "key": "part:P-9"}]

    q = lambda **r: formats.select(where, {"table": "tools"} | r, ())
    assert rids(q(where=[["model", "=", "DEMO-X"], ["since", ">", 2021]])) == ["p/a-r3"]
    assert rids(q(where=[["tool_id", "in", ["T-01", "T-03"]]])) == ["p/a-r1", "p/a-r3"]
    assert rids(q(where=[["model", "contains", "demo-y"]])) == ["p/a-r2"]
    assert rids(q(where=[["extra", "is_null", False]])) == ["p/a-r3"]
    assert rids(q(where=[["model", "=", "x'; drop table t_tools; --"]])) == []  # 值以參數帶入
    assert [i["content"]["values"]["tool_id"] for i in q(columns=["tool_id"], order_by=[["since", "desc"]])["items"]] == ["T-03", "T-02", "T-01"]
    page1 = q(limit=2)
    assert len(page1["items"]) == 2 and page1["next_offset"] == 2 and "next_offset" not in q(limit=2, offset=2)

    groups = q(group_by=["area"], aggregate=[{"fn": "count", "as": "n"}, {"fn": "avg", "column": "since", "as": "mean"}], order_by=[["area", "asc"]])
    assert [g["content"] for g in groups["items"]] == [{"table": "tools", "group": {"area": "A"}, "values": {"n": 2, "mean": 2021.5}, "rows": 2},
                                                       {"table": "tools", "group": {"area": "B"}, "values": {"n": 1, "mean": 2023.0}, "rows": 1}]
    assert groups["items"][0]["based_on"] == ["p/a-r1", "p/a-r2"] and groups["items"][0]["based_on_count"] == 2
    hidden_b = formats.select(where, {"table": "tools", "aggregate": [{"fn": "count", "as": "n"}, {"fn": "max", "column": "since", "as": "last"}]}, {SRC_B})
    assert hidden_b["items"][0]["content"]["values"] == {"n": 2, "last": 2022}  # 撤回在聚合之前

    for bad in ({"table": "nope"}, {"table": "tools", "columns": ["nope"]}, {"table": "tools", "where": [["since", "=", "2021"]]},
                {"table": "tools", "where": [["model", "like", "%"]]}, {"table": "tools", "where": [["extra", "=", {}]]},
                {"table": "tools", "aggregate": [{"fn": "median", "column": "since", "as": "m"}]},
                {"table": "tools", "aggregate": [{"fn": "sum", "column": "model", "as": "m"}]},
                {"table": "tools", "columns": ["model"], "aggregate": [{"fn": "count", "as": "n"}]},
                {"table": "tools", "order_by": [["since; drop", "asc"]]}, {"table": "tools", "limit": 101}, {"table": "tools", "sql": "select 1"}):
        with pytest.raises(ValueError):
            q(**{k: v for k, v in bad.items() if k != "table"}) if bad["table"] == "tools" else formats.select(where, bad, ())

    assert formats.describe("rdb", where, ()) == {"tables": [
        {"table": "parts", "rows": 1, "columns": [{"name": "part_id", "type": "text"}, {"name": "key", "type": "text"}]},
        {"table": "tools", "rows": 3, "columns": [{"name": "tool_id", "type": "text"}, {"name": "model", "type": "text"},
                                                  {"name": "since", "type": "bigint"}, {"name": "area", "type": "text"},
                                                  {"name": "extra", "type": "jsonb"}]}]}
    assert formats.describe("rdb", where, {SRC_B})["tables"] == [  # 只剩 B 的表與欄不出現
        {"table": "tools", "rows": 2, "columns": [{"name": c, "type": t} for c, t in
                                                  (("tool_id", "text"), ("model", "text"), ("since", "bigint"), ("area", "text"))]}]
    assert rids(formats.get("rdb", where, "T-02", ())) == ["p/a-r2"]
    assert formats.get("rdb", where, "T-03", {SRC_B})["items"] == []

    assert formats.erase("rdb", where, [SRC_B]) == 2
    assert rids(formats.select(where, {"table": "tools"}, ())) == ["p/a-r1", "p/a-r2"]
    assert pg().execute(f'select count(*) as n from "{where}".t_parts').fetchone()["n"] == 0  # 資料表的列真的刪掉
    formats.drop("rdb", where)
    assert not formats.exists("rdb", where)
    assert pg().execute("select 1 from pg_namespace where nspname = %s", (where,)).fetchone() is None


def test_rdb_rejects_invalid_and_leaves_nothing(loc):
    where = loc("rdb")
    mixed = _rows() + [item("p/a-r5", "core/row@0", {"table": "tools", "values": {"since": "2024"}}, SRC_A)]
    with pytest.raises(ValueError, match="tools 的欄 since 型別不一致"):
        formats.write("rdb", where, mixed)
    for bad in ({"table": "Items; drop", "values": {}}, {"table": "items", "values": {}}, {"table": "t", "values": {"rid": 1}},
                {"table": "t", "values": {"Bad Col": 1}}, {"table": "t" * 49, "values": {}}):
        with pytest.raises(ValueError):
            formats.write("rdb", where, _rows() + [item("p/a-r9", "core/row@0", bad, SRC_A)])
    assert not formats.exists("rdb", where)
    assert pg().execute("select 1 from pg_namespace where nspname = %s", (where,)).fetchone() is None
    with pytest.raises(LookupError):  # 不是 formats 建的 schema 不讀也不刪
        formats.drop("rdb", "control")


def test_rdb_column_labels(loc):
    """欄的顯示名稱（原表頭）：存成欄的註解，describe 回傳 label；欄名仍是安全的識別字。"""
    where = loc("rdb")
    sly = "批號'); drop schema public cascade; --"
    rows = [item(f"p/a-l{n}", "core/row@0", {"table": "lots", "key": lot, "values": {"h_1": lot, "h_2": rate},
                                              "labels": {"h_1": sly, "h_2": "良率"}}, SRC_A) for n, (lot, rate) in enumerate([("LT-1", "88.5%"), ("LT-2", "95.8%")])]
    assert formats.write("rdb", where, rows) == 2
    assert formats.describe("rdb", where, ())["tables"][0]["columns"] == [{"name": "h_1", "type": "text", "label": sly},
                                                                          {"name": "h_2", "type": "text", "label": "良率"}]
    assert rids(formats.select(where, {"table": "lots", "where": [["h_1", "=", "LT-2"]]}, ())) == ["p/a-l1"]
    assert pg().execute("select 1 from pg_namespace where nspname = 'public'").fetchone()  # 名稱照原樣存，不會被當成 SQL

    other = loc("rdb")
    for labels in ({"h_3": "沒有這欄"}, {"h_1": "日期"}, {"Bad Col": "x"}):  # 欄不存在、同一欄兩個名稱、欄名不合規則
        bad = item("p/a-l9", "core/row@0", {"table": "lots", "values": {"h_1": "LT-9"}, "labels": labels}, SRC_A)
        with pytest.raises(ValueError):
            formats.write("rdb", other, [rows[0], bad])
    assert not formats.exists("rdb", other)


def _queries(monkeypatch, fn):
    """fn 送出的 PostgreSQL 查詢數。"""
    conn, sent = formats.pg(), []

    class Spy:
        def execute(self, *args):
            sent.append(args)
            return conn.execute(*args)

        def __getattr__(self, name):
            return getattr(conn, name)
    with monkeypatch.context() as m:
        m.setattr(formats, "pg", Spy)
        fn()
    return len(sent)


def _refused(where, hidden=(), /, **request):
    with pytest.raises(ValueError) as exc:
        formats.select(where, {"table": "lots"} | request, hidden)
    return str(exc.value)


def test_rdb_errors_list_the_names(loc, monkeypatch):
    """表名、欄名寫錯時，錯誤列出看得到的名稱與原表頭 [D285]。"""
    where = loc("rdb")
    row = lambda n, table, src, values, **labels: item(f"p/a-n{n}", "core/row@0", {"table": table, "values": values, "labels": labels}, src)
    formats.write("rdb", where, [
        row(1, "lots", SRC_A, {"c1": "LT-1", "c2": 3, "plain": True}, c1="批號", c2="缺陷數"),
        row(2, "lots", SRC_B, {"c1": "LT-2", "c2": 4, "gone": "x"}, gone="撤回欄"),
        row(3, "withdrawn", SRC_B, {"w1": 1}, w1="撤回表的欄")])
    names = "這個表的欄：c1（批號）、c2（缺陷數）、plain"
    count = {"fn": "count", "as": "n"}
    for request in ({"columns": ["批號"]}, {"where": [["批號", "contains", "99999"]]}, {"where": [["批號", "=", 1]]}, {"where": [["批號", "in", ["x"]]]},
                    {"where": [["批號", "is_null", True]]}, {"where": [["批號", "like", "x"]]}, {"order_by": [["批號", "desc"]]},
                    {"group_by": ["批號"]}, *({"aggregate": [{"fn": fn, "column": "批號", "as": "n"}]} for fn in ("count", "sum", "avg", "min", "max"))):
        assert _refused(where, {SRC_B}, **request) == f"沒有這個欄：批號。{names}", request
    assert _refused(where, columns=["nope"]) == f"沒有這個欄：nope。{names}、gone（撤回欄）"
    assert _refused(where, where=[[["c1"], "=", "x"]]).startswith("沒有這個欄：['c1']。")
    assert _refused(where, table="批") == "沒有這個表：批。這個部件的表：lots、withdrawn"

    # 分組後只能用分組與聚合的名稱排序
    assert _refused(where, group_by=["c1"], aggregate=[count], order_by=[["缺陷數", "desc"]]) == "沒有這個排序名稱：缺陷數。分組或聚合後可用的排序名稱：c1、n"
    assert '[["c1", "desc"]]' in _refused(where, order_by=[["c1", "down"]]) and '"as": "mean"' in _refused(where, aggregate=[{"fn": "avg", "column": "c2", "as": "平均"}])

    # 撤回的表與不存在的表，訊息相同
    gone, never = (_refused(where, {SRC_B}, table=t, columns=["nope"]) for t in ("withdrawn", "never"))
    assert gone.replace("withdrawn", "never") == never == "沒有這個表：never。這個部件的表：lots"
    assert _refused(where, {SRC_A, SRC_B}, table="x") == "沒有這個表：x。這個部件的表：沒有"

    # 很長的輸入
    long = "長" * 5000
    for request in ({"table": long}, {"columns": [long]}, {"where": [["c2", "=", long]]}, {"where": [["c1", long, "x"]]}, {"where": [[long]]},
                    {"order_by": [[long, "asc"]]}, {"order_by": [[long]]}, {"aggregate": [{"fn": long}]}):
        assert len(_refused(where, **request)) < 300, request

    # 位置、欄位、資料各一次。正確的查詢不查名稱
    assert _queries(monkeypatch, lambda: formats.select(where, {"table": "lots", "where": [["c1", "=", "LT-1"]], "order_by": [["c2", "desc"]]}, ())) == 3


def test_name_lists_are_capped(loc):
    where = loc("rdb")
    cols = [f"c{n}" for n in range(200)]
    formats.write("rdb", where, [item("p/a-w1", "core/row@0", {"table": "lots", "values": dict.fromkeys(cols, 1), "labels": {"c150": "目標"}}, SRC_A),
                                 item("p/a-w2", "core/row@0", {"table": "wide", "values": dict.fromkeys(cols, 1), "labels": {c: "長" * 256 for c in cols}}, SRC_A)])
    got = _refused(where, columns=["目標"])
    assert got.startswith("沒有這個欄：目標。這個表的欄：c150（目標）、c0、c1、") and got.endswith("、c48、另有 150 個，請用 describe 看全部")
    got = _refused(where, table="wide", columns=["長" * 5000])
    assert "c0（長" in got and "請用 describe 看全部" in got and len(got) < 1300


# ---- 檔案目錄（MinIO）----

def test_files_crud(loc):
    where = loc("files")
    bucket = where.split("/")[0]
    png = b"\x89PNG fake"
    asset = f"assets/{hashlib.sha256(png).hexdigest()}"
    from io import BytesIO
    s3().put_object(bucket, asset, BytesIO(png), len(png))
    long_text = "長" * 150_000
    files = [item("p/a-f1", "core/file@0", {"path": "doc-a/p1.md", "media_type": "text/markdown", "text": "# 第一頁"}, SRC_A),
             item("p/a-f2", "core/file@0", {"path": "doc-a/p2.md", "media_type": "text/markdown", "text": long_text}, SRC_A),
             item("p/a-f3", "core/file@0", {"path": "doc-b/p1.md", "media_type": "text/markdown", "text": "# B",
                                            "refs": [{"part": "entities", "key": "tool:T-01"}]}, SRC_B),
             item("p/a-f4", "core/file@0", {"path": "doc-b/p1.png", "media_type": "image/png", "asset": asset}, SRC_B),
             item("p/a-f5", "core/file@0", {"path": "readme.md", "media_type": "text/markdown", "text": "根目錄"}, SRC_A)]
    assert formats.write("files", where, files) == 5

    root = formats.list_files(where, ())["items"]
    assert [i["content"] for i in root] == [{"path": "doc-a", "kind": "dir", "files": 2}, {"path": "doc-b", "kind": "dir", "files": 2},
                                            {"path": "readme.md", "media_type": "text/markdown", "size": len("根目錄".encode())}]
    assert root[1]["based_on"] == ["p/a-f3", "p/a-f4"]
    assert [i["content"]["path"] for i in formats.list_files(where, {SRC_B})["items"]] == ["doc-a", "readme.md"]  # 目錄只由可見路徑推得
    assert rids(formats.list_files(where, (), "doc-b")) == ["p/a-f3", "p/a-f4"]
    assert formats.list_files(where, (), limit=2)["next_offset"] == 2

    first = formats.read_file(where, "doc-a/p2.md", ())["items"][0]["content"]
    rest = formats.read_file(where, "doc-a/p2.md", (), offset=formats.READ_MAX)["items"][0]["content"]
    assert first["total"] == 150_000 and first["text"] + rest["text"] == long_text
    assert formats.read_file(where, "doc-b/p1.png", ())["items"][0]["content"] == {"path": "doc-b/p1.png", "media_type": "image/png",
                                                                                     "size": len(png), "binary": True}
    got = formats.read_file(where, "doc-b/p1.md", ())["items"][0]
    assert got["content"]["text"] == "# B" and got["refs"] == [{"part": "entities", "key": "tool:T-01"}] and got["key"] == "doc-b/p1.md"
    assert formats.read_file(where, "doc-b/p1.md", {SRC_B}) == formats.read_file(where, "no/such.md", ()) == {"items": []}
    assert rids(formats.get("files", where, "readme.md", ())) == ["p/a-f5"]
    assert formats.describe("files", where, ()) == {"files": 5} and formats.describe("files", where, {SRC_B}) == {"files": 3}
    for bad in ("../x", "/x", "a//b", "a/./b"):
        with pytest.raises(ValueError):
            formats.read_file(where, bad, ())
    with pytest.raises(ValueError):
        formats.list_files(where, (), "../")

    prefix = where.split("/", 1)[1]
    assert formats.erase("files", where, [SRC_B]) == 2
    names = {o.object_name for o in s3().list_objects(bucket, f"{prefix}/", recursive=True)}
    assert f"{prefix}/doc-b/p1.md" not in names and f"{prefix}/doc-b/p1.png" not in names and f"{prefix}/doc-a/p1.md" in names
    assert [i["content"]["path"] for i in formats.list_files(where, ())["items"]] == ["doc-a", "readme.md"]  # index.json 已改寫
    formats.drop("files", where)
    assert not formats.exists("files", where) and not list(s3().list_objects(bucket, f"{prefix}/", recursive=True))
    assert s3().stat_object(bucket, asset)  # 只刪位置內的東西


def test_files_rejects_invalid_and_leaves_nothing(loc):
    where = loc("files")
    bucket, prefix = where.split("/", 1)
    ok = item("p/a-f1", "core/file@0", {"path": "a.md", "media_type": "text/markdown", "text": "x"}, SRC_A)
    for payload in ({"path": "../a.md"}, {"path": "/a.md"}, {"path": "a//b.md"}, {"path": "a/./b.md"}, {"path": "index.json"},
                    {"path": "x" * 513}, {"text": None, "asset": "assets/" + "0" * 64}):
        bad = item("p/a-f2", "core/file@0", ok["payload"] | {"path": "b.md"} | payload, SRC_A)
        bad["payload"] = {k: v for k, v in bad["payload"].items() if v is not None}
        with pytest.raises(ValueError):
            formats.write("files", where, [ok, bad])
    with pytest.raises(ValueError, match="路徑重複"):
        formats.write("files", where, [ok, item("p/a-f2", "core/file@0", ok["payload"], SRC_A)])
    with pytest.raises(ValueError, match="asset 不存在"):
        formats.write("files", where, [item("p/a-f2", "core/file@0", {"path": "b.png", "media_type": "image/png",
                                                                       "asset": "assets/" + "0" * 64}, SRC_A)])
    assert not formats.exists("files", where) and not list(s3().list_objects(bucket, f"{prefix}/", recursive=True))
    with pytest.raises(ValueError, match="位置"):
        formats.write("files", f"{bucket}/../x", [ok])


def test_files_are_uploaded_in_parallel_and_failure_leaves_nothing(loc, monkeypatch):
    """檔案同時上傳幾個。索引的順序不變。一個檔案失敗時，等上傳中的檔案結束再清掉 [D286]。"""
    where = loc("files")
    bucket, prefix = where.split("/", 1)
    files = [item(f"p/f-{i}", "core/file@0", {"path": f"d/{i:03d}.md", "media_type": "text/markdown", "text": "x" * i}, SRC_A) for i in range(60)]
    put, busy, most, lock = s3().put_object, [], [], threading.Lock()

    def slow(bucket, name, *a, fail=None, **k):
        if name.endswith(str(fail)):
            raise RuntimeError("上傳失敗")
        with lock:
            busy.append(name)
            most.append(len(busy))
        time.sleep(0.01)
        try:
            return put(bucket, name, *a, **k)
        finally:
            with lock:
                busy.remove(name)
    with monkeypatch.context() as m:
        m.setattr(s3(), "put_object", lambda *a, **k: slow(*a, fail="/020.md", **k))
        with pytest.raises(RuntimeError, match="上傳失敗"):
            formats.write("files", where, files)
    assert not busy and not list(s3().list_objects(bucket, f"{prefix}/", recursive=True))
    monkeypatch.setattr(s3(), "put_object", slow)
    assert formats.write("files", where, files[::-1]) == 60 and max(most) > 1
    assert [(f["path"], f["size"]) for f in formats._index(where)[2]] == [(f"d/{i:03d}.md", i) for i in range(60)]


# ---- 關係圖（PostgreSQL）----

def _graph(extra=()):
    node = lambda rid, key, kind, src, **props: item(rid, "core/graph.node@0", {"key": key, "kind": kind, "props": props}, src)
    edge = lambda rid, f, t, kind, src: item(rid, "core/graph.edge@0", {"from": f, "to": t, "kind": kind}, src)
    return [node("p/a-n1", "doc:a", "document", SRC_A), node("p/a-n2", "doc:b", "document", SRC_B),
            node("p/a-n3", "page:a1", "page", SRC_A, no=1), node("p/a-n4", "page:b1", "page", SRC_B, no=1),
            node("p/a-n5", "topic:yield", "topic", SRC_A), node("p/a-n6", "topic:yield", "topic", SRC_B),  # 同一 key 兩列，不合併
            edge("p/a-e1", "doc:a", "page:a1", "has_page", SRC_A), edge("p/a-e2", "doc:b", "page:b1", "has_page", SRC_B),
            edge("p/a-e3", "topic:yield", "page:a1", "about", SRC_A), edge("p/a-e4", "topic:yield", "page:b1", "about", SRC_B),
            *extra]


def test_graph_crud(loc):
    where = loc("graph")
    assert formats.write("graph", where, _graph()) == 10
    assert rids(formats.match(where, (), kind="page")) == ["p/a-n3", "p/a-n4"]
    assert rids(formats.match(where, {SRC_B}, kind="page")) == ["p/a-n3"]
    assert rids(formats.match(where, (), props={"no": 1})) == ["p/a-n3", "p/a-n4"]
    assert formats.match(where, (), kind="page", limit=1)["next_offset"] == 1

    walk = formats.traverse(where, "topic:yield", (), depth=1)["items"]
    assert sorted(i["item_id"] for i in walk) == ["p/a-e3", "p/a-e4", "p/a-n3", "p/a-n4", "p/a-n5", "p/a-n6"]
    walk_a = formats.traverse(where, "topic:yield", {SRC_B}, direction="both", depth=2)["items"]
    assert sorted(i["item_id"] for i in walk_a) == ["p/a-e1", "p/a-e3", "p/a-n1", "p/a-n3", "p/a-n5"]  # 撤回 B 後只走得到 A
    assert rids(formats.traverse(where, "page:a1", (), direction="in", edge_kinds=["has_page"], depth=5)) == ["p/a-e1", "p/a-n1", "p/a-n3"]
    assert rids(formats.traverse(where, "topic:yield", (), node_kinds=["document"])) == ["p/a-n5", "p/a-n6"]  # page 不符：不走
    with pytest.raises(ValueError):
        formats.traverse(where, "topic:yield", (), depth=6)
    assert "hint" not in formats.traverse(where, "page:a1", ()) and "hint" not in formats.match(where, ())

    assert formats.describe("graph", where, ()) == {
        "node_kinds": [{"kind": "document", "count": 2, "example_key": "doc:a", "props": []}, {"kind": "page", "count": 2, "example_key": "page:a1", "props": ["no"]},
                       {"kind": "topic", "count": 2, "example_key": "topic:yield", "props": []}],
        "edge_kinds": [{"kind": "about", "count": 2, "from_kinds": ["topic"], "to_kinds": ["page"]},
                       {"kind": "has_page", "count": 2, "from_kinds": ["document"], "to_kinds": ["page"]}]}
    assert rids(formats.get("graph", where, "topic:yield", ())) == ["p/a-n5", "p/a-n6"]
    assert rids(formats.get("graph", where, "topic:yield", {SRC_B})) == ["p/a-n5"]

    assert formats.erase("graph", where, [SRC_B]) == 5
    assert pg().execute(f'select count(*) as n from "{where}".edges').fetchone()["n"] == 2
    formats.drop("graph", where)
    assert not formats.exists("graph", where)


def test_graph_hints(loc):
    """找不到節點時 items 是空的，另帶 hint 說明下一步 [D275]。hint 與 example_key 只由看得到的節點產生。"""
    where = loc("graph")
    node = lambda n, key, kind="pump", src=SRC_A, **props: item(f"p/a-h{n}", "core/graph.node@0", {"key": key, "kind": kind, "props": props}, src)
    odd = "50%_a\\b'\"c"  # 含 LIKE 的萬用字元、反斜線與引號的 key
    formats.write("graph", where, [
        node(1, "pump:PX-101", code="PX-101"), node(2, "pump:AA-1", src=SRC_B, code="AA-1"), node(3, "valve:PX-101", "valve"),
        node(4, "PX-9", "bare"), node(5, odd, "odd"), node(6, "secret:Z", "secret", SRC_B), *(node(10 + n, f"g{n}:SAME", "g") for n in range(7)),
        item("p/a-he", "core/graph.edge@0", {"from": "pump:PX-101", "to": "valve:PX-101", "kind": "feeds"}, SRC_A)])
    walk = lambda start, hidden=(), **k: formats.traverse(where, start, hidden, **k)

    for start in ("PX-101", "px-101", "PUMP:px-101", "tank:PX-101"):  # 只有代號、大小寫不同、前綴不同
        got = walk(start)
        assert got["items"] == [] and "相近的 key：pump:PX-101、valve:PX-101。" in got["hint"], start
    assert "相近的 key：PX-9。" in walk("pump:px-9")["hint"]  # key 沒有前綴
    assert f"相近的 key：{odd}。" in walk("K:" + odd.upper())["hint"]
    assert walk("same")["hint"].count(":SAME") == formats.NEAR_MAX == 5
    for start in ("%", "_X-101", "PX%", "PX-10", "\\", "'; drop table nodes; --", '"', "", ":", "無"):  # 不是樣式，也不比對部分字串
        got = walk(start)
        assert got["items"] == [] and "相近" not in got["hint"] and f"「{start}」" in got["hint"] and "match" in got["hint"], start
    assert len(walk("長" * 5000)["hint"]) < 200

    for kwargs in ({"direction": "in"}, {"edge_kinds": ["feeds"], "node_kinds": ["pump"]}):  # 有起點、沒有邊或被濾掉
        got = walk("pump:PX-101", **kwargs)
        assert rids(got) == ["p/a-h1"] and "hint" not in got

    # 撤回的節點與不存在的節點，回應相同
    assert walk("pump:AA-1")["items"] and "hint" not in walk("pump:AA-1")
    assert "相近" in walk("aa-1")["hint"]
    for hidden_key, missing in (("pump:AA-1", "pump:QQ-1"), ("aa-1", "qq-1"), ("Z", "Y")):
        assert json.dumps(walk(hidden_key, {SRC_B}), ensure_ascii=False).replace(hidden_key, "X") == \
            json.dumps(walk(missing, {SRC_B}), ensure_ascii=False).replace(missing, "X")
    find = lambda hidden=(), **k: formats.match(where, hidden, **k)
    assert find({SRC_B}, props={"code": "AA-1"}) == find({SRC_B}, props={"code": "QQ-1"})
    assert find({SRC_B}, kind="secret")["hint"].replace("secret", "none") == find({SRC_B}, kind="none")["hint"]
    kinds = lambda hidden: {k["kind"]: k["example_key"] for k in formats.describe("graph", where, hidden)["node_kinds"]}
    assert kinds(())["pump"] == "pump:AA-1" and kinds(())["secret"] == "secret:Z"
    assert kinds({SRC_B})["pump"] == "pump:PX-101" and "secret" not in kinds({SRC_B})

    assert "hint" not in find(props={"code": "PX-101"})
    got = find(props={"code": "px-101"})
    assert got["items"] == [] and "大小寫" in got["hint"] and "describe" in got["hint"]
    assert find(offset=100) == {"items": []}  # 不是第一頁：讀完了，不是查錯

    # 圖是空的與全部撤回，回應相同
    empty = loc("graph")
    formats.write("graph", empty, [])
    everything = {SRC_A, SRC_B}
    assert formats.traverse(empty, "PX-101", ()) == walk("PX-101", everything) == walk("no", everything)
    assert formats.match(empty, ()) == find(everything) == find(everything, kind="pump") and "空的" in find(everything)["hint"]
    assert formats.describe("graph", empty, ()) == formats.describe("graph", where, everything) == {"node_kinds": [], "edge_kinds": []}


def test_graph_hints_list_the_names(loc, monkeypatch):
    """種類或屬性名寫錯時，hint 列出看得到的名稱 [D285]。"""
    where = loc("graph")
    node = lambda n, key, kind, src=SRC_A, **props: item(f"p/a-k{n}", "core/graph.node@0", {"key": key, "kind": kind, "props": props}, src)
    edge = lambda n, a, b, kind, src=SRC_A: item(f"p/a-ke{n}", "core/graph.edge@0", {"from": a, "to": b, "kind": kind}, src)
    formats.write("graph", where, [node(1, "p1", "pump", code="P", name="甲"), node(2, "v1", "valve", size=1), node(3, "s1", "secret", SRC_B, hush=1),
                                   edge(1, "p1", "v1", "feeds"), edge(2, "p1", "s1", "hides"), edge(3, "p1", "v1", "old", SRC_B)])
    find = lambda hidden={SRC_B}, **k: formats.match(where, hidden, **k)
    walk = lambda hidden={SRC_B}, **k: formats.traverse(where, "p1", hidden, **k)
    assert find(kind="Pump") == {"items": [], "hint": "沒有這個節點種類：Pump。這個圖的節點種類：pump、valve"}
    assert find(kind="pump", props={"size": 1})["hint"] == "沒有這個屬性：size。這種節點的屬性：code、name"
    assert find(kind="x", props={"y": 1})["hint"] == "沒有這個節點種類：x。這個圖的節點種類：pump、valve。沒有這個屬性：y。這個圖的屬性：code、name、size"
    assert find((), kind="x")["hint"].endswith("：pump、secret、valve")
    assert "大小寫" in find(kind="pump", props={"code": "p"})["hint"]

    got = walk(edge_kinds=["Feeds"])
    assert rids(got) == ["p/a-k1"] and got["hint"] == "沒有這個邊的種類：Feeds。這個圖的邊的種類：feeds"
    assert walk(node_kinds=["tank"])["hint"] == "沒有這個節點種類：tank。這個圖的節點種類：pump、valve"
    for hidden_kind in ("hides", "old"):  # 另一端撤回、邊自己撤回
        assert walk(edge_kinds=[hidden_kind])["hint"].replace(hidden_kind, "no") == walk(edge_kinds=["no"])["hint"]
    assert "hint" not in walk(edge_kinds=["feeds"]) and "hint" not in walk(direction="in", edge_kinds=["feeds"]) and "hint" not in walk(edge_kinds=[])
    for got in (find(kind="長" * 5000), find(props={"長" * 5000: 1}), walk(edge_kinds=["長" * 5000])):
        assert len(got["hint"]) < 300
    # 有結果時不查名稱
    assert _queries(monkeypatch, lambda: find(kind="pump")) == 2 and _queries(monkeypatch, lambda: walk(edge_kinds=["feeds"])) == 4


def test_graph_cycle_and_truncation(loc, monkeypatch):
    where = loc("graph")
    ring = [item(f"p/a-n{i}", "core/graph.node@0", {"key": f"k{i}", "kind": "k"}, SRC_A) for i in range(4)]
    ring += [item(f"p/a-e{i}", "core/graph.edge@0", {"from": f"k{i}", "to": f"k{(i + 1) % 4}", "kind": "next"}, SRC_A) for i in range(4)]
    formats.write("graph", where, ring)
    got = formats.traverse(where, "k0", (), depth=5)  # 成環：深度有上限，查詢會結束
    assert len(got["items"]) == 8 and "truncated" not in got
    monkeypatch.setattr(formats, "TRAVERSE_MAX", 3)
    got = formats.traverse(where, "k0", (), depth=5)
    assert len(got["items"]) == 3 and got["truncated"] is True


def test_graph_rejects_invalid_and_leaves_nothing(loc):
    where = loc("graph")
    dangling = item("p/a-e9", "core/graph.edge@0", {"from": "doc:a", "to": "tool:T-99", "kind": "x"}, SRC_A)
    with pytest.raises(ValueError, match="懸空的邊 p/a-e9"):
        formats.write("graph", where, _graph([dangling]))
    for bad in (item("p/a-n9", "core/graph.node@0", {"kind": "tool"}, SRC_A),  # 缺 key
                item("p/a-e9", "core/graph.edge@0", {"from": "doc:a", "to": "doc:b", "kind": "x", "refs": []}, SRC_A)):  # 邊帶 refs
        with pytest.raises(ValueError):
            formats.write("graph", where, _graph([bad]))
    assert not formats.exists("graph", where)


# ---- GraphRAG：四個位置各寫一次、各查一次 ----

UPSTREAM = [  # 合成的上游（概念同 samples/graphrag/upstream.json，內容另造）：(id, 來源, 文字)
    ("v_test000000d1/u-01", "v_test000000d1", "機台清單：T-01，型號 DEMO-X，示範區 A"),
    ("v_test000000d1/u-02", "v_test000000d1", "機台清單：T-02，型號 DEMO-Y，示範區 A"),
    ("v_test000000d2/u-01", "v_test000000d2", "T-01 更換了零件 P-9"),
    ("v_test000000d2/u-02", "v_test000000d2", "T-02 也使用零件 P-9"),
]


def _compose():
    """像 Compose 一樣，從上游造出四個部件的紀錄，再補上必備欄位。"""
    up = {u: (src, text) for u, src, text in UPSTREAM}
    rec = lambda n, type_, payload, *ups: item(f"p_test/a-{n:02d}", type_, payload, *sorted({up[u][0] for u in ups}), upstream=ups)
    tools = {"T-01": ("DEMO-X", "v_test000000d1/u-01"), "T-02": ("DEMO-Y", "v_test000000d1/u-02")}
    uses = {"T-01": "v_test000000d2/u-01", "T-02": "v_test000000d2/u-02"}
    rows = [rec(n, "core/row@0", {"table": "tools", "key": t, "values": {"tool_id": t, "model": m}}, u) for n, (t, (m, u)) in enumerate(tools.items())]
    graph = [rec(10 + n, "core/graph.node@0", {"key": f"tool:{t}", "kind": "tool", "refs": [{"part": "attributes", "key": t}]}, tools[t][1], uses[t])
             for n, t in enumerate(tools)]
    graph += [rec(12, "core/graph.node@0", {"key": "part:P-9", "kind": "part"}, *uses.values())]
    graph += [rec(13 + n, "core/graph.edge@0", {"from": f"tool:{t}", "to": "part:P-9", "kind": "uses"}, uses[t]) for n, t in enumerate(tools)]
    passages = [rec(20 + n, "core/chunk@0", {"text": text, "key": u}, u) for n, (u, _, text) in enumerate(UPSTREAM)]
    communities = [rec(30, "core/chunk@0", {"text": "機台 T-01、T-02 透過零件 P-9 相連", "key": "community:P-9",
                                            "refs": [{"part": "entities", "key": "part:P-9"}]}, *up)]
    files = [rec(40 + n, "core/file@0", {"path": f"tools/{t}.md", "media_type": "text/markdown", "text": f"# {t}\n型號 {m}",
                                         "refs": [{"part": "entities", "key": f"tool:{t}"}]}, u) for n, (t, (m, u)) in enumerate(tools.items())]
    return {"attributes": ("rdb", rows), "entities": ("graph", graph), "passages": ("retrieval", passages),
            "communities": ("retrieval", communities), "pages": ("files", files)}


def test_graphrag_parts_round_trip(loc):
    where = {}
    for part, (kind, items) in _compose().items():
        where[part] = loc(kind)
        assert formats.write(kind, where[part], items) == len(items)

    hidden = {"v_test000000d2"}  # 撤回維修紀錄那份
    assert rids(formats.search(where["passages"], "零件 P-9", ())) == ["p_test/a-22", "p_test/a-23"]
    assert formats.search(where["passages"], "零件 P-9", hidden)["items"] == []
    summary = formats.search(where["communities"], "P-9", ())["items"][0]
    assert summary["content"]["refs"] == [{"part": "entities", "key": "part:P-9"}]
    target = summary["content"]["refs"][0]  # 照 refs 到 entities 以鍵取（日後 follow 的做法）
    assert rids(formats.get("graph", where["entities"], target["key"], ())) == ["p_test/a-12"]
    tools = formats.traverse(where["entities"], "part:P-9", (), direction="in")["items"]
    assert sorted(i["content"]["key"] for i in tools if "key" in i["content"]) == ["part:P-9", "tool:T-01", "tool:T-02"]
    attr = next(i for i in tools if i["content"].get("key") == "tool:T-01")["refs"][0]
    assert formats.get("rdb", where["attributes"], attr["key"], ())["items"][0]["content"] == {"table": "tools", "values": {"tool_id": "T-01", "model": "DEMO-X"}}
    assert formats.select(where["attributes"], {"table": "tools", "aggregate": [{"fn": "count", "as": "n"}]}, hidden)["items"][0]["content"]["values"] == {"n": 2}
    assert formats.read_file(where["pages"], "tools/T-02.md", ())["items"][0]["content"]["text"].startswith("# T-02")
    assert formats.describe("graph", where["entities"], hidden) == {"node_kinds": [], "edge_kinds": []}  # 節點都依據 d2

    for part, (kind, _) in _compose().items():
        formats.drop(kind, where[part])
        assert not formats.exists(kind, where[part])
