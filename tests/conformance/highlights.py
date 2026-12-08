"""以實際系統只跑 Extract，逐筆核對 core.extract.highlight 的裁決與樣本產生器裡的已知答案 [D145]。

  source ~/.config/kmp/gateway.env && export KMP_OCR_URL=… && uv run python -m tests.conformance.highlights

每一組標示列出對象、signal、裁決（legend / context / decorative / unknown / 未通過核對）、meaning、evidence；
對照答案算出正確、漏掉、多出的筆數與各種裁決的比例，寫到 out/highlights.json。
不經 Densify、Compose、檢索與問答。直接讀資料管理端的儲存，僅供開發時驗證。
"""
import json
import re
import sys
import time
import uuid

from kmp.reading import flat
from kmp_platform import control, driver, gateway, storage, pipeline

from ..acceptance.helpers import REPO, SAMPLES

# 答案。basis 為 none：不應產出（裝飾或看不出來）。meaning：意義應含其中一個字。cells：（列, 欄）。
# sample-03 的答案寫在 gen_sample03.py（expected.json 的 highlights）；sample-02 的寫在 gen_sample02.py 第 9 頁：
# 依數值上色（> 5 淡紅、2.5–5 琥珀、< 2.5 淡綠），圖例「■ > 5（NG）　■ 2.5–5（watch）　■ < 2.5（OK）」。
LEAK = {"EX-05": (1.3, 1.4, 1.4, 1.5, 1.5), "EX-06": (2.6, 2.9, 3.1, 3.3, 3.4), "EX-07": (8.2, 1.2, 1.2, 1.3, 1.3), "EX-08": (1.0, 1.0, 1.1, 1.1, 1.1)}
cells_where = lambda ok: [[r, c] for r, vs in enumerate(LEAK.values(), 2) for c, v in enumerate(vs, 1) if ok(v)]
TRUTH = {"sample-02.pptx": [
    {"slide": 9, "target": "table", "signal": "紅色底色", "cells": cells_where(lambda v: v > 5), "basis": "legend", "evidence": "> 5（NG）", "meaning": ["NG", "5"]},
    {"slide": 9, "target": "table", "signal": "黃色底色", "cells": cells_where(lambda v: 2.5 <= v <= 5), "basis": "legend", "evidence": "2.5–5（watch）",
     "meaning": ["watch", "2.5"]},
    {"slide": 9, "target": "table", "signal": "綠色底色", "cells": cells_where(lambda v: v < 2.5), "basis": "legend", "evidence": "< 2.5（OK）", "meaning": ["OK", "2.5"]}],
    "sample-03.pptx": json.loads((SAMPLES / "sample-03.expected.json").read_text(encoding="utf-8"))["highlights"]}
GROUP = re.compile(r"^(g\d+) (表格|文字|圖片或圖表)(?: (e\d+))?(.*)：([^：]+)$")


def verdicts(calls: list[tuple[str, str]], page_of) -> list[dict]:
    """gateway 上的每一次裁決呼叫 -> 每一組的最後回答。重問的提示詞是原提示詞加上問題，回答覆蓋前一次。"""
    out = {}
    for prompt, answer in calls:
        retry = "\n\n上一次的輸出有以下問題" in prompt
        head = prompt.split("\n\n上一次的輸出有以下問題")[0]
        listing = head.split("標示：\n")[1].split("\n\n")[0].splitlines()
        elements = dict(re.findall(r"^(e\d+) \[[^\]]+\] (.*)$", head.split("頁面的內容：\n")[1].split("\n\n標示：")[0], re.M))
        page = page_of([t for t in elements.values()])
        try:
            got = {g["id"]: g for g in json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", answer.strip()))["groups"]}
        except (ValueError, KeyError, TypeError):
            got = {}
        for line in listing:
            m = GROUP.match(line)
            if not m:
                continue
            gid, what, code, desc, signal = m.groups()
            key = (page, what, code, signal)
            old = (out.get(key) or {}).get("answer") or {}
            # 重問時 plugin 只採用上一次沒通過的組；decorative、unknown 不會沒通過
            if not retry or (gid in got and old.get("basis") not in ("decorative", "unknown")):
                out[key] = {"slide": page, "target": {"表格": "table", "文字": "text"}.get(what, "other"), "code": code, "signal": signal,
                            "listed": desc.strip(), **(out.get(key, {}) if retry else {}), "answer": got.get(gid)}
    return list(out.values())


def main() -> int:
    system, calls, report, totals = driver.make(), {}, [], {}
    real = gateway.call

    def call(project, model, messages, **options):
        result = real(project, model, messages, **options)
        if options.get("response_format", {}).get("json_schema", {}).get("name") == "highlights":
            calls.setdefault(project, []).append((messages[0]["content"][0]["text"], result[0]))
        return result
    gateway.call = call
    started = time.strftime("%Y-%m-%d %H:%M:%S")

    for sample, truth in TRUTH.items():
        name = f"dp-hl-{uuid.uuid4().hex[:8]}"
        system.create_data_project(name, catalog_listed=False)
        system.upload(name, SAMPLES / sample, classification="C", owner="conformance")
        while todo := [k for k, st in pipeline.plan(name).items() if st == "pending" and pipeline._plugins[k[0]][0]["stage"] == "extract"]:
            for plugin, unit in todo:
                pipeline.run_unit(name, plugin, unit)
        key = control.data_project(name)["key"]
        nodes = storage.records(key, "extract")
        page = lambda n: n["lineage"]["locators"][0]["page"]
        texts = {}
        for n in nodes:
            if n["payload"].get("text") and n["type"] in ("core/node.text@0", "core/node.table@0"):
                texts.setdefault(page(n), set()).add(" ".join(n["payload"]["text"].split()))
        # ponytail: 提示詞裡沒有頁碼，以列出的文字對回頁；兩頁文字完全相同時會對錯，合成樣本沒有這種頁
        page_of = lambda listed: next((p for p, ts in sorted(texts.items()) if all(" ".join(t.split()) in ts or any(" ".join(t.split()) in x for x in ts)
                                                                                 for t in listed)), None)
        groups = verdicts(calls.get(name, []), page_of)
        made = [n for n in nodes if n["version"]["producer"]["plugin"] == "core.extract.highlight"]
        checks = [c for r in storage.runs(key, "extract") if r["plugin"] == "core.extract.highlight" for c in r["checks"]]
        by_id = {n["id"]: n for n in nodes}
        kind_of = lambda i: {"table": "table", "text": "text"}.get(by_id[i]["type"].split(".")[-1].split("@")[0], "other") if i in by_id else "other"
        for g in groups:  # 產出的 record（核對通過的）蓋過 model 的回答
            rec = next((r for r in made if page(r) == g["slide"] and r["payload"]["signal"] == g["signal"]
                        and kind_of(r["payload"]["members"][0]) == g["target"]), None)
            g["record"] = rec["payload"] if rec else None
            if rec:
                made.remove(rec)
            a = g["answer"] or {}
            g["verdict"] = rec["payload"]["basis"] if rec else a.get("basis") if a.get("basis") in ("decorative", "unknown") else "unresolved" if a else "no_answer"
        result = {"correct": 0, "missed": 0, "extra": 0, "wrong_meaning": 0, "basis_differs": 0}
        rows = []
        for t in truth:
            g = next((g for g in groups if g["slide"] == t["slide"] and g["signal"] == t["signal"] and g["target"] == t["target"]), None)
            p = g and g["record"]
            if t["basis"] == "none":
                status = "missed_group" if g is None else "extra" if p else "correct"
            elif not p:
                status = "missed"
            elif not any(k.lower() in p["meaning"].lower() for k in t["meaning"]) or ("cells" in t and sorted(map(list, (
                    (c["row"], c["col"]) for c in p.get("cells", [])))) != sorted(t["cells"])):
                status = "wrong_meaning"
            else:
                status = "correct"
                if p["basis"] != t["basis"] or (t["basis"] == "legend" and flat(t["evidence"]) not in flat(p.get("evidence", ""))):
                    result["basis_differs"] += 1
            result["missed" if status in ("missed", "missed_group") else status] += 1
            rows.append({"truth": t, "status": status, "group": g})
        known = {id(r["group"]) for r in rows if r["group"]}
        others = [g for g in groups if id(g) not in known]
        result["unlisted"] = len(others)
        result["unlisted_with_record"] = sum(1 for g in others if g["record"])
        ratio = {}
        for g in groups:
            ratio[g["verdict"]] = ratio.get(g["verdict"], 0) + 1
        print(f"== {sample}（{name}）：{len(groups)} 組標示，{len(calls.get(name, []))} 次呼叫；裁決 {ratio}；檢查 {[(c['level'], c['code']) for c in checks]}")
        for r in rows:
            g = r["group"] or {}
            print(f"   [{r['status']}] 第 {r['truth']['slide']} 頁 {r['truth']['signal']}（答案 {r['truth']['basis']}）→ "
                  f"{g.get('verdict', '找不到這組')} {json.dumps(g.get('record') and {k: g['record'].get(k) for k in ('meaning', 'basis', 'evidence', 'cells', 'target_text')}, ensure_ascii=False)}")
        for g in others:
            print(f"   [答案以外] 第 {g['slide']} 頁 {g['target']} {g['listed'][:60]}：{g['signal']} → {g['verdict']} "
                  f"{json.dumps(g['record'] and {k: g['record'].get(k) for k in ('meaning', 'basis', 'evidence')}, ensure_ascii=False)}")
        print(f"   {result}")
        totals = {k: totals.get(k, 0) + v for k, v in result.items()}
        report.append({"sample": sample, "project": name, "ratio": ratio, "result": result, "checks": checks,
                       "groups": [{k: g[k] for k in ("slide", "target", "listed", "signal", "verdict", "answer", "record")} for g in groups],
                       "truth": [{"status": r["status"], **r["truth"]} for r in rows]})
    (REPO / "out").mkdir(exist_ok=True)
    (REPO / "out" / "highlights.json").write_text(json.dumps({"started": started, "totals": totals, "samples": report}, ensure_ascii=False, indent=1),
                                                  encoding="utf-8")
    print(f"合計 {totals}")
    return 1 if totals.get("missed") or totals.get("extra") or totals.get("wrong_meaning") else 0


if __name__ == "__main__":
    sys.exit(main())
