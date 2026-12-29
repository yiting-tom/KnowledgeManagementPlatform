"""第 1 到 7 組合成資料（samples/formats，design 11.2）的評分：讀一個 project 的紀錄，對照該組的 expected.json。
只讀資料，不呼叫 model。結果印成 JSON。量測方法與結果見 docs/experiments/general-pipeline-stage9.md@b7acd51。

    KMP_PROJECT=formats-g3 uv run python samples/pipeline/grade.py samples/formats/g3-topics

每組都有：處理報告的每個檔（狀態、頁數、事實數、check 代碼）、主題數、單一來源主題的比例、
point 數對事實數的比例（points_per_fact）、只引用一筆事實的 point 的比例（single_fact_points）。另依 expected.json 的內容：
- topics（第 3 組）、items（第 7 組）：種下的事實找到幾筆，Cluster 的 BCubed（score.py）。沒有對上答案的事實各自一群
- cells（第 1 組）：Extract 讀出的顯示字串對了幾個，顯示字串出現在事實或頁單元裡的有幾個
- values（第 2 組）：每個檔的數值讀對幾個（有資料標籤與 xlsx 要完全相同），沒有資料標籤的估計值有沒有標成估計
- conflicts（第 4 組）：同一批、不同批的 conflict 各抓到幾個。同內容不同格式的配對是否同一個主題、是否被誤判成 conflict
- changed（第 5 組）：新舊兩版的數字是否在同一個 conflict、是否在同一個主題
- files（第 6 組）：每個檔的狀態與拒收代碼是否等於答案
"""
import json
import os
import re
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from samples.pipeline.score import bcubed, from_relations, single_source  # noqa: E402


def has(text: str, value) -> bool:
    """text 裡有 value 這個數（1 與 1.0 相同）。values 會把「38.2 萬」讀成 382000，所以寫了「萬」的數另外比對原文。"""
    from kmp.reading import values
    want = Decimal(str(value)).normalize()
    return want in {k.normalize() for key in values(text) for k in key if isinstance(k, Decimal)} | {
        Decimal(m).normalize() for m in re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*萬", text)}


def coded(text: str, code: str) -> bool:
    from kmp.reading import codes
    return code.lower() in codes(text)


def about(text: str, name: str) -> bool:
    """text 講的是 name：name 有代號時比代號（ET-1 不等於 ET-12），沒有時比名稱。"""
    from kmp.reading import codes
    return coded(text, found[-1]) if (found := codes(name)) else name in text


def load(project: str, rows: list[dict] | None = None) -> dict:
    """rows：build 回傳的處理報告。它含上傳前就擋下的檔，那些檔不在 project 裡，重新產生的報告看不到。"""
    from kmp_platform import control, pipeline, report, storage
    control.init()
    key = control.data_project(project)["key"]
    name = {r["id"]: r["payload"]["filename"] for r in storage.records(key, "acquire") if r["state"] == "active"}
    file_of = lambda r: name.get((r["lineage"].get("locators") or [{}])[0].get("source"), "")
    units = storage.records(key, "densify")
    from samples.pipeline import run
    for p in run.PLUGINS:  # 處理報告要讀已裝的 plugin
        pipeline.install_plugin(run.REPO / "plugins" / p)
    return {"key": key, "file_of": file_of, "facts": [u for u in units if u["type"] == "core/unit.fact@0"],
            "pages": [u for u in units if u["type"] == "core/unit.page@0"], "nodes": storage.records(key, "extract"),
            "relations": storage.records(key, "cluster"), "insights": storage.records(key, "synthesize"), "report": rows or report.build(project)}


def condensing(d: dict) -> dict:
    """濃縮的程度：point 數對事實數的比例，只引用一筆事實的 point 占全部 point 的比例。"""
    points = [len({s["id"] for s in i["lineage"].get("support", [])}) for i in d["insights"] if i["payload"]["kind"] == "point"]
    return {"points_per_fact": round(len(points) / len(d["facts"]), 3) if d["facts"] else None,
            "single_fact_points": round(points.count(1) / len(points), 3) if points else None}


def common(d: dict) -> dict:
    src = {u["id"]: (u["lineage"].get("locators") or [{}])[0].get("source") for u in d["facts"]}
    return {"files": {r["filename"]: {"status": r["status"], "pages": r.get("pages"), "facts": r.get("facts"), "codes": r.get("codes", {})}
                      for r in d["report"]},
            "facts": len(d["facts"]), "topics": len(d["relations"]), "grouped": sum(len(r["payload"]["members"]) for r in d["relations"]),
            "single_source_ratio": single_source(d["relations"], src) if d["relations"] else None,
            "insights": {k: sum(i["payload"]["kind"] == k for i in d["insights"]) for k in ("summary", "point", "conflict")}} | condensing(d)


def clustering(d: dict, gold_of) -> dict:
    """gold_of(事實) → 答案的主題或 None。BCubed 對全部事實算，沒有對上答案的事實各自一群。"""
    pred, gold = from_relations(d["relations"]), {}
    for f in d["facts"]:
        gold[f["id"]] = gold_of(f)
    return {"bcubed": bcubed({i: pred.get(i) for i in gold}, gold), "matched_facts": sum(g is not None for g in gold.values())}


def g3(d: dict, exp: dict) -> dict:
    gold = [(t["topic"], f["file"], t["tool"], f["value"]) for t in exp["topics"] for f in t["facts"]]

    def gold_of(f):
        hits = [g for g in gold if g[1] == d["file_of"](f) and about(f["payload"]["text"], g[2]) and has(f["payload"]["text"], g[3])]
        return hits[0][0] if hits else None
    found = sum(any(gold_of(f) == g[0] and d["file_of"](f) == g[1] and has(f["payload"]["text"], g[3]) for f in d["facts"]) for g in gold)
    return {"planted_facts": len(gold), "planted_found": found, **clustering(d, gold_of), "gold_topics": len(exp["topics"])}


def g7(d: dict, exp: dict) -> dict:
    tools = {t["topic"].split()[-1]: t["topic"] for t in exp["items"]}

    def gold_of(f):
        from kmp.reading import codes
        hit = [tools[c.upper()] for c in codes(f["payload"]["text"]) if c.upper() in tools]
        return hit[0] if hit else None
    return {"planted_facts": sum(len(t["facts"]) for t in exp["items"]), **clustering(d, gold_of), "gold_topics": len(exp["items"])}


def g1(d: dict, exp: dict) -> dict:
    from kmp import sheets
    tables = {}
    for n in d["nodes"]:
        if n["type"] == "core/node.table@0":
            sheet = (n["lineage"].get("locators") or [{}])[0].get("anchor", "").removeprefix("sheet:")
            tables[sheet] = sheets.cells(n["payload"])[1]
    text = "\n".join(u["payload"].get("text", "") for u in d["facts"] + d["pages"]) + json.dumps(
        [u["payload"].get("tables") for u in d["pages"]], ensure_ascii=False)
    scored = [c for c in exp["cells"] if c["scored"]]
    shown = lambda c: (tables.get(c["sheet"]) or [[]] * 999)[int(c["cell"][1:]) - 2][1:2] or [""]
    ok = [c for c in scored if (got := shown(c)[0]) == c["text"] or got.startswith(c["text"] + "（")]
    return {"scored_cells": len(scored), "extract_correct": len(ok), "wrong": [(c["sheet"], c["cell"], c["text"], shown(c)[0]) for c in scored if c not in ok],
            "in_units": sum(c["text"] in text for c in scored)}


def g2(d: dict, exp: dict) -> dict:
    out = {}
    for fname, spec in exp["files"].items():
        mine = [f for f in d["facts"] if d["file_of"](f) == fname]
        row = {}
        for code, v in exp["values"].items():
            cands = [f for f in mine if coded(f["payload"]["text"], code)]
            exact = [f for f in cands if has(f["payload"]["text"], v)]
            marked = lambda f: "chart_estimate" in f["payload"].get("derived", []) or "≈" in f["payload"]["text"] or "約" in f["payload"]["text"]
            row[code] = {"facts": len(cands), "exact": bool(exact), "estimate_marked": any(marked(f) for f in cands)}
        out[fname] = {"exact": sum(r["exact"] for r in row.values()), "with_code": sum(r["facts"] > 0 for r in row.values()),
                      "estimate_marked": sum(r["estimate_marked"] for r in row.values()), "of": len(exp["values"]),
                      "texts": [f["payload"]["text"][:80] for f in mine][:12]}
    return {"files_values": out}


def cited(d: dict, insight: dict) -> list[dict]:
    by_id = {f["id"]: f for f in d["facts"]}
    return [by_id[s["id"]] for s in insight["lineage"].get("support", []) if s["id"] in by_id]


def g4(d: dict, exp: dict) -> dict:
    conflicts = [i for i in d["insights"] if i["payload"]["kind"] == "conflict"]
    label = from_relations(d["relations"])
    hits, matched = {"same": 0, "cross": 0}, set()
    total = {"same": 0, "cross": 0}
    for c in exp["conflicts"]:
        total[c["batch"]] += 1
        tool, (a, b) = c["tool"], (v["value"] for v in c["values"])
        ok = {i["id"] for i in conflicts if (texts := [f["payload"]["text"] for f in cited(d, i) if about(f["payload"]["text"], tool)])
              and any(has(t, a) for t in texts) and any(has(t, b) for t in texts)}
        hits[c["batch"]] += bool(ok)
        matched |= ok
    pairs = []
    for p in exp["not_conflicts"]:
        fa = [f for f in d["facts"] if d["file_of"](f) == p["a"]]
        fb = [f for f in d["facts"] if d["file_of"](f) == p["b"]]
        both = lambda i: {d["file_of"](f) for f in cited(d, i)} >= {p["a"], p["b"]}
        pairs.append({"pair": f"{p['a']} / {p['b']}", "facts": [len(fa), len(fb)],
                      "same_topic": bool({label.get(f["id"]) for f in fa} & {label.get(f["id"]) for f in fb} - {None}),
                      "false_conflict": sum(both(i) for i in conflicts if i["id"] not in matched)})  # 種下的 conflict 可以同時引用這兩份檔
    return {"conflict_recall": {k: f"{hits[k]}/{total[k]}" for k in hits}, "conflicts_found": len(conflicts),
            "decoys_flagged": sum(any(all(any(about(f["payload"]["text"], c["tool"]) and has(f["payload"]["text"], v) for f in cited(d, i)) for v in c["values"])
                                      for i in conflicts) for c in exp.get("decoys", [])),
            "other_conflicts": [i["payload"]["statement"][:80] for i in conflicts if i["id"] not in matched], "same_content": pairs}


def g5(d: dict, exp: dict) -> dict:
    label = from_relations(d["relations"])
    out = []
    for c in exp["changed"]:
        old = [f for f in d["facts"] if d["file_of"](f) == c["old"] and has(f["payload"]["text"], c["from"])]
        new = [f for f in d["facts"] if d["file_of"](f) == c["new"] and has(f["payload"]["text"], c["to"])]
        conflict = [i for i in d["insights"] if i["payload"]["kind"] == "conflict"
                    and {c["old"], c["new"]} <= {d["file_of"](f) for f in cited(d, i)}]
        out.append({"pair": f"{c['old']} / {c['new']}", "facts": [len(old), len(new)],
                    "same_topic": bool({label.get(f["id"]) for f in old} & {label.get(f["id"]) for f in new} - {None}),
                    "conflict": len(conflict), "statements": [i["payload"]["statement"][:80] for i in conflict]})
    return {"versions": out}


def g6(d: dict, exp: dict) -> dict:
    rows = {r["filename"]: r for r in d["report"]}
    out = {}
    for name, want in exp["files"].items():
        r = rows.get(name)
        codes = set(r.get("codes", {})) | {n["code"] for n in r.get("notes", [])} if r else set()
        text = json.dumps(r, ensure_ascii=False) if r else ""
        out[name] = {"status": r and r["status"], "ok": bool(r) and r["status"] == want["status"]
                     and (want["code"] in codes or want["code"] in text) and (not want["detail"] or want["detail"] in text)}
    others = [r["filename"] for r in d["report"] if r["filename"] not in exp["files"]]
    return {"failures_correct": f"{sum(v['ok'] for v in out.values())}/{len(out)}", "files_detail": out, "unexpected_rows": others}


def grade(group_dir: str, project: str, rows: list[dict] | None = None) -> dict:
    exp = json.loads((Path(group_dir) / "expected.json").read_text(encoding="utf-8"))
    d = load(project, rows)
    out = {"project": project, "group": exp.get("group"), **common(d)}
    for key, fn in (("topics", g3), ("items", g7), ("cells", g1), ("values", g2), ("conflicts", g4), ("changed", g5), ("files", g6)):
        if isinstance(exp.get(key), (list, dict)) and not (key == "files" and exp.get("group") != 6):  # 第 7 組的 topics 是主題的個數
            out |= fn(d, exp)
    return out


if __name__ == "__main__":
    print(json.dumps(grade(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else os.environ.get("KMP_PROJECT", "pipeline-demo")),
                     ensure_ascii=False, indent=1, default=str))
