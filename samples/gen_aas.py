"""產生 AAS（Asset Administration Shell）V3 的合成 JSON 檔。內容全為虛構，識別碼都用 example.com。不呼叫 model。

用法：
    uv run python samples/gen_aas.py                    # samples/aas/pump-line.json 與 expected.json
    uv run python samples/gen_aas.py --mb 20 大檔.json   # 約 20 MB 的檔，量時間與記憶體用。不要放進 repo

重跑得到逐位元組相同的檔。結構照 IDTA-01001 Part 1 Metamodel V3 自己寫，沒有複製規格的範例檔。
"""
import argparse
import json
from pathlib import Path

OUT = Path(__file__).parent / "aas"
ID = "https://example.com"

lang = lambda **texts: [{"language": k.replace("_", "-"), "text": v} for k, v in texts.items()]
external = lambda value: {"type": "ExternalReference", "keys": [{"type": "GlobalReference", "value": value}]}
model_ref = lambda *keys: {"type": "ModelReference", "keys": [{"type": t, "value": v} for t, v in keys]}
prop = lambda name, value, type_="xs:string", **more: {"modelType": "Property", "idShort": name, "valueType": type_, "value": value} | more


def concept(name: str, unit: str | None, names: dict, definition: dict) -> dict:
    content = {"modelType": "DataSpecificationIec61360", "preferredName": lang(**names), "definition": lang(**definition)} | ({"unit": unit} if unit else {})
    return {"modelType": "ConceptDescription", "id": f"{ID}/cd/{name}", "idShort": name,
            "embeddedDataSpecifications": [{"dataSpecification": external(f"{ID}/ds/iec61360"), "dataSpecificationContent": content}]}


def shell(name: str, submodels: list[str], **info) -> dict:
    return {"modelType": "AssetAdministrationShell", "id": f"{ID}/aas/{name}", "idShort": name,
            "assetInformation": {"assetKind": "Instance", "globalAssetId": f"{ID}/asset/{name}"} | info,
            "submodels": [model_ref(("Submodel", s)) for s in submodels]}


def submodel(key: str, name: str, elements: list[dict], **more) -> dict:
    return {"modelType": "Submodel", "id": f"{ID}/sm/{key}", "idShort": name, "submodelElements": elements} | more


CONCEPTS = [
    concept("RatedFlow", "L/min", {"zh_TW": "額定流量", "en": "Rated flow"}, {"zh_TW": "泵在額定轉速下每分鐘送出的液體體積。", "en": "Volume delivered per minute at rated speed."}),
    concept("RatedVoltage", "V", {"zh_TW": "額定電壓", "en": "Rated voltage"}, {"zh_TW": "製造商標示的供電電壓。", "en": "Supply voltage stated by the manufacturer."}),
    concept("OperatingTemperature", "°C", {"zh_TW": "工作溫度", "en": "Operating temperature"}, {"zh_TW": "可以連續運轉的環境溫度範圍。", "en": "Ambient range for continuous operation."}),
    concept("SerialNumber", None, {"zh_TW": "序號", "en": "Serial number"}, {"zh_TW": "製造商給這一台的編號。", "en": "Number given to this unit by the manufacturer."}),
]


def sample() -> dict:
    """兩台泵。各有自己的 Nameplate 與 TechnicalData，共用一個 Handover。每種 SubmodelElement 至少出現一次。"""
    sem = lambda name: {"semanticId": external(f"{ID}/cd/{name}")}
    plate = lambda serial, year: [
        {"modelType": "MultiLanguageProperty", "idShort": "ManufacturerName", "value": lang(zh_TW="虛構泵業", en="Fictional Pumps")},
        prop("SerialNumber", serial, **sem("SerialNumber")), prop("YearOfConstruction", year, "xs:gYear")]
    tech = lambda flow, volt: [
        {"modelType": "SubmodelElementCollection", "idShort": "Hydraulic", "value": [
            prop("RatedFlow", flow, "xs:decimal", **sem("RatedFlow")),
            {"modelType": "Range", "idShort": "OperatingTemperature", "valueType": "xs:double", "min": "-10", "max": "45.5"} | sem("OperatingTemperature")]},
        {"modelType": "SubmodelElementCollection", "idShort": "Electrical", "value": [prop("RatedVoltage", volt, "xs:int", **sem("RatedVoltage"))]},
        prop("ExplosionProof", "true", "xs:boolean", description=lang(zh_TW="可以放在有爆炸風險的區域時是 true。", en="True if rated for hazardous areas."))]
    handover = [
        {"modelType": "File", "idShort": "Manual", "contentType": "application/pdf", "value": "/aasx/files/manual.pdf"},
        {"modelType": "Blob", "idShort": "Photo", "contentType": "image/png", "value": "AAECAwQFBgc="},
        {"modelType": "SubmodelElementList", "idShort": "MaintenanceSteps", "orderRelevant": True, "typeValueListElement": "Property", "valueTypeListElement": "xs:string",
         "value": [{"modelType": "Property", "valueType": "xs:string", "value": v} for v in ("關閉入口閥", "更換軸封", "測試洩漏")]},
        {"modelType": "ReferenceElement", "idShort": "Standard", "value": external(f"{ID}/standard/pump-safety")},
        {"modelType": "RelationshipElement", "idShort": "SealFitsHousing", "first": model_ref(("Submodel", f"{ID}/sm/P-101/tech"), ("SubmodelElementCollection", "Hydraulic")),
         "second": external(f"{ID}/part/seal-9")},
        {"modelType": "AnnotatedRelationshipElement", "idShort": "SealReplaces", "first": external(f"{ID}/part/seal-9"), "second": external(f"{ID}/part/seal-8"),
         "annotations": [prop("Reason", "舊型號停產")]},
        {"modelType": "Entity", "idShort": "Seal", "entityType": "SelfManagedEntity", "globalAssetId": f"{ID}/part/seal-9", "statements": [prop("Quantity", "2", "xs:int")]},
        {"modelType": "Operation", "idShort": "Start", "inputVariables": [{"value": prop("TargetSpeed", "1450", "xs:int")}], "outputVariables": [{"value": prop("Accepted", "true", "xs:boolean")}]},
        {"modelType": "Capability", "idShort": "Pumping"},
        {"modelType": "BasicEventElement", "idShort": "SpeedChanged", "observed": model_ref(("Submodel", f"{ID}/sm/P-101/tech")), "direction": "output", "state": "on"}]
    return {
        "assetAdministrationShells": [
            shell("P-101", [f"{ID}/sm/P-101/plate", f"{ID}/sm/P-101/tech", f"{ID}/sm/shared/handover"], specificAssetIds=[{"name": "工位", "value": "A 區 3 號"}]),
            shell("P-102", [f"{ID}/sm/P-102/plate", f"{ID}/sm/P-102/tech", f"{ID}/sm/shared/handover"])],
        "submodels": [submodel("P-101/plate", "Nameplate", plate("SN-00417", "2026")), submodel("P-101/tech", "TechnicalData", tech("120.50", "400")),
                      submodel("P-102/plate", "Nameplate", plate("SN-00418", "2025")), submodel("P-102/tech", "TechnicalData", tech("95.0", "230")),
                      submodel("shared/handover", "Handover", handover, description=lang(zh_TW="兩台泵共用的交付文件", en="Handover documents for both pumps"))],
        "conceptDescriptions": CONCEPTS}


EXPECTED = {"file": "pump-line.json", "facts": [
    {"asset": "P-101", "submodel": "TechnicalData", "path": "Hydraulic.RatedFlow", "value": "120.50", "unit": "L/min"},
    {"asset": "P-102", "submodel": "TechnicalData", "path": "Hydraulic.RatedFlow", "value": "95.0", "unit": "L/min"},
    {"asset": "P-101", "submodel": "TechnicalData", "path": "Electrical.RatedVoltage", "value": "400", "unit": "V"},
    {"asset": "P-102", "submodel": "TechnicalData", "path": "Electrical.RatedVoltage", "value": "230", "unit": "V"},
    {"asset": "P-101", "submodel": "Nameplate", "path": "SerialNumber", "value": "SN-00417", "unit": None}]}


def fleet(mb: float, groups: int = 10) -> dict:
    """約 mb MB：很多台設備，每台一個 TechnicalData（groups 組，每組 4 個屬性）。每個屬性有 semanticId，20 個概念。"""
    concepts = [concept(f"Quantity{i:02d}", ("V", "A", "°C", "L/min", "mm")[i % 5], {"zh_TW": f"量測量 {i:02d}", "en": f"Quantity {i:02d}"},
                        {"zh_TW": f"第 {i} 種量測量的虛構定義。", "en": f"Fictional definition of quantity {i}."}) for i in range(20)]

    def tech(k: int) -> dict:
        return submodel(f"U{k:06d}/tech", "TechnicalData", [{"modelType": "SubmodelElementCollection", "idShort": f"Group{g:02d}", "value": [
            prop(f"Quantity{(g * 4 + i) % 20:02d}", f"{(k * 37 + g * 11 + i) % 9973 / 10:.1f}", "xs:double",
                 semanticId=external(f"{ID}/cd/Quantity{(g * 4 + i) % 20:02d}")) for i in range(4)]} for g in range(groups)])
    size = lambda x: len(json.dumps(x, ensure_ascii=False).encode())
    unit = lambda k: (shell(f"U{k:06d}", [f"{ID}/sm/U{k:06d}/tech"]), tech(k))
    n = max(1, round((mb * 1e6 - size(concepts)) / (sum(map(size, unit(0))) + 4)))
    pairs = [unit(k) for k in range(n)]
    return {"assetAdministrationShells": [a for a, _ in pairs], "submodels": [s for _, s in pairs], "conceptDescriptions": concepts}


def main(out: Path = OUT) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name, data in (("pump-line.json", sample()), ("expected.json", EXPECTED)):
        (out / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="產生 AAS 的合成 JSON 檔")
    ap.add_argument("--mb", type=float, help="產生約這個大小（MB）的檔")
    ap.add_argument("--groups", type=int, default=10, help="每台設備有幾組屬性，每組 4 個。數字越大，設備越少")
    ap.add_argument("path", nargs="?", type=Path, help="--mb 的輸出檔")
    a = ap.parse_args()
    if a.mb:
        if not a.path:
            ap.error("--mb 要給輸出檔")
        a.path.write_text(json.dumps(fleet(a.mb, a.groups), ensure_ascii=False), encoding="utf-8")
    else:
        main()
