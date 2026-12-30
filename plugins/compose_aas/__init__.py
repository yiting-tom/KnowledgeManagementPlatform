"""AAS composer：把頁單元排成一份 AAS（Asset Administration Shell）成品的部件紀錄。全部用規則，不呼叫 model。

資產的規則：種類在設定 assets 裡的實體（預設是機台 tool 與零件 part；實體的規則見 kmp.compose）。一個資產一個外殼，外殼下最多三個子模型：
- ReportData：屬性（Property）。只取兩種寫法，取不到就沒有，不推測：
  1. 表格列：第一格就是這個資產的代號（可帶一段「/ 腔體」，例如「EX-07 / B」），其餘有值的欄各成一個屬性，idShort 是表頭的安全欄名。
  2. 文中一行「名稱: 代號=數字, 代號=數字…」（例如「Before (W41): EX-05=96.1, EX-06=95.8」），每個代號得到一個屬性「名稱」。
  單位只在表頭或名稱的括號裡有設定 units 列的單位時填。semanticId 一律留空。
- Documentation：檔案（File）Description，指到 documents 的 assets/<代號>.md。
- Relations：參照（ReferenceElement），指到同一行出現過的其他資產。

| 部件 | 型別 | 這裡產生的紀錄 |
|---|---|---|
| structure | graph | 點：外殼 shell、子模型 submodel、元素 property／file／reference。邊：has_submodel、has_element、references、related_to |
| properties | rdb | 表 properties：每個屬性一列（資產、子模型、idShort、名稱、valueType、value、單位、semanticId、出處） |
| documents | files | 每個資產一個說明檔 assets/<代號>.md，加上 AAS 的 JSON 序列化 aas.json |
| descriptions | retrieval（`part: descriptions`） | 每個資產與子模型一段文字，refs 指到 structure 的點 |

資產從頁文字與表格的列（頁單元的 tables）兩處找 [D286]。試算表的清單在頁文字只留前段，其餘的列只在 tables。
同一頁的文字已經有某一列的實體與關係時，這一列不再算一次。
有表格的輸入設上限：說明檔的一節、說明檔與檢索段落的一份清單最多 SECTION_BYTES 位元組，一列最多 PAIR_MAX 個實體建關係。
超過時固定取前面的，記 warning 級的 check，並在檔案與段落寫明。structure、properties 與 aas.json 不截斷。沒有表格的輸入不設上限。

鍵：外殼 `aas:<代號>`、子模型 `sm:<代號>/<idShort>`、元素 `el:<代號>/<子模型>/<idShort>`；列 `<代號>/<子模型>/<idShort>`。
aas.json 照 AAS metamodel V3 的 JSON 結構寫，沒有用官方工具驗證過。
"""
import json
import math
import re

from kmp.compose import (CODE, PAIR_MAX, SECTION_BYTES, cell_text, column_names, documents, listing, md_cell, mentions, tables,
                         where)
from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult

NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
PAIRS = re.compile(r"^(?P<name>[^:：=]+)[:：]\s*(?P<pairs>[A-Z0-9-]+=-?\d+(?:\.\d+)?(?:\s*,\s*[A-Z0-9-]+=-?\d+(?:\.\d+)?)*)$")
URN = "urn:kmp"  # ponytail: id 只在這份成品內唯一；要跨成品唯一時改用資料負責人給的命名空間


def _id_short(code: str) -> str:
    """AAS 的 idShort 只能有英數與 _，且以字母開頭：EX-07 → EX_07、8D-1 → A_8D_1。"""
    s = re.sub(r"[^A-Za-z0-9_]", "_", code)
    return s if s[:1].isalpha() else f"A_{s}"


def _unit(name: str, units: list[str]) -> str:
    """名稱括號裡的單位；只認設定裡列的，認不出時留空。"""
    inside = re.findall(r"[(（]([^()（）]+)[)）]", name)
    return next((u for u in units if any(x.strip() == u for x in inside)), "")


def compose(inputs: list[Record], cfg: dict, checks: list[Check] | None = None) -> list[Draft]:
    """checks：有給時，把超過上限而截斷的說明加進去。"""
    kinds, terms, assets, units = cfg.get("kinds", {}), cfg.get("terms", {}), cfg.get("assets", {}), cfg.get("units", [])
    sup = lambda rs: [{"id": r["id"], "rev": r["version"]["rev"]} for r in {r["id"]: r for r in rs}.values()]
    pages, docs, title = documents(inputs)
    found = {e["code"]: e | {"key": k} for k, e in mentions(pages, kinds, terms, rows=True).items() if e["kind"] in assets}
    by_key = {e["key"]: code for code, e in found.items()}

    limit, short = SECTION_BYTES if any(tables(r) for r in pages) else math.inf, {}  # short：有內容被截斷的資產

    def text_of(code, items, sep, rest):
        text, cut = listing(items, sep, rest, limit)
        if cut:
            short[code] = None
        return text

    def asset_of(cell):
        """一列的第一格是哪個資產：整格是代號，或代號後面帶一段「/ 腔體」。"""
        m = re.fullmatch(r"(.*?)\s*/\s*\w+", cell, re.S)
        return min((c for c in (cell, m and m[1]) if c in found), key=lambda c: found[c]["key"], default=None)

    head_of = lambda r: next((l.strip() for l in r["payload"]["text"].splitlines() if l.strip()), "")  # 頁的第一行，通常是標題
    props: dict[str, list[dict]] = {code: [] for code in found}  # 代號 -> [{name, value, source, page, context, r}]
    for r in pages:
        src, page = where(r)
        for t in tables(r):
            for row in ([cell_text(v) for v in row] for row in t["rows"] if row):
                code = asset_of(row[0])
                for head, value in zip(t["headers"][1:], row[1:]):
                    if code and value:
                        props[code].append({"name": head, "value": value, "source": src, "page": page, "context": f"表格，{head_of(r)}", "r": r})
        for line in (l.strip() for l in r["payload"]["text"].splitlines()):
            if m := PAIRS.match(line):
                for pair in m["pairs"].split(","):
                    code, value = (x.strip() for x in pair.split("="))
                    if code in found and CODE.fullmatch(code):
                        props[code].append({"name": m["name"].strip(), "value": value, "source": src, "page": page, "context": f"文中，{head_of(r)}", "r": r})

    out, nodes, edges, shells, submodels, chunks = [], [], [], [], [], []
    for code, e in found.items():
        rs = list({r["id"]: r for r, _ in e["lines"]}.values())
        aid, doc = _id_short(code), f"assets/{code.replace('/', '_')}.md"
        shell = {"modelType": "AssetAdministrationShell", "id": f"{URN}:aas:{code}", "idShort": aid,
                 "assetInformation": {"assetKind": assets[e["kind"]], "globalAssetId": f"{URN}:asset:{code}"}, "submodels": []}
        nodes.append(({"key": f"aas:{code}", "kind": "shell", "props": {"idShort": aid, "id": shell["id"], "asset_kind": assets[e["kind"]],
                                                                         "asset_type": e["kind"], "code": code},
                       "refs": [{"part": "documents", "key": doc}]}, rs))
        related = sorted(by_key[k] for k in e["related"] if k in by_key)
        targets = {_id_short(o): o for o in related}
        ps, names = props[code], column_names([p["name"] for p in props[code]])
        parts = {  # 子模型 idShort -> [(元素, 依據的頁, refs, 給 properties 表的列)]
            "ReportData": [({"modelType": "Property", "idShort": n, "valueType": "xs:double" if NUMBER.fullmatch(p["value"]) else "xs:string",
                             "value": p["value"]} | ({"qualifiers": [{"type": "Unit", "valueType": "xs:string", "value": u}]}
                                                     if (u := _unit(p["name"], units)) else {}), [p["r"]],
                            [{"part": "properties", "key": f"{code}/ReportData/{n}"}], p | {"unit": u}) for n, p in zip(names, ps)],
            "Documentation": [({"modelType": "File", "idShort": "Description", "contentType": "text/markdown", "value": doc}, rs,
                               [{"part": "documents", "key": doc}], None)],
            "Relations": [({"modelType": "ReferenceElement", "idShort": _id_short(o), "value": {"type": "ModelReference", "keys": [
                {"type": "AssetAdministrationShell", "value": f"{URN}:aas:{o}"}]}}, rs, [], None) for o in related]}
        for sm, elements in parts.items():
            if not elements:
                continue
            sm_id, sm_key = f"{URN}:sm:{code}:{sm}", f"sm:{code}/{sm}"
            shell["submodels"].append({"type": "ModelReference", "keys": [{"type": "Submodel", "value": sm_id}]})
            submodels.append({"modelType": "Submodel", "id": sm_id, "idShort": sm, "kind": "Instance",
                              "submodelElements": [el for el, *_ in elements]})
            sm_pages = [r for _, prs, _, _ in elements for r in prs]
            nodes.append(({"key": sm_key, "kind": "submodel", "props": {"idShort": sm, "id": sm_id}, "refs": [{"part": "documents", "key": "aas.json"}]},
                          sm_pages))
            edges.append(({"from": f"aas:{code}", "to": sm_key, "kind": "has_submodel"}, sm_pages))
            for el, prs, refs, row in elements:
                el_key = f"el:{code}/{sm}/{el['idShort']}"
                kind = el["modelType"].replace("Element", "").lower()  # property、file、reference
                nodes.append(({"key": el_key, "kind": kind, "props": {k: v for k, v in el.items() if k in ("idShort", "valueType", "value")
                                                                      and isinstance(v, str)}, "refs": refs}, prs))
                edges.append(({"from": sm_key, "to": el_key, "kind": "has_element"}, prs))
                if kind == "reference":
                    edges.append(({"from": el_key, "to": f"aas:{targets[el['idShort']]}", "kind": "references"}, prs))
                if row:
                    out.append(Draft("core/row@0", {"table": "properties", "key": f"{code}/{sm}/{el['idShort']}", "values": {
                        "asset": code, "submodel": sm, "id_short": el["idShort"], "name": row["name"], "value_type": el["valueType"],
                        "value": row["value"], "unit": row["unit"], "semantic_id": "", "source": row["source"], "page": row["page"],
                        "context": row["context"]}, "labels": {"id_short": "idShort", "value_type": "valueType", "semantic_id": "semanticId",
                                                               "name": "名稱（原表頭）"},
                        "refs": [{"part": "structure", "key": el_key}]}, sup(prs)))
            names_values = text_of(code, [f"{el['idShort']}={el['value']}" if el["modelType"] == "Property" else el["idShort"] for el, *_ in elements],
                                   "、", "全部的元素在部件 structure")
            chunks.append(({"key": sm_key, "text": f"資產 {code} 的子模型 {sm}，{len(elements)} 個元素：{names_values}。"}, sm_pages))
        for o in related:
            if code < o:  # 兩個資產同一行出現：一條邊
                edges.append(({"from": f"aas:{code}", "to": f"aas:{o}", "kind": "related_to"}, rs))
        shells.append(shell)
        lines = list(dict.fromkeys(line for _, line in e["lines"]))
        srcs = list(dict.fromkeys(where(r)[0] for r in rs))
        summary = (f"資產 {code}（{e['kind']}，assetKind {assets[e['kind']]}）。出現在：{'、'.join(title[s] for s in srcs)}。"
                   f"屬性 {len(ps)} 個" + (f"；相關資產：{text_of(code, related, '、', '全部的關係在部件 structure')}" if related else "") + "。")
        chunks.append(({"key": f"aas:{code}", "text": summary + "\n" + "\n".join(lines[:5])}, rs))
        md = (f"# {code}\n\n{summary}\n\n## 屬性（子模型 ReportData）\n\n"
              + ("| idShort | 名稱 | 值 | 單位 | 出處 |\n|---|---|---|---|---|\n" + text_of(
                  code, [f"| {n} | {md_cell(p['name'])} | {md_cell(p['value'])} | {_unit(p['name'], units)} | "
                         f"{md_cell('〈' + title[p['source']] + '〉第 ' + str(p['page']) + ' 頁（' + p['context'] + '）')} |"
                         for n, p in zip(names, ps)], "\n", "全部的屬性在部件 properties") if ps else "報告裡沒有可以用規則取出的屬性。")
              + "\n\n## 原文\n\n" + text_of(code, [f"- 「{l}」" for l in lines], "\n", "全部的列在來源的表格") + "\n")
        out.append(Draft("core/file@0", {"path": doc, "media_type": "text/markdown", "text": md, "refs": [{"part": "structure", "key": f"aas:{code}"}]},
                         sup(rs)))

    for n, rs in nodes:
        out.append(Draft("core/graph.node@0", n, sup(rs)))
    for e, rs in edges:
        out.append(Draft("core/graph.edge@0", e | {"props": {}}, sup(rs)))
    for c, rs in chunks:
        out.append(Draft("core/chunk@0", {"part": "descriptions", "key": c["key"], "text": c["text"],
                                          "refs": [{"part": "structure", "key": c["key"]}]}, sup(rs)))
    if shells:
        env = {"assetAdministrationShells": shells, "submodels": submodels}
        out.append(Draft("core/file@0", {"path": "aas.json", "media_type": "application/json",
                                         "text": json.dumps(env, ensure_ascii=False, indent=2) + "\n"},
                         sup([r for e in found.values() for r, _ in e["lines"]])))
    if checks is not None:
        for name, hit, why in (("aas_pairs_truncated", [c for c, e in found.items() if e["cut"]], f"個資產所在的表格列超過 {PAIR_MAX} 個實體，只用前 {PAIR_MAX} 個建關係"),
                               ("aas_text_truncated", list(short), "個資產的說明檔或檢索段落太長，只列前面的")):
            if hit:
                checks.append(Check("warning", name, "compose", f"{len(hit)} {why}。第一個是 {hit[0][:100]}"))
    return out


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    checks = []
    out = compose(inputs, cfg, checks)
    used = {s["id"] for d in out for s in d.support}
    return StageResult(outputs=out, dropped=[Dropped(r["id"], "這一頁沒有提到資產") for r in inputs if r["id"] not in used],
                       checks=checks)
