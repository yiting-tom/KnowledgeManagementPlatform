"""字典 Compose：把詞條表組成 ontology 字典成品的部件紀錄。說明見 docs/interfaces/ontology-dictionary.md。

詞條表是文件裡的表格，經 Extract 與 Densify 成為頁單元的 tables。這裡依表頭（不分大小寫、不管順序）認出三種表：

| 表頭 | 一列是 |
|---|---|
| concept, label, label_en, category | 一個 concept |
| concept, text, lang, kind, primary | 一個 alias。primary 填 Y、yes、true 或「是」表示主要的意思 |
| from, kind, to | 一條關係（broader、part_of、related） |

輸出：concept 的 node 與 edge（部件 concepts），alias 的列（部件 aliases，表 aliases）。
每個 concept 的 label 與 label_en 自動加成 kind 為 label 的 alias。只對到一個 concept 的 alias，primary 一律是 true。
詞條表不合格時整次拒絕（丟出 ValueError，列出全部問題），上一版的紀錄不變。沒有任何詞條表時不輸出。
"""
from collections import Counter
from graphlib import CycleError, TopologicalSorter

from kmp import dictionary as d
from kmp.contract import Record
from kmp.plugin import Draft, Dropped, StageContext, StageResult

NAME, VERSION = "core.compose.dictionary", "0.1.0"
HEADERS = {"concepts": ("concept", "label", "label_en", "category"), "aliases": ("concept", "text", "lang", "kind", "primary"),
           "relations": ("from", "kind", "to")}
YES = ("y", "yes", "true", "是")


def read(inputs: list[Record]) -> dict[str, list[tuple[dict, Record]]]:
    """頁單元 → {表的種類: [(一列 {表頭: 值}, 它所在的頁單元)]}。表頭對不上的表不讀。"""
    out = {k: [] for k in HEADERS}
    for r in sorted(inputs, key=lambda r: r["id"]):
        for t in r["payload"].get("tables", []):
            heads = [h.strip().lower() for h in t["headers"]]
            for kind, need in HEADERS.items():
                if sorted(heads) == sorted(need):
                    out[kind] += [(dict(zip(heads, (v.strip() for v in row))), r) for row in t["rows"] if any(v.strip() for v in row)]
    return out


def check(tables: dict) -> list[str]:
    """不合格的地方，每項一句。空清單表示合格。"""
    errors, codes = [], {}
    for row, _ in tables["concepts"]:
        if not row["concept"] or not row["label"]:
            errors.append(f"concept 代號與 label 不能是空的：{row}")
        elif row["concept"] in codes:
            errors.append(f"concept 代號重複：{row['concept']}")
        codes[row["concept"]] = row
    primary = {}
    for row, _ in tables["aliases"]:
        if row["concept"] not in codes:
            errors.append(f"alias「{row['text']}」指到不存在的 concept：{row['concept']}")
        if row["kind"] not in d.ALIAS_KINDS or not row["text"]:
            errors.append(f"alias 的 kind 要是 {d.ALIAS_KINDS} 之一，text 不能是空的：{row}")
        if row["primary"].lower() in YES:
            primary.setdefault(row["text"], set()).add(row["concept"])
    errors += [f"alias「{t}」有多個主要的意思：{sorted(cs)}" for t, cs in primary.items() if len(cs) > 1]
    broader = TopologicalSorter()
    for row, _ in tables["relations"]:
        if row["kind"] not in d.EDGE_KINDS:
            errors.append(f"關係的 kind 要是 {d.EDGE_KINDS} 之一：{row}")
        errors += [f"關係 {row['from']} {row['kind']} {row['to']} 的 {row[end]} 不存在" for end in ("from", "to") if row[end] not in codes]
        if row["kind"] == "broader":
            broader.add(row["from"], row["to"])
    try:
        broader.prepare()
    except CycleError as exc:
        errors.append(f"broader 有循環：{' → '.join(exc.args[1])}")
    return errors


def drafts(tables: dict) -> list[Draft]:
    sup = lambda r: [{"id": r["id"], "rev": r["version"]["rev"]}]  # 依據：這一列所在的頁單元
    out, aliases = [], {}
    for row, r in tables["concepts"]:
        out.append(Draft("core/graph.node@0", {"key": row["concept"], "kind": d.CONCEPT, "props": {
            "label": row["label"], "label_en": row["label_en"], "category": row["category"]}}, sup(r)))
        for text, lang in ((row["label"], "zh"), (row["label_en"], "en")):
            if text:
                aliases.setdefault((row["concept"], text), ({"lang": lang, "kind": "label", "primary": False}, r))
    for row, r in tables["relations"]:
        out.append(Draft("core/graph.edge@0", {"from": row["from"], "to": row["to"], "kind": row["kind"], "props": {}}, sup(r)))
    for row, r in tables["aliases"]:  # 與 label 同字時保留 label 那一列，只合併 primary
        old, _ = aliases.setdefault((row["concept"], row["text"]), ({"lang": row["lang"], "kind": row["kind"], "primary": False}, r))
        old["primary"] |= row["primary"].lower() in YES
    meanings = Counter(text for _, text in aliases)
    for (concept, text), (v, r) in sorted(aliases.items()):
        values = {"concept": concept, "text": text, "lang": v["lang"], "kind": v["kind"], "primary": v["primary"] or meanings[text] == 1}
        out.append(Draft("core/row@0", {"table": d.ALIASES, "key": f"{concept}|{text}", "values": values}, sup(r)))
    return out


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    tables = read(inputs)
    if not tables["concepts"] and not tables["aliases"] and not tables["relations"]:
        return StageResult(dropped=[Dropped(r["id"], "沒有詞條表") for r in inputs])
    if errors := check(tables):
        raise ValueError("詞條表不合格，整次不輸出：\n" + "\n".join(errors))
    used = {r["id"] for rows in tables.values() for _, r in rows}
    return StageResult(outputs=drafts(tables), dropped=[Dropped(r["id"], "這一頁沒有詞條表") for r in inputs if r["id"] not in used])
