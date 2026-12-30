"""人工校驗疊加層 [D288]：原始紀錄不動，人的決定另外存，每個階段讀取時才合併。不呼叫 model。資料都是合成的。

revise 的測試不需要儲存。其餘需要 deploy/compose.yaml 的儲存，未啟動時略過。env 沿用 test_supersede（一行一筆紀錄）。
"""
import copy
import hashlib
import json
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from types import SimpleNamespace

import openpyxl
import pytest

import kmp_dagster
import kmp_service
from kmp import tables
from kmp.contract import ReviewRecord
from kmp.plugin import Draft, StageResult
from kmp.revise import revise, spans
from kmp_platform import artifact, control, driver, gateway, pipeline, review, services, storage
from kmp_platform.config import pg

from .acceptance.helpers import REPO, uniq
from .test_platform import stores  # noqa: F401
from .test_services import _serve
from .test_supersede import _bump, env, sup  # noqa: F401（env 是 fixture）

WHO = {"reason": "和原檔不同", "reviewer": "tester"}


# ---- kmp.revise：同一筆紀錄裡重複的內容 ----

def sheet(*columns, layout="list"):
    """試算表的表：每欄是（表頭, [(text, value, 其他鍵)]）。"""
    cells = [{"row": 0, "col": c, "text": h, "value": h} for c, (h, _) in enumerate(columns)]
    cells += [{"row": r, "col": c, "text": t, "value": v} | (x[0] if x else {}) for c, (_, vs) in enumerate(columns) for r, (t, v, *x) in enumerate(vs, 1)]
    p = tables.finish(1 + max(len(v) for _, v in columns), len(columns), cells, 1)
    return p | {"origin": "native", "layout": layout, "text": tables.sheet_readable(p)}


def edit(p, row, col, **change):
    p = copy.deepcopy(p)
    next(c for c in p["cells"] if (c["row"], c["col"]) == (row, col)).update(change)
    return p


@pytest.mark.parametrize("cell, text, value", [
    (("88", 88), "98", 98), (("88", 88), "98.5", 98.5), (("1,234", 1234), "1,300", 1300), (("97%", 0.9743), "98%", 0.98),
    (("NT$1,200", 1200), "NT$1,300", 1300), (("0.97", 0.97), "98%", 0.98), (("88", 88), "N/A", "N/A"), (("88", 88), "停機", "停機"), (("88", 88), "", None),
    (("TRUE", True), "FALSE", False), (("LT-1001", "LT-1001"), "LT-1002", "LT-1002"),
    (("2026-03-15", "2026-03-15", {"date": True}), "2026-03-16", "2026-03-16"),
    (("2026-03-15", "2026-03-15", {"date": True}), "2026/3/16", "2026-03-16"),
    (("3/15（2026-03-15）", "2026-03-15", {"date": True}), "3/16（2026-03-16）", "2026-03-16"),
])
def test_one_edited_cell_text_updates_the_other_two_places(cell, text, value):
    p = sheet(("機台", [("EX-07", "EX-07"), ("EX-08", "EX-08")]), ("值", [cell, cell]))
    got = revise("core/node.table@0", [p], edit(p, 1, 1, text=text))
    c = next(c for c in got["cells"] if (c["row"], c["col"]) == (1, 1))
    assert (c["text"], c["value"], type(c["value"])) == (text, value, type(value)) and c.get("date") == (cell[2]["date"] if len(cell) > 2 else None)
    assert got["text"] == f"機台: EX-07 | 值: {text}\n機台: EX-08 | 值: {cell[0]}"


@pytest.mark.parametrize("cell, change, why", [
    (("NT$1,200", 1200), {"text": "1,300 元"}, "只改數字"), (("97%", 0.97), {"text": "98"}, "只改數字"), (("(1,200)", -1200), {"text": "(1,300)"}, "只改數字"),
    (("2026-03-15", "2026-03-15", {"date": True}), {"text": "下週"}, "日期"), (("2026-03-15", "2026-03-15", {"date": True}), {"text": "12:30"}, "日期"),
    (("3/15（2026-03-15）", "2026-03-15", {"date": True}), {"text": "3/16（2026-03-15）"}, "括號"),
    (("88", 88), {"value": 98}, "不一致"), (("88", 88), {"text": "95", "value": 98}, "不一致"), (("TRUE", True), {"text": "可能"}, "TRUE 或 FALSE"),
])
def test_values_that_cannot_be_derived_are_refused(cell, change, why):
    p = sheet(("機台", [("EX-07", "EX-07")]), ("值", [cell]))
    with pytest.raises(ValueError, match=why) as exc:
        revise("core/node.table@0", [p], edit(p, 1, 1, **change))
    assert "第 2 列第 2 欄" in str(exc.value)


def test_table_edits_with_explicit_values_formulas_and_column_types():
    p = sheet(("值", [("(1,200)", -1200), ("3", 3)]), ("和", [("5", 5, {"formula": "=A1+1"}), ("6", 6)]), ("料號", [("N/A", "N/A"), ("A1", "A1")]),
              ("量", [("N/A", "N/A"), ("7", 7)]), ("混", [("N/A", "N/A"), ("A1", "A1"), ("8", 8)]))
    cell = lambda q, r, c: next(x for x in q["cells"] if (x["row"], x["col"]) == (r, c))
    do = lambda r, c, **ch: cell(revise("core/node.table@0", [p], edit(p, r, c, **ch)), r, c)
    assert do(1, 0, text="1,300", value=1300)["value"] == 1300  # 自己給一致的 text 與 value
    assert "formula" not in do(1, 1, text="9") and "formula" in do(1, 1, fill={"name": "紅", "hex": "#FF0000"})
    assert do(1, 2, text="123")["value"] == "123" and do(1, 3, text="123")["value"] == 123  # 同一欄是文字或數字
    with pytest.raises(ValueError, match="文字還是數字"):
        do(1, 4, text="123")
    now = revise("core/node.table@0", [p], edit(p, 2, 0, text="4"))  # 看著改過的內容再改一次，或改回來
    assert cell(revise("core/node.table@0", [p, now], edit(now, 2, 0, text="5")), 2, 0)["value"] == 5
    assert revise("core/node.table@0", [p, now], edit(now, 2, 0, text="3")) == p
    with pytest.raises(ValueError, match="text 和 cells"):
        revise("core/node.table@0", [p], p | {"text": "亂寫"})
    with pytest.raises(ValueError, match="增減列"):
        revise("core/node.table@0", [p], p | {"rows": 9})
    with pytest.raises(ValueError, match="算不出這張表"):
        revise("core/node.table@0", [odd := p | {"text": "別的寫法"}], edit(odd, 2, 0, text="4"))


def test_plain_table_rows_can_be_added():
    p = tables.finish(2, 2, [{"row": r, "col": c, "text": t} for r, row in enumerate([["機台", "值"], ["EX-07", "35"]]) for c, t in enumerate(row)]) | {"origin": "ocr"}
    more = copy.deepcopy(p) | {"rows": 3}
    more["cells"] += [{"row": 2, "col": 0, "text": "EX-08"}, {"row": 2, "col": 1, "text": "36"}]
    assert revise("core/node.table@0", [p], more)["text"] == "機台: EX-07 | 值: 35\n機台: EX-08 | 值: 36"
    with pytest.raises(ValueError, match="沒有 value"):
        revise("core/node.table@0", [p], edit(p, 1, 1, text="36", value=36))
    with pytest.raises(ValueError, match="重複的位置"):
        revise("core/node.table@0", [p], p | {"cells": p["cells"] + p["cells"][:1]})


def test_ocr_chart_and_spans():
    o = {"origin": "ocr", "target": "t", "lines": [{"text": t, "bbox": [0, 0, 1, 1], "confidence": 0.9} for t in ("壓力 35", "正常")], "text": "壓力 35\n正常"}
    by_text, lines = revise("core/node.ocr@0", [o], o | {"text": "壓力 53\n正常"}), copy.deepcopy(o)
    lines["lines"][0]["text"] = "壓力 53"
    assert by_text == revise("core/node.ocr@0", [o], lines) and by_text["lines"][0]["text"] == "壓力 53" and by_text["text"] == "壓力 53\n正常"
    for bad in (o | {"text": "壓力 53"}, lines | {"text": "壓力 54\n正常"}):
        with pytest.raises(ValueError):
            revise("core/node.ocr@0", [o], bad)
    c = {"origin": "native", "title": "良率", "series": [{"name": "A", "points": [{"category": "1月", "y": 90.0}]}]}
    c["text"] = tables.chart_text(c)
    new = copy.deepcopy(c)
    new["series"][0]["points"][0]["y"] = 95
    assert revise("core/node.chart@0", [c], new)["text"] == "良率\nA: 1月=95"
    assert tables.chart_text({"series": c["series"], "axes": {"value": {"number_format": "0%"}}}) == "A: 1月=90"  # 沒有標題，軸也沒有
    with pytest.raises(ValueError, match="series"):
        revise("core/node.chart@0", [c], c | {"text": "良率\nA: 1月=95"})
    with pytest.raises(ValueError, match="數字格式"):
        revise("core/node.chart@0", [c | {"text": "良率\nA: 1月=90%"}], new)
    mark = lambda a, b: [{"start": a, "end": b, "marks": ["sup"]}]
    assert spans("10-6 Pa", "102-6 Pa", mark(2, 4)) == mark(3, 5) and spans("10-6 Pa", "10-7 Pa", mark(2, 4)) == mark(2, 4)
    assert spans("abc", "xyzw", mark(0, 3)) == mark(0, 4) and spans("10-6 Pa", "10-6 kPa", mark(2, 4)) == mark(2, 4)
    with pytest.raises(ValueError, match="重疊"):
        spans("abcd", "aXYd", mark(0, 2))
    t = {"origin": "native", "role": "body", "text": "10-6 Pa", "spans": mark(2, 4)}
    assert revise("core/node.text@0", [t], t | {"text": "約 10-6 Pa"})["spans"] == mark(4, 6)


# ---- 平台：env 是一行一筆紀錄的文件 ----

def line(e, text, unit=None):
    return next(r for r in storage.records(e.key, "extract", unit) if r["payload"]["text"] == text)


def decide(e, r, action, **kw):
    if action == "correct" and "text" in kw:
        kw["value"] = r["payload"] | {"text": kw.pop("text")}
    return review.submit(e.dp, r["id"], action, fingerprint=r["version"]["fingerprint"], **WHO | kw)


def status(e):
    return {(d["target_id"], d["action"]): d["status"] for d in review.decisions(e.dp)}


def raw(e):
    """全部儲存的紀錄，一列不差。"""
    return pg().execute(f"select id, rev, live, doc from dp_{e.key}.records order by seq").fetchall()


def test_correct_reject_and_withdraw(env):  # noqa: F811
    env.put("a.txt", "甲一\n甲二\n雜訊\n表一|1")
    env.drain()
    base, before, base_text = raw(env), {r["id"]: r for r in storage.records(env.key, "compose")}, env.published()
    doc = decide(env, line(env, "甲一"), "correct", text="甲1")
    assert set(doc) == set(ReviewRecord.__annotations__)  # 形狀和 A1 第 4 節相同
    decide(env, line(env, "雜訊"), "reject")
    decide(env, line(env, "表一|1"), "correct", text="表一|2")
    assert raw(env) == base  # 提交決定不改任何紀錄
    with pytest.raises(pipeline.ReviewPending, match="人的決定"):
        env.published()
    env.drain()
    assert env.published() == sorted(["甲1", "甲二", "表一|2", "表一|2"])
    assert [r for r in raw(env) if "/n-" in r["id"]] == [r for r in base if "/n-" in r["id"]]  # 原始讀取紀錄不變
    for t in ("甲一", "雜訊", "表一|1"):
        decide(env, line(env, t), "approve")
    env.drain()
    after = {r["id"]: r for r in storage.records(env.key, "compose")}
    # 群不比：s.topics 沿用上一次的成員順序，退回過的成員回來時排在最後（有狀態的 Cluster 都可能這樣）
    strip = lambda rs: {i: (r["type"], r["payload"], r["version"]["fingerprint"]) for i, r in rs.items() if r["payload"]["text"] != "群"}
    assert strip(after) == strip(before) and env.published() == base_text
    assert pg().execute(f"select count(*) as n from dp_{env.key}.reviews").fetchone()["n"] == 6  # 只新增


def test_submit_checks_before_writing(env):  # noqa: F811
    src = env.put("a.txt", "甲一\n甲二")
    env.drain()
    r, unit, out = line(env, "甲一"), storage.records(env.key, "densify")[0], storage.records(env.key, "compose")[0]
    fp = r["version"]["fingerprint"]

    def refused(match, target=r["id"], action="reject", **kw):
        with pytest.raises(review.ReviewError, match=match):
            review.submit(env.dp, target, action, **{"fingerprint": fp} | WHO | kw)
    refused("沒有紀錄", target=f"{src}/n-0000")
    refused("沒有紀錄", target=src + "x")
    refused("fingerprint", fingerprint="sha256:x")
    refused("reason", reason=" ")
    refused("reviewer", reviewer="")
    refused("adjudicate", action="adjudicate", value={})
    refused("value", action="correct")
    refused("value", action="reject", value={"text": "x"})
    refused("extract.*改", target=unit["id"], fingerprint=unit["version"]["fingerprint"])
    refused("compose.*改", target=out["id"], fingerprint=out["version"]["fingerprint"])
    refused("不能改", target=src, fingerprint=storage.get(env.key, src)["version"]["fingerprint"])
    refused("JSON", action="correct", value={"text": float("nan")})
    refused("其他紀錄", action="correct", value={"text": "x", "target": line(env, "甲二")["id"]})
    env.put("a.txt", "甲三", supersedes=src)
    env.drain()
    refused("不是現行")
    assert review.decisions(env.dp) == []


def test_no_decisions_means_no_change(env, monkeypatch):  # noqa: F811
    env.put("a.txt", "甲一\n表一|1")
    env.drain()
    env.published()
    fps = {(r["plugin"], r["unit"]): r["input_fp"] for st in pipeline.STAGES[1:] for r in storage.runs(env.key, st)}
    for (name, unit), fp in fps.items():
        m = pipeline._plugins[name][0]
        assert fp == pipeline._input_fp(m, {}, pipeline._raw_inputs(env.key, m, unit)) == pipeline._input_fp(m, {}, pipeline._inputs(env.key, m, unit))
    seen, execute = [], type(pg()).execute
    monkeypatch.setattr(type(pg()), "execute", lambda self, q, *a, **k: seen.append(str(q)) or execute(self, q, *a, **k))
    assert set(pipeline.plan(env.dp).values()) == {"ok"}
    assert sum("reviews" in q or "to_regclass" in q for q in seen) == 1  # 一次 plan 只多一個查詢，問表存不存在
    assert artifact.item(env.dp, env.key, storage.records(env.key, "compose")[0])["review"] == "auto-passed"


def test_everything_rejected_clears_the_old_output(env):  # noqa: F811
    a = env.put("a.txt", "甲一\n表一|1")
    env.drain()
    for r in storage.records(env.key, "extract", a):
        decide(env, r, "reject")
    env.drain()
    assert env.published() == [] and not storage.records(env.key, "compose") and pipeline.pending(env.dp) == []
    for r in storage.records(env.key, "extract", a):
        decide(env, r, "approve")
    env.drain()
    assert env.published() == ["甲一", "表一|1", "表一|1"]


def test_a_correction_can_empty_a_later_stage(env):  # noqa: F811
    """s.tab 只輸出有 | 的行。改掉之後 s.tables 沒有輸入，舊的輸出也要清掉。"""
    env.put("a.txt", "甲一\n表一|1")
    env.drain()
    decide(env, line(env, "表一|1"), "correct", text="表一 1")
    env.drain()
    assert env.text("s.tables") == [] and env.published() == ["甲一", "表一 1"]


def test_rejecting_the_bad_input_unblocks_a_failed_plugin(env):  # noqa: F811
    env.broken.add("s.units")
    env.put("a.txt", "!壞")
    env.drain()
    assert [s for (p, _), s in pipeline.plan(env.dp).items() if p == "s.units"] == ["failed"]
    decide(env, line(env, "!壞"), "reject")
    env.drain()
    assert set(pipeline.plan(env.dp).values()) == {"ok"}


def test_empty_input_without_a_decision_keeps_the_old_output(env):  # noqa: F811
    """關閉上游部件時的行為不變：輸入變成空的，舊的輸出留著。別的文件有決定也一樣。"""
    env.put("a.txt", "甲一\n表一|1")
    b = env.put("b.txt", "乙一")
    env.drain()
    decide(env, line(env, "乙一", b), "reject")
    env.drain()
    manifest, run, d = pipeline._plugins["s.tab"]
    pipeline._plugins["s.tab"] = (manifest | {"optional": True}, run, d)
    pipeline.set_profile(env.dp, {"s.tab": {"enabled": False}}, by="u")
    env.drain()
    assert env.text("s.tables") == ["表一|1"]


# ---- 補上的內容 ----

@pytest.fixture
def real(stores, tmp_path, monkeypatch):  # noqa: F811
    """真的內建 plugin（不呼叫 model）、一個合成的事實 plugin，與一個 HTTP 服務。"""
    monkeypatch.setattr(pipeline, "_plugins", {})
    for n in ("extract_text", "extract_sheet", "extract_blocks", "densify_basic", "compose_chunks", "compose_graphrag", "compose_okf", "compose_sheets"):
        pipeline.install_plugin(REPO / "plugins" / n)

    def facts(ctx, inputs, prev, cfg):
        return StageResult(outputs=[Draft("core/unit.fact@0", {"origin": "program", "text": ln, "topic": "t"}, [sup(r)])
                                    for r in inputs for ln in r["payload"]["text"].splitlines() if ln.strip()])
    pipeline.install({"name": "t.facts", "version": "1", "stage": "densify", "input_types": ["core/node.text@0"], "output_types": ["core/unit.fact@0"],
                      "deterministic": True, "models": [], "unit_of_work": "document"}, facts, {})
    pipeline.install({"name": "t.said", "version": "1", "stage": "compose", "input_types": ["core/unit.fact@0"], "output_types": ["core/chunk@0"],
                      "deterministic": True, "models": [], "unit_of_work": "project"},
                     lambda ctx, inputs, prev, cfg: StageResult(outputs=[Draft("core/chunk@0", {"text": r["payload"]["text"]}, [sup(r)]) for r in inputs]), {})
    dp = uniq("review")
    storage.create_project(key := control.create_data_project(dp, catalog_listed=False))
    sent, http = [], services._http

    def spy(url, body=None, *a, **k):
        if url.endswith("/run"):
            sent.append(json.loads(body))
        return http(url, body, *a, **k)
    monkeypatch.setattr(services, "_http", spy)
    example = shutil.copytree(REPO / "packages" / "kmp-service" / "example", tmp_path / "service")  # 名稱每次不同，免得和同時執行的測試撞名
    (example / "manifest.yaml").write_text((example / "manifest.yaml").read_text(encoding="utf-8").replace("name: example", f"name: {dp}"), encoding="utf-8")
    server, url = _serve(kmp_service.app(example))
    name = services.register_service(url, project=dp, by="t")

    def put(filename, content, **kw):
        path = tmp_path / filename
        if isinstance(content, str):
            path.write_text(content, encoding="utf-8")
        else:
            wb = openpyxl.Workbook()
            for row in content:
                wb.active.append(row)
            wb.save(path)
        return pipeline.upload(dp, path, classification="C", owner="u", **kw)

    def drain():
        while todo := [k for k, s in pipeline.plan(dp).items() if s == "pending"]:
            assert pipeline.run_unit(dp, *todo[0])["status"] == "ok"
    said = lambda r: re.sub(r"[0-9a-f]{8,}", "", json.dumps(r["payload"], ensure_ascii=False))  # 去掉 id：id 是亂數，可能剛好含有要找的數字
    find = lambda word, kind="": next(r for r in storage.records(key, "extract") if word in said(r) and kind in r["type"])
    has = lambda word: {r["version"]["producer"]["plugin"].split(".")[-1] for r in storage.records(key, "compose") if word in said(r)}
    yield SimpleNamespace(dp=dp, key=key, put=put, drain=drain, find=find, has=has, sent=sent)
    services.remove_service(name, by="t")
    server.shutdown()
    server.server_close()
    artifact.drop(f"{dp}/a")
    artifact.drop(f"{dp}/chunks")
    storage.drop_project(key)
    pg().execute("delete from control.data_projects where name = %s", (dp,))


def shape(x):
    """只留結構：鍵與型別。"""
    if isinstance(x, dict):
        return {k: shape(v) for k, v in sorted(x.items())}
    if isinstance(x, list):
        return sorted({json.dumps(shape(v), sort_keys=True) for v in x})
    return "number" if isinstance(x, (int, float)) and not isinstance(x, bool) else type(x).__name__


ROWS = [["批號", "機台", "良率"], *[[f"LT-{1000 + i}", "EX-07", 60 + i] for i in range(29)]]
SAID = [{"name": "said", "type": "retrieval", "composer": "t.said"}]


def test_real_plugins_and_an_http_service_need_no_change(real):
    a = real.put("a.md", "# 保養 PM-01\n\nEX-07 的壓力是 35 mTorr\n\n雜訊浮水印 ZZ-99\n")
    real.put("b.xlsx", ROWS)
    real.drain()
    first, base = [shape(s) for s in real.sent], {r["id"]: r["payload"] for r in storage.records(real.key, "compose")}
    real.sent.clear()
    t = real.find("LT-1028", "table")
    decide(real, r := real.find("35 mTorr", "text"), "correct", text=r["payload"]["text"].replace("35", "53"))
    decide(real, real.find("ZZ-99", "text"), "reject")
    decide(real, t, "correct", value=edit(t["payload"], 29, 2, text="99"))  # 只改一格的 text
    x = review.add(real.dp, a, "core/node.text@0", {"origin": "native", "text": "EX-09 漏讀的備註", "role": "body"}, {"page": 1}, **WHO)
    real.drain()
    assert real.sent and {json.dumps(shape(i), sort_keys=True) for s in real.sent for i in s["inputs"]} <= {json.dumps(i, sort_keys=True) if isinstance(i, dict) else i for s in first for i in s["inputs"]}
    assert all(set(s) == {"inputs", "prev", "cfg", "blobs"} for s in real.sent) and "53 mTorr" in json.dumps(real.sent, ensure_ascii=False)
    assert not real.has("35 mTorr") and not real.has("ZZ-99") and not real.has("88") and real.has("漏讀的備註") >= {"chunks", "said"}
    assert {"chunks", "sheets", "graphrag", "okf"} <= real.has("99")
    row = next(r for r in storage.records(real.key, "compose", plugin="core.compose.sheets") if "LT-1028" in json.dumps(r["payload"]) and r["type"] == "core/row@0")
    assert 99 in row["payload"]["values"].values()  # rdb 的值是數字
    rec = storage.get(real.key, x)
    assert rec["version"]["producer"]["plugin"] == "human" and rec["lineage"]["locators"][0] | {"page": 1} == rec["lineage"]["locators"][0]
    assert storage.input_ids(real.key, rec) == [a] and set(rec) == set(r)
    version = artifact.publish_parts(real.dp, f"{real.dp}/a", SAID)
    assert artifact.build(f"{real.dp}/a", version) and artifact.publish(real.dp, f"{real.dp}/chunks")
    for d in review.decisions(real.dp):  # 收回：用原始內容，補上的退回
        decide(real, storage.get(real.key, d["target_id"]), "reject" if d["target_id"] == x else "approve")
    real.drain()
    assert {r["id"]: r["payload"] for r in storage.records(real.key, "compose")} == base


def test_review_status_follows_every_path(real):
    real.put("a.md", "第一段 A1\n\n第二段 B2\n")
    real.drain()
    decide(real, real.find("A1", "text"), "approve")
    seen = lambda plugin: {r["payload"]["text"]: i["review"] for r in storage.records(real.key, "compose", plugin=plugin)
                           for i in [artifact.item(real.dp, real.key, r, view=review.View(real.key))]}
    assert seen("t.said") == {"第一段 A1": "human-reviewed", "第二段 B2": "auto-passed"}
    # 整頁的段落還有一條路沒有人看過
    assert seen("core.compose.chunks") == {"第一段 A1\n第二段 B2": "auto-passed", "第一段 A1": "human-reviewed", "第二段 B2": "auto-passed"}
    version = artifact.publish_parts(real.dp, f"{real.dp}/a", SAID)  # 核准不改內容，不必重跑
    snap = pg().execute("select snapshot from control.artifact_versions where name = %s and version = %s", (f"{real.dp}/a", version)).fetchone()["snapshot"]
    assert sorted(json.loads(ln)["review"] for ln in storage.get_blob(real.key, snap).splitlines()) == ["auto-passed", "human-reviewed"]
    for r in storage.records(real.key, "extract"):
        decide(real, r, "approve")
    assert set(seen("core.compose.chunks").values()) == {"human-reviewed"}


def test_add_is_checked_and_can_be_withdrawn(real):
    a = real.put("a.md", "第一段 A1\n")
    real.put("b.xlsx", ROWS)
    real.drain()
    node = {"origin": "native", "text": "漏讀", "role": "body"}

    def refused(match, source=a, type_="core/node.text@0", payload=node, locator={"page": 1}, **kw):
        with pytest.raises(review.ReviewError, match=match):
            review.add(real.dp, source, type_, payload, locator, **WHO | kw)
    refused("沒有來源", source="v_none")
    refused("core/node", type_="core/unit.fact@0")
    refused("text", payload={"origin": "native", "role": "body"})
    refused("page", locator={})
    refused("page", locator={"page": 0})
    refused("range", type_="core/node.table@0", payload=sheet(("值", [("1", 1)])))
    refused("reason", reason="")
    refused("其他紀錄", type_="core/node.picture@0", payload={"origin": "native", "asset": "assets/" + "0" * 64})
    refused("text", type_="core/node.table@0", payload=sheet(("值", [("1", 1)])) | {"text": "別的"}, locator={"page": 1, "range": "A1:A2"})
    assert not review.decisions(real.dp)
    x = review.add(real.dp, a, "core/node.text@0", node, {"page": 1}, **WHO)
    assert review.add(real.dp, a, "core/node.text@0", node, {"page": 1}, **WHO) == x  # 同一筆補兩次還是一筆
    again = review.add(real.dp, a, "core/node.text@0", node | {"text": "第一段 A1"}, {"page": 1}, **WHO)  # 和讀到的內容相同（漏讀第二次出現）
    assert again != real.find("第一段 A1", "text")["id"]
    real.drain()
    assert real.has("漏讀")
    _bump("core.extract.text")
    real.drain()
    assert real.has("漏讀") and artifact.publish_parts(real.dp, f"{real.dp}/a", SAID)
    decide(real, storage.get(real.key, x), "reject")
    real.drain()
    assert not real.has("漏讀")
    review.add(real.dp, a, "core/node.text@0", node, {"page": 1}, **WHO)
    real.drain()
    assert real.has("漏讀")


def test_copies_of_the_old_text_are_reported(env):  # noqa: F811
    """流程圖的連接線在讀取時抄下圖形的文字。改了圖形，連接線不會跟著變，所以要提醒。"""
    a = env.put("a.txt", "甲一\n乙一")
    env.drain()
    r = line(env, "乙一")
    pg().execute(f"update dp_{env.key}.records set doc = jsonb_set(doc, '{{payload,from_text}}', '\"甲一\"') where id = %s", (r["id"],))
    with pytest.warns(UserWarning, match=r["id"]):
        decide(env, line(env, "甲一", a), "correct", text="甲1")


def test_reserved_plugin_name(env):  # noqa: F811
    manifest, run, _ = pipeline._plugins["s.tab"]
    with pytest.raises(ValueError, match="保留"):
        pipeline.install(manifest | {"name": "human"}, run, {})


def test_existing_projects_get_the_table(env):  # noqa: F811
    """project 沒有 reviews 表時讀取照常。第一次提交決定時才建表，多個連線同時提交也正確。"""
    names = "甲乙丙丁戊己庚辛"
    env.put("a.txt", "\n".join(names))
    env.drain()
    has = lambda: pg().execute("select to_regclass(%s) as t", (f"dp_{env.key}.reviews",)).fetchone()["t"]
    assert len(env.published()) == 8 and review.decisions(env.dp) == [] and not has()
    targets, gate = [line(env, t) for t in names], threading.Barrier(8)
    with ThreadPoolExecutor(8) as pool:  # 每個執行緒有自己的連線
        list(pool.map(lambda r: (gate.wait(20), decide(env, r, "correct", text=r["payload"]["text"] + "1")), targets))
    assert has() and len(review.decisions(env.dp)) == 8
    env.drain()
    assert env.published() == sorted(t + "1" for t in names)
    control.init()  # 不為其他 project 建表
    assert "reviews" not in storage.UPGRADE


# ---- 換新版的沿用 ----

def test_decisions_follow_a_new_version_before_its_first_run(env):  # noqa: F811
    v1 = env.put("a.txt", "甲一\n甲二\n雜訊\n看過")
    env.drain()
    decide(env, line(env, "甲一"), "correct", text="甲1")
    decide(env, line(env, "雜訊"), "reject")
    decide(env, line(env, "看過"), "approve")
    env.drain()
    v2 = env.put("a.txt", "新的一行\n甲一\n雜訊\n甲二\n看過", supersedes=v1)
    env.step()  # 只讀了新版。下游第一次執行就要讀到沿用的內容
    texts = lambda name: [r["payload"]["text"] for r in pipeline._inputs(env.key, pipeline._plugins[name][0], v2)]
    assert texts("s.units") == ["新的一行", "甲1", "甲二", "看過"]
    env.drain()
    assert not [r for r in storage.records(env.key, "densify", v2) if r["payload"]["text"] in ("甲一", "雜訊")]
    assert env.state(v1) == "stale" and env.published() == sorted(["新的一行", "甲1", "甲二", "看過"]) and review.unconfirmed(env.dp) == []
    assert status(env) == {(line(env, t, v1)["id"], a): "carried" for t, a in (("甲一", "correct"), ("雜訊", "reject"), ("看過", "approve"))}
    v3 = env.put("a.txt", "甲一\n雜訊", supersedes=v2)  # 再換一版：沿用的決定繼續沿用
    env.drain()
    assert env.published() == ["甲1"]
    decide(env, line(env, "甲一", v3), "approve")  # 對新紀錄的決定優先
    env.drain()
    assert env.published() == ["甲一"]
    v4 = pipeline.restore(env.dp, v2)
    env.drain()
    assert env.state(v4) == "active" and env.published() == sorted(["新的一行", "甲一", "甲二", "看過"])  # 最近的決定是用原始內容


@pytest.mark.parametrize("text, n", [("甲3\n乙一", 0), ("甲一\n甲一\n乙一", 2)])
def test_unmatched_decisions_block_publishing_until_confirmed(env, text, n):  # noqa: F811
    v1 = env.put("a.txt", "甲一\n乙一")
    env.drain()
    old = line(env, "甲一")
    decide(env, old, "correct", text="甲1")
    env.drain()
    env.published()
    v2 = env.put("a.txt", text, supersedes=v1)
    assert env.published() == ["乙一", "甲1"]  # 新版還在等待，舊版照常
    env.drain()
    with pytest.raises(pipeline.ReviewPending, match=old["id"]):
        env.published()
    [todo] = review.unconfirmed(env.dp)
    assert todo["target_id"] == old["id"] and todo["source"] == v2 and len(todo["candidates"]) == n and todo["filename"] == "a.txt"
    new = [r for r in storage.records(env.key, "extract", v2) if r["payload"]["text"].startswith("甲")]
    decide(env, new[0], "correct", text="甲1")
    decide(env, old, "approve")  # 對舊目標提交 approve：不再沿用
    env.drain()
    assert review.unconfirmed(env.dp) == [] and "甲1" in env.published()


def test_duplicates_are_not_guessed(env):  # noqa: F811
    """舊版有兩筆相同的內容，人只退回一筆。新版剩一筆時，不能把它也退回。"""
    v1 = env.put("a.txt", "甲一\n甲一\n乙一")
    env.drain()
    second = next(r for r in storage.records(env.key, "extract", v1) if r["id"].endswith(".2"))
    decide(env, second, "reject")
    env.drain()
    env.put("a.txt", "甲一\n乙一", supersedes=v1)
    env.drain()
    assert "甲一" in env.text() and [d["target_id"] for d in review.unconfirmed(env.dp)] == [second["id"]]


def test_removed_sources_and_unmatched_approvals_do_not_block(env):  # noqa: F811
    a, b = env.put("a.txt", "甲一"), env.put("b.txt", "乙一")
    env.drain()
    decide(env, line(env, "甲一"), "correct", text="甲1")
    decide(env, line(env, "乙一"), "approve")
    pipeline.remove(env.dp, a)
    env.put("b.txt", "乙二", supersedes=b)
    env.drain()
    assert env.published() == ["乙二"] and set(status(env).values()) == {"inactive"}
    pipeline.restore(env.dp, a)
    env.drain()
    assert env.published() == ["乙二", "甲1"]


def test_added_content_must_be_confirmed_in_a_new_version(real):
    a = real.put("a.md", "第一段 A1\n")
    real.drain()
    node = {"origin": "native", "visibility": "visible", "text": "漏讀 C3", "role": "body"}  # 和 plugin 讀到時的 payload 相同
    x = review.add(real.dp, a, "core/node.text@0", node, {"page": 1}, **WHO)
    real.drain()
    a2 = real.put("a.md", "第一段 A1\n\n第二段 B2\n", supersedes=a)
    real.drain()
    assert [d["target_id"] for d in review.unconfirmed(real.dp)] == [x]
    review.add(real.dp, a2, "core/node.text@0", node, {"page": 1}, **WHO)  # 再補一次就算確認
    real.drain()
    assert review.unconfirmed(real.dp) == [] and real.has("漏讀 C3") and artifact.publish_parts(real.dp, f"{real.dp}/a", SAID)
    real.put("a.md", "第一段 A1\n\n漏讀 C3\n", supersedes=a2)  # 新版自己讀到了：不必再補
    real.drain()
    assert review.unconfirmed(real.dp) == [] and sum(r["payload"]["text"] == "漏讀 C3" for r in storage.records(real.key, "compose", plugin="t.said")) == 1


def test_ids_that_change_in_a_rerun_follow_the_same_rules(env):  # noqa: F811
    """同一個來源重跑後讀出的內容不同：對不到的決定待確認。"""
    a = env.put("a.txt", "甲一\n乙一")
    env.drain()
    old = line(env, "甲一")
    decide(env, old, "correct", text="甲1")
    manifest, run, d = pipeline._plugins["s.extract"]

    def other(ctx, inputs, prev, cfg):
        res = run(ctx, inputs, prev, cfg)
        for x in res.outputs:
            x.payload["text"] = x.payload["text"].replace("甲一", "甲壹")
        return res
    pipeline._plugins["s.extract"] = (manifest | {"version": "2"}, other, d)
    env.drain()
    assert [(d["target_id"], d["source"]) for d in review.unconfirmed(env.dp)] == [(old["id"], a)]
    with pytest.raises(pipeline.ReviewPending):
        env.published()
    pipeline._plugins["s.extract"] = (manifest | {"version": "3"}, run, d)  # 內容回來了，決定再次生效
    env.drain()
    assert env.published() == ["乙一", "甲1"]


# ---- 發佈的檢查、執行中的提交、Dagster、Cluster ----

def test_publish_waits_until_the_affected_units_succeed(env):  # noqa: F811
    a, b = env.put("a.txt", "甲一"), env.put("b.txt", "!乙一")
    env.broken.add("s.facts")  # 選用的 plugin 在 b 失敗，和人的決定無關
    env.drain()
    env.published()
    r = line(env, "甲一", a)
    env.broken.add("s.units")
    decide(env, r, "correct", text="!甲1")
    with pytest.raises(pipeline.ReviewPending, match="s.units") as exc:
        env.published()
    assert "a.txt" in str(exc.value) and "b.txt" not in str(exc.value) and "執行一次 pipeline" in str(exc.value)
    env.drain()  # s.units 失敗，下游還是舊的內容
    with pytest.raises(pipeline.ReviewPending, match="s.units"):
        env.published()
    decide(env, r, "correct", text="甲1")
    env.drain()
    env.put("c.txt", "丙一")  # 還沒處理的新文件不擋：成品已經用了人的決定
    assert env.published() == ["!乙一", "甲1"]


def test_chunk_set_publish_is_checked_too(real):
    real.put("a.md", "第一段 A1\n")
    real.drain()
    decide(real, r := real.find("A1", "text"), "correct", text="第一段 A9")
    with pytest.raises(pipeline.ReviewPending):
        artifact.publish(real.dp, f"{real.dp}/chunks")
    real.drain()
    assert artifact.publish(real.dp, f"{real.dp}/chunks") and r


def test_a_decision_during_a_run_is_not_lost(env, monkeypatch):  # noqa: F811
    a = env.put("a.txt", "甲一")
    env.drain()
    _bump("s.units")
    started, go = threading.Event(), threading.Event()
    manifest, run, d = pipeline._plugins["s.units"]

    def slow(*args):
        started.set()
        go.wait(20)
        return run(*args)
    pipeline._plugins["s.units"] = (manifest, slow, d)
    t = threading.Thread(target=pipeline.run_unit, args=(env.dp, "s.units", a))
    t.start()
    assert started.wait(20)
    decide(env, line(env, "甲一"), "correct", text="甲1")
    go.set()
    t.join()
    assert ("s.units", a) in pipeline.pending(env.dp)
    pipeline._plugins["s.units"] = (manifest, run, d)
    env.drain()
    assert env.published() == ["甲1"]


def test_dagster_reruns_after_each_decision(env):  # noqa: F811
    seen, ran = set(), []

    def sensor():  # 模擬 Dagster：同一個 run key 只執行一次
        while new := [r for r in kmp_dagster.run_requests([env.dp])[0] if r.run_key not in seen]:
            for r in new:
                seen.add(r.run_key)
                ran.append(r.asset_selection[0].path[1].replace("_", ".", 1))
                pipeline.run_unit(env.dp, ran[-1], r.partition_key.rsplit("/", 1)[1])
    env.put("a.txt", "甲一\n乙一")
    sensor()
    r = line(env, "甲一")
    for action, kw, want in (("correct", {"text": "甲1"}, ["乙一", "甲1"]), ("approve", {}, ["乙一", "甲一"]), ("correct", {"text": "甲1"}, ["乙一", "甲1"]), ("reject", {}, ["乙一"])):
        ran.clear()
        decide(env, r, action, **kw)
        sensor()
        assert env.published() == want and set(ran) >= {"s.units", "s.all"} and pipeline.pending(env.dp) == []


@pytest.fixture
def groups(env):  # noqa: F811
    """Cluster 輸出 core/relation@1，沿用上一次的名稱（和 core.cluster.topics 相同）。"""
    def cluster(ctx, inputs, prev, cfg):
        label = prev[0]["payload"]["label"] if prev else "群一"
        if any(r["payload"]["text"].startswith("!") for r in inputs):
            raise RuntimeError("boom")
        return StageResult(outputs=[Draft("core/relation@1", {"origin": "program", "kind": "related", "label": label, "members": [r["id"] for r in inputs]}, [sup(r) for r in inputs])])
    say = lambda ctx, inputs, prev, cfg: StageResult(outputs=[Draft("core/chunk@0", {"text": r["payload"]["label"], "part": "g"}, [sup(r)]) for r in inputs])
    base = {"version": "1", "deterministic": True, "models": [], "unit_of_work": "project"}
    pipeline.install(base | {"name": "s.rel", "stage": "cluster", "input_types": ["x/unit@0"], "output_types": ["core/relation@1"], "optional": True}, cluster, {})
    pipeline.install(base | {"name": "s.say", "stage": "compose", "input_types": ["core/relation@1"], "output_types": ["core/chunk@0"]}, say, {})
    return env


def test_one_batch_cannot_give_two_groups_the_same_label(groups):
    groups.put("a.txt", "甲一")
    groups.drain()
    [rel] = [r for r in storage.records(groups.key, "cluster") if r["type"] == "core/relation@1"]
    other = copy.deepcopy(rel) | {"id": rel["id"] + ".2"}
    other["payload"]["label"] = "群二"
    storage.append(groups.key, "cluster", rel["version"]["producer"]["plugin"], rel["id"].split("/")[0], other, ("x", []))
    res = review.submit_many(groups.dp, [{"target_id": r["id"], "fingerprint": r["version"]["fingerprint"], "action": "correct", "value": r["payload"] | {"label": "新名稱"}}
                                         for r in (rel, other)], **WHO)
    assert [d["target_id"] for d in res["accepted"]] == [rel["id"]] and "唯一" in res["errors"][0]["message"]


def test_cluster_reads_the_corrected_previous_output(groups):
    env = groups  # noqa: F811
    env.put("a.txt", "甲一")
    env.drain()
    [rel] = storage.records(env.key, "cluster", plugin="s.rel")
    with pytest.raises(review.ReviewError, match="members"):
        decide(env, rel, "correct", value=rel["payload"] | {"members": ["v_000000000000/u-00000000000000000000000000000000"]})
    decide(env, rel, "correct", value=rel["payload"] | {"label": "人改的名稱"})
    env.drain()
    assert env.text("s.say") == ["人改的名稱"]
    b = env.put("b.txt", "!乙一")
    env.drain()  # Cluster 失敗：原來的紀錄留著，沒有把改過的內容寫進去
    assert storage.records(env.key, "cluster", plugin="s.rel") == [rel] and env.text("s.say") == ["人改的名稱"]
    decide(env, line(env, "!乙一", b), "correct", text="乙一")
    env.drain()
    [new] = storage.records(env.key, "cluster", plugin="s.rel")
    assert new["payload"]["label"] == "人改的名稱" and len(new["payload"]["members"]) == 2  # 沿用的是人改過的名稱
    assert [d["target_id"] for d in review.unconfirmed(env.dp)] == [rel["id"]]  # 群的成員變了，由人確認
    decide(env, new, "approve")
    decide(env, rel, "approve")
    env.drain()
    assert env.published()


def test_trial_and_failure_do_not_store_the_corrected_view(env):  # noqa: F811
    a = env.put("a.txt", "甲一")
    env.drain()
    decide(env, line(env, "甲一"), "correct", text="甲1")
    env.drain()
    manifest, run, _ = pipeline._plugins["s.units"]
    pipeline._plugins["s.units"] = (manifest | {"config_schema": {"type": "object", "properties": {"n": {"type": "integer"}}}}, run, {"n": 1})
    before = raw(env)
    assert pipeline.trial(env.dp, {"s.units": {"n": 2}}, [a])["s.units"] == {"status": "ok", "changed": [], "added": [], "removed": []}
    assert raw(env) == before


def test_driver_correct_uses_the_same_path(env):  # noqa: F811
    env.put("a.txt", "甲一")
    env.drain()
    p = driver.Platform()
    r = line(env, "甲一")
    p.correct(env.dp, r["id"], {"text": "甲1"}, "u")
    [seen] = p.list_records(env.dp, stage="extract")
    assert (seen["payload"], seen["review"], seen["id"]) == ({"text": "甲1"}, "human-reviewed", r["id"])
    with pytest.raises(review.ReviewError):
        p.correct(env.dp, storage.records(env.key, "densify")[0]["id"], {"text": "x"}, "u")


def test_decision_time_uses_the_database_clock(env):  # noqa: F811
    env.put("a.txt", "甲一")
    env.drain()
    from datetime import datetime
    at = datetime.fromisoformat(decide(env, line(env, "甲一"), "approve")["at"])
    assert abs(at - storage.clock()) < timedelta(seconds=30)


# ---- payload 指到其他紀錄的型別：OCR、圖的種類、圖形結構、箭頭、群 ----

@pytest.fixture
def deck(stores, monkeypatch):  # noqa: F811
    """真的 pptx plugin 加上假的 OCR 與假的 model，跑 sample-02 與它的新版（只有第 1 頁與第 10 頁不同）。"""
    ran = []
    monkeypatch.setattr(pipeline, "_plugins", {})
    monkeypatch.setattr(gateway, "ocr", lambda project, engine, image, media_type, **k: [
        {"text": f"讀到 {hashlib.sha256(image).hexdigest()[:8]}", "bbox": [0, 0, 1, 0.5], "confidence": 0.9}, {"text": "第二行", "bbox": [0, 0.5, 1, 1], "confidence": 0.9}])
    monkeypatch.setattr(gateway, "call", lambda project, model, messages, **k: ("other", model))
    for n in ("extract_pptx", "extract_ocr", "extract_figure_type", "extract_blocks", "densify_basic", "compose_chunks"):
        pipeline.install_plugin(REPO / "plugins" / n)

    def structs(ctx, inputs, prev, cfg):
        """每筆 OCR：箭頭由圖片指到 OCR，以及包住這個箭頭的群組（兩層的 id）。"""
        by = {r["id"]: r for r in inputs}
        out = []
        for r in inputs:
            if r["type"] == "core/node.ocr@0":
                pic = r["payload"]["target"]
                out.append(Draft("core/node.structure@0", {"origin": "program", "kind": "flow", "members": [pic, r["id"]], "container": pic,
                                                           "edges": [{"from": pic, "to": r["id"]}], "note": "箭頭"}, [sup(r), sup(by[pic])]))
        return StageResult(outputs=out)

    def outer(ctx, inputs, prev, cfg):
        return StageResult(outputs=[Draft("core/node.structure@0", {"origin": "program", "kind": "group", "members": [r["id"]], "note": "外層"}, [sup(r)])
                                    for r in inputs if "箭頭" in r["payload"].get("note", "")])

    def facts(ctx, inputs, prev, cfg):
        return StageResult(outputs=[Draft("core/unit.fact@0", {"origin": "program", "text": r["payload"]["text"], "topic": "t"}, [sup(r)]) for r in inputs])

    def rel(ctx, inputs, prev, cfg):  # 和 core.cluster.topics 一樣：成員依來源與 id 排序，所以換版後順序會變
        inputs = sorted(inputs, key=lambda r: r["id"])
        return StageResult(outputs=[Draft("core/relation@1", {"origin": "program", "kind": "related", "label": "群", "members": [r["id"] for r in inputs]}, [sup(r) for r in inputs])])
    base = {"version": "1", "deterministic": True, "models": [], "unit_of_work": "document"}
    pipeline.install(base | {"name": "t.arrow", "stage": "extract", "input_types": ["core/node.ocr@0", "core/node.picture@0"], "output_types": ["core/node.structure@0"]}, structs, {})
    pipeline.install(base | {"name": "t.outer", "stage": "extract", "input_types": ["core/node.structure@0"], "output_types": ["core/node.structure@0"]}, outer, {})
    pipeline.install(base | {"name": "t.facts", "stage": "densify", "input_types": ["core/node.ocr@0"], "output_types": ["core/unit.fact@0"]}, facts, {})
    pipeline.install(base | {"name": "t.rel", "stage": "cluster", "input_types": ["core/unit.fact@0"], "output_types": ["core/relation@1"], "unit_of_work": "project"}, rel, {})
    dp = uniq("review")
    storage.create_project(key := control.create_data_project(dp, catalog_listed=False))
    pipeline.set_profile(dp, {"core.extract.ocr": {"page_images": False}}, by="t")

    def drain():
        while todo := [k for k, s in pipeline.plan(dp).items() if s == "pending"]:
            ran.append(todo[0])
            assert pipeline.run_unit(dp, *todo[0])["status"] == "ok"
    put = lambda name, **kw: pipeline.upload(dp, REPO / "samples" / name, classification="C", owner="u", **kw)
    yield SimpleNamespace(dp=dp, key=key, put=put, drain=drain)
    artifact.drop(f"{dp}/chunks")
    storage.drop_project(key)
    pg().execute("delete from control.data_projects where name = %s", (dp,))


pages = lambda r: {loc["page"] for loc in r["lineage"]["locators"]}
SAME = set(range(2, 10))  # 新舊兩版相同的頁


def test_decisions_on_records_that_point_to_others_follow_a_new_version(deck):
    v1 = deck.put("sample-02.pptx")
    deck.drain()
    old = [r for r in storage.records(deck.key, "extract", v1) if pages(r) <= SAME]
    kinds = {"core/node.ocr@0", "core/node.figure_type@0", "core/node.structure@0", "core/node.picture@0", "pptx/connector@0"}
    assert kinds <= {r["type"] for r in old}
    ocr = next(r for r in old if r["type"] == "core/node.ocr@0")
    arrow = next(r for r in old if r["payload"].get("note") == "箭頭" and ocr["id"] in r["payload"]["members"])
    outer = next(r for r in old if r["payload"].get("note") == "外層" and r["payload"]["members"] == [arrow["id"]])
    decide(deck, ocr, "correct", value=ocr["payload"] | {"text": "人改的字\n第二行"})
    decide(deck, arrow, "correct", value=arrow["payload"] | {"note": "人改的箭頭"})
    decide(deck, outer, "reject")
    done = {ocr["id"], arrow["id"], outer["id"]}
    for r in [r for k in sorted(kinds) for r in [r for r in old if r["type"] == k and r["id"] not in done][:15]]:  # 每一種都要有
        decide(deck, r, "correct", value=r["payload"])  # 內容沒有改：效果等於核准
    deck.drain()
    v2 = deck.put("sample-02-v2.pptx", supersedes=v1)
    deck.drain()
    assert storage.get(deck.key, v1)["state"] == "stale" and review.unconfirmed(deck.dp) == []
    recs = review.View(deck.key).apply(storage.records(deck.key, "extract", v2))
    new = next(r for r in recs if r["payload"].get("text", "").startswith("人改的字"))
    assert v1 not in json.dumps([r["payload"] for r in recs])  # 沿用的值不指到舊版的紀錄
    ids = {r["id"]: r for r in recs}
    assert ids[new["payload"]["target"]]["type"] == "core/node.picture@0" and new["payload"]["lines"][0]["text"] == "人改的字"
    a = next(r for r in recs if r["payload"].get("note") == "人改的箭頭")
    assert a["payload"]["members"] == [new["payload"]["target"], new["id"]] and a["payload"]["edges"] == [{"from": new["payload"]["target"], "to": new["id"]}]
    assert a["payload"]["container"] == new["payload"]["target"]
    assert not [r for r in recs if r["payload"].get("note") == "外層" and r["payload"]["members"] == [a["id"]]]
    facts = [r["payload"]["text"] for r in storage.records(deck.key, "densify", v2) if r["type"] == "core/unit.fact@0"]
    assert "人改的字\n第二行" in facts
    used = {d["type"] for d in review.decisions(deck.dp) if d["status"] == "carried"}
    assert kinds <= used and artifact.publish(deck.dp, f"{deck.dp}/chunks")


def test_facts_and_groups_follow_a_new_version_with_the_same_content(deck):
    """事實與群也用 id 指到其他紀錄。內容相同的新版（restore）要全部沿用，群的成員換成新版的 id。"""
    v1 = deck.put("sample-02.pptx")
    deck.drain()
    fact = next(r for r in storage.records(deck.key, "densify", v1) if r["type"] == "core/unit.fact@0")
    decide(deck, fact, "correct", value=fact["payload"] | {"text": "人改的事實"})
    deck.drain()
    [rel] = storage.records(deck.key, "cluster")
    decide(deck, rel, "correct", value=rel["payload"] | {"label": "人改的群", "members": rel["payload"]["members"][1:]})
    deck.drain()
    pipeline.remove(deck.dp, v1)
    v2 = pipeline.restore(deck.dp, v1)
    deck.drain()
    assert review.unconfirmed(deck.dp) == []
    [new] = review.View(deck.key).apply(storage.records(deck.key, "cluster"))
    assert new["payload"]["label"] == "人改的群" and len(new["payload"]["members"]) == len(rel["payload"]["members"]) - 1
    assert all(m.startswith(v2) for m in new["payload"]["members"])
    dropped = storage.latest(deck.key, [rel["payload"]["members"][0], *(set(storage.records(deck.key, "cluster")[0]["payload"]["members"]) - set(new["payload"]["members"]))])
    assert len({r["payload"]["text"] for r in dropped.values()}) == 1  # 少掉的是同一筆事實


def test_a_correction_without_a_change_never_blocks(env):  # noqa: F811
    v1 = env.put("a.txt", "甲一\n乙一")
    env.drain()
    r = line(env, "甲一")
    decide(env, r, "correct", value=r["payload"])
    assert not [k for k, s in pipeline.plan(env.dp).items() if s == "pending"]  # 內容沒變，不重跑
    assert review.View(env.key).reviewed(r)
    env.put("a.txt", "乙一", supersedes=v1)
    env.drain()
    assert review.unconfirmed(env.dp) == [] and env.published() == ["乙一"]


def test_only_one_of_two_same_pictures_is_not_guessed(env):  # noqa: F811
    """內容相同的兩筆，只有一筆核准：新版不沿用，也不擋。"""
    v1 = env.put("a.txt", "甲一\n甲一")
    env.drain()
    decide(env, storage.records(env.key, "extract", v1)[0], "approve")
    v2 = env.put("a.txt", "甲一\n甲一\n乙一", supersedes=v1)
    env.drain()
    view = review.View(env.key)
    assert env.published() and not any(view.reviewed(r) for r in storage.records(env.key, "extract", v2))


# ---- 審核政策 [D291] ----

def look(e, action="approve", **kw):
    """提交決定給全部還沒看過的紀錄。"""
    return review.submit_many(e.dp, [r | {"action": action} for r in review.unreviewed(e.dp)], **WHO | kw)


def pending(e):
    return [k for k, s in pipeline.plan(e.dp).items() if s == "pending"]


def versions(e):
    return pg().execute("select count(*) as n from control.artifact_versions where name = %s", (f"{e.dp}/a",)).fetchone()["n"]


def test_policy_all_needs_every_item_reviewed(env):  # noqa: F811
    env.put("a.txt", "甲一\n甲二")
    env.put("b.txt", "乙一")
    env.drain()
    assert review.policy(env.dp) == "none" and env.published() == ["乙一", "甲一", "甲二"]  # 預設：沒有人看過也能發佈
    before = raw(env)
    review.set_policy(env.dp, "all", by="tester")
    assert not pending(env) and raw(env) == before  # 切換政策不觸發重跑
    with pytest.raises(pipeline.ReviewPending) as exc:
        env.published()
    said = str(exc.value)
    assert versions(env) == 1 and "還要看 3 筆" in said and "a.txt" in said and "2 筆，第 1、2 頁" in said and "b.txt" in said and "review.unreviewed" in said
    todo = review.unreviewed(env.dp)
    assert [(r["filename"], r["pages"], r["stage"]) for r in todo] == [("a.txt", [1], "extract"), ("a.txt", [2], "extract"), ("b.txt", [1], "extract")]
    decide(env, line(env, "甲一"), "approve")
    decide(env, line(env, "甲二"), "correct", text="甲二改")
    with pytest.raises(pipeline.ReviewPending, match="再執行一次 pipeline"):
        env.published()
    env.drain()
    with pytest.raises(pipeline.ReviewPending, match="還要看 1 筆"):
        env.published()
    decide(env, line(env, "乙一"), "reject")
    env.drain()
    assert review.unreviewed(env.dp) == [] and env.published() == ["甲一", "甲二改"]
    review.set_policy(env.dp, "none", by="other")
    assert not pending(env) and [(h["policy"], h["by"]) for h in review.policy_history(env.dp)] == [("all", "tester"), ("none", "other")]


def test_policy_all_with_a_new_version(env):  # noqa: F811
    """沿用的決定算看過。只有新的內容要再看。"""
    v1 = env.put("a.txt", "甲一\n甲二")
    env.drain()
    review.set_policy(env.dp, "all", by="t")
    assert len(look(env)["accepted"]) == 2 and env.published() == ["甲一", "甲二"]
    env.put("a.txt", "甲一\n甲二\n甲三", supersedes=v1)
    env.drain()
    assert [r["pages"] for r in review.unreviewed(env.dp)] == [[3]]
    with pytest.raises(pipeline.ReviewPending, match="還要看 1 筆"):
        env.published()
    look(env)
    assert env.published() == ["甲一", "甲三", "甲二"]


def test_policy_all_does_not_block_what_the_platform_makes(env):  # noqa: F811
    """處理報告沒有上游紀錄，不檢查。空的 project 也沒有要看的內容。"""
    review.set_policy(env.dp, "all", by="t")
    alone = [{"name": "report", "type": "files", "composer": artifact.report.COMPOSER}]
    assert review.unreviewed(env.dp) == [] and artifact.publish_parts(env.dp, f"{env.dp}/a", alone) and env.published() == []
    env.put("a.txt", "甲一")
    env.drain()
    both = alone + [{"name": "all", "type": "retrieval", "composer": "s.all"}]
    with pytest.raises(pipeline.ReviewPending):
        artifact.publish_parts(env.dp, f"{env.dp}/a", both)
    look(env)
    assert artifact.publish_parts(env.dp, f"{env.dp}/a", both)


def test_only_the_published_parts_are_checked(env):  # noqa: F811
    env.put("a.txt", "甲一\n表一|1")
    env.drain()
    review.set_policy(env.dp, "all", by="t")
    tables_only = [{"name": "t", "type": "retrieval", "composer": "s.tables"}]
    [r] = review.unreviewed(env.dp, tables_only)
    assert r["target_id"] == line(env, "表一|1")["id"]
    review.submit_many(env.dp, [r | {"action": "approve"}], **WHO)
    assert artifact.publish_parts(env.dp, f"{env.dp}/a", tables_only)
    with pytest.raises(pipeline.ReviewPending):
        env.published()


def test_chunk_set_follows_the_policy(real):
    real.put("a.md", "第一段 A1\n")
    real.drain()
    review.set_policy(real.dp, "all", by="t")
    name = f"{real.dp}/chunks"
    with pytest.raises(pipeline.ReviewPending, match="審核政策是 all"):
        artifact.publish(real.dp, name)
    chunks = [{"type": "retrieval", "composer": "core.compose.chunks"}]
    res = review.submit_many(real.dp, [r | {"action": "approve"} for r in review.unreviewed(real.dp, chunks)], **WHO)
    assert res["accepted"] and not res["errors"] and artifact.publish(real.dp, name)


def test_policy_stays_when_the_plugin_settings_change(env):  # noqa: F811
    review.set_policy(env.dp, "all", by="t")
    first = pipeline.set_profile(env.dp, {"s.facts": {"enabled": False}}, by="t")
    review.set_policy(env.dp, "none", by="t")
    pipeline.set_profile(env.dp, {}, by="t")
    pipeline.rollback_profile(env.dp, first, by="t")  # 退回 plugin 的設定，不退回政策
    assert review.policy(env.dp) == "none" and pipeline._overrides(env.dp)["s.facts"] == {"enabled": False}
    review.set_policy(env.dp, "all", by="t")
    assert pipeline._overrides(env.dp)["s.facts"] == {"enabled": False}
    with pytest.raises(ValueError, match="set_policy"):
        pipeline.set_profile(env.dp, {"review_policy": "none"}, by="t")
    for bad in (dict(value="sample", by="t"), dict(value="all", by=" ")):
        with pytest.raises(ValueError):
            review.set_policy(env.dp, **bad)
    with pytest.raises(ValueError, match="沒有這個 project"):
        review.set_policy("no-such-project", "all", by="t")


def test_submit_many_checks_each_decision(env):  # noqa: F811
    env.put("a.txt", "甲一\n甲二\n甲三")
    env.drain()
    a, b, c = (line(env, t) for t in ("甲一", "甲二", "甲三"))
    one = lambda r, action, **kw: {"target_id": r["id"], "fingerprint": r["version"]["fingerprint"], "action": action} | kw
    res = review.submit_many(env.dp, [one(a, "approve"), one(b, "approve") | {"fingerprint": "sha256:old"}, one(c, "correct"), one(c, "reject", reason="雜訊"),
                                      {"target_id": "v_000000000000/n-0000", "action": "approve"}], **WHO)
    assert [(d["target_id"], d["action"], d["reason"]) for d in res["accepted"]] == [(a["id"], "approve", WHO["reason"]), (c["id"], "reject", "雜訊")]
    assert [e["target_id"] for e in res["errors"]] == [b["id"], c["id"], "v_000000000000/n-0000"] and "fingerprint" in res["errors"][0]["message"]
    twice = review.submit_many(env.dp, [one(b, "correct", value=b["payload"] | {"text": "改"}), one(b, "approve")], **WHO)  # 同一個目標以最後一筆為準
    assert len(twice["accepted"]) == 2 and review.View(env.key).last[b["id"]].action == "approve"
    assert len(review.decisions(env.dp)) == 3 and review.submit_many(env.dp, [], **WHO) == {"accepted": [], "errors": []}


# ---- model 寫的內容要有人看過它本身 [D291] ----

@pytest.fixture
def written(env, monkeypatch):  # noqa: F811
    """env 加上由假 model 寫的圖片描述、事實、群、知識，以及不用 model 的整頁單元。m.compose 每個來源紀錄產生一個 chunk。"""
    monkeypatch.setattr(gateway, "call", lambda project, model, messages, **k: ("回覆", model))
    said = lambda r: r["payload"].get("text") or r["payload"].get("statement") or r["payload"]["label"]

    def add(name, stage, ins, out, make, unit="document", model=True):
        def run(ctx, inputs, prev, cfg):
            if model:
                ctx.model.call("m", [])
            return StageResult(outputs=make(inputs))
        pipeline.install({"name": name, "version": "1", "stage": stage, "input_types": ins, "output_types": [out], "deterministic": True,
                          "models": ["m"] if model else [], "unit_of_work": unit}, run, {})
    each = lambda type_, body: lambda inputs: [Draft(type_, body(r), [sup(r)]) for r in inputs]
    add("m.figure", "extract", ["x/line@0"], "core/node.figure@0", each("core/node.figure@0", lambda r: {"origin": "model", "target": r["id"], "text": "圖:" + said(r)}))
    add("m.facts", "densify", ["x/line@0"], "core/unit.fact@0", each("core/unit.fact@0", lambda r: {"origin": "model", "text": "事實:" + said(r), "topic": "t"}))
    add("m.figures", "densify", ["core/node.figure@0"], "x/figures@0", each("x/figures@0", lambda r: {"text": said(r)}), model=False)  # 圖片描述照抄進單元
    add("m.page", "densify", ["x/line@0"], "x/page@0", lambda inputs: [Draft("x/page@0", {"text": "整頁"}, [sup(r) for r in inputs])], model=False)
    add("m.topics", "cluster", ["core/unit.fact@0"], "core/relation@1", lambda inputs: [Draft("core/relation@1", {
        "origin": "model", "kind": "related", "label": "群", "members": [r["id"] for r in inputs]}, [sup(r) for r in inputs])], "project")
    add("m.insight", "synthesize", ["core/relation@1"], "core/knowledge.insight@0", each("core/knowledge.insight@0", lambda r: {
        "origin": "model", "kind": "summary", "topic": "t", "statement": "重點"}), "project")
    add("m.compose", "compose", ["x/figures@0", "core/unit.fact@0", "x/page@0", "core/relation@1", "core/knowledge.insight@0"], "core/chunk@0",
        each("core/chunk@0", lambda r: {"text": said(r)}), "project", model=False)
    env.install = add
    env.parts = [{"name": "m", "type": "retrieval", "composer": "m.compose"}]
    env.publish = lambda: artifact.publish_parts(env.dp, f"{env.dp}/a", env.parts)
    env.seen = lambda: {r["payload"]["text"]: artifact.item(env.dp, env.key, r)["review"] for r in storage.records(env.key, "compose", plugin="m.compose")}
    return env


def test_what_a_model_wrote_needs_its_own_decision(written):
    env = written  # noqa: F811
    env.put("a.txt", "甲一")
    env.drain()
    env.publish()  # 政策是 none 時和之前相同
    decide(env, line(env, "甲一"), "approve")  # 只看過原文
    texts = ["圖:甲一", "事實:甲一", "群", "重點"]
    assert env.seen() == {"整頁": "human-reviewed"} | dict.fromkeys(texts, "auto-passed")  # 整頁沒有經過 model，由上游繼承
    todo = review.unreviewed(env.dp, env.parts)
    assert sorted(r["type"] for r in todo) == ["core/knowledge.insight@0", "core/node.figure@0", "core/relation@1", "core/unit.fact@0"]
    review.set_policy(env.dp, "all", by="t")
    recs = {r["id"]: r for s in ("extract", "densify", "cluster", "synthesize") for r in storage.records(env.key, s)}
    for n, (text, type_) in enumerate(zip(texts, ("core/node.figure@0", "core/unit.fact@0", "core/relation@1", "core/knowledge.insight@0"))):
        with pytest.raises(pipeline.ReviewPending, match=f"還要看 {4 - n} 筆"):
            env.publish()
        decide(env, next(r for r in recs.values() if r["type"] == type_), "approve")
        assert env.seen()[text] == "human-reviewed" and list(env.seen().values()).count("human-reviewed") == n + 2  # 一次只多一筆
    assert not pending(env) and review.unreviewed(env.dp, env.parts) == [] and env.publish()


def test_deciding_everything_listed_is_enough(written):
    """每一條路只列最靠近成品的一筆。全部核准之後就能發佈，不必看原文。有修改時，model 重寫的內容要再看。"""
    env = written  # noqa: F811
    env.put("a.txt", "甲一\n甲二")
    env.put("b.txt", "乙一")
    env.drain()
    review.set_policy(env.dp, "all", by="t")
    only = lambda t: [r["type"] for r in review.unreviewed(env.dp, env.parts)].count(t)
    assert (only("x/line@0"), only("core/node.figure@0"), only("core/unit.fact@0"), only("core/relation@1"), only("core/knowledge.insight@0")) == (3, 3, 3, 1, 1)
    res = review.submit_many(env.dp, [r | {"action": "approve"} for r in review.unreviewed(env.dp, env.parts)], **WHO)
    assert not res["errors"] and review.unreviewed(env.dp, env.parts) == [] and env.publish()
    # 只發佈知識時，只要看知識那一筆
    env.install("m.top", "compose", ["core/knowledge.insight@0"], "core/chunk@0", lambda inputs: [Draft("core/chunk@0", {"text": "只有重點"}, [sup(r)]) for r in inputs], "project", False)
    env.put("c.txt", "丙一")
    env.drain()
    assert [r["type"] for r in review.unreviewed(env.dp, [{"type": "retrieval", "composer": "m.top"}])] == ["core/knowledge.insight@0"]
    look(env)
    decide(env, line(env, "丙一"), "correct", text="丙一改")
    env.drain()
    assert {"core/node.figure@0", "core/unit.fact@0"} <= {r["type"] for r in review.unreviewed(env.dp, env.parts)}
    look(env)
    assert env.publish() and "事實:丙一改" in env.seen()


def test_model_output_that_cannot_be_decided_says_why(written):
    env = written  # noqa: F811
    env.install("m.writer", "compose", ["x/page@0"], "core/chunk@0", lambda inputs: [Draft("core/chunk@0", {"text": "改寫"}, [sup(r)]) for r in inputs], "project")
    env.put("a.txt", "甲一")
    env.drain()
    review.set_policy(env.dp, "all", by="t")
    look(env)
    with pytest.raises(pipeline.ReviewPending, match="m.writer 的 core/chunk@0 由 model 產生.*請關閉這個 plugin"):
        artifact.publish_parts(env.dp, f"{env.dp}/a", [{"name": "w", "type": "retrieval", "composer": "m.writer"}])
    assert env.publish()  # 其他部件不受影響
