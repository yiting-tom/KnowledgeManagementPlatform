"""以實際系統只跑 Extract，逐項核對 PDF 樣本的解析結果與 samples/sample-pdf-01.expected.json [D153]。

  source ~/.config/kmp/gateway.env && export KMP_OCR_URL=… && uv run python -m tests.conformance.pdf

同一個 project 上傳 sample-pdf-01.pdf、它的掃描版與 sample-01.pptx：PDF 只由 core.extract.pdf 解析，pptx 只由 render 與 pptx 解析。
核對文字（與原文相同的段數、角色）、閱讀順序、頁首頁尾、圖片、表格逐格（跨頁的兩筆接起來比）、底色、陷阱，以及 Extract 的合格檢查。
不經 Densify 之後的階段。直接讀資料管理端的儲存，僅供開發時驗證。結果寫到 out/pdf-conformance.json。
"""
import difflib
import json
import sys
import time
import unicodedata
import uuid

from kmp_platform import control, driver, gateway, pipeline, storage

from ..acceptance.helpers import REPO, SAMPLES
from .extract import violations

E = json.loads((SAMPLES / "sample-pdf-01.expected.json").read_text(encoding="utf-8"))
ROLE_OK = {"title": {"title", "heading"}}
sq = lambda s: "".join(unicodedata.normalize("NFKC", s or "").split())
page = lambda n: n["lineage"]["locators"][0]["page"]
kind = lambda n: n["type"].split("@")[0].split(".")[-1]


def score(nodes: list[dict]) -> dict:
    texts = [n for n in nodes if kind(n) == "text"]
    exact, sims, roles, order = 0, [], 0, []
    for t in E["texts"]:
        here = [n for n in texts if page(n) == t["page"]]
        if not here:
            sims.append(0)
            continue
        n = max(here, key=lambda n: difflib.SequenceMatcher(None, sq(t["text"]), sq(n["payload"]["text"])).ratio())
        r = difflib.SequenceMatcher(None, sq(t["text"]), sq(n["payload"]["text"])).ratio()
        sims.append(r)
        exact += r == 1.0
        roles += n["payload"]["role"] in ROLE_OK.get(t["role"], {t["role"]}) and n["payload"].get("level", 1) == t.get("level", 1)
        order.append((page(n), n["lineage"]["locators"][0]["order"]))
    everything = sq(" ".join(n["payload"].get("text", "") for n in nodes if kind(n) in ("text", "table")))
    out = {"texts_exact": f"{exact}/{len(E['texts'])}", "mean_similarity": round(sum(sims) / len(sims), 4), "roles_ok": f"{roles}/{len(E['texts'])}",
           "order_inversions": sum(b < a for a, b in zip(order, order[1:])),
           "header_pages": sorted({page(n) for n in texts if n["payload"]["role"] == "header"}),
           "footer_pages": sorted({page(n) for n in texts if n["payload"]["role"] == "footer"}),
           "pictures": {p["page"]: sum(kind(n) == "picture" and page(n) == p["page"] for n in nodes) for p in E["pictures"]},
           "traps_visible": all(sq(t["text"])[:14] in everything for t in E["traps"]["visible"]),
           "traps_leaked": [t["text"][:16] for t in E["traps"]["invisible"] if sq(t["text"])[:14] in everything]}
    for exp in E["tables"]:
        known = {sq(c["text"]) for c in exp["cells"]}
        pieces = sorted((n for n in nodes if kind(n) == "table" and page(n) in exp["pages"]
                         and sum(sq(c["text"]) in known for c in n["payload"]["cells"]) > len(n["payload"]["cells"]) / 2), key=page)
        grid, base = {}, 0
        for k, n in enumerate(pieces):
            p, head = n["payload"], exp["header_rows"] if k else 0  # 後面幾頁重複的表頭跳過
            for c in p["cells"]:
                if c["row"] >= head:
                    grid[(base + c["row"] - head, c["col"])] = c
            base += p["rows"] - head
        got = lambda c: grid.get((c["row"], c["col"]))
        fills = {f"{c['row']},{c['col']}": c["fill"]["name"] for c in grid.values() if "fill" in c}
        out[exp["name"]] = {"pieces": [f"{n['payload']['rows']}x{n['payload']['cols']}（表頭 {n['payload']['header_rows']}）" for n in pieces],
                            "origin": sorted({n["payload"]["origin"] for n in pieces}), "rows": base,
                            "cells_ok": f"{sum(bool(got(c)) and sq(got(c)['text']) == sq(c['text']) for c in exp['cells'])}/{len(exp['cells'])}",
                            "spans_ok": f"{sum(bool(got(c)) and (got(c).get('rowspan', 1), got(c).get('colspan', 1)) == (c.get('rowspan', 1), c.get('colspan', 1)) for c in exp['cells'])}/{len(exp['cells'])}",
                            "fills_ok": fills == exp.get("fills", {}), "fills": fills}
    return out


def main() -> int:
    system, seconds = driver.make(), []
    document = gateway.document

    def timed(*args, **kwargs):
        t = time.time()
        result = document(*args, **kwargs)
        seconds.append(round(time.time() - t, 2))
        return result
    gateway.document = timed
    name = f"dp-pdf-{uuid.uuid4().hex[:8]}"
    system.create_data_project(name, catalog_listed=False)
    ids = {f: system.upload(name, SAMPLES / f, classification="C", owner="conformance") for f in (E["file"], E["scan"], "sample-01.pptx")}
    t0 = time.time()
    while todo := [k for k, st in pipeline.plan(name).items() if st == "pending" and pipeline._plugins[k[0]][0]["stage"] == "extract"]:
        for plugin, unit in todo:
            pipeline.run_unit(name, plugin, unit)
    key = control.data_project(name)["key"]
    nodes, runs = storage.records(key, "extract"), storage.runs(key, "extract")
    ran = {(r["plugin"], r["unit"]): r["status"] for r in runs}
    report, problems = {"project": name, "extract_seconds": round(time.time() - t0, 1), "document_call_seconds": seconds}, []
    for f, sid in ids.items():
        mine = [n for n in nodes if n["id"].startswith(sid)]
        statuses = {p: st for (p, u), st in ran.items() if u == sid}
        report[f] = {"runs": statuses, "records": {t: sum(n["type"] == t for n in mine) for t in sorted({n["type"] for n in mine})},
                     "checks": sorted({(c["level"], c["code"], c.get("detail", "")[:40]) for r in runs if r["unit"] == sid for c in r["checks"]})}
        problems += [f"{f}：{p} {st}" for p, st in statuses.items() if st != "ok"]
        wrong = {"core.extract.render", "core.extract.pptx"} if f.endswith(".pdf") else {"core.extract.pdf"}
        problems += [f"{f}：不該由 {p} 處理" for p in statuses if p in wrong]
        if f.endswith(".pdf"):
            report[f]["score"] = score(mine)
        problems += [f"{f}：{v}" for v in violations(mine, lambda asset: storage.get_blob(key, asset))]
    (REPO / "out").mkdir(exist_ok=True)
    (REPO / "out" / "pdf-conformance.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1, default=str))
    print("\n".join(problems) if problems else "合格：沒有失敗的執行、沒有交錯處理的格式、沒有違反合格檢查")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
