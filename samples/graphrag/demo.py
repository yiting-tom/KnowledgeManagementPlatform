"""讀 upstream.json → 跑 Compose → 本機檢查 → 印出各部件的樣本、「會存成什麼樣」、一次取用的四步。

用法：python3 samples/graphrag/demo.py
「存成什麼樣」與「取用」是照提案在記憶體裡模擬的（平台上實際跑的版本是同目錄的 e2e.py），只為了讓教學的樣本有出處。
"""
import copy
import hashlib
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from check_parts import check, key_of, select  # noqa: E402
from compose_graphrag import chunks, run  # noqa: E402
from other_cases import QA_PARTS, SOP_PARTS, run_sop  # noqa: E402

ARTIFACT, VERSION = "demo-fab/graphrag", "1"
PARTS = [  # 宣告（提案的形狀）：artifact.define("demo-fab", "demo-fab/graphrag", parts=PARTS)
    {"name": "entities",    "type": "graph",     "composer": "demo.compose.graph"},
    {"name": "attributes",  "type": "rdb",       "composer": "demo.compose.graph"},
    {"name": "passages",    "type": "retrieval", "composer": "core.compose.chunks"},
    {"name": "communities", "type": "retrieval", "composer": "demo.compose.graph", "label": "communities"},
]


def j(o):
    return json.dumps(o, ensure_ascii=False)


def sha(s, n):  # 32 碼：record id 用 sha256；10、12 碼：位置與 project key 用 sha1
    return (hashlib.sha256 if n == 32 else hashlib.sha1)(s.encode()).hexdigest()[:n]


def build():
    up = json.loads((pathlib.Path(__file__).parent / "upstream.json").read_text())
    inputs = up["records"]
    records = [{"composer": "demo.compose.graph", **d} for d in run(inputs)] + \
              [{"composer": "core.compose.chunks", **d} for d in chunks(inputs)]
    return up, inputs, records


def store(project, inputs, chosen):
    """模擬發佈後的樣子：rid、位置、必備欄位（平台填，plugin 設定不了）。"""
    key, by_id = sha(project, 12), {r["id"]: r for r in inputs}  # project 的 key：名稱的 sha1 前 12 碼
    out = {}
    for part, rs in chosen.items():
        loc = f"dp_{key}_{sha(f'{ARTIFACT}@{VERSION}/{part}', 10)}"  # 每個部件一個位置（提案，Q17）
        items = []
        for r in rs:  # rid：A1 1.1 的 <scope>/a-<雜湊前 32 碼>；Compose 的處理單位是整個 project（p_<key>）
            ids = sorted(s["id"] for s in r["support"])
            canon = json.dumps(r["payload"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            rid = f"p_{key}/a-{sha(chr(31).join([r['type'], canon, *ids]), 32)}"
            sources = sorted({loc_["source"] for i in ids for loc_ in by_id[i]["lineage"]["locators"]})
            items.append({"rid": rid, "rec": r, "key": key_of(r), "refs": r["payload"].get("refs", []),
                          "lineage_ids": [rid, *ids, *sources]})  # 示範只走到本檔的上游
        out[part] = {"location": loc, "items": items}
    return out


def table(head, rows):
    print("| " + " | ".join(head) + " |\n|" + "---|" * len(head))
    for r in rows:
        print("| " + " | ".join(str(c) for c in r) + " |")


def env(part, it, content=None):
    return {"item_id": it["rid"], "artifact": {"name": ARTIFACT, "version": VERSION, "part": part},
            "content": content if content is not None else it["rec"]["payload"]}


def main():
    up, inputs, records = build()

    print("=== 1. 本機檢查（GraphRAG） ===")
    report = check(PARTS, records)
    print(j(report))
    assert report["errors"] == [] and report["warnings"] == [], report
    assert report["counts"] == {"entities": 8, "attributes": 3, "passages": 13, "communities": 2}

    used = {s["id"] for r in records if r["composer"] == "demo.compose.graph" for s in r["support"]}
    print("沒用到、要列進 dropped 的上游：", [r["id"] for r in inputs if r["id"] not in used])

    print("\n=== 2. Compose 交出的紀錄（每個部件挑幾筆） ===")
    chosen = select(PARTS, records)
    for part, picks in [("entities", [2, 5]), ("attributes", [0]), ("passages", [4]), ("communities", [0])]:
        for i in picks:
            r = dict(chosen[part][i])
            r.pop("composer")
            print(f"[{part}] {j(r)}")

    print("\n=== 3. 發佈後會存成什麼樣（模擬） ===")
    st = store(up["project"], inputs, chosen)
    for part in st:
        print(f"{part}：{st[part]['location']}")
    ent, att = st["entities"]["items"], st["attributes"]["items"]
    nodes = [i for i in ent if i["rec"]["type"] == "core/graph.node@0"]
    edges = [i for i in ent if i["rec"]["type"] == "core/graph.edge@0"]
    print("\nentities 的 nodes 表")
    table(["rid", "key", "kind", "props"], [[i["rid"], i["key"], i["rec"]["payload"]["kind"], j(i["rec"]["payload"]["props"])]
                                              for i in nodes[2:5]])
    print("\nentities 的 edges 表")
    table(["rid", "from", "to", "kind"], [[i["rid"], *(i["rec"]["payload"][k] for k in ("from", "to", "kind"))] for i in edges[:2]])
    print("\nentities 的 items 表（必備欄位，節選）")
    table(["rid", "key", "refs", "lineage_ids"], [[i["rid"], j(i["key"]), j(i["refs"]), j(i["lineage_ids"])] for i in nodes[2:4]])
    print("\nattributes 的 t_tools 表")
    table(["rid", "tool_id", "model", "area", "since"], [[i["rid"], *i["rec"]["payload"]["values"].values()] for i in att])
    print("\nattributes 的 items 表（必備欄位，節選）")
    table(["rid", "key", "refs", "lineage_ids"], [[i["rid"], j(i["key"]), j(i["refs"]), j(i["lineage_ids"])] for i in att[:2]])
    for part, sl in [("passages", slice(4, 6)), ("communities", slice(0, 2))]:
        print(f"\n{part} 的 collection（向量欄位由平台算，省略）")
        table(["rid", "text", "key", "meta.refs", "lineage_ids"],
              [[i["rid"], i["rec"]["payload"]["text"], j(i["key"]), j(i["refs"]), j(i["lineage_ids"])] for i in st[part]["items"][sl]])

    print("\n=== 4. 取用方的一次 GraphRAG 查詢（模擬，只印 envelope 的三個欄位） ===")
    q = {"op": "search", "part": "communities", "text": "P-9 機台", "top_k": 1}
    words = q["text"].split()
    hit = max(st["communities"]["items"], key=lambda i: sum(w in i["rec"]["payload"]["text"] for w in words))
    print("search 請求：", j(q)); print("search 回傳：", j(env("communities", hit)))

    q = {"op": "follow", "part": "communities", "item_id": hit["rid"], "to": "entities"}
    want = {r["key"] for r in hit["refs"] if r["part"] == "entities"}
    found = [i for i in nodes if i["key"] in want]
    print("\nfollow 請求：", j(q)); print("follow 回傳：", j([env("entities", i) for i in found[:1]]), f"…共 {len(found)} 筆")

    q = {"op": "traverse", "part": "entities", "start": "tool:T-01", "direction": "both", "depth": 2}
    seen, frontier, got = {"tool:T-01"}, {"tool:T-01"}, []
    for _ in range(q["depth"]):
        step = [e for e in edges if {e["rec"]["payload"]["from"], e["rec"]["payload"]["to"]} & frontier and e not in got]
        got += step
        frontier = {e["rec"]["payload"][k] for e in step for k in ("from", "to")} - seen
        seen |= frontier
    print("\ntraverse 請求：", j(q))
    print("traverse 回傳：", j([env("entities", e) for e in got]), "＋節點", sorted(seen - {"tool:T-01"}))

    tools = sorted(k[5:] for k in seen if k.startswith("tool:"))
    q = {"op": "select", "part": "attributes", "table": "tools", "columns": ["tool_id", "model", "area"],
         "where": [["tool_id", "in", tools]]}
    rows = [i for i in att if i["rec"]["payload"]["values"]["tool_id"] in tools]
    print("\nselect 請求：", j(q))
    print("select 回傳：", j([env("attributes", i, {"table": "tools", "values": {c: i["rec"]["payload"]["values"][c]
                                                                            for c in q["columns"]}}) for i in rows]))

    print("\n=== 5. 故意弄壞一個 refs ===")
    broken = copy.deepcopy(records)
    summary = next(r for r in broken if r["payload"].get("part") == "communities")
    summary["payload"]["refs"][0]["key"] = "tool:T-09"
    bad = check(PARTS, broken)
    print(j(bad["errors"]))
    assert bad["errors"] == ["communities：community:T-01 指到 entities 中不存在的鍵 tool:T-09"], bad

    print("\n=== 6. 換成你的案例 ===")
    qa = check(QA_PARTS, [{"composer": "core.compose.chunks", **d} for d in chunks(inputs)])
    print("一般問答：", j(qa))
    sop_records = [{"composer": "demo.compose.sop", **d} for d in run_sop(inputs)]
    sop = check(SOP_PARTS, sop_records)
    print("SOP 文件庫：", j(sop))
    for r in select(SOP_PARTS, sop_records)["docs"][:1] + select(SOP_PARTS, sop_records)["passages"][:1]:
        print(j({k: v for k, v in r.items() if k != "composer"}))
    assert qa["errors"] == sop["errors"] == [] and sop["counts"] == {"docs": 3, "passages": 13}
    print("\n全部檢查通過")


if __name__ == "__main__":
    main()
