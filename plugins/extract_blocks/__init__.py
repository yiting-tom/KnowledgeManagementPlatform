"""Extract 版面關係：依原生結構劃出元素之間的關係，不呼叫 model [D120, D133]。

四種：flow（連接線相連的圖形）、cell（表格與格內圖片）、group（群組圖形）、contain（一個圖形的範圍包住其他元素）。
輸出共用的 core/node.structure，下游不需要讀 pptx 專屬的連接線與圖形就能得知關係 [D130]。
support 指向成員；payload 的 members、edges、cells、container 以 record id 引用成員。
另有兩種依位置決定 [D290]：沒接上圖形、兩端都在元素旁邊的箭頭，寫成流程或圖說。一頁有多張圖或表時，找出各自的圖說。
位置來自框架算好的 lineage.locators；anchor 是圖形在檔案裡的路徑（見 extract_pptx）。
"""
import math
import re
from collections import Counter

from kmp.contract import Record
from kmp.plugin import Draft, Dropped, StageContext, StageResult


def _kind(node) -> str:
    return node["type"].split("@")[0].split("/")[-1].split(".")[-1]


def _at(node) -> dict:
    return node["lineage"]["locators"][0]


def _inside(inner, outer, tol=0.005) -> bool:
    return (outer[0] - tol <= inner[0] and outer[1] - tol <= inner[1] and inner[2] <= outer[2] + tol and inner[3] <= outer[3] + tol
            and (inner[2] - inner[0]) * (inner[3] - inner[1]) < (outer[2] - outer[0]) * (outer[3] - outer[1]))


BLOCK_ARROWS = {"rightArrow": 0, "downArrow": 90, "leftArrow": 180, "upArrow": 270, "notchedRightArrow": 0, "stripedRightArrow": 0}  # 所指的方向（度）
REACH = 0.03  # 箭頭的一端離元素多近才算接上（佔頁面的比例）。暫定。core.extract.marks 用相同的值
CAPTION = re.compile(r"\s*[▲▼△▽]|\s*(圖|表|照片|fig|table|photo)", re.I)


def running(n) -> tuple:
    """頁首、頁尾這類文字的特徵：位置相同，去掉數字（頁碼）後文字也相同。"""
    return (*(round(v, 2) for v in _at(n)["region"]), re.sub(r"\d", "", n["payload"]["text"]))


def ends_of(n) -> list | None:
    """箭頭的（起點, 終點），座標是佔頁面的比例。沒有方向的線與其他圖形是 None。"""
    p, b = n["payload"], _at(n).get("region")
    if _kind(n) == "connector":
        line = _at(n).get("line")
        return [line[:2], line[2:]] if line and p.get("directed") else None
    if _kind(n) != "shape" or p.get("geometry") not in BLOCK_ARROWS:
        return None
    turn = math.radians(BLOCK_ARROWS[p["geometry"]] + p.get("turn", 0))
    dx, dy = round(math.cos(turn)) * (b[2] - b[0]) / 2, round(math.sin(turn)) * (b[3] - b[1]) / 2
    x, y = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    return [[x - dx, y - dy], [x + dx, y + dy]]


def nearest(point, shapes: dict, reach: float) -> str | None:
    """離這個點最近、而且在 reach 之內的元素的 anchor。疊在一起時取比較小的。"""
    def far(b):
        return math.hypot(max(b[0] - point[0], 0, point[0] - b[2]), max(b[1] - point[1], 0, point[1] - b[3]))
    size = lambda b: (b[2] - b[0]) * (b[3] - b[1])
    found = [(far(b), size(b), a) for a, ms in shapes.items() if _kind(ms[0]) != "shape" and "/" not in a.split("shape:")[-1] for b in [_at(ms[0])["region"]]]
    return min((f for f in found if f[0] <= reach), default=(0, 0, None))[2]


def captions(shapes: dict, repeated: set) -> list[tuple]:
    """一頁有兩個以上的圖、圖表或表格時，[(圖說, 它說明的元素)]：緊鄰上方或下方的一段短文字，左右對齊，而且只說明一個。repeated 是每頁重複的文字的特徵。"""
    # ponytail: 只認上下相鄰。左右並排的說明與跨好幾張圖的總標題不處理
    box = lambda ms: _at(ms[0])["region"]
    things = [ms for ms in shapes.values() if _kind(ms[0]) in ("picture", "chart", "table") and not ms[0]["payload"].get("cell")
              and (box(ms)[2] - box(ms)[0]) * (box(ms)[3] - box(ms)[1]) > 0.02]
    if len(things) < 2:
        return []
    best = {}
    for ms in shapes.values():
        t = ms[0]
        if len(ms) != 1 or _kind(t) != "text" or t["payload"]["role"] not in ("body", "caption") or len(t["payload"]["text"]) > 60 or running(t) in repeated:
            continue
        b, near = box(ms), []
        for other in things:
            o = box(other)
            mid, below, above = (b[0] + b[2]) / 2, b[1] - o[3], o[1] - b[3]
            if o[0] <= mid <= o[2] and b[2] - b[0] <= 1.2 * (o[2] - o[0]) and (gap := below if below > -0.02 else above) > -0.02 and gap <= 0.05:
                near.append((not CAPTION.match(t["payload"]["text"]), gap, gap is above, other[0]))
        near.sort(key=lambda x: x[:3])
        if near and (len(near) == 1 or near[1][1] - near[0][1] > 0.01):  # 夾在兩張圖正中間：分不出來
            best.setdefault(near[0][3]["id"], []).append((*near[0], t))
    return [(min(c, key=lambda x: x[:3])[4], c[0][3]) for c in best.values()]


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

    repeated = {k for k, times in Counter(running(n) for ns in pages.values() for n in ns if _kind(n) == "text").items() if times >= 3}

    for page, nodes in sorted(pages.items()):
        shapes = {}  # anchor -> 該圖形產生的元素（一個圖形可拆成多段文字）；儲存格背景圖與填滿的圖片另有自己的 anchor
        for n in nodes:
            if _kind(n) != "connector":
                shapes.setdefault(_at(n)["anchor"], []).append(n)
        first = lambda anchor: shapes[anchor][0]["id"] if anchor in shapes else None
        box = lambda n: _at(n)["region"]

        # flow：以連接線為邊的連通分量
        links, root = [n for n in nodes if _kind(n) == "connector" and n["payload"].get("from") and n["payload"].get("to")], {}
        for n in nodes:  # 沒接上的箭頭：兩端各找最近的元素
            if n in links or not (ends := ends_of(n)):
                continue
            p = n["payload"]
            a, b = (p.get(k) or nearest(point, shapes, REACH) for k, point in zip(("from", "to"), ends))
            if not a or not b or a == b or a not in shapes or b not in shapes:
                continue
            if _kind(shapes[a][0]) == _kind(shapes[b][0]) == "text":
                name = lambda s: " ".join(" ".join(m["payload"]["text"] for m in shapes[s]).split())
                links.append({**n, "payload": {**p, "from": a, "to": b, "directed": True, "from_text": name(a), "to_text": name(b)}})
            elif _kind(shapes[a][0]) == "text" and _kind(shapes[b][0]) != "table":  # 指向表格的是標到某一格，由標記解讀處理
                emit("caption_of", [shapes[a][0], shapes[b][0]], note="以箭頭指向它", via=n["id"])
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

        for text, thing in captions(shapes, repeated):
            emit("caption_of", [text, thing])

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
