"""Extract 標記解讀：疊在或指向其他元素的標記（勾、叉、圈、框、底線、箭頭、色塊）[D140]。

打勾與框起來、底線、箭頭是同一種東西：單看一個圖形沒有意義，要和它疊著的元素一起看。能由位置與顏色決定的由程式決定，剩下的才看圖 [D290]：
1. 顏色（_lights）：旁邊或格子裡的小圓點、方塊、三角形，以及底色和其他方塊不同的方塊。只寫看得到的顏色，不解釋意思。
   另一組圖形像圖例時，加上它和哪段文字旁邊的圖形同色。顏色只是裝飾時不寫。這一步不需要頁面影像。
2. 裝飾（_decor）與已寫成流程的箭頭（_joined，由 core.extract.blocks 寫出）不算標記。
3. 位置（_judge）：core.extract.render 的 text_boxes 是每個字的位置，程式算出圈、框、底線、色塊標到哪幾個字，箭頭指到哪一格，勾打在哪一個方格。
4. 其餘的（例如圖片上的圈、手繪的線條）由視覺 model 看圖。一頁一次呼叫，候選旁邊畫上代號（Set-of-Mark，arXiv:2310.11441）。
5. 程式核對 model 的回答：被標記的文字必須是原文裡的一段，勾選的選項必須是原文裡方格後面的選項。不通過時重問一次，
   仍不通過就不產出，記 warning `mark_unresolved`：標記不會無聲地消失。
每個標記一筆 core/node.structure（kind: mark），members 是 [標記, 對象]。origin 是 program 或 model。原生文字不被改寫。
方格勾選（文字或儲存格裡的方格符號、另外畫的小正方形）是同一個機制：一組選項一筆，列出 checked 與 unchecked。
輸出的格式與核對寫在程式裡，不能由設定改變 [D122]。
"""
import base64
import io
import json
import math
import re

from PIL import Image, ImageDraw

from kmp import tables
from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult
from kmp.reading import flat
from kmp.types import MARK_KINDS

BOXES = "□☐▢❏❑"  # 文字裡的方格
SQUARES = ("rect", "roundRect", "flowChartProcess", "frame")  # 可以當作方格的圖形
NAMES = {"shape": "圖形", "connector": "線條", "picture": "小圖片", "text": "符號"}
SCHEMA = {"type": "object", "required": ["id", "mark"], "properties": {
    "id": {"type": "string"}, "mark": {"type": "string", "enum": [*MARK_KINDS, "none"]},
    "target_text": {"type": "string"}, "note": {"type": "string"}}}


def _kind(node) -> str:
    return node["type"].split("@")[0].split("/")[-1].split(".")[-1]


def _at(node) -> dict:
    return node["lineage"]["locators"][0]


def _meet(a, b):
    box = [max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])]
    return box if box[0] <= box[2] and box[1] <= box[3] else None


def _area(box) -> float:
    return (box[2] - box[0]) * (box[3] - box[1]) if box else 0.0


def _grow(box, by):
    return [box[0] - by, box[1] - by, box[2] + by, box[3] + by]


def _union(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def options(text: str) -> list[str]:
    """文字裡方格後面的選項：「□合格 □不合格」-> ["合格", "不合格"]。"""
    return [o for part in re.split(f"[{BOXES}]", text)[1:] if (o := part.strip(" 　\t\n:：、，,;；/"))]


def _cluster(items, key, tol):
    groups = []
    for it in sorted(items, key=key):
        groups[-1].append(it) if groups and key(it) - key(groups[-1][-1]) <= tol else groups.append([it])
    return groups


# ---- 程式的判斷 [D290] ----

FORMAT = """
只輸出 JSON：{"marks": [{"id": "m1", "mark": "…", "target_text": "…", "note": "…"}]}
列出的每個元素都要回答一筆。影像上每個元素旁邊有它的代號。mark 只能是：
check（勾）、cross（叉）、circle（圈起來）、frame（框起來）、underline（底線）、arrow（箭頭指向）、highlight（色塊或螢光標示）、
other（其他有意義的標記）、none（不是標記：只是裝飾、分隔線，或和對象無關）
target_text：這個標記標到的原文片段，必須是它的對象的原文裡連續的一段，一個字都不要改；標到整段就寫整段。
對象列出方格選項時，target_text 寫這個標記勾到的選項，文字要和列出的選項完全相同。對象沒有原文時留空，改在 note 用一句話說明標到的是什麼。"""
ARROWS = {"rightArrow": 0, "downArrow": 90, "leftArrow": 180, "upArrow": 270, "notchedRightArrow": 0, "stripedRightArrow": 0}
GLYPHS = {"✓": "check", "✔": "check", "√": "check", "☑": "check", "v": "check", "V": "check", "x": "cross", "X": "cross", "✗": "cross",
          "✘": "cross", "×": "cross", "○": "circle", "◯": "circle", "〇": "circle"}
OUTLINES = {"ellipse": "circle", "donut": "circle", "rect": "frame", "roundRect": "frame", "frame": "frame"}
PLAIN = "黑白灰"
REACH = 0.03  # 箭頭的一端離元素多近才算接上。和 core.extract.blocks 相同
LIGHTS = {"ellipse": "圓點", "flowChartConnector": "圓點", "rect": "方塊", "roundRect": "方塊", "triangle": "三角形", "diamond": "菱形"}  # 燈號的形狀
STATUS = "紅橙黃綠"  # 沒有圖例時，一組圖形只用這幾種顏色才像燈號
REPEAT = 3  # 同一個圖形在這麼多頁的同一個位置出現，或一頁有這麼多個同樣大小、同樣顏色的圖形，就是版面的裝飾


def _hue(n) -> str | None:
    """圖形填滿的顏色。沒有填滿、黑白灰或不知道時是 None。"""
    name = (n["payload"].get("fill") or {}).get("name")
    return name if name and name not in PLAIN else None


def _thin(n) -> bool:
    """線，或很扁的長條。"""
    b = _at(n)["region"]
    return _kind(n) == "connector" or (_kind(n) == "shape" and min(b[2] - b[0], b[3] - b[1]) < 0.012)


def _decor(pages: dict) -> tuple[set[str], set[str]]:
    """（裝飾的 id, 其中跨頁重複的）：跨頁重複的圖形、標題的底線、分隔線、一頁好幾個相同的色塊、墊在文字後面的底板。"""
    # ponytail: 規則只看位置、大小與顏色，可能把少見的標記當成裝飾
    out, at = set(), {}
    own = {p: [n for n in nodes if _kind(n) in ("shape", "connector", "picture") and "region" in _at(n)] for p, nodes in pages.items()}
    size = lambda n: (round(_at(n)["region"][2] - _at(n)["region"][0], 2), round(_at(n)["region"][3] - _at(n)["region"][1], 2))
    for page, nodes in own.items():
        for n in nodes:
            at.setdefault((_kind(n), n["payload"].get("geometry"), _hue(n), *(round(v, 2) for v in _at(n)["region"])), {})[page] = n["id"]
        for n in nodes:
            b, p = _at(n)["region"], n["payload"]
            texts = [t for t in pages[page] if _kind(t) == "text" and "region" in _at(t)]
            if _thin(n) and not p.get("directed"):
                if b[3] - b[1] > b[2] - b[0]:  # 直線：分隔線或段落旁的色條
                    out.add(n["id"])
                elif b[3] - b[1] < 0.012:
                    mid = (b[1] + b[3]) / 2
                    over = [t for t in texts if _at(t)["region"][1] < mid <= _at(t)["region"][3] + 0.02 and _at(t)["region"][0] < b[2] and b[0] < _at(t)["region"][2]]
                    top = min((_at(t)["region"][1] for t in texts), default=0)
                    heading = lambda t: t["payload"]["role"] in ("title", "heading") or (_at(t)["region"][1] <= top + 0.01 and _at(t)["region"][3] < 0.25)
                    table = any(_kind(t) == "table" and _meet(b, _at(t)["region"]) for t in pages[page])
                    if not table and (not over or any(map(heading, over)) or b[2] - b[0] > max(_at(t)["region"][2] - _at(t)["region"][0] for t in over) + 0.01):
                        out.add(n["id"])
            elif _kind(n) == "shape" and _hue(n) and p.get("geometry") not in ARROWS and not p.get("translucent"):
                family = [m for m in nodes if _kind(m) == "shape" and m["payload"].get("geometry") == p.get("geometry") and size(m) == size(n)]
                if len(family) >= REPEAT and len({_hue(m) for m in family}) == 1:
                    out.add(n["id"])
                elif _area(b) > 0.004 and not any(_inside(b, _at(t)["region"]) for t in texts if _area(b) < 0.6 * _area(_at(t)["region"])):
                    out.add(n["id"])  # 比文字大的不透明色塊：底板
    repeated = {i for places in at.values() if len(places) >= REPEAT for i in places.values()}
    return out | repeated, repeated


def _inside(a, b, tol=0.01) -> bool:
    return b[0] - tol <= a[0] and b[1] - tol <= a[1] and a[2] <= b[2] + tol and a[3] <= b[3] + tol


def _ends(n) -> list | None:
    """箭頭的（起點, 終點）。不是箭頭時是 None。"""
    p, b = n["payload"], _at(n)["region"]
    if _kind(n) == "connector":
        line = _at(n).get("line")
        return [line[:2], line[2:]] if line and p.get("directed") else None
    if _kind(n) != "shape" or p.get("geometry") not in ARROWS:
        return None
    turn = math.radians(ARROWS[p["geometry"]] + p.get("turn", 0))
    dx, dy, x, y = round(math.cos(turn)) * (b[2] - b[0]) / 2, round(math.sin(turn)) * (b[3] - b[1]) / 2, (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    return [[x - dx, y - dy], [x + dx, y + dy]]


def _joined(n, targets) -> bool:
    """箭頭由一段文字指向另一段文字或圖片：它是流程或圖說，由 core.extract.blocks 的 snap_arrows 寫出，兩邊用同一個規則找最近的元素。
    指向表格的不算，要算出是哪一格。"""
    if not (ends := _ends(n)):
        return False

    def nearest(pt):
        far = lambda b: math.hypot(max(b[0] - pt[0], 0, pt[0] - b[2]), max(b[1] - pt[1], 0, pt[1] - b[3]))
        found = min(targets, key=lambda t: (far(_at(t)["region"]), _area(_at(t)["region"])), default=None)
        return found if found and far(_at(found)["region"]) <= REACH else None
    tail, tip = map(nearest, ends)
    return bool(tail and tip and _at(tail)["anchor"] != _at(tip)["anchor"] and _kind(tail) == "text" and _kind(tip) != "table")


def _snippet(letters: str, text: str) -> str | None:
    """letters（圈到的字，沒有空白）在原文裡的那一段。切到一半的數字與英文字補成整個。找不到、或出現兩次以上時是 None。"""
    at = [i for i, ch in enumerate(text) if flat(ch)]
    plain, want = "".join(flat(text[i])[:1] for i in at), flat(letters)
    if not want or plain.count(want) != 1:
        return None
    a = plain.index(want)
    i, j = at[a], at[a + len(want) - 1] + 1
    word = lambda ch: ch.isascii() and (ch.isalnum() or ch in ".-_%")
    while i and word(text[i]) and word(text[i - 1]):
        i -= 1
    while j < len(text) and word(text[j - 1]) and word(text[j]):
        j += 1
    return text[i:j].strip()


def _cell(table, row: int, col: int) -> tuple[dict, str]:
    """（structure 的 cell, 這一格的文字）。"""
    p = table["payload"]
    at = {(r, c): d for d in p["cells"] for r in range(d["row"], d["row"] + d.get("rowspan", 1)) for c in range(d["col"], d["col"] + d.get("colspan", 1))}
    head = " / ".join(dict.fromkeys(at[r, col]["text"] for r in range(p["header_rows"]) if at.get((r, col), {}).get("text")))
    return {"row": row, "col": col, "row_header": at.get((row, 0), {}).get("text", ""), "col_header": head}, at.get((row, col), {}).get("text", "")


def _lights(nodes: list, letters: list, repeated: set, cfg: dict) -> tuple[list[dict], set]:
    """一頁的（[{shape, target, color, cell, like}], 看過而沒有意義的圖形的 id）。shape 是有顏色的小圖形，target 是它旁邊的文字或所在的表格。

    沒有意義的：跨頁重複的，壓在線上的（時間軸），旁邊沒有文字的，一組同色的（項目符號），一組裡有燈號以外的顏色的（顏色輪流用）。
    """
    # ponytail: 只認和文字同一列、緊鄰左右的圖形。整組三個都是綠燈的清單會當成項目符號。文字符號畫的 ● 不看顏色
    own = [n for n in nodes if "region" in _at(n) and "/" not in _at(n).get("anchor", "").split("shape:")[-1]]
    texts = [n for n in own if _kind(n) == "text"]
    grids = [n for n in own if _kind(n) == "table" and _at(n).get("grid")]
    lines = [_at(n)["region"] for n in own if _thin(n)]
    size = lambda n: tuple(round(_at(n)["region"][i + 2] - _at(n)["region"][i], 2) for i in (0, 1))
    found, seen = [], set()
    for m in own:
        b, p = _at(m)["region"], m["payload"]
        w, h, mid = b[2] - b[0], b[3] - b[1], [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]
        if not (_kind(m) == "shape" and _hue(m) and not p.get("translucent") and p.get("geometry") in LIGHTS and w <= cfg["max_box"] and 0.6 <= h / max(w, 1e-6) <= 4):
            continue
        if any(b[0] <= (c[1] + c[3]) / 2 <= b[2] and b[1] <= (c[2] + c[4]) / 2 <= b[3] for c in letters):
            continue  # 蓋在字上：是標記，不是燈號
        seen.add(m["id"])
        if m["id"] in repeated or any(_meet(b, x) for x in lines):
            continue
        one = {"shape": m, "color": _hue(m), "group": (LIGHTS[p["geometry"]], size(m))}
        for t in grids:
            g, head = _at(t)["grid"], t["payload"]["header_rows"]
            row, col = (next((i for i, (a, z) in enumerate(zip(v, v[1:])) if a <= q < z), None) for v, q in ((g["ys"], mid[1]), (g["xs"], mid[0])))
            if row is not None and col is not None:
                if row >= head and not (cell := _cell(t, row, col))[1].strip():
                    found.append(one | {"target": t, "cell": cell[0], "group": None})
                break
        else:
            near = []
            for t in texts:
                box = _at(t)["region"]
                if not box[1] <= mid[1] <= box[3]:
                    continue
                ink = [c for c in letters if c[2] <= mid[1] <= c[4] and _meet(box, [(c[1] + c[3]) / 2, (c[2] + c[4]) / 2] * 2)]  # 同一行的字真正的範圍
                x0, x1 = (min(c[1] for c in ink), max(c[3] for c in ink)) if ink else (box[0], box[2])
                gap = x0 - b[2] if x0 > mid[0] else b[0] - x1
                if -0.01 <= gap <= 0.05 + 2 * w:
                    near.append((gap, x0 < mid[0], t))
            if near:
                found.append(one | {"target": min(near, key=lambda x: x[:2])[2]})
    groups = {}  # 同樣形狀與大小的是一組，表格裡的另成一組
    for one in found:
        groups.setdefault(one["group"], []).append(one)
    hues = {k: [o["color"] for o in g] for k, g in groups.items()}
    same = lambda k: len(hues[k]) > 1 and len(set(hues[k])) == 1  # 整組同色

    def explains(a, b) -> bool:
        """a 像 b 的圖例：每個顏色只出現一次，b 沒有用到別的顏色。整組同色的 b 只有在 a 都是燈號的顏色時才算，否則是項目符號。"""
        return (a != b and a is not None and len(hues[a]) > 1 and len(set(hues[a])) == len(hues[a]) and set(hues[b]) <= set(hues[a])
                and (b is None or not same(b) or set(hues[a]) <= set(STATUS)))
    out = []
    for key, g in groups.items():
        legends = [k for k in groups if explains(k, key)]
        lit = key is None or legends or any(explains(key, k) for k in groups) or (set(hues[key]) <= set(STATUS) and not same(key))
        for one in g if lit else []:
            like = [" ".join(o["target"]["payload"]["text"].split()) for k in legends for o in groups[k] if o["color"] == one["color"]]
            out.append(one | ({"like": like[0]} if len(like) == 1 else {}))
    return out, seen


def _judge(m, targets, letters: list, cfg: dict) -> list[dict] | None:
    """只看位置與顏色判斷一個候選。回傳標記的清單 [{mark, target, …}]，空的是裝飾。None：判斷不了，要問 model。"""
    # ponytail: 手繪的線條、小貼圖、圖片上的標記、原文找不到圈到的字時都問 model
    b, p, k = _at(m)["region"], m["payload"], _kind(m)
    texts, tables_ = [t for t in targets if _kind(t) == "text"], [t for t in targets if _kind(t) == "table" and _at(t).get("grid")]
    mid = [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]
    under = [c for c in letters if b[0] <= (c[1] + c[3]) / 2 <= b[2] and b[1] <= (c[2] + c[4]) / 2 <= b[3]]
    ends, near, h = _ends(m), cfg["near"], b[3] - b[1]

    def grid_at(t, x, y):
        g = _at(t)["grid"]
        row, col = (next((i for i, (a, z) in enumerate(zip(v, v[1:])) if a <= q < z), None) for v, q in ((g["ys"], y), (g["xs"], x)))
        return None if row is None or col is None else (row, col)

    def on_table(mark, x, y, **extra):
        for t in tables_:
            if (at := grid_at(t, x, y)) and at[0] >= t["payload"]["header_rows"]:
                info, text = _cell(t, *at)
                return [{"mark": mark, "target": t, "cell": info, "target_text": text} | extra]

    if ends:
        tip = ends[1]
        if found := on_table("arrow", *tip):
            return found
        hit = [t for t in texts if _meet(_grow(_at(t)["region"], near), [*tip, *tip])]
        return [{"mark": "arrow", "target": min(hit, key=lambda t: _area(_at(t)["region"]))}] if hit else None

    if not letters:  # 沒有字的位置：不知道標到哪幾個字
        return None
    if k == "text":
        mark = GLYPHS.get(p["text"].strip())
    elif k == "shape" and p.get("geometry") in OUTLINES and not _thin(m):
        mark = "highlight" if _hue(m) else OUTLINES[p["geometry"]]
    elif _thin(m) and h < 0.012:
        mark = "underline"
        rows = [c for c in letters if b[0] <= (c[1] + c[3]) / 2 <= b[2] and c[4] - 0.6 * (c[4] - c[2]) <= mid[1] <= c[4] + 0.02]
        base = max((c[4] for c in rows), default=0)
        under = [c for c in rows if c[4] > base - 0.01]
    else:
        mark = None
    if mark is None:
        return None
    if k == "text" and not under:  # 符號旁邊的格或文字：要看它標的是什麼。表格的格可以直接算
        return on_table(mark, *mid)

    for t in tables_:  # 圈住幾格，或整列、整欄
        g, head = _at(t)["grid"], t["payload"]["header_rows"]
        if not _meet(b, _at(t)["region"]):
            continue
        full = lambda v: [i for i, (a, z) in enumerate(zip(v, v[1:])) if b[0 if v is g["xs"] else 1] <= (a + z) / 2 <= b[2 if v is g["xs"] else 3]]
        rows, cols = [r for r in full(g["ys"]) if r >= head], full(g["xs"])
        if not rows or not cols:
            found = on_table(mark, *mid)
            if found and (part := _snippet("".join(c[0] for c in under), found[0]["target_text"])):
                found[0]["target_text"] = part
            return found
        if len(cols) >= len(g["xs"]) - 1 and len(rows) >= len(g["ys"]) - 1 - head > 1:
            return []  # 圍住整張表格：版面的外框
        if len(cols) >= len(g["xs"]) - 1 or len(rows) * len(cols) > 4:
            whole = len(cols) >= len(g["xs"]) - 1
            if not whole and len(cols) > 1:
                return None
            return [{"mark": mark, "target": t, "cell": (c := _cell(t, r, 0))[0], "target_text": c[1], "note": "標到整列"} for r in rows] if whole else [
                {"mark": mark, "target": t, "cell": (c := _cell(t, r, cols[0]))[0], "target_text": c[1]} for r in rows]
        return [{"mark": mark, "target": t, "cell": (c := _cell(t, r, cl))[0], "target_text": c[1]} for r in rows for cl in cols]

    if not under:
        return None if any(_kind(t) in ("picture", "chart") and _meet(b, _at(t)["region"]) for t in targets) else []
    out, rest = [], "".join(c[0] for c in under)
    for t in sorted((t for t in texts if _meet(_grow(b, near), _at(t)["region"])), key=lambda t: (_at(t)["region"][1], _at(t)["region"][0])):
        inside = "".join(c[0] for c in under if _meet(_grow(_at(t)["region"], near), [(c[1] + c[3]) / 2, (c[2] + c[4]) / 2] * 2))
        whole = t["payload"]["text"]
        part = _snippet(rest, whole) or _snippet(inside, whole) or (whole if flat(whole) in flat(rest) else None)
        if part:
            out.append({"mark": mark, "target": t, "target_text": part})
    if len(out) > 2:  # 圍住三段以上：版面的外框，由 core.extract.blocks 的 contain 記下
        return []
    return out or None


def _picked(boxes: list, options_: list[str], marks: list, side: float) -> list[str] | None:
    """每個標記的中心落在哪一個方格 -> 勾選的選項。boxes 是方格的範圍，順序和選項相同。對不上時是 None。"""
    if len(boxes) != len(options_):
        return None
    out = []
    for m in marks:
        b = _at(m)["region"]
        mid = [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]
        hit = [i for i, x in enumerate(boxes) if _meet(_grow(x, side), [*mid, *mid])]
        if not hit:
            return None
        out.append(options_[min(hit, key=lambda i: math.hypot((boxes[i][0] + boxes[i][2]) / 2 - mid[0], (boxes[i][1] + boxes[i][3]) / 2 - mid[1]))])
    return out


def _parse(answer: str, views: list) -> tuple[dict, dict]:
    """一頁一次的回覆 -> （{代號: 回答}, {對象的序號: 問題}）。"""
    try:
        data = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", answer.strip()))
        got = {m["id"]: m for m in data["marks"] if isinstance(m, dict) and m.get("mark") in (*MARK_KINDS, "none")}
    except (ValueError, KeyError, TypeError):
        return {}, {i: "輸出不是合格的 JSON" for i in range(len(views))}
    bad = {}
    for i, v in enumerate(views):
        for code in v["ids"]:
            text = (got.get(code, {}).get("target_text") or "").strip()
            if code not in got:
                bad[i] = f"{code} 沒有回答，或 mark 不是規定的值"
            elif got[code]["mark"] != "none" and ((v["opts"] and text not in v["opts"]) or (v["native"] is not None and (not text or text not in v["native"]))):
                bad[i] = f"{code} 的 target_text「{text}」不是{'列出的選項' if v['opts'] else '原文裡的一段'}"
            else:
                got[code]["target_text"] = text
    return got, bad


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out, checks, used, pages = [], [], set(), {}
    for n in inputs:
        pages.setdefault(_at(n)["page"], []).append(n)
    ref = lambda n: {"id": n["id"], "rev": n["version"]["rev"]}
    (decor, repeated), reasons = _decor(pages), {}

    for page, nodes in sorted(pages.items()):
        image = next((n for n in nodes if _kind(n) == "page_image"), None)
        # 只看投影片本身、畫面上有位置的元素；範本、背景、備忘稿、儲存格背景圖不參與
        own = [n for n in nodes if "region" in _at(n) and _at(n).get("anchor", "").startswith(("shape:", "group:"))
               and "/" not in _at(n)["anchor"].split("shape:")[-1]]
        asset = image["payload"].get("text_boxes") if image else None
        letters = json.loads(ctx.blob.read(asset)) if asset else []

        def emit(origin, mark, parts, info=None, **extra):
            parts = list({n["id"]: n for n in parts}.values())
            seen = [image, *parts] if image else parts
            used.update(n["id"] for n in seen)
            vis = {k: parts[-1]["payload"][k] for k in ("visibility", "retained_as") if k in parts[-1]["payload"]}
            out.append(Draft("core/node.structure@0", {"origin": origin, **vis, "kind": "mark"} | ({"cell": info} if info else {})
                             | {"mark": mark, "members": [n["id"] for n in parts]} | {k: v for k, v in extra.items() if v}, [*map(ref, seen)]))

        # ---- 顏色：不需要頁面影像 ----
        lights, seen_lights = _lights(own, letters, repeated, cfg)
        for one in lights:
            emit("program", "other", [one["shape"], one["target"]], one.get("cell"), color=one["color"], shape=LIGHTS[one["shape"]["payload"]["geometry"]], like=one.get("like"))
        reasons |= dict.fromkeys(seen_lights - {o["shape"]["id"] for o in lights}, "顏色看起來只是裝飾")
        filled = set()
        for t in own:
            if (fill := t["payload"].get("fill")) and _kind(t) == "text" and _at(t)["anchor"] not in filled:
                filled.add(_at(t)["anchor"])  # 一個方塊有好幾段文字時只寫一筆
                emit("program", "other", [t], color=fill["name"], shape="底色")

        if image is None or not own:
            continue
        w, h = image["payload"]["width"], image["payload"]["height"]
        px = lambda box: [box[0] * w, box[1] * h, box[2] * w, box[3] * h]  # 以像素比大小與距離：頁面不是正方形
        box = lambda n: px(_at(n)["region"])
        mid = lambda b: ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        near = cfg["near"] * w

        def candidate(n) -> bool:
            p, k = n["payload"], _kind(n)
            return ((k == "shape" and not p.get("covers")) or (k == "connector" and not (p.get("from") and p.get("to")))
                    or (k == "picture" and _area(_at(n)["region"]) < cfg["max_picture_area"])
                    or (k == "text" and p["text"].strip() in cfg["symbols"]))
        cands = [n for n in own if candidate(n)]
        targets = [n for n in own if not candidate(n) and (_kind(n) in ("text", "picture", "chart")
                                                         or (_kind(n) == "table" and n["payload"]["origin"] == "native"))]
        texts = [t for t in targets if _kind(t) == "text"]
        gone = {c["id"] for c in cands if c["id"] in decor or _joined(c, targets)}
        reasons |= dict.fromkeys(gone, "裝飾，或已寫成流程的箭頭")
        cands = [c for c in cands if c["id"] not in gone | seen_lights]

        # ---- 另外畫的方格：小正方形，右邊緊鄰一段文字，而且沒有疊在文字上 ----
        # ponytail: 只認「方格在左、選項文字在右」；方格在文字上方或與文字在同一個群組的版面要另外加規則。
        labels = {}  # 方格的 id -> 選項文字的 node
        for s in cands:
            b = box(s)
            side = b[2] - b[0]
            if (_kind(s) != "shape" or s["payload"].get("geometry") not in SQUARES or side > cfg["max_box"] * w
                    or not 0.8 <= side / max(b[3] - b[1], 1e-6) <= 1.25
                    or any(_area(_meet(b, box(t))) > 0.3 * _area(b) for t in texts)):
                continue
            right = [t for t in texts if box(t)[1] <= mid(b)[1] <= box(t)[3] and b[0] <= box(t)[0] <= b[2] + 2 * side]
            if right:
                labels[s["id"]] = min(right, key=lambda t: box(t)[0])
        squares = [s for s in cands if s["id"] in labels]
        side = max((box(s)[2] - box(s)[0] for s in squares), default=0)
        rows = _cluster(squares, lambda s: mid(box(s))[1], side)  # 同一排的是一組；落單的再看是不是同一欄
        sets = [g for g in rows if len(g) > 1] + _cluster([g[0] for g in rows if len(g) == 1], lambda s: mid(box(s))[0], side)

        # ---- 位置就能決定的 ----
        for m in list(cands):
            region = _at(m)["region"]
            in_set = any(_meet(_grow(box(s), side / 2), [*mid(box(m)), *mid(box(m))]) for g in sets for s in g)
            over_option = any(c[0] in BOXES for c in letters if _meet(_grow([c[1], c[2], c[3], c[4]], 0.01), [*mid(region), *mid(region)]))
            if m["id"] in labels or in_set or over_option:  # 方格勾選在下面以一組處理
                continue
            if (found := _judge(m, targets, letters, cfg)) is None:
                continue
            cands.remove(m)
            if not found:
                reasons[m["id"]] = "由位置判斷不是標記"
            for f in found:
                emit("program", f.pop("mark"), [m, f.pop("target")], f.pop("cell", None), **f)

        # ---- 其餘的每個可能的標記找它的對象 ----
        groups = {}  # (對象的 id 或方格組的序號, 儲存格) -> {"marks": [...], …}
        for m in (c for c in cands if c["id"] not in labels):
            b = box(m)
            line = _at(m).get("line")
            tip = (line[2] * w, line[3] * h) if line and m["payload"].get("directed") else None  # 箭頭所指的一點
            hit = next((i for i, g in enumerate(sets) if any(_meet(_grow(box(s), side / 2), [*mid(b), *mid(b)]) for s in g)), None)
            if hit is not None:
                groups.setdefault((hit, None), {"set": sets[hit], "marks": []})["marks"].append(m)
                continue
            thick = [b[0], b[1], max(b[2], b[0] + 2), max(b[3], b[1] + 2)]  # 線條沒有面積：給它一點粗細
            if tip:
                found = [(1.0, t) for t in targets if _meet(_grow(box(t), near), [*tip, *tip])]
            else:
                found = [(_area(_meet(thick, _grow(box(t), near))) / _area(thick), t) for t in targets
                         if _meet(thick, _grow(box(t), near)) and (_kind(m) == "connector" or _area(b) < cfg["max_ratio"] * _area(box(t)))]
            if not found:
                continue
            _, target = max(found, key=lambda f: (round(f[0], 2), -_area(box(f[1]))))
            cell, grid = None, _at(target).get("grid")
            if _kind(target) == "table" and grid:  # 程式依格線算出是哪一格
                x, y = tip or mid(_meet(thick, _grow(box(target), near)))
                cols = [i for i, v in enumerate(grid["xs"][:-1]) if v * w <= x]
                rows_ = [i for i, v in enumerate(grid["ys"][:-1]) if v * h <= y]
                cell = (rows_[-1] if rows_ else 0, cols[-1] if cols else 0)
            groups.setdefault((target["id"], cell), {"target": target, "cell": cell, "marks": []})["marks"].append(m)

        views = []  # 這一頁要問 model 的對象
        for g in groups.values():
            marks, target, cell, info = g["marks"], g.get("target"), g.get("cell"), None
            members, native, text, around = [target] if target else [], None, None, [box(m) for m in marks]
            if target is None:  # 另外畫的方格
                picks = [labels[s["id"]] for s in g["set"]]
                opts = [" ".join(t["payload"]["text"].split()) for t in picks]
                members = [*g["set"], *picks]
                around += [box(n) for n in members]
                boxes = [_at(s)["region"] for s in g["set"]]
                about = "它是一排方格選項，每個選項的左邊有一個方格。"
            else:
                area = _at(target)["region"]
                if cell is not None:
                    grid, d = _at(target)["grid"], tables.layout(target["payload"]["cells"]).get(cell, {"row": cell[0], "col": cell[1]})
                    info, text = _cell(target, *cell)
                    info |= {"row": d["row"], "col": d["col"]}
                    area = [grid["xs"][d["col"]], grid["ys"][d["row"]], grid["xs"][min(d["col"] + d.get("colspan", 1), len(grid["xs"]) - 1)],
                            grid["ys"][min(d["row"] + d.get("rowspan", 1), len(grid["ys"]) - 1)]]
                    opts = options(text)
                    about = f"它是表格的一格（列：{info['row_header'] or '無'}；欄：{info['col_header'] or '無'}），原文：「{text}」"
                elif _kind(target) == "text":
                    native = target["payload"]["text"]
                    opts = options(native)
                    about = f"它是一段文字，原文：「{native}」"
                else:
                    opts = []
                    about = f"它是一張{ {'chart': '圖表', 'table': '表格'}.get(_kind(target), '圖片') }，沒有原文。"
                around.append(px(area))
                boxes = [c[1:] for c in letters if c[0] in BOXES and _meet(area, [(c[1] + c[3]) / 2, (c[2] + c[4]) / 2] * 2)]
            # 方格的位置已知：畫的方格看圖形，文字裡的方格看字的位置
            if opts and (picked := _picked(boxes, opts, marks, 0.012)) is not None:
                kinds = {GLYPHS.get(m["payload"].get("text", "").strip(), "check") for m in marks}
                emit("program", kinds.pop() if len(kinds) == 1 else "other", [*marks, *members], info,
                     checked=[o for o in opts if o in picked], unchecked=[o for o in opts if o not in picked])
                continue
            views.append({"marks": marks, "members": members, "about": about, "opts": opts, "native": None if opts else native, "info": info, "around": around, "text": text})
        if not views:
            continue

        # ---- 一頁問一次。影像是這些對象與標記的範圍，每個候選旁邊畫上代號 ----
        # ponytail: 不限一次問幾個。一頁有幾十個候選時回覆可能超過 max_tokens，那時分批
        shot = Image.open(io.BytesIO(ctx.blob.read(image["payload"]["asset"]))).convert("RGB")
        n, lines = 0, []
        x0, y0, x1, y1 = _meet(_grow(_union([b for v in views for b in v["around"]]), cfg["pad"] * w), [0, 0, w, h])
        crop = shot.crop((round(x0), round(y0), round(x1), round(y1)))
        zoom = min(4, max(1, cfg["min_side"] / max(crop.size)))
        crop = crop.resize((round(crop.width * zoom), round(crop.height * zoom)), Image.LANCZOS)
        draw = ImageDraw.Draw(crop)
        for v in views:
            v["ids"] = {}
            lines.append(f"對象：{v['about']}" + (f" 方格選項：{'、'.join(v['opts'])}" if v["opts"] else ""))
            for m in v["marks"]:
                n += 1
                v["ids"][f"m{n}"], b = m, box(m)
                draw.text((max((b[0] - x0) * zoom - 26, 0), max((b[1] - y0) * zoom - 14, 0)), f"m{n}", fill="#C000C0", font_size=18, stroke_width=2, stroke_fill="white")
                lines.append(f"- m{n} [{NAMES[_kind(m)]}{' ' + m['payload']['geometry'] if m['payload'].get('geometry') else ''}"
                             f"{' ' + m['payload']['text'].strip() if _kind(m) == 'text' else ''}]")
        buf = io.BytesIO()
        crop.save(buf, "PNG")
        url = f"data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}"
        prompt = cfg["prompt"].format(marks="\n".join(lines)) + FORMAT
        schema = {"type": "object", "required": ["marks"], "properties": {"marks": {"type": "array", "items": SCHEMA, "maxItems": n}}}
        ask = lambda text: ctx.model.call(cfg["model"], [{"role": "user", "content": [
            {"type": "text", "text": text}, {"type": "image_url", "image_url": {"url": url}}]}], temperature=0, max_tokens=cfg["max_tokens"] + 80 * n,
            response_format={"type": "json_schema", "json_schema": {"name": "marks", "schema": schema}})
        got, bad = _parse(ask(prompt), views)
        if bad:
            again, worse = _parse(ask(prompt + "\n\n上一次的輸出有以下問題，請修正後重新輸出全部的元素：\n" + "\n".join(list(bad.values())[:10])), views)
            got |= {c: again[c] for i in bad if i not in worse for c in views[i]["ids"]}  # 第一次就對的留著
            bad = {i: worse[i] for i in bad if i in worse}
        used.add(image["id"])
        for i, v in enumerate(views):
            used.update(m["id"] for m in v["marks"])  # 問過了：不是標記的也算交代過
            if i in bad:
                checks.append(Check("warning", "mark_unresolved", image["id"], f"第 {page} 張投影片：{bad[i]}"[:200]))
                continue
            real = [c for c in v["ids"] if got[c]["mark"] != "none"]
            if v["opts"] and real:
                picked = {got[c]["target_text"] for c in real}
                emit("model", got[real[0]]["mark"], [*(v["ids"][c] for c in real), *v["members"]], v["info"],
                     checked=[o for o in v["opts"] if o in picked], unchecked=[o for o in v["opts"] if o not in picked])
            for c in real if not v["opts"] else []:
                emit("model", got[c]["mark"], [v["ids"][c], *v["members"]], v["info"], note=got[c].get("note"),
                     target_text=got[c]["target_text"] if v["native"] is not None else v["text"])

    return StageResult(outputs=out, checks=checks,
                       dropped=[Dropped(n["id"], reasons.get(n["id"], "不是標記，也不是標記的對象")) for n in inputs if n["id"] not in used])
