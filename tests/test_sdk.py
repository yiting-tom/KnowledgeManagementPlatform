"""SDK 的宣告與 A1 的範例一致（A1 第 1 節、5.3、7.1）。"""
import dataclasses
import typing

from kmp import access, agent, contract, plugin, tables, types


def test_record_and_envelope_fields_match_a1():
    assert set(contract.Record.__annotations__) == {"id", "type", "payload", "lineage", "acl", "version", "state"}
    assert set(contract.Version.__annotations__) == {"rev", "at", "producer", "fingerprint"}
    assert set(contract.Envelope.__annotations__) == {
        "item_id", "artifact", "content", "classification", "source_project", "review", "state", "locators", "retained"}
    assert set(contract.Locator.__annotations__) == {"page", "kind", "region", "range", "order", "anchor", "label", "grid", "line"}  # A1 1.3
    assert set(contract.RecordLineage.__annotations__) == {"support", "inputs", "inputs_fp", "locators"}
    assert set(contract.ReviewRecord.__annotations__) == {
        "target_id", "fingerprint", "action", "value", "reason", "reviewer", "at"}


def test_enums_match_a1():
    assert contract.CLASSIFICATION_ORDER == ("A", "B", "C", "property")
    assert typing.get_args(contract.State) == ("active", "stale", "tombstoned")
    assert typing.get_args(contract.ReviewAction) == ("approve", "reject", "correct", "adjudicate")
    assert typing.get_args(contract.ReviewStatus) == ("human-reviewed", "auto-passed", "flagged")


def test_draft_has_no_framework_fields():
    assert [f.name for f in dataclasses.fields(plugin.Draft)] == ["type", "payload", "support"]
    assert [f.name for f in dataclasses.fields(plugin.StageResult)] == ["outputs", "dropped", "proposals", "checks", "metrics"]


def test_manifest_and_check_carry_internal_types_and_info():
    assert "internal_types" in plugin.Manifest.__annotations__
    assert typing.get_args(plugin.Check.__annotations__["level"]) == ("error", "warning", "info")
    assert plugin.Check("info", "excluded_off_canvas", "v_1").detail == ""


def test_shared_type_schemas_accept_examples_and_reject_positions():
    """只裝 SDK 就能驗證：schema 是純資料。"""
    from jsonschema import Draft202012Validator
    examples = {
        "core/node.text@0": {"origin": "native", "text": "10-6", "role": "body", "spans": [{"start": 2, "end": 4, "marks": ["sup"]}]},
        "core/node.table@0": {"origin": "native", "rows": 2, "cols": 1, "header_rows": 1, "text": "狀態: 異常（紅底）", "cells": [
            {"row": 0, "col": 0, "text": "狀態", "header": True}, {"row": 1, "col": 0, "text": "異常", "fill": {"name": "紅", "hex": "#FF0000"}}]},
        "core/node.picture@0": {"origin": "native", "asset": "assets/x", "media_type": "image/png", "alt": "管制圖"},
        "core/node.chart@0": {"origin": "native", "kind": "xy_scatter", "text": "S1: (1, 2)", "series": [{"name": "S1", "points": [{"x": 1, "y": 2}]}]},
        "core/node.container@0": {"origin": "native", "kind": "slide", "title": "摘要", "visibility": "retained", "retained_as": "hidden_container"},
        "core/node.page_image@0": {"origin": "native", "asset": "assets/x", "media_type": "image/png", "width": 800, "height": 600},
        "core/node.ocr@0": {"origin": "ocr", "target": "n-1", "text": "LCL", "lines": [{"text": "LCL", "bbox": [0, 0, 1, 1], "confidence": 0.9}]},
        "core/node.figure_type@0": {"origin": "model", "target": "n-1", "figure_type": "chart"},
        "core/node.figure@0": {"origin": "model", "target": "n-1", "text": "一張管制圖"},
        "core/node.structure@0": {"origin": "program", "kind": "flow", "members": ["n-1", "n-2"], "edges": [{"from": "n-1", "to": "n-2", "directed": True}]},
        "core/unit.fact@0": {"origin": "program", "text": "量測：批號：L01；判定：NG（紅底）", "topic": "量測"},
        "core/relation@1": {"origin": "model", "kind": "related", "members": ["u-1", "u-2"], "label": "腔體漏率", "note": "漏率異常的處置"},
        "core/knowledge.insight@0": {"origin": "model", "kind": "point", "statement": "兩次漏率異常都更換了 O-ring。", "topic": "腔體漏率"},
    }
    assert set(examples) == set(types.SCHEMAS)
    errors = lambda t, payload: [e.message for e in Draft202012Validator(types.SCHEMAS[t]).iter_errors(payload)]
    for t, payload in examples.items():
        assert not errors(t, payload), t
        assert errors(t, payload | {"page": 3}) and errors(t, payload | {"bbox": [0, 0, 1, 1]}), f"{t}：位置不得在 payload"
        assert errors(t, {k: v for k, v in payload.items() if k != "origin"}), f"{t}：origin 必填"
    assert errors("core/node.text@0", {"origin": "native", "role": "body", "text": ""})  # 文字不為空
    assert errors("core/node.text@0", {"origin": "native", "role": "note", "text": "x", "visibility": "retained"})  # retained 要說明種類
    assert errors("core/node.structure@0", {"origin": "model", "kind": "relation", "members": ["n-1"]})
    assert not errors("core/relation@1", {"origin": "model", "kind": "related", "members": ["u-1"], "label": "其他內容"})  # 主題可以只有一個成員 [D258]
    assert errors("core/relation@1", {"origin": "model", "kind": "related", "members": []})
    for kind in ("same", "conflict", "supersede"):  # 兩個東西之間的關係：至少兩個成員
        assert errors("core/relation@1", {"origin": "model", "kind": kind, "members": ["u-1"]}), kind
        assert not errors("core/relation@1", {"origin": "model", "kind": kind, "members": ["u-1", "u-2"]}), kind
    assert errors("core/knowledge.insight@0", {"origin": "model", "kind": "trend", "statement": "x", "topic": "t"})  # 趨勢不做


def test_context_handles_match_a1():
    public = lambda p: {n for n in dir(p) if not n.startswith("_")} - set(dir(typing.Protocol))
    assert set(plugin.StageContext.__annotations__) | public(plugin.StageContext) == {"model", "ocr", "blob", "source", "log", "metric", "map", "embed"}  # embed：general-pipeline-formats design 9.1
    assert set(agent.AgentContext.__annotations__) | public(agent.AgentContext) == {"knowledge", "model", "memory", "tools", "peers", "emit"}
    assert public(access.AccessLayer) == {"query", "trace", "discover", "request_grant", "report"}


def test_table_color_names_follow_hue():
    names = {h: tables.color(h)["name"] for h in ("FF0000", "FFC7CE", "C0504D", "00B050", "C6EFCE", "9BBB59", "FFFF00", "FFEB9C", "0070C0",
                                                  "7030A0", "FFA500", "FFFFFF", "D9D9D9", "000000", "E9EBF5")}
    assert names == {"FF0000": "紅", "FFC7CE": "紅", "C0504D": "紅", "00B050": "綠", "C6EFCE": "綠", "9BBB59": "綠", "FFFF00": "黃", "FFEB9C": "黃",
                     "0070C0": "藍", "7030A0": "紫", "FFA500": "橙", "FFFFFF": "白", "D9D9D9": "白", "000000": "黑", "E9EBF5": "白"}  # 淺色與深色同名


def test_table_text_carries_multi_level_headers_and_fills():
    cells = [{"row": 0, "col": 0, "rowspan": 2, "text": "機台"}, {"row": 0, "col": 1, "colspan": 2, "text": "膜厚"},
             {"row": 1, "col": 1, "text": "中心"}, {"row": 1, "col": 2, "text": "邊緣"},
             {"row": 2, "col": 0, "text": "CVD-01"}, {"row": 2, "col": 1, "text": "45.2", "fill": tables.color("FF0000")}, {"row": 2, "col": 2, "text": ""}]
    table = tables.finish(3, 3, cells)
    assert table["header_rows"] == 2 and table["text"] == "機台: CVD-01 | 膜厚 / 中心: 45.2（紅底） | 膜厚 / 邊緣: "
    assert [c.get("header", False) for c in cells] == [True] * 4 + [False] * 3


def test_only_meaningful_fills_are_kept():
    """表頭、沒有色彩的、隔列變色不算；個別上色的格與唯一被標示的一列才算 [D134]。"""
    band, sheet = ["FCE4D6", "FFFFFF"], {}
    for r in range(6):
        for c in range(4):
            sheet[r, c] = "4F81BD" if r == 0 else band[r % 2]  # 表頭藍色，資料列橘白相間
    sheet[2, 3], sheet[3, 1] = "FF0000", "FFFF00"              # 兩格個別上色
    sheet.update({(5, c): "C6EFCE" for c in range(4)})         # 整列綠色，只有這一列
    cells = [{"row": r, "col": c, "text": "x"} for r, c in sheet]
    cells[4 * 3 + 1]["fill"] = tables.color("123456")          # 檔案裡明寫的不動
    tables.keep_fills(sheet, cells, 1)
    got = {(c["row"], c["col"]): c["fill"]["name"] for c in cells if "fill" in c}
    assert got == {(2, 3): "紅", (3, 1): "藍", **{(5, c): "綠" for c in range(4)}}


def test_grid_lines_snap_to_what_the_image_shows():
    profile = [0] * 100
    for i in (10, 11, 30, 31, 50, 70, 90):
        profile[i] = 255
    profile[40] = 100  # 一行文字：邊界不到六成寬，不算格線
    assert tables.lines(profile) == [10.5, 30.5, 50, 70, 90]
    file = [0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70]          # 檔案裡每列 0.10，畫面上被撐高到 0.20
    assert tables.snap([0.105, 0.305, 0.50, 0.70, 0.90], file, 1.0) == [0.105, 0.305, 0.50, 0.70, 0.90, 1.0]  # 找不到的以檔案裡的大小接續，超出頁面的不列
    assert tables.snap([0.40, 0.45], file, 1.0) == file        # 第一條線對不上：用檔案裡的
    assert tables.snap([0.10, 0.15, 0.20, 0.30], file, 1.0) == file  # 夾著不是格線的線：用檔案裡的
