"""Extract 標示的裁決：一頁上已擷取的標示是什麼意思 [D145]。

1. 程式收集一頁上的標示：有底色的儲存格、有顏色或螢光標示的文字區段（文字與儲存格裡的）、已解讀的標記（D140，
   方格勾選除外：它的意義就是勾了哪一項）。依（對象, 標示方式, 顏色）分組，signal 由程式寫。不重新偵測，不看影像。
2. 一頁一次只含文字的 model 呼叫，一頁的所有組放在一起（紅與綠是一對）。每組回答 legend（頁面上有說明）、
   context（由上下文推得）、decorative（裝飾）或 unknown（看不出來）。
3. 程式核對：legend 的 evidence 必須是該頁某個文字或儲存格原文裡連續的一段；meaning 裡的數字與代號必須出現在該頁原文
   （NFKC、去空白，與原子事實的核對相同）。不通過的組附上問題重問一次，仍不通過就不產出，記 warning `highlight_unresolved`。
有意義的組各一筆 core/node.structure（kind: emphasis, origin: model）；裝飾與看不出來的不產出，後者另記 info。
輸出的格式與核對寫在程式裡，不能由設定改變 [D122]。
"""
import json
import re

from kmp import tables
from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult
from kmp.reading import MARKS, flat, kind, unsupported
from kmp.types import BASES

ANSWERS = (*BASES, "decorative", "unknown")
SCHEMA = {"type": "object", "required": ["groups"], "properties": {
    "groups": {"type": "array", "items": {"type": "object", "required": ["id", "basis"], "properties": {
        "id": {"type": "string"}, "basis": {"type": "string", "enum": list(ANSWERS)},
        "meaning": {"type": "string"}, "evidence": {"type": "string"}}}}}}
FORMAT = """

只輸出 JSON：{"groups": [{"id": "g1", "basis": "legend", "meaning": "…", "evidence": "…"}]}
列出的每一組都要回答一筆。basis 只能是 legend、context、decorative、unknown；legend 與 context 要寫 meaning，legend 另外要寫 evidence。
meaning 是寫給讀者看的一句話，不要寫 e1、g1 這類代號。"""
SPAN = {"color": "文字", "highlight": "螢光標示"}
PLAIN = "黑白灰"  # 沒有色彩的不算標示，與表格的可讀文字相同（kmp.tables）
# 回答不採用時，被標示的元素略過的原因
REASONS = {"decorative": "標示為裝飾", "unknown": "標示的意義看不出來", "unresolved": "標示的裁決未通過核對"}


def _parse(answer: str, ids: list[str], sources: list[str]) -> tuple[dict, dict]:
    """回傳（{組: 回答}, {組: 問題}）。sources 是該頁每個文字與儲存格的原文。"""
    try:
        data = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", answer.strip()))
        got = {g["id"]: g for g in data["groups"] if isinstance(g, dict) and "id" in g}
    except (ValueError, KeyError, TypeError):
        return {}, {i: "輸出不是合格的 JSON" for i in ids}
    good, bad, page = {}, {}, "|".join(sources)  # 以 | 分隔：數字不會跨兩段原文湊出來
    for i in ids:
        g = got.get(i)
        if not g or g.get("basis") not in ANSWERS:
            bad[i] = f"{i} 沒有回答，或 basis 不是規定的值"
            continue
        basis, meaning, evidence = g["basis"], " ".join(str(g.get("meaning", "")).split()), str(g.get("evidence", "")).strip()
        if basis in BASES and not meaning:
            bad[i] = f"{i} 沒有寫 meaning"
        elif basis == "legend" and (not flat(evidence) or not any(flat(evidence) in flat(s) for s in sources)):
            bad[i] = f"{i} 的 evidence「{evidence}」不是頁面原文裡連續的一段"
        elif basis in BASES and (miss := unsupported(meaning, page)):
            bad[i] = f"{i} 的 meaning 含頁面上沒有的 {'、'.join(miss[:3])}"
        else:
            good[i] = {"basis": basis} | ({"meaning": meaning} if basis in BASES else {}) | ({"evidence": evidence} if basis == "legend" else {})
    return good, bad


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out, checks, pages, support_ids, reasons = [], [], {}, set(), {}
    for n in inputs:
        pages.setdefault(n["lineage"]["locators"][0]["page"], []).append(n)
    by_id = {n["id"]: n for n in inputs}
    ref = lambda n: {"id": n["id"], "rev": n["version"]["rev"]}

    for page, nodes in sorted(pages.items()):
        texts = [n for n in nodes if kind(n) == "text" and n["payload"]["role"] not in ("header", "footer")]
        grids = [n for n in nodes if kind(n) == "table"]
        groups = {}  # (對象, 標示方式, 顏色) -> {"target", "signal", "cells", "spans", "marks"}

        def add(target_id, how, color, signal):
            return groups.setdefault((target_id, how, color), {"target": target_id, "signal": signal, "cells": [], "spans": [], "marks": []})

        def spans(target_id, text, spans_, cell=None):
            for s in spans_:
                for k in SPAN:
                    if k in s["marks"] and s[k]["name"] not in PLAIN:
                        g = add(target_id, k, s[k]["name"], f"{s[k]['name']}色{SPAN[k]}")
                        g["cells" if cell else "spans"].append(cell or text[s["start"]:s["end"]])
        for t in grids:
            for d in t["payload"]["cells"]:
                if d.get("header"):  # 表頭的配色不算標示（與 kmp.tables.keep_fills 相同）
                    continue
                if (fill := d.get("fill", {}).get("name")) and fill not in PLAIN:
                    add(t["id"], "fill", fill, f"{fill}色底色")["cells"].append((d["row"], d["col"]))
                spans(t["id"], d["text"], d.get("spans", []), (d["row"], d["col"]))
        for t in texts:
            spans(t["id"], t["payload"]["text"], t["payload"].get("spans", []))
        for m in nodes:
            p = m["payload"]
            if kind(m) == "structure" and p["kind"] == "mark" and "checked" not in p and "mark" in p:
                lit = p.get("color")  # 燈號與底色：顏色才有意義，不同顏色分開裁決 [D290]
                g = add(p["members"][-1], "mark", lit or p["mark"], f"{lit}色{p['shape']}" if lit else f"被{MARKS[p['mark']]}")
                g["marks"].append(m)
                g["cells"] += [(p["cell"]["row"], p["cell"]["col"])] if "cell" in p else []
                g["spans"] += [p["target_text"]] if p.get("target_text") and "cell" not in p else []
        if not groups:
            continue

        # ---- 提示詞：該頁的文字與表格、每一組標示 ----
        code = {n["id"]: f"e{i}" for i, n in enumerate(texts + grids, 1)}
        role = lambda n: n["payload"].get("role", "table")
        elements = "\n".join(f"{code[n['id']]} [{role(n)}] {n['payload']['text']}" for n in texts + grids)
        gid = {f"g{i}": g for i, g in enumerate(groups.values(), 1)}

        def describe(g):
            t = by_id.get(g["target"])
            what = f"{'表格' if t and kind(t) == 'table' else '文字' if t else '圖片或圖表'}{' ' + code[g['target']] if g['target'] in code else ''}"
            if g["cells"] and t and kind(t) == "table":
                grid, head = tables.layout(t["payload"]["cells"]), t["payload"]["header_rows"]
                cell = lambda r, c: "／".join(x for x in (grid.get((r, 0), {}).get("text", ""), tables.header(grid, head, c)) if x) + f"：{grid.get((r, c), {}).get('text') or '（空白）'}"
                cells = sorted(set(g["cells"]))
                what += f" 的 {len(cells)} 格（{'；'.join(cell(r, c) for r, c in cells[:20])}{'；…' if len(cells) > 20 else ''}）"
            elif g["spans"]:
                what += " 中的" + "".join(f"「{s}」" for s in dict.fromkeys(g["spans"]))
            return f"{what}：{g['signal']}"
        prompt = cfg["prompt"].format(elements=elements or "（無）", highlights="\n".join(f"{i} {describe(g)}" for i, g in gid.items())) + FORMAT
        ask = lambda text: ctx.model.call(cfg["model"], [{"role": "user", "content": [{"type": "text", "text": text}]}], temperature=0,
                                          max_tokens=cfg["max_tokens"], chat_template_kwargs={"enable_thinking": False},
                                          response_format={"type": "json_schema", "json_schema": {"name": "highlights", "schema": SCHEMA}})

        # ---- 核對：原文是該頁每個文字與儲存格的文字；不通過的組重問一次 ----
        sources = [n["payload"]["text"] for n in texts] + [d["text"] for t in grids for d in t["payload"]["cells"] if d["text"]]
        good, bad = _parse(ask(prompt), list(gid), sources)
        if bad:
            again, bad = _parse(ask(prompt + "\n\n上一次的輸出有以下問題，請修正後重新輸出全部的組：\n" + "\n".join(list(bad.values())[:10])), list(bad), sources)
            good |= {i: a for i, a in again.items() if i in gid}
        for i, g in gid.items():
            target, a = by_id.get(g["target"]), good.get(i)
            status = "unresolved" if i in bad else a["basis"]
            anchor = g["target"] if target else g["marks"][0]["id"]
            if status == "unresolved":
                checks.append(Check("warning", "highlight_unresolved", anchor, f"第 {page} 頁：{bad[i]}"[:200]))
            elif status == "unknown":
                checks.append(Check("info", "highlight_unknown", anchor, f"第 {page} 頁：{describe(g)}"[:200]))
            if status not in BASES:
                for n in [target, *g["marks"]]:
                    if n:
                        reasons.setdefault(n["id"], REASONS[status])
                continue
            # 依據的原文所在的元素也列在 support
            source = next((n for n in texts if flat(a["evidence"]) in flat(n["payload"]["text"])), None) if "evidence" in a else None
            source = source or next((t for t in grids if "evidence" in a and any(flat(a["evidence"]) in flat(d["text"]) for d in t["payload"]["cells"])), None)
            parts = list({n["id"]: n for n in (target, *g["marks"], source) if n}.values())
            support_ids.update(n["id"] for n in parts)
            vis = {k: target["payload"][k] for k in ("visibility", "retained_as") if target and k in target["payload"]}
            cells = [{"row": r, "col": c} for r, c in sorted(set(g["cells"]))]
            text = "、".join(dict.fromkeys(g["spans"]))
            out.append(Draft("core/node.structure@0", {"origin": "model", **vis, "kind": "emphasis", "members": [g["target"]], "signal": g["signal"]}
                             | ({"cells": cells} if cells else {}) | ({"target_text": text} if text and not cells else {}) | a,
                             [ref(n) for n in parts]))

    return StageResult(outputs=out, checks=checks, dropped=[Dropped(n["id"], reasons.get(n["id"], "沒有標示，或僅作為上下文"))
                                                            for n in inputs if n["id"] not in support_ids])
