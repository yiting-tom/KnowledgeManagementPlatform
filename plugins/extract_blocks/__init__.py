"""Extract 版面關係：依原生結構劃出元素之間的關係，不呼叫 model [D120, D133]。

四種：flow（連接線相連的圖形）、cell（表格與格內圖片）、group（群組圖形）、contain（一個圖形的範圍包住其他元素）。
輸出共用的 core/node.structure，下游不需要讀 pptx 專屬的連接線與圖形就能得知關係 [D130]。
support 指向成員；payload 的 members、edges、cells、container 以 record id 引用成員。
位置來自框架算好的 lineage.locators；anchor 是圖形在檔案裡的路徑（見 extract_pptx）。
"""
from kmp.contract import Record
from kmp.plugin import Draft, Dropped, StageContext, StageResult


def _kind(node) -> str:
    return node["type"].split("@")[0].split("/")[-1].split(".")[-1]


def _at(node) -> dict:
    return node["lineage"]["locators"][0]


def _inside(inner, outer, tol=0.005) -> bool:
    return (outer[0] - tol <= inner[0] and outer[1] - tol <= inner[1] and inner[2] <= outer[2] + tol and inner[3] <= outer[3] + tol
            and (inner[2] - inner[0]) * (inner[3] - inner[1]) < (outer[2] - outer[0]) * (outer[3] - outer[1]))


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out, used, pages = [], set(), {}
    for n in inputs:  # 只看投影片本身、畫面上有位置的元素；範本、背景、備忘稿不參與
        at = _at(n)
        if "region" in at and at.get("anchor", "").startswith(("shape:", "group:")):
            pages.setdefault(at["page"], []).append(n)

    def emit(kind, members, **extra):
        members = list({m["id"]: m for m in members}.values())
        used.update(m["id"] for m in members)
        vis = {k: members[0]["payload"][k] for k in ("visibility", "retained_as") if k in members[0]["payload"]}
        out.append(Draft("core/node.structure@0", {"origin": "program", **vis, "kind": kind, "members": [m["id"] for m in members], **extra},
                         [{"id": m["id"], "rev": m["version"]["rev"]} for m in members]))

    for page, nodes in sorted(pages.items()):
        shapes = {}  # anchor -> 該圖形產生的元素（一個圖形可拆成多段文字）；儲存格背景圖與填滿的圖片另有自己的 anchor
        for n in nodes:
            if _kind(n) != "connector":
                shapes.setdefault(_at(n)["anchor"], []).append(n)
        first = lambda anchor: shapes[anchor][0]["id"] if anchor in shapes else None
        box = lambda n: _at(n)["region"]

        # flow：以連接線為邊的連通分量
        links, root = [n for n in nodes if _kind(n) == "connector" and n["payload"].get("from") and n["payload"].get("to")], {}
        def find(x):
            while root.setdefault(x, x) != x:
                x = root[x]
            return x
        for c in links:
            root[find(c["payload"]["from"])] = find(c["payload"]["to"])
        for r in sorted({find(x) for x in root}):
            part = [c for c in links if find(c["payload"]["from"]) == r]
            ends = list(dict.fromkeys(s for c in part for s in (c["payload"]["from"], c["payload"]["to"])))
            emit("flow", [m for s in ends for m in shapes.get(s, [])] + part, edges=[
                {"from": first(c["payload"]["from"]), "to": first(c["payload"]["to"]), "directed": c["payload"]["directed"],
                 "from_text": c["payload"].get("from_text"), "to_text": c["payload"].get("to_text")} for c in part])

        # cell：表格，加上落在它範圍內、帶著儲存格資訊的圖片
        for table in (n for n in nodes if _kind(n) == "table"):
            b = box(table)
            pics = [n for n in nodes if _kind(n) == "picture" and n["payload"].get("cell")
                    and b[0] <= (box(n)[0] + box(n)[2]) / 2 <= b[2] and b[1] <= (box(n)[1] + box(n)[3]) / 2 <= b[3]]
            emit("cell", [table, *pics], cells=[{"row": p["payload"]["cell"]["row"], "col": p["payload"]["cell"]["col"],
                                                 "picture": p["id"], "source": p["payload"]["cell"].get("source")} for p in pics])

        # group：同一個群組圖形的成員
        # ponytail: 巢狀群組只看最內層；外層群組的關係交給整頁解讀。
        groups = {}
        for anchor, members in shapes.items():
            if anchor.startswith("group:"):
                groups.setdefault(anchor.rsplit("/shape:", 1)[0], []).append(anchor)
        for anchors in groups.values():
            if len(anchors) > 1:
                emit("group", [m for a in anchors for m in shapes[a]])

        # contain：一個圖形的範圍包住其他圖形（外框、底色塊、蓋在圖片上的標註）。接近整頁的不算，那是背景。
        for anchor, own in shapes.items():
            b = box(own[0])
            if _kind(own[0]) == "table" or "/" in anchor.split("shape:")[-1] or (b[2] - b[0]) * (b[3] - b[1]) > cfg["max_container_area"]:
                continue
            inner = [m for other, ms in shapes.items() if other != anchor and _inside(box(ms[0]), b) for m in ms]
            if inner:
                emit("contain", own + inner, container=own[0]["id"])

    return StageResult(outputs=out, dropped=[Dropped(n["id"], "不屬於任何版面關係") for n in inputs if n["id"] not in used])
