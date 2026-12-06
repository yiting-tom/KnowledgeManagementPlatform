"""Extract 標記解讀：疊在或指向其他元素的標記（勾、叉、圈、框、底線、箭頭、色塊）[D140]。

打勾與框起來、底線、箭頭是同一種東西：單看一個圖形沒有意義，要和它疊著的元素一起看。pptx 不記錄每個字在畫面上的位置，
所以分工是：
1. 程式依幾何找出可能的標記（沒有文字的圖形、沒有接上圖形的線、小圖片、只有符號的文字方塊）與它的對象。
   蓋住別的元素的不透明矩形是遮蓋，不是標記。寧可多找：model 可以回答「不是標記」。
2. 對象是表格時，程式依格線算出是哪一格；對象是文字時，由視覺 model 看放大的局部影像，回答標到原文的哪一段。
3. 程式核對：被標記的文字必須是原文裡的一段，勾選的選項必須是原文裡方格後面的選項。不通過時重問一次，
   仍不通過就不產出，記 warning `mark_unresolved`：標記不會無聲地消失。
每個標記一筆 core/node.structure（kind: mark, origin: model），members 是 [標記, 對象]。原生文字不被改寫。
方格勾選（文字或儲存格裡的方格符號、另外畫的小正方形）是同一個機制：一組選項一筆，列出 checked 與 unchecked。
輸出的格式與核對寫在程式裡，不能由設定改變 [D122]。
"""
import base64
import io
import json
import re

from PIL import Image

from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult
from kmp.types import MARK_KINDS

BOXES = "□☐▢❏❑"  # 文字裡的方格
SQUARES = ("rect", "roundRect", "flowChartProcess", "frame")  # 可以當作方格的圖形
NAMES = {"shape": "圖形", "connector": "線條", "picture": "小圖片", "text": "符號"}
SCHEMA = {"type": "object", "required": ["marks", "checked"], "properties": {
    "marks": {"type": "array", "items": {"type": "object", "required": ["id", "mark"], "properties": {
        "id": {"type": "string"}, "mark": {"type": "string", "enum": [*MARK_KINDS, "none"]},
        "target_text": {"type": "string"}, "note": {"type": "string"}}}},
    "checked": {"type": "array", "items": {"type": "string"}}}}
FORMAT = """
只輸出 JSON：{"marks": [{"id": "m1", "mark": "…", "target_text": "…", "note": "…"}], "checked": ["…"]}
列出的每個元素都要回答一筆。mark 只能是：
check（勾）、cross（叉）、circle（圈起來）、frame（框起來）、underline（底線）、arrow（箭頭指向）、highlight（色塊或螢光標示）、
other（其他有意義的標記）、none（不是標記：只是裝飾、分隔線，或和對象無關）
target_text：這個標記標到的原文片段，必須是原文裡連續的一段，一個字都不要改；標到整段就寫整段。對象沒有原文時留空，改在 note 用一句話說明標到的是什麼。
checked：只有列出方格選項時才填，寫出方格上有標記（勾、叉、塗滿）的選項，文字要和列出的選項完全相同；沒有列出選項時輸出空陣列。"""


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


def _parse(answer: str, ids: list[str], native: str | None, opts: list[str]) -> tuple[dict, list[str], list[str]]:
    """回傳（{代號: 回答}, checked, 問題）。native 是對象的原文（由 model 指出片段時才給）。"""
    try:
        data = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", answer.strip()))
        got = {m["id"]: m for m in data["marks"] if isinstance(m, dict) and m.get("mark") in (*MARK_KINDS, "none")}
        checked = [c for c in data.get("checked", []) if isinstance(c, str)]
    except (ValueError, KeyError, TypeError):
        return {}, [], ["輸出不是合格的 JSON"]
    problems = [f"{i} 沒有回答，或 mark 不是規定的值" for i in ids if i not in got]
    real = [i for i in ids if i in got and got[i]["mark"] != "none"]
    if opts:
        problems += [f"checked 的「{c}」不是列出的選項" for c in checked if c not in opts]
        if real and not checked:
            problems.append("有標記，但 checked 是空的")
    elif native is not None:
        for i in real:
            text = (got[i].get("target_text") or "").strip()
            got[i]["target_text"] = text
            if not text or text not in native:
                problems.append(f"{i} 的 target_text「{text}」不是原文裡的一段")
    return got, checked, problems


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out, checks, used, pages = [], [], set(), {}
    for n in inputs:
        pages.setdefault(_at(n)["page"], []).append(n)
    ref = lambda n: {"id": n["id"], "rev": n["version"]["rev"]}

    for page, nodes in sorted(pages.items()):
        image = next((n for n in nodes if _kind(n) == "page_image"), None)
        # 只看投影片本身、畫面上有位置的元素；範本、背景、備忘稿、儲存格背景圖不參與
        own = [n for n in nodes if "region" in _at(n) and _at(n).get("anchor", "").startswith(("shape:", "group:"))
               and "/" not in _at(n)["anchor"].split("shape:")[-1]]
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

        # ---- 每個可能的標記找它的對象 ----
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

        shot = Image.open(io.BytesIO(ctx.blob.read(image["payload"]["asset"]))).convert("RGB") if groups else None
        for g in groups.values():
            marks, target, cell, info = g["marks"], g.get("target"), g.get("cell"), None
            members, native, around = [target] if target else [], None, [box(m) for m in marks]
            if target is None:  # 另外畫的方格
                picks = [labels[s["id"]] for s in g["set"]]
                opts = [" ".join(t["payload"]["text"].split()) for t in picks]
                members = [*g["set"], *picks]
                around += [box(n) for n in members]
                about = "它是一排方格選項，每個選項的左邊有一個方格。"
            elif cell is not None:
                grid, table = _at(target)["grid"], target["payload"]
                at = {(r, c): d for d in table["cells"] for r in range(d["row"], d["row"] + d.get("rowspan", 1))
                      for c in range(d["col"], d["col"] + d.get("colspan", 1))}
                d = at.get(cell, {"row": cell[0], "col": cell[1], "text": ""})
                head = " / ".join(dict.fromkeys(at[r, cell[1]]["text"] for r in range(table["header_rows"]) if at.get((r, cell[1]), {}).get("text")))
                info = {"row": d["row"], "col": d["col"], "row_header": at.get((cell[0], 0), {}).get("text", ""), "col_header": head}
                opts, text = options(d["text"]), d["text"]
                r1, c1 = min(d["row"] + d.get("rowspan", 1), len(grid["ys"]) - 1), min(d["col"] + d.get("colspan", 1), len(grid["xs"]) - 1)
                around.append([grid["xs"][d["col"]] * w, grid["ys"][min(d["row"], r1)] * h, grid["xs"][c1] * w, grid["ys"][r1] * h])
                about = f"它是表格的一格（列：{info['row_header'] or '無'}；欄：{head or '無'}），原文：「{text}」"
            else:
                text = target["payload"].get("text", "") if _kind(target) == "text" else ""
                native, opts = (text if _kind(target) == "text" else None), options(text)
                around.append(box(target))
                about = (f"它是一段文字，原文：「{text}」" if native is not None else
                         f"它是一張{'圖表' if _kind(target) == 'chart' else '表格' if _kind(target) == 'table' else '圖片'}，沒有原文。")
            native = None if opts else native  # 方格選項只問勾了哪些，不問片段

            # 局部影像：對象與標記的範圍，四周多留一點，太小就放大
            x0, y0, x1, y1 = _meet(_grow(_union(around), cfg["pad"] * w), [0, 0, w, h])
            crop = shot.crop((round(x0 * shot.width / w), round(y0 * shot.height / h), round(x1 * shot.width / w), round(y1 * shot.height / h)))
            zoom = min(4, max(1, cfg["min_side"] / max(crop.size)))
            buf = io.BytesIO()
            crop.resize((round(crop.width * zoom), round(crop.height * zoom)), Image.LANCZOS).save(buf, "PNG")
            url = f"data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}"
            ids = {f"m{i}": m for i, m in enumerate(marks, 1)}
            rel = lambda b: ", ".join(f"{v:.2f}" for v in ((b[0] - x0) / (x1 - x0), (b[1] - y0) / (y1 - y0), (b[2] - x0) / (x1 - x0), (b[3] - y0) / (y1 - y0)))
            listing = "\n".join(f"{i} [{NAMES[_kind(m)]}{' ' + m['payload']['geometry'] if m['payload'].get('geometry') else ''}"
                                f"{' ' + m['payload']['text'].strip() if _kind(m) == 'text' else ''}] ({rel(box(m))})" for i, m in ids.items())
            prompt = cfg["prompt"].format(target=about, marks=listing, options=f"方格選項：{'、'.join(opts)}" if opts else "") + FORMAT
            ask = lambda text: ctx.model.call(cfg["model"], [{"role": "user", "content": [
                {"type": "text", "text": text}, {"type": "image_url", "image_url": {"url": url}}]}], temperature=0, max_tokens=cfg["max_tokens"],
                response_format={"type": "json_schema", "json_schema": {"name": "marks", "schema": SCHEMA}})

            got, checked, problems = _parse(ask(prompt), list(ids), native, opts)
            if problems:  # 重問一次，附上問題
                got, checked, problems = _parse(ask(prompt + "\n\n上一次的輸出有以下問題，請修正後重新輸出：\n" + "\n".join(problems[:10])), list(ids), native, opts)
            used.add(image["id"])
            used.update(m["id"] for m in marks)  # 問過了：不是標記的也算交代過
            if problems:
                checks.append(Check("warning", "mark_unresolved", image["id"], f"第 {page} 張投影片：{problems[0]}"[:200]))
                continue
            real = [i for i in ids if got[i]["mark"] != "none"]
            if not real:
                continue
            vis = {k: members[0]["payload"][k] for k in ("visibility", "retained_as") if k in members[0]["payload"]}
            base = {"origin": "model", **vis, "kind": "mark"} | ({"cell": info} if info else {})

            def emit(mark, parts, **extra):
                parts = list({n["id"]: n for n in parts}.values())
                used.update(n["id"] for n in parts)
                out.append(Draft("core/node.structure@0", base | {"mark": mark, "members": [n["id"] for n in parts]}
                                 | {k: v for k, v in extra.items() if v}, [ref(image), *map(ref, parts)]))
            if opts:  # 一組選項一筆
                emit(got[real[0]]["mark"], [*(ids[i] for i in real), *members],
                     checked=[o for o in opts if o in checked], unchecked=[o for o in opts if o not in checked] or None)
            else:
                for i in real:
                    emit(got[i]["mark"], [ids[i], *members], note=got[i].get("note"),
                         target_text=got[i].get("target_text") if native is not None else text if cell is not None else None)

    return StageResult(outputs=out, checks=checks,
                       dropped=[Dropped(n["id"], "不是標記，也不是標記的對象") for n in inputs if n["id"] not in used])
