"""示範用的 GraphRAG Compose（虛構的 demo.compose.graph）：把上游的原子事實排成三個部件的紀錄。

- entities（關係圖）：機台、零件是點；同一句事實提到機台與零件，就連一條 uses 邊。
- attributes（表格）：「機台清單」表格逐列拆出的事實，變成表 tools 的列。
- communities（檢索索引，帶 part 標籤）：關係圖上連在一起的一群，拼一段規則式摘要（不呼叫 model）。

只用標準函式庫，單獨可跑。依據的規則多數是提案（part、refs、key 三個保留鍵），見 docs/interfaces/compose-guide-graphrag.md。
"""
import re

TOOL, PART = re.compile(r"T-\d+"), re.compile(r"P-\d+")
CFG = {"table_topic": "機台清單",  # 哪個主題的表格事實要變成表格部件
       "columns": {"機台編號": "tool_id", "型號": "model", "區域": "area", "啟用年份": "since"},
       "ints": ["since"]}  # 欄位型別要一致：整欄都轉成整數


def sup(r):  # support 的一項：依據哪一筆上游紀錄
    return {"id": r["id"], "rev": r["version"]["rev"]}


def run(inputs, cfg=CFG):
    """inputs：上游紀錄（原子事實）。回傳 Draft 形狀的 dict：{type, payload, support}。"""
    nodes, edges, rows = {}, {}, {}
    for r in inputs:
        text = r["payload"]["text"]
        if r["payload"].get("topic") == cfg["table_topic"]:  # 表格列：「主題：表頭：值；表頭：值」
            cells = dict(c.split("：", 1) for c in text.split("：", 1)[1].split("；"))
            values = {cfg["columns"][h]: (int(v) if cfg["columns"][h] in cfg["ints"] else v) for h, v in cells.items()}
            rows[values["tool_id"]] = {"values": values, "support": [sup(r)]}
            continue
        tools, parts = TOOL.findall(text), PART.findall(text)
        for t in tools:
            nodes.setdefault(f"tool:{t}", {"kind": "tool", "props": {}, "support": []})["support"].append(sup(r))
        for p in parts:
            n = nodes.setdefault(f"part:{p}", {"kind": "part", "props": {}, "support": []})
            n["support"].append(sup(r))
            if m := re.search(rf"{p} 是(.+?)。", text):
                n["props"]["desc"] = m.group(1)
        for t in tools:
            for p in parts:
                edges.setdefault((f"tool:{t}", f"part:{p}"), []).append(sup(r))

    out = []
    for key, n in sorted(nodes.items()):
        payload = {"key": key, "kind": n["kind"], "props": n["props"]}
        if n["kind"] == "tool" and key[5:] in rows:  # 點指到表格的列：只在那一列真的存在時才寫
            payload["refs"] = [{"part": "attributes", "key": key[5:]}]
        out.append({"type": "core/graph.node@0", "payload": payload, "support": n["support"]})
    for (a, b), s in sorted(edges.items()):
        out.append({"type": "core/graph.edge@0", "payload": {"from": a, "to": b, "kind": "uses", "props": {}}, "support": s})
    for key, row in sorted(rows.items()):
        out.append({"type": "core/row@0", "payload": {"table": "tools", "key": key, "values": row["values"]}, "support": row["support"]})

    for group in communities(nodes, edges):
        tools = [k[5:] for k in group if k.startswith("tool:")]
        parts = [k[5:] for k in group if k.startswith("part:")]
        info = [rows[t]["values"] for t in tools if t in rows]
        text = (f"機台 {'、'.join(tools)} 透過零件 {'、'.join(parts)} 相連；"
                f"型號 {'、'.join(sorted({v['model'] for v in info}))}；區域 {'、'.join(sorted({v['area'] for v in info}))}。")
        support = [s for k in group for s in nodes[k]["support"]] + [s for t in tools if t in rows for s in rows[t]["support"]]
        out.append({"type": "core/chunk@0",
                    "payload": {"part": "communities", "key": f"community:{tools[0]}", "text": text,
                                "refs": [{"part": "entities", "key": k} for k in group]},
                    "support": list({s["id"]: s for s in support}.values())})
    return out


def communities(nodes, edges):
    """關係圖上連在一起的點分成一群（只取同時有機台與零件的群）。"""
    link = {k: set() for k in nodes}
    for a, b in edges:
        link[a].add(b), link[b].add(a)
    seen, groups = set(), []
    for k in sorted(nodes):
        if k in seen:
            continue
        group, todo = set(), [k]
        while todo:
            x = todo.pop()
            if x not in group:
                group.add(x), todo.extend(link[x])
        seen |= group
        if any(g.startswith("tool:") for g in group) and any(g.startswith("part:") for g in group):
            groups.append(sorted(group))
    return sorted(groups, key=lambda g: [k for k in g if k.startswith("tool:")])  # 依群裡的機台排序


def chunks(inputs):
    """代表內建的 core.compose.chunks：一個單元一段，只有 {text, unit}，不帶 part、key、refs。"""
    return [{"type": "core/chunk@0", "payload": {"text": r["payload"]["text"], "unit": r["type"].split("@")[0].split(".")[-1]},
             "support": [sup(r)]} for r in inputs]


# 接到平台時改成這樣（需要 kmp-sdk；本檔不依賴它）：
#
# from kmp.plugin import Draft, Dropped, StageResult
#
# def run(ctx, inputs, prev, cfg):
#     out = [Draft(d["type"], d["payload"], d["support"]) for d in compose(inputs, cfg)]  # compose 即本檔的 run
#     used = {s["id"] for d in out for s in d.support}
#     return StageResult(outputs=out, dropped=[Dropped(r["id"], "沒有提到機台或零件") for r in inputs if r["id"] not in used])
