"""core.compose.sheets：資料清單的列寫進 rdb 部件，每張清單一張表卡（design 5.3）。

前半以假的 ctx 執行（extract_sheet → densify_basic → compose_sheets）。後半寫進真的儲存，以 MCP 的 select 查詢。
測試資料都由這裡的程式產生，內容是虛構的。
"""
import io
import json
import re

import pytest

from kmp import okf, sheets
from kmp.types import CONTAINER_SCHEMAS as SCHEMAS, IDENT
from jsonschema import Draft202012Validator

from .test_plugins import feed, kind, make_ctx, plugin, records


def compose(*files, **cfg):
    """files：(檔名, csv 文字, extract 的設定)。回傳（result, 頁單元, 組成的 records）。"""
    units = []
    for i, (name, text, extract_cfg) in enumerate(files):
        manifest, module, defaults = plugin("extract_sheet")
        src = {"id": f"src{i}", "type": "core/source@1", "version": {"rev": 1}, "payload": {"filename": name}}
        nodes = records(module.run(make_ctx({src["id"]: text.encode()}), [src], [], defaults | extract_cfg), manifest, [src])
        for n in nodes:
            n["id"] = f"{src['id']}/{n['id']}"
        manifest, module, _ = plugin("densify_basic")
        page = records(module.run(make_ctx({}), feed(manifest, nodes), [], {}), manifest, nodes)
        page[0]["id"] = f"unit/{name}"
        units += page
    manifest, module, defaults = plugin("compose_sheets")
    result = module.run(make_ctx({}), feed(manifest, units), [], defaults | cfg)
    return result, units, records(result, manifest, units)


def rows_of(recs):
    return [r for r in recs if r["type"] == "core/row@0"]


def card_of(recs):
    (card,) = [r for r in recs if r["type"] == "core/file@0"]
    return card


def valid(recs):
    """每筆合 schema，也合 formats 寫入 rdb 前的檢查（同一欄只有一種型別、同一欄只有一個顯示名稱）。"""
    from kmp_platform import formats
    assert all(not list(Draft202012Validator(SCHEMAS[r["type"]]).iter_errors(r["payload"])) for r in recs)
    rows = [{"rid": r["id"], "payload": r["payload"]} for r in rows_of(recs)]
    assert formats._check_rows(rows) == []


MIXED = "批號,厚度,良率\n" + "".join(f"L{i:04d},{i if i % 2 else i + 0.5},{'N/A' if i % 9 == 0 else '95%'}\n" for i in range(30))


def test_rows_carry_fixed_columns_and_normalized_types():
    result, units, recs = compose(("量測.csv", MIXED, {}))
    rows = rows_of(recs)
    valid(recs)
    assert len(rows) == 30 and len({r["payload"]["table"] for r in rows}) == 1
    first = rows[0]["payload"]
    assert list(first["values"])[:3] == ["source", "page", "row"]
    assert first["values"]["source"] == "src0" and first["values"]["page"] == 1 and first["values"]["row"] == 2
    labels = first["labels"]
    by_label = {v: k for k, v in labels.items()}
    assert by_label["批號"] and by_label["列"] == "row"
    assert first["values"][by_label["厚度"]] == 0.5 and rows[1]["payload"]["values"][by_label["厚度"]] == 1.0  # int 與 float 混在一欄：都是 float
    assert first["values"][by_label["良率"]] is None and rows[1]["payload"]["values"][by_label["良率"]] == 0.95
    assert first["key"] == f"{first['table']}/r2"
    loc = rows[0]["lineage"]["locators"][0]
    assert loc["range"] == "A2:C2" and loc["anchor"] == "sheet:CSV row:2" and loc["label"] == "sheet「CSV」"  # 每列指回原檔的列
    assert not [c for c in result.checks if c.level != "info"]


def test_dates_are_iso_and_text_keeps_the_original():
    raw = "日期,時間,料號,數量\n" + "".join(f"2026/1/{i + 1},08:{i:02d},00{i:03d},\"1,{i:03d}\"\n" for i in range(5))
    _, _, recs = compose(("a.csv", raw, {}))
    valid(recs)
    v = rows_of(recs)[0]["payload"]
    by_label = {l: v["values"][c] for c, l in v["labels"].items()}
    assert by_label["日期"] == "2026-01-01" and by_label["時間"] == "08:00:00" and by_label["料號"] == "00000" and by_label["數量"] == 1000


def test_column_names_are_legal_unique_and_stable_for_hostile_headers():
    """中文、重複、空、很長、特殊字元、SQL 關鍵字、只差大小寫的表頭：欄名合法、不重複、每次相同。原表頭留在 labels。"""
    heads = ["良率", "良率", "", "很長的表頭" * 80, 'a"; DROP TABLE items; --', "select", "Name", "name", "source", "row", "rid", "1st", "'"]
    raw = ",".join(json.dumps(h, ensure_ascii=False) if h else "" for h in heads) + "\n" + ",".join(str(i) for i in range(len(heads))) + "\n"
    raw = raw.replace('\\"', '""')
    _, _, recs = compose(("a.csv", raw, {}))
    valid(recs)
    (row,) = rows_of(recs)
    names = list(row["payload"]["values"])
    assert len(names) == len(set(names)) == len(heads) + 3 and all(re.fullmatch(IDENT, n) for n in names) and "rid" not in names
    labels = row["payload"]["labels"]
    assert [labels[n] for n in names[3:]] == ["良率", "良率", "第 3 欄", ("很長的表頭" * 80)[:256], 'a"; DROP TABLE items; --',
                                             "select", "Name", "name", "source", "row", "rid", "1st", "'"]
    assert names[3:] == [n for n in rows_of(compose(("a.csv", raw, {}))[2])[0]["payload"]["values"]][3:]  # 穩定


def test_two_files_with_the_same_headers_get_different_tables():
    raw = "批號,良率\n" + "".join(f"L{i},0.9\n" for i in range(3))
    _, _, recs = compose(("a.csv", raw, {}), ("b.csv", raw, {}))
    valid(recs)
    tables = {r["payload"]["table"] for r in rows_of(recs)}
    assert len(tables) == 2 and all(re.fullmatch(IDENT, t) and t.startswith("csv_") for t in tables)
    assert len([r for r in recs if r["type"] == "core/file@0"]) == 2


CARD_ROWS = ('lot,note,qty,f\nL1,"a | b",1,=SUM(A1:A3)\nL2,"line1\nline2",2,+1\nL3,[x](http://example.invalid) <b>,3,@y\n'
             'L4,"=HYPERLINK(""http://example.invalid"")",4,-x\n')


def test_card_has_description_samples_and_a_select_example():
    _, _, recs = compose(("a.csv", CARD_ROWS, {}))
    card = card_of(recs)
    text, table = card["payload"]["text"], rows_of(recs)[0]["payload"]["table"]
    assert card["payload"]["path"] == f"{table}.md" and card["payload"]["media_type"] == "text/markdown"
    assert f"# 表 {table}" in text and "4 列" in text and "`sheets`" in text
    assert "| 2 | L1 | a \\| b | 1 | =SUM(A1:A3) |" in text and "| 3 | L2 | line1 line2 | 2 | +1 |" in text  # | 與換行不會切開表格
    assert "| 4 | L3 | \\[x\\](http://example.invalid) \\<b> | 3 | @y |" in text  # 不變成連結或 HTML。公式樣式的值照原文
    assert "| 4 | L3 |" in text and "| 5 | L4 |" not in text  # 只有 3 列樣本
    fence = re.search(r"^(`{3,})text\n(.*?)\n\1$", text, re.S | re.M)
    examples = [json.loads(line) for line in fence[2].splitlines()]
    assert examples[0]["table"] == table and examples[0]["columns"][0] == "row"
    sample = text[text.index("## 樣本"):text.index("## select")]
    assert {len(re.split(r"(?<!\\)\|", l)) for l in sample.splitlines() if l.startswith("|")} == {7}  # 每一列都是 5 格


def test_card_without_samples_and_truncated():
    raw = "批號,良率\n" + "".join(f"L{i},0.9\n" for i in range(8))
    _, _, recs = compose(("a.csv", raw, {"list_max_rows": 5, "on_limit": "truncate"}), sample_rows=0, top_values=0)
    text = card_of(recs)["payload"]["text"]
    assert "樣本" not in text and "L0" not in text and len(rows_of(recs)) == 5
    assert "select 的計數與加總只涵蓋前 5 列" in text and "原檔有 8 列" in text


def test_report_and_slide_pages_are_dropped():
    result, units, recs = compose(("季報.csv", "區域,營收\n北,1\n小計,1\n", {"layout_overrides": [{"file": "*", "layout": "report"}]}))
    assert recs == [] and [d.input_id for d in result.dropped] == [units[0]["id"]]


def test_header_only_list_has_no_rows_and_no_card():
    result, units, recs = compose(("a.csv", "批號,良率\n", {}))
    assert recs == [] and [d.input_id for d in result.dropped] == [units[0]["id"]]


def test_large_list_rows_and_one_card():
    raw = "批號,機台,良率\n" + "".join(f"L{i:05d},T{i % 5},0.9{i % 10}\n" for i in range(3000))
    _, _, recs = compose(("a.csv", raw, {}))
    valid(recs)
    assert len(rows_of(recs)) == 3000 and len(card_of(recs)["payload"]["text"]) < 3000
    assert rows_of(recs)[-1]["payload"]["values"]["row"] == 3001


def test_okf_any_keeps_other_pages_when_cards_are_added():
    """core.compose.okf_any 多處理 sheet_cards 時，既有的頁逐字不變，只有根目錄的 index.md 多列一個部件（tasks 5.6）。"""
    from .test_okf_any import ANY, CONV, RECORDS
    _, _, recs = compose(("a.csv", CARD_ROWS, {}))
    card = card_of(recs)
    before = ANY.bundle(ANY.convert(RECORDS, CONV))
    conv = CONV | {"sources": [*CONV["sources"], {"name": "sheet_cards", "type": "files", "composer": "core.compose.sheets"}]}
    after = ANY.bundle(ANY.convert(RECORDS + [card], conv))
    assert {p for p in before if before[p] != after.get(p)} == {"index.md"} and okf.check(after) == []
    assert set(after) - set(before) == {"sheet_cards/index.md", f"sheet_cards/{card['payload']['path']}"}
    page = after[f"sheet_cards/{card['payload']['path']}"]
    assert page.startswith('---\ntype: "document"\ntitle: "表 csv_') and card["payload"]["text"].strip() in page  # 表卡照一般的 md 轉成文件


# ---- 寫進真的儲存：MCP select ----

from .test_platform import stores  # noqa: E402,F401（stores 是 fixture）


def _fake_gateway(monkeypatch):
    from kmp_platform import gateway
    from .test_extract_text import facts_answer

    def fake(project, model, messages, *, allowed, cache=True, **options):
        p = messages[0]["content"][0]["text"]
        if '"assign"' in p:
            answer = {"assign": [{"unit": u, "topic": "t1"} for u in re.findall(r"^(u\d+) ", p, re.M)]}
        elif '"topics"' in p:
            answer = {"topics": [{"label": "量測清單", "note": "批號與良率"}]}
        elif '"insights"' in p:
            answer = {"insights": [{"kind": "point", "statement": t, "refs": [c]} for c, t in re.findall(r"^(f\d+) 〔[^〕]*〕 (.*)$", p, re.M)][:3],
                      "dropped": []}
        elif '"summary"' in p:
            answer = {"summary": "量測清單。"}
        else:
            return facts_answer(p), model
        return json.dumps(answer, ensure_ascii=False), model
    monkeypatch.setattr(gateway, "call", fake)


def test_build_publishes_sheets_and_select_finds_the_rows(stores, tmp_path, monkeypatch):
    """run.py：上傳合成的 csv，<project>/okf-knowledge 有 sheets（rdb）與 sheet_cards（files）。MCP 的 select 找得到列，惡意表頭不會注入 SQL。"""
    from kmp_platform import mcp_server, pipeline
    from samples.pipeline import run as runner
    from .acceptance.helpers import uniq
    _fake_gateway(monkeypatch)
    monkeypatch.setattr(pipeline, "_plugins", {})
    every = runner.artifacts
    monkeypatch.setattr(runner, "artifacts", lambda project: {k: v for k, v in every(project).items() if k.endswith("/okf-knowledge")})
    lots = tmp_path / "量測.csv"
    lots.write_text("批號,機台,厚度,良率\n" + "".join(f"L{i:04d},T{i % 3},{i if i % 2 else i + 0.5},0.9{i % 10}\n" for i in range(3000)), encoding="utf-8")
    evil = tmp_path / "evil.csv"
    evil.write_text('"a""; DROP TABLE items; --",select,Name,name\n"x\'; --",1,=1+1,@b\n', encoding="utf-8")
    project = uniq("sheet")
    try:
        res = runner.build([lots, evil], project=project)
        assert not res["failed"] and [r["status"] for r in res["report"]] == ["complete", "complete"]
        from kmp_platform import control, storage
        facts = [r for r in storage.records(control.data_project(project)["key"], "densify") if r["type"] == "core/unit.fact@0"]
        assert len(facts) == 2 and all(f["payload"]["text"].startswith("資料清單：") for f in facts)  # 每張清單一筆表說明，沒有逐列的事實
        runner.release(art := f"{project}/okf-knowledge")
        (shape,) = mcp_server.describe(art, part="sheets")["items"][0]["content"]["parts"]
        lot = next(t for t in shape["tables"] if t["rows"] == 3000)
        bad = next(t for t in shape["tables"] if t is not lot)
        assert len(shape["tables"]) == 2 and bad["rows"] == 1
        assert {re.search(r"表 (\w+)", f["payload"]["text"])[1] for f in facts} == {t["table"] for t in shape["tables"]}  # 表說明與 rdb 同一個表名
        by_label = {c.get("label"): c for c in lot["columns"]}
        assert by_label["厚度"]["type"] == "double precision" and by_label["良率"]["type"] == "double precision"
        assert sorted(c["label"] for c in bad["columns"]) == sorted(['a"; DROP TABLE items; --', "select", "Name", "name", "來源", "頁", "列"])
        thick, machine = by_label["厚度"]["name"], by_label["機台"]["name"]
        found = mcp_server.select(art, lot["table"], part="sheets", columns=["row", by_label["批號"]["name"], thick],
                                  where=[[thick, ">", 2990]], order_by=[["row", "asc"]])
        print("select", json.dumps(found, ensure_ascii=False)[:800])
        values = [i["content"]["values"] for i in found["items"]]
        assert [v["row"] for v in values] == list(range(2992, 3002)) and values[0][thick] == 2990.5 and values[1][thick] == 2991.0
        assert found["items"][0]["locators"][0]["anchor"] == "sheet:CSV row:2992"  # 每列指回原檔的列
        grouped = mcp_server.select(art, lot["table"], part="sheets", group_by=[machine], aggregate=[{"fn": "count", "as": "n"}],
                                    order_by=[[machine, "asc"]])
        assert [(i["content"]["group"][machine], i["content"]["values"]["n"]) for i in grouped["items"]] == [("T0", 1000), ("T1", 1000), ("T2", 1000)]
        (row,) = mcp_server.select(art, bad["table"], part="sheets")["items"]  # 惡意表頭的表照常查得到，值照原文
        assert {v for k, v in row["content"]["values"].items() if k not in ("source", "page", "row")} == {1, "=1+1", "@b", "x'; --"}
        assert mcp_server.select(art, lot["table"], part="sheets", aggregate=[{"fn": "count", "as": "n"}])["items"][0]["content"]["values"]["n"] == 3000
        cards = mcp_server.list_(art, part="sheet_cards")
        print("cards", json.dumps(cards, ensure_ascii=False)[:600])
        card = mcp_server.read(art, f"{lot['table']}.md", part="sheet_cards")["items"][0]["content"]["text"]
        assert "select 的範例" in card and lot["table"] in card and "L02999" not in card
        print("card", card)
    finally:
        runner.clean(project)


def test_build_takes_xlsx_and_xlsm_and_select_points_back_to_the_cells(stores, tmp_path, monkeypatch):
    """6.7 與要特別注意的事 6：run.py 收 xlsx、xlsm。一個 workbook 多個 sheet、一個 sheet 兩張清單、sheet 名稱只差大小寫與有中文空白，
    表名唯一。型別來自 cell（日期 ISO 8601、數字、文字型的數字）。MCP 的 select 查得到，出處指回正確的 sheet 與列。"""
    import datetime as dt
    from openpyxl import Workbook
    from kmp_platform import control, mcp_server, pipeline, storage
    from samples.pipeline import run as runner
    from .acceptance.helpers import uniq
    _fake_gateway(monkeypatch)
    monkeypatch.setattr(pipeline, "_plugins", {})
    every = runner.artifacts
    monkeypatch.setattr(runner, "artifacts", lambda project: {k: v for k, v in every(project).items() if k.endswith("/okf-knowledge")})
    wb = Workbook()
    wb.remove(wb.active)
    for name in ("Data", "data", "量測 結果"):
        ws = wb.create_sheet(name)
        ws.append(["批號", "日期", "厚度", "代碼"])
        for i in range(25):
            ws.append([f"{name[:1]}{i:03d}", dt.date(2026, 1, 1) + dt.timedelta(days=i), 10 + i / 4, f"{i:05d}"])
            ws.cell(ws.max_row, 2).number_format = "yyyy/m/d"
    ws = wb["量測 結果"]  # 同一個 sheet 的第二張清單：H 欄起
    ws["H1"], ws["I1"] = "機台", "良率"
    for i in range(25):
        ws.cell(i + 2, 8, f"T{i % 3}"), ws.cell(i + 2, 9, 0.9 + i / 1000)
    from .test_extract_sheet import patch
    same_but_case = lambda x: x.replace(b'name="data1"', b'name="data"')  # openpyxl 寫檔時把 data 改成 data1：改回來
    buf = io.BytesIO()
    wb.save(buf)
    (tmp_path / "量測.xlsx").write_bytes(patch(buf.getvalue(), xl__workbook_dot_xml=same_but_case))
    wb["Data"]["A2"] = "XLSM-1"  # 內容不同的另一份
    buf = io.BytesIO()
    wb.save(buf)
    (tmp_path / "巨集.xlsm").write_bytes(patch(buf.getvalue(), xl__workbook_dot_xml=same_but_case))
    project = uniq("xlsx")
    try:
        res = runner.build([tmp_path / "量測.xlsx", tmp_path / "巨集.xlsm"], project=project)
        assert not res["failed"] and [r["status"] for r in res["report"]] == ["complete", "complete"]
        runner.release(art := f"{project}/okf-knowledge")
        (shape,) = mcp_server.describe(art, part="sheets")["items"][0]["content"]["parts"]
        assert len(shape["tables"]) == 8 and len({t["table"] for t in shape["tables"]}) == 8  # 2 份 × 4 張清單
        sources = {r["payload"]["filename"]: r["id"] for r in storage.records(control.data_project(project)["key"], "acquire")}
        found = []
        for t in shape["tables"]:
            cols = {c.get("label"): c for c in t["columns"]}
            if "日期" not in cols:
                continue
            assert cols["日期"]["type"] == "text" and cols["厚度"]["type"] == "double precision" and cols["代碼"]["type"] == "text"
            got = mcp_server.select(art, t["table"], part="sheets", where=[[cols["日期"]["name"], ">=", "2026-01-24"]], order_by=[["row", "asc"]])
            found.append((t["table"], [(i["content"]["values"]["page"], i["content"]["values"]["row"], i["content"]["values"][cols["代碼"]["name"]],
                                        i["locators"][0]["anchor"], i["locators"][0]["source"]) for i in got["items"]]))
        print("select", json.dumps(found, ensure_ascii=False)[:1200])
        assert len(found) == 6
        rows = sorted(r for _, rs in found for r in rs)
        assert {(p, a) for p, _, _, a, _ in rows} == {(1, "sheet:Data row:25"), (1, "sheet:Data row:26"), (2, "sheet:data row:25"),
                                                     (2, "sheet:data row:26"), (3, "sheet:量測 結果 row:25"), (3, "sheet:量測 結果 row:26")}
        assert {c for _, _, c, _, _ in rows} == {"00023", "00024"} and {s for *_, s in rows} == set(sources.values())
    finally:
        runner.clean(project)
