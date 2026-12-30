"""AAS JSON 的 Extract：core.extract.aas [D289]。以假的 ctx 執行，不呼叫 model，不連線。

資料由 samples/gen_aas.py 與這裡的程式產生，內容是虛構的。最後一個測試寫進真的儲存，經過 publish、build、release，再以 MCP 的 select 與 search 查詢。
"""
import copy
import json
import random
import socket

import pytest

from kmp import safety, sheets
from kmp_platform.pipeline import record_hash
from samples import gen_aas as gen

from .conformance.extract import violations
from .test_compose_sheets import _fake_gateway
from .test_compose_sheets import valid
from .test_extract_text import facts_answer
from .test_platform import stores  # noqa: F401（fixture）
from .test_plugins import PLUGINS, feed, kind, make_ctx, plugin, records

concept, external, lang, model_ref, prop, shell, submodel = gen.concept, gen.external, gen.lang, gen.model_ref, gen.prop, gen.shell, gen.submodel
codes = lambda result: {c.code: c for c in result.checks}
loc = lambda r: r["lineage"]["locators"][0]


def extract(data, sizes=None, **cfg):
    """data：dict（寫成 JSON）、str 或位元組。sizes：改用小的 TABLE_MIN、TABLE_SOFT、TABLE_MAX，測分張。回傳（result, records）。"""
    manifest, module, defaults = plugin("extract_aas")
    if sizes:
        module.TABLE_MIN, module.TABLE_SOFT, module.TABLE_MAX = sizes
    raw = data if isinstance(data, bytes) else (data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)).encode()
    src = {"id": "src", "type": "core/source@1", "version": {"rev": 1}, "payload": {"filename": "a.json"}}
    result = module.run(make_ctx({"src": raw}), [src], [], defaults | cfg)
    recs = records(result, manifest, [src])
    assert violations(recs, None) == []
    return result, recs


def table(recs, sheet):
    """某張表的每一列：{表頭: 原文}，空的格不列。"""
    (t,) = [r for r in recs if kind(r) == "table" and loc(r)["anchor"] == f"sheet:{sheet}"]
    heads, rows = sheets.cells(t["payload"])
    return [{h: v for h, v in zip(heads, row) if v} for row in rows]


def elements(*els, concepts=(), **cfg):
    """一個 submodel S 的元素表：{idShortPath: 列}，與 checks。"""
    result, recs = extract({"submodels": [submodel("s", "S", list(els))], "conceptDescriptions": list(concepts)}, **cfg)
    return {path(r): r for r in table(recs, "S")}, codes(result)


path = lambda row: ".".join([v for k, v in row.items() if k.startswith("parent")] + [row["idShort"]])


def rejected(data, code, **cfg):
    with pytest.raises(safety.Rejected) as e:
        extract(data, **cfg)
    assert e.value.code == code, e.value
    return str(e.value)


# ---- 樣本 ----

def test_sample_files_match_the_generator_and_the_known_answers(tmp_path):
    gen.main(tmp_path)
    for p in tmp_path.iterdir():
        assert p.read_bytes() == (gen.OUT / p.name).read_bytes(), p.name
    result, recs = extract((gen.OUT / "pump-line.json").read_bytes())
    assert not [c for c in result.checks if c.level != "info"]
    for f in gen.EXPECTED["facts"]:
        (row,) = [r for r in table(recs, f["submodel"]) if r["asset"] == f["asset"] and path(r) == f["path"]]
        assert (row["value"], row.get("unit"), row["submodel"]) == (f["value"], f["unit"], f["submodel"])


def test_no_free_text_nodes_so_densify_does_not_ask_the_model():
    _, recs = extract(gen.sample())
    assert {r["payload"]["role"] for r in recs if kind(r) == "text"} == {"title"}
    manifest, module, cfg = plugin("densify_facts")
    ctx = make_ctx({}, facts_answer)
    result = module.run(ctx, feed(manifest, recs), [], cfg)
    texts = [d.payload["text"] for d in result.outputs]
    assert ctx.calls == [] and not [c for c in result.checks if c.level == "error"]
    assert any("P-101" in t and "https://example.com/asset/P-101" in t for t in texts)


# ---- 每種 SubmodelElement ----

def test_every_element_type_becomes_a_row():
    _, recs = extract(gen.sample())
    rows = {path(r): r for r in table(recs, "Handover")}
    value = {p: r.get("value") for p, r in rows.items()}
    assert value["Manual"] == "/aasx/files/manual.pdf" and rows["Manual"]["contentType"] == "application/pdf"
    assert "8 位元組" in value["Photo"] and "AAEC" not in json.dumps([r["payload"] for r in recs])  # Blob 只有大小與類型
    assert [value[f"MaintenanceSteps[{i}]"] for i in range(3)] == ["關閉入口閥", "更換軸封", "測試洩漏"]
    assert value["Standard"] == "(GlobalReference)https://example.com/standard/pump-safety"
    assert value["SealFitsHousing"] == ("first: (Submodel)https://example.com/sm/P-101/tech, (SubmodelElementCollection)Hydraulic\n"
                                        "second: (GlobalReference)https://example.com/part/seal-9")
    assert value["SealReplaces.Reason"] == "舊型號停產" and value["Seal.Quantity"] == "2"
    assert "globalAssetId: https://example.com/part/seal-9" in value["Seal"]
    assert value["Start.inputVariables.TargetSpeed"] == "1450" and value["Start.outputVariables.Accepted"] == "true"
    assert rows["Pumping"]["modelType"] == "Capability" and "direction: output" in value["SpeedChanged"]
    types = {r["modelType"] for s in ("Handover", "TechnicalData", "Nameplate") for r in table(recs, s)}
    assert types == {"Property", "MultiLanguageProperty", "Range", "File", "Blob", "ReferenceElement", "RelationshipElement", "AnnotatedRelationshipElement",
                     "Entity", "SubmodelElementCollection", "SubmodelElementList", "Operation", "Capability", "BasicEventElement"}


def test_nested_lists_use_the_official_path_and_numeric_order():
    inner = lambda k: {"modelType": "SubmodelElementList", "typeValueListElement": "Property", "value": [
        {"modelType": "Property", "valueType": "xs:int", "value": str(k * 100 + i)} for i in range(12)]}
    rows, _ = elements({"modelType": "SubmodelElementList", "idShort": "M", "typeValueListElement": "SubmodelElementList", "value": [inner(0), inner(1)]})
    assert rows["M[1][11]"]["value"] == "111"
    assert [p for p in rows if p.startswith("M[0][")] == [f"M[0][{i}]" for i in range(12)]


def test_unknown_model_type_is_kept_and_reported():
    rows, checks = elements({"modelType": "FutureElement", "idShort": "X", "value": [prop("Inner", "7")]}, {"modelType": "Other", "idShort": "Y", "value": "z"},
                            {"idShort": "NoType", "value": "w"})
    assert rows["X"]["modelType"] == "FutureElement" and rows["X.Inner"]["value"] == "7" and rows["Y"]["value"] == "z" and rows["NoType"]["value"] == "w"
    assert checks["unknown_model_type"].level == "warning" and "3" in checks["unknown_model_type"].detail


def test_qualifiers_extensions_and_value_id_are_rows():
    rows, _ = elements(prop("P", "a", qualifiers=[{"type": "Cardinality", "valueType": "xs:string", "value": "One"}],
                            extensions=[{"name": "note", "value": "n1"}], valueId=external("urn:x:1")))
    assert (rows["P.Cardinality"]["modelType"], rows["P.Cardinality"]["value"]) == ("Qualifier", "One")
    assert (rows["P.note"]["modelType"], rows["P.note"]["value"]) == ("Extension", "n1") and rows["P.valueId"]["value"] == "(GlobalReference)urn:x:1"


# ---- 值 ----

def test_values_keep_the_original_string():
    big = "123456789012345678901234567890"
    given = {"Dec": ("1.10", "xs:decimal"), "Zero": ("007", "xs:string"), "Big": (big, "xs:integer"), "Bool": ("true", "xs:boolean"),
             "Date": ("2026-01-02", "xs:date"), "Inf": ("INF", "xs:double"), "Bad": ("abc", "xs:int"), "Exp": ("1E3", "xs:double"), "None": (None, "xs:string"), "Dash": ("-", "xs:string")}
    rows, checks = elements(*(prop(k, *v) for k, v in given.items()))
    assert {k: rows[k].get("value") for k in given} == {k: v for k, (v, _) in given.items()}
    assert {k: r["number"] for k, r in rows.items() if "number" in r} == {"Dec": "1.10", "Exp": "1E3"}  # 超出 bigint、INF、不是數字的留空
    assert "1" in checks["value_not_numeric"].detail and checks["value_like_null"].level == "info"
    _, recs = extract('{"modelType":"Submodel","id":"s","idShort":"S","submodelElements":[{"modelType":"Property","idShort":"N","valueType":"xs:double","value":1.10}]}')
    assert table(recs, "S")[0]["value"] == "1.10"  # 沒有加引號的數字也照原文


def test_range_and_multi_language_values():
    rows, _ = elements({"modelType": "Range", "idShort": "R", "valueType": "xs:int", "min": "-10"},
                       {"modelType": "MultiLanguageProperty", "idShort": "M", "value": lang(zh_TW="甲", de="A", en="B")})
    assert rows["R"]["value"] == "min: -10" and rows["R"]["min"] == "-10" and "max" not in rows["R"]
    assert rows["M"]["value"] == "de: A\nen: B\nzh-TW: 甲"


def test_long_value_is_split_into_rows_and_not_cut():
    text = "".join(random.Random(1).choice("甲乙丙丁戊") for _ in range(30000))
    _, recs = extract({"submodels": [submodel("s", "S", [prop("Long", text), prop("Short", "1")])]})
    rows = [r for r in table(recs, "S") if r["idShort"] == "Long"]
    assert "".join(r["value"] for r in rows) == text and [r["part"] for r in rows] == [f"{i + 1}/{len(rows)}" for i in range(len(rows))]
    assert max(len(r["value"].encode()) for r in rows) < 30000


def test_control_characters_and_lone_surrogates_are_removed():
    _, recs = extract('{"submodels":[{"modelType":"Submodel","id":"s","idShort":"S","submodelElements":'
                      '[{"modelType":"Property","idShort":"P","valueType":"xs:string","value":"a\\u0000b\\ud800c"}]}]}')
    assert table(recs, "S")[0]["value"] == "abc"
    json.dumps([r["payload"] for r in recs], ensure_ascii=False).encode()


# ---- 單位、名稱、定義 ----

def test_unit_comes_from_the_concept_the_element_or_the_unit_reference():
    uom = {"modelType": "ConceptDescription", "id": "u:bar", "embeddedDataSpecifications": [{"dataSpecification": external("ds"), "dataSpecificationContent": {
        "modelType": "DataSpecificationUom", "preferredName": lang(en="bar"), "symbol": "bar"}}]}
    by_id = concept("Pressure", None, {"en": "Pressure"}, {"en": "p"})
    by_id["embeddedDataSpecifications"][0]["dataSpecificationContent"]["unitId"] = external("u:bar")
    own = concept("x", "kPa", {"en": "Own"}, {"en": "o"})["embeddedDataSpecifications"]
    rows, checks = elements(prop("A", "1", "xs:int", semanticId=external(by_id["id"])), prop("B", "2", "xs:int", embeddedDataSpecifications=own),
                            prop("C", "3", "xs:int", semanticId=external("urn:not-in-file")), prop("D", "4", "xs:int"),
                            {"modelType": "SubmodelElementList", "idShort": "L", "typeValueListElement": "Property", "semanticIdListElement": external(f"{gen.ID}/cd/RatedFlow"),
                             "value": [{"modelType": "Property", "valueType": "xs:int", "value": "5"}]}, concepts=[by_id, uom, *gen.CONCEPTS])
    assert {k: r.get("unit") for k, r in rows.items() if r["modelType"] == "Property"} == {"A": "bar", "B": "kPa", "C": None, "D": None, "L[0]": "L/min"}
    assert checks["concept_missing"].level == "info" and "1" in checks["concept_missing"].detail


def test_all_languages_are_kept_and_labelled():
    _, recs = extract(gen.sample())
    flow = next(r for r in table(recs, "TechnicalData") if r["idShort"] == "RatedFlow")
    assert flow["name zh-TW"] == "額定流量" and flow["name en"] == "Rated flow"
    rows = {r["language"]: r for r in table(recs, "semantics") if r["idShort"] == "RatedFlow"}
    assert rows["zh-TW"]["definition"] == "泵在額定轉速下每分鐘送出的液體體積。" and rows["en"]["definition"].startswith("Volume delivered")
    assert rows["en"]["semanticId"] == f"{gen.ID}/cd/RatedFlow" and rows["en"]["unit"] == "L/min"


def test_repeated_definitions_are_written_once():
    _, recs = extract(gen.fleet(0.5))
    assert len(table(recs, "semantics")) == 40  # 20 個概念 × 2 種語言，和元素數無關


def test_many_definitions_are_split_so_each_row_can_be_searched():
    """平台只把不超過 200 列的表逐列切段。semantics 分成數張，短的定義也搜尋得到。"""
    many = [concept(f"C{i:03d}", None, {"en": f"n{i}"}, {"en": f"d{i}"}) for i in range(450)]
    _, recs = extract({"conceptDescriptions": many})
    assert [len(table(recs, s)) for s in ("semantics", "semantics 2", "semantics 3")] == [200, 200, 50]


def test_unused_concepts_are_kept():
    _, recs = extract({"conceptDescriptions": gen.CONCEPTS})
    assert {r["idShort"] for r in table(recs, "semantics")} == {"RatedFlow", "RatedVoltage", "OperatingTemperature", "SerialNumber"}


# ---- 資產與 submodel ----

def test_shared_submodel_lists_every_asset():
    _, recs = extract(gen.sample())
    assert {r["asset"] for r in table(recs, "Handover")} == {"P-101、P-102"}
    many = [shell(f"Asset{i}", ["urn:s"]) for i in range(40)]
    _, recs = extract({"assetAdministrationShells": many, "submodels": [submodel("s", "S", [prop("P", "1")]) | {"id": "urn:s"}]})
    assert table(recs, "S")[0]["asset"] == "40 assets"
    assert len({r["asset"] for r in table(recs, "assetSubmodels")}) == 40  # 完整的對應在總覽


def test_asset_identifiers_are_in_the_overview():
    _, recs = extract(gen.sample())
    assert table(recs, "assets")[0]["globalAssetId"] == f"{gen.ID}/asset/P-101" and table(recs, "assets")[0]["assetKind"] == "Instance"
    assert table(recs, "assetIds") == [{"asset": "P-101", "name": "工位", "value": "A 區 3 號"}]


def test_unresolved_reference_and_orphan_submodel_are_reported():
    result, recs = extract({"assetAdministrationShells": [shell("A", ["urn:gone"])], "submodels": [submodel("s", "S", [prop("P", "1")])]})
    assert codes(result)["submodel_missing"].level == "warning" and codes(result)["submodel_without_asset"].level == "info"
    assert table(recs, "assetSubmodels")[0] == {"asset": "A", "submodel id": "urn:gone", "status": "missing"}
    assert "asset" not in table(recs, "S")[0]


def test_same_names_stay_apart():
    """同名的 AAS、同名的 submodel、同一層同名的元素：都保留，可以分辨，並記 check。"""
    a, b = shell("A", ["urn:1"]), shell("A", ["urn:2"]) | {"id": "urn:other"}
    s = [submodel("x", "S", [prop("P", str(i)), prop("P", str(i + 10))]) | {"id": f"urn:{i}"} for i in (1, 2)]
    result, recs = extract({"assetAdministrationShells": [a, b], "submodels": s})
    rows = table(recs, "S")
    assert len({(r["asset"], r["submodel id"]) for r in rows}) == 2 and sorted(r["value"] for r in rows) == ["1", "11", "12", "2"]
    assert codes(result)["duplicate_id_short"].level == "warning"
    result, recs = extract({"submodels": [s[0], s[0]]})
    assert "duplicate_id" in codes(result) and len({r["submodel id"] for r in table(recs, "S")}) == 2


def test_missing_id_short_is_reported():
    rows, checks = elements({"modelType": "Property", "valueType": "xs:string", "value": "v"})
    assert list(rows.values())[0]["value"] == "v" and checks["missing_id_short"].level == "warning"


# ---- 整份檔的寫法 ----

def test_single_submodel_and_single_shell_files():
    _, recs = extract(gen.sample()["submodels"][1])
    assert table(recs, "TechnicalData")
    _, recs = extract(shell("A", ["urn:1"]))
    assert table(recs, "assets")[0]["asset"] == "A"


@pytest.mark.parametrize("more", [{}, {"administration": {"version": "1", "revision": "2", "createdAt": "2026-01-01T00:00:00Z"}}])
def test_fields_of_v31_and_v32_are_accepted(more):
    env = gen.sample()
    env["submodels"][0] |= more
    env["assetAdministrationShells"][0]["assetInformation"]["assetKind"] = "Batch"
    _, recs = extract(env)
    assert table(recs, "assets")[0]["assetKind"] == "Batch"
    assert any(r.get("version") == "1.2" for r in table(recs, "submodels")) == bool(more)


@pytest.mark.parametrize("raw, code", [
    ('{"a": 1}', "json_not_aas"), ("[]", "json_not_aas"), ('"x"', "json_not_aas"), ("3", "json_not_aas"), ("{}", "json_not_aas"),
    ('{"submodels": []}', "json_not_aas"), ('{"submodels": [{"name": "x"}]}', "json_not_aas"), ('{"submodels": {"a": 1}}', "json_not_aas"),
    ('{"submodels": [{"id": "s"}]}', "json_not_aas"), ('{"identification": {"id": "1"}}', "json_not_aas"),  # 剛好有相同 key 的其他 JSON
    ('{"Nameplate": {"SerialNumber": "1"}}', "json_not_aas"),  # Value-only
    ('{"modelType": "Property", "idShort": "x", "valueType": "xs:int", "value": "1"}', "json_not_aas"),
    ('{"submodels": [{"modelType": "Submodel", "id": "s", "submodelElements": {"SerialNumber": "1"}}]}', "aas_invalid"),
    ('{"submodels": [{"modelType": "Submodel", "id": "s", "submodelElements": ["x"]}]}', "aas_invalid"),
    ('{"assetAdministrationShells": [], "assets": [], "submodels": [], "conceptDescriptions": []}', "aas_v2_unsupported"),
    ('{"submodels": [{"modelType": {"name": "Submodel"}, "identification": {"id": "s", "idType": "IRI"}}]}', "aas_v2_unsupported"),
    ('{"submodels": [{"id": "s", "id": "t"}]}', "json_duplicate_key"), ('{"a": NaN}', "json_invalid_number"), ('{"a": -Infinity}', "json_invalid_number"),
    ('{"submodels": [', "corrupt_file"), ("", "empty_file"), (" \n", "empty_file"), ("[" * 100000, "json_too_deep"),
    (b"PK\x03\x04aasx", "format_mismatch"), (b'{"a": "\xff\xfe"}', "text_encoding_unknown")])
def test_bad_files_are_rejected_with_a_fixed_code(raw, code):
    message = rejected(raw, code)
    assert "SerialNumber" not in message and "Nameplate" not in message  # 訊息不帶檔案內容
    if code == "json_not_aas":
        assert "只支援 AAS 的 JSON" in message


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "utf-16-le"])
def test_encodings_give_the_same_records(encoding):
    text = json.dumps(gen.sample(), ensure_ascii=encoding == "utf-16-le")
    assert [r["payload"] for r in extract(text.encode(encoding))[1]] == [r["payload"] for r in extract(text)[1]]


def test_limits_reject_and_never_truncate():
    assert "10 個元素的上限" in rejected(gen.sample(), "too_many_elements", max_elements=10)
    rejected(gen.sample(), "too_large", max_bytes=100)
    rejected(gen.sample(), "too_many_cells", max_cells=100)
    rejected(gen.sample(), "too_many_tables", max_tables=2)
    rejected(gen.sample(), "too_much_text", max_text_bytes=1000)
    rejected(gen.sample(), "too_many_ids", max_ids=3)
    rejected({"submodels": [submodel("s", "S" * 129, [])]}, "aas_invalid")
    deep = prop("Leaf", "1")
    for i in range(40):
        deep = {"modelType": "SubmodelElementCollection", "idShort": f"L{i}", "value": [deep]}
    rejected({"submodels": [submodel("s", "S", [deep])]}, "json_too_deep")


def test_deep_paths_keep_every_level():
    deep = prop("Leaf", "1")
    for i in range(12):
        deep = {"modelType": "SubmodelElementCollection", "idShort": f"L{i}", "value": [deep]}
    rows, _ = elements(deep)
    assert ".".join(f"L{i}" for i in range(11, -1, -1)) + ".Leaf" in rows


def test_does_not_open_connections(monkeypatch):
    monkeypatch.setattr(socket, "socket", lambda *a, **k: pytest.fail("連線"))
    extract(gen.sample())


# ---- 換新版與重跑 ----

def test_order_in_the_file_does_not_change_the_records():
    hashes = lambda env: sorted(record_hash(r["type"], r["payload"], ["src"]) for r in extract(env)[1])
    env = gen.sample()
    other = copy.deepcopy(env)
    for v in other.values():
        v.reverse()
    for s in other["submodels"]:
        s["submodelElements"].reverse()
    assert hashes(env) == hashes(env) == hashes(other)
    other["submodels"][0]["submodelElements"].append(prop("New", "1"))  # 改一個 submodel：其他頁不變
    assert len(set(hashes(env)) - set(hashes(other))) <= 2


# ---- 太大的表分成數張 ----

SIZES = (70_000, 110_000, 130_000)  # 預設值的千分之一
split_tables = lambda recs: {loc(r)["anchor"][6:]: r for r in recs if kind(r) == "table" and loc(r)["anchor"].startswith("sheet:part")}


def test_big_table_is_split_and_nothing_is_lost():
    env = gen.fleet(0.2)
    whole, (result, recs) = table(extract(env)[1], "TechnicalData"), extract(env, SIZES)
    parts = split_tables(recs)
    assert len(parts) >= 3 and [n for n in parts] == [f"part{i:03d} TechnicalData" for i in range(1, len(parts) + 1)]
    assert [row for name in parts for row in table(recs, name)] == whole  # 列與順序都相同
    heads = {tuple(c["text"] for c in t["payload"]["cells"] if c["row"] == 0) for t in parts.values()}
    assert len(heads) == 1 and len({loc(t)["page"] for t in parts.values()}) == len(parts)  # 欄位相同，一張一頁
    assert codes(result)["table_split"].level == "info"
    for sheet in ("submodels", "assetSubmodels"):  # 總覽寫每個 submodel 在哪一張表
        at = {r["submodel id"]: r["table"].split("、") for r in table(recs, sheet)}
        assert all(name[:7] in at[row["submodel id"]] for name in parts for row in table(recs, name))
    assert not split_tables(extract(gen.sample())[1]) and "table" not in table(extract(gen.sample())[1], "submodels")[0]


def test_small_edit_keeps_the_other_tables():
    env = gen.fleet(0.6)
    before = {record_hash(r["type"], r["payload"], ["src"]) for r in split_tables(extract(env, SIZES)[1]).values()}
    env["submodels"][3]["submodelElements"].append(prop("New", "1"))
    after = {record_hash(r["type"], r["payload"], ["src"]) for r in split_tables(extract(env, SIZES)[1]).values()}
    assert len(before) >= 8 and len(after - before) <= 2


def test_one_huge_submodel_is_split_inside_and_an_insert_stays_local():
    env = {"submodels": [submodel("s", "S", [prop(f"P{i:05d}", str(i)) for i in range(4000)])]}
    recs = extract(env, SIZES)[1]
    parts = split_tables(recs)
    assert len(parts) >= 5 and table(recs, "submodels")[0]["table"] == "、".join(n[:7] for n in parts)
    env["submodels"][0]["submodelElements"].insert(0, prop("A", "1"))
    after = split_tables(extract(env, SIZES)[1])
    payloads = [t["payload"] for t in parts.values()]
    assert sum(t["payload"] not in payloads for t in after.values()) <= 3


def test_split_tables_are_separate_tables_in_rdb():
    _, recs = extract(gen.fleet(0.2), SIZES)
    manifest, module, _ = plugin("densify_basic")
    units = records(module.run(make_ctx({}), feed(manifest, recs), [], {}), manifest, recs)
    manifest, module, cfg = plugin("compose_sheets")
    out = records(module.run(make_ctx({}), feed(manifest, units), [], cfg), manifest, units)
    valid(out)
    names = {r["payload"]["table"] for r in out if r["type"] == "core/row@0" and r["payload"]["table"].startswith("part")}
    assert len(names) == len(split_tables(recs)) and {n[:7] for n in names} == {n[:7] for n in split_tables(recs)}


# ---- 下游 ----

def test_big_submodel_does_not_make_one_fact_per_element():
    _, recs = extract(gen.fleet(0.5))
    manifest, module, cfg = plugin("densify_facts")
    result = module.run(make_ctx({}, facts_answer), feed(manifest, recs), [], cfg)
    n = len(table(recs, "TechnicalData"))
    per_row = [d for d in result.outputs if d.payload["topic"] == "TechnicalData"]
    assert n > 1000 and len(per_row) == 1  # 只有一筆表說明


def test_rows_are_valid_for_compose_sheets():
    _, recs = extract(gen.sample())
    manifest, module, _ = plugin("densify_basic")
    units = records(module.run(make_ctx({}), feed(manifest, recs), [], {}), manifest, recs)
    manifest, module, cfg = plugin("compose_sheets")
    out = records(module.run(make_ctx({}), feed(manifest, units), [], cfg), manifest, units)
    valid(out)
    row = next(r for r in out if r["type"] == "core/row@0" and r["payload"]["values"].get("idshort") == "RatedFlow" and r["payload"]["values"].get("asset") == "P-101")
    v = row["payload"]["values"]
    assert (v["value"], v["number"], v["unit"], v["parent1"], v["submodel"]) == ("120.50", 120.5, "L/min", "Hydraulic", "TechnicalData")


def test_from_file_to_mcp(stores, tmp_path, monkeypatch):  # noqa: F811
    """上傳 → publish → build → release。select 查得到屬性、單位與 submodel。文字搜尋找得到屬性的列與定義。普通的 JSON 列為 failed。"""
    from kmp_platform import mcp_server, pipeline
    from samples.pipeline import run as runner
    from .acceptance.helpers import uniq
    _fake_gateway(monkeypatch)
    monkeypatch.setattr(pipeline, "_plugins", {})
    (tmp_path / "pump-line.json").write_bytes((gen.OUT / "pump-line.json").read_bytes())
    (tmp_path / "config.json").write_text('{"name": "not aas"}', encoding="utf-8")
    project = uniq("aas")
    try:
        res = runner.build([tmp_path / "pump-line.json", tmp_path / "config.json"], project=project)
        by_name = {r["filename"]: r for r in res["report"]}
        assert by_name["pump-line.json"]["status"] == "complete" and by_name["config.json"]["status"] == "failed"
        assert "只支援 AAS 的 JSON" in (bad := json.dumps(by_name["config.json"], ensure_ascii=False)) and "json_not_aas" in bad
        runner.release(art := f"{project}/knowledge")
        (shape,) = mcp_server.describe(art, part="sheets")["items"][0]["content"]["parts"]
        name = next(t["table"] for t in shape["tables"] if t["table"].startswith("technicaldata"))
        found = mcp_server.select(art, name, part="sheets", columns=["asset", "submodel", "value", "unit"],
                                  where=[["asset", "=", "P-101"], ["idshort", "=", "RatedVoltage"]])
        assert [i["content"]["values"] for i in found["items"]] == [{"asset": "P-101", "submodel": "TechnicalData", "value": "400", "unit": "V"}]
        over = mcp_server.select(art, name, part="sheets", columns=["asset"], where=[["idshort", "=", "RatedFlow"], ["number", ">", 100]])
        assert [i["content"]["values"]["asset"] for i in over["items"]] == ["P-101"]
        hits = lambda text: json.dumps(mcp_server.search(art, text, top_k=10, mode="keyword"), ensure_ascii=False)
        assert "RatedVoltage" in hits("額定電壓") and "400" in hits("額定電壓 P-101")
        assert "製造商標示的供電電壓" in hits("製造商標示的供電電壓")
    finally:
        runner.clean(project)
