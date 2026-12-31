"""處理報告：每個來源的狀態、頁數、事實數、check 的數量與代碼、dead 的處理單位（design 9.2、8.3）。

只讀 storage 與 pipeline.plan()，自己不寫資料庫，不改 plan() 的回傳值。plan() 會讓處理成功的新版取代舊版 [D250]。報告自己的 check（source_unclaimed、near_duplicate_of）
在讀取時算出，不寫進 runs 表，所以 Dagster 的畫面看不到它們（design 9.2 的已知上限）。

來源的狀態：
- unclaimed：Extract 沒有現行輸出、沒有不是 ok 的執行，plan 中也沒有待處理或等待的 Extract。記 warning source_unclaimed。
- pending：plan 中這個來源還有待處理或等待的單位（例如 OCR 服務不在線）。
- failed：非選用的 plugin 在這個來源的執行不是 ok，或有 plugin 失敗而且 Extract 沒有任何現行輸出 [D295]。
- partial：選用的 plugin 執行不是 ok、有 dead 的單位，或有 error 級的 check。
- complete：其他。
沒有經過 Extract、由 project 層 plugin 直接讀的來源不是 unclaimed：狀態取自那些 plugin，另記 source_read_directly [D295]。
等待取代舊版的新版另有一列，附 warning supersede_waiting。被取代的舊版與已移除的來源不列（run.py sources 列得出來）[D254]。
Cluster 階段的 check 記在整個 project 的執行紀錄。target 是某個來源的 record、級別是 warning 或 error 時，列在那個來源的 notes，
依 plugin 與代碼合計筆數 [D258]。不改變來源的狀態、check 的數量與新版取代舊版的條件。說明取自 manifest 的 check_notes，不用 check 的 detail，
因為報告會發佈，而 detail 可能含原文。target 對不到現在有效的內容時不列（例如 target 是 cluster，或來源已移除），它們仍在執行紀錄（show.py）。
沒有上傳的檔（rejected_format、skipped_duplicate）由上傳的程式（samples/pipeline/run.py）加進報告。
沒有載入 plugin 時（例如單獨執行 show），不判斷 pending 與 dead，plugin 一律當成非選用。
"""
import json
from collections import Counter
from pathlib import Path

from kmp.contract import CLASSIFICATION_ORDER

from . import control, pipeline, storage

NEAR_DUPLICATE = 0.7  # Extract 文字的 5-gram Jaccard 門檻，沒有依據（design 8.3）
LEVELS = ("error", "warning", "info")
COMPOSER = "core.platform.report"  # 保留的 composer 名稱：artifact 的部件用它時，發佈時以 items() 產生內容（design 9.4）


def _shingles(text: str, k: int = 5) -> set[str]:
    t = "".join(text.split()).casefold()
    return {t[i:i + k] for i in range(len(t) - k + 1)}


def build(project: str) -> list[dict]:
    """每個 active 的來源一列，依上傳的順序。"""
    key = control.data_project(project)["key"]
    states = pipeline.plan(project) if pipeline._plugins else {}
    manifest = lambda name: pipeline._plugins[name][0] if name in pipeline._plugins else {}
    runs = [r for stage in pipeline.STAGES[1:] for r in storage.runs(key, stage)]
    rows, shingles, grouped = [], {}, {}  # grouped：（plugin, 級別, 代碼）→ Cluster 的 check 指到的 record
    for r in runs:
        for c in r["checks"] if r["stage"] == "cluster" else []:
            if c["level"] != "info":
                grouped.setdefault((r["plugin"], c["level"], c["code"]), set()).add(c["target"])
    srcs = {r["id"]: r for r in storage.records(key, "acquire")}
    for src in (r for r in srcs.values() if r["state"] == "active"):
        sid, name = src["id"], src["payload"]["filename"]
        mine = [r for r in runs if r["unit"] == sid]
        here = {p: s for (p, u), s in states.items() if u == sid}
        nodes = storage.records(key, "extract", sid)
        checks = [c | {"plugin": r["plugin"]} for r in mine for c in r["checks"]]
        bad = [r for r in mine if r["status"] != "ok"]
        dead = sorted(p for p, s in here.items() if s == "dead")
        units = storage.records(key, "densify", sid)
        notes = []
        if (not nodes and not any(r["stage"] == "extract" for r in bad)
                and not any(s in ("pending", "wait") and manifest(p).get("stage") == "extract" for p, s in here.items())):
            if direct := pipeline.direct_readers(key, sid):
                got = {p: states.get((p, f"p_{key}"), "wait") for p in direct}  # 不在 plan 中：前面的階段還沒做完
                bad = sorted(p for p, s in got.items() if s in ("failed", "dead"))
                codes = sorted({f"{r['plugin']} {c['code']}" for r in runs if r["plugin"] in direct for c in r["checks"] if c["level"] == "error"})
                status = "failed" if bad else "pending" if {"pending", "wait"} & set(got.values()) else "partial" if codes else "complete"
                notes.append({"level": "warning" if bad or codes else "info", "code": "source_read_directly", "detail": f"沒有經過 Extract。直接讀它的 plugin：{'、'.join(direct)}"
                              + (f"。{'失敗' if bad else '有 error'}：{'、'.join(codes or bad)}。這個 plugin 一次讀很多檔，問題可能在另一個檔" if bad or codes else "")})
            else:
                status = "unclaimed"
                notes.append({"level": "warning", "code": "source_unclaimed", "detail": f"沒有 plugin 處理副檔名 {Path(name).suffix.lower().lstrip('.') or '（無）'}"})
        elif {"pending", "wait"} & set(here.values()):
            status = "pending"
        elif any(not manifest(r["plugin"]).get("optional") for r in bad) or (bad and not nodes):  # 什麼都沒讀到時不是「部分完成」
            status = "failed"
        elif bad or dead or any(c["level"] == "error" for c in checks):
            status = "partial"
        else:
            status = "complete"
        if old := pipeline.waiting_for(srcs, sid):
            hard, soft = pipeline.obstacles(key, sid, states)
            todo = ("排除後重跑" if hard else f"看過這份報告後可以接受這一版：run.py accept {sid}（pipeline.accept）") + f"。不要這一版時移除它：run.py remove {sid}"
            notes.append({"level": "warning", "code": "supersede_waiting", "detail": f"還沒有取代 {'、'.join(o['id'] for o in old)}，舊版維持有效。"
                          f"原因：{'；'.join(hard + soft)}。{todo}"})
        ids = {r["id"] for r in nodes + units}
        for (plugin, level, code), targets in sorted(grouped.items()):
            if n := len(targets & ids):
                why = manifest(plugin).get("check_notes", {}).get(code, "分群時有這個問題，意義見 plugin 的說明")
                notes.append({"level": level, "code": code, "detail": f"這個檔有 {n} 筆內容：{why}（{plugin}）"})
        rows.append({"source": sid, "filename": name, "status": status,
                     "pages": len({loc["page"] for n in nodes for loc in n["lineage"].get("locators", []) if loc["source"] == sid}),
                     "facts": sum(r["type"] == "core/unit.fact@0" for r in units),
                     "checks": {lv: sum(c["level"] == lv for c in checks) for lv in LEVELS},
                     "codes": dict(Counter(c["code"] for c in checks)),
                     "errors": [f"{c['plugin']} {c['code']}：{c.get('detail', '')}" for c in checks if c["level"] == "error"],
                     "dead": dead, "notes": notes})
        shingles[sid] = _shingles("\n".join(n["payload"]["text"] for n in nodes if isinstance(n["payload"].get("text"), str)))
    # ponytail: 兩兩比對全部的 5-gram 集合，來源數的平方。來源上千份時改用 MinHash 加 LSH。
    for i, row in enumerate(rows):
        a = shingles[row["source"]]
        score = lambda other: len(a & shingles[other["source"]]) / len(a | shingles[other["source"]]) if a else 0.0
        if (best := max(rows[:i], key=score, default=None)) and (j := score(best)) >= NEAR_DUPLICATE:
            row["notes"].append({"level": "info", "code": "near_duplicate_of", "detail": f"{best['source']}（{best['filename']}）相似度 {j:.3f}"})
    return rows


def items(project: str, key: str) -> list[dict]:
    """artifact 的報告部件：processing-report.md 與 processing-report.json 兩個 core/file@0（design 9.4）。

    error 只留 plugin 與代碼，不留 detail：detail 可能是例外訊息的原文。只列有效的來源，不列等待取代舊版的新版 [D250]。
    classification 是有效來源中最高的一級，沒有來源時用最高的一級。locators 列出全部有效的來源。lineage_ids 只有自己：來源上千份時不超過 formats 的上限。
    """
    rows, out = build(project), pipeline.inactive(key)
    sources = [r for r in storage.records(key, "acquire") if r["id"] not in out]
    rows = [r | {"errors": [e.partition("：")[0] for e in r["errors"]]} for r in rows if r["source"] not in out]
    classification = min((r["acl"]["classification"] for r in sources), key=CLASSIFICATION_ORDER.index, default=CLASSIFICATION_ORDER[0])
    locators = [{"source": r["id"]} for r in sources]
    files = {"processing-report.md": ("text/markdown", f"# 處理報告\n\n```text\n{text(rows)}\n```\n"),
             "processing-report.json": ("application/json", json.dumps(rows, ensure_ascii=False, indent=2))}
    return [{"rid": path, "type": "core/file@0", "payload": {"path": path, "media_type": media_type, "text": body},
             "classification": classification, "source_project": project, "review": "auto-passed", "state": "active",
             "locators": locators, "lineage": {"records": [], "sources": [{"source": s["source"], "locator": {}} for s in locators]},
             "lineage_ids": [path]} for path, (media_type, body) in files.items()]


def text(rows: list[dict]) -> str:
    """給人看的報告。rows 是 build() 的結果，可以另加只有 filename、status、notes 的列（沒有上傳的檔）。"""
    counts = Counter(r["status"] for r in rows)
    lines = [f"處理報告：{len(rows)} 個檔，" + "、".join(f"{s} {n}" for s, n in counts.items())]
    for r in rows:
        line = f"  [{r['status']}] {r['filename']}" + (f"  {r['source']}" if "source" in r else "")
        if "checks" in r:
            c = r["checks"]
            line += f"  頁 {r['pages']}、事實 {r['facts']}、check error {c['error']} / warning {c['warning']} / info {c['info']}"
        lines.append(line)
        lines += [f"      {n['level']} {n['code']}：{n['detail']}" for n in r.get("notes", [])]
        lines += [f"      error {e}" for e in r.get("errors", [])]
        lines += [f"      dead：{'、'.join(r['dead'])}"] if r.get("dead") else []
    return "\n".join(lines)
