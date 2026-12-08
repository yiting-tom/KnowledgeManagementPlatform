"""以實際系統只跑 Extract，統計 sample-02、sample-03 每張圖片描述裡的數值與代碼有沒有圖上的依據 [D150]。

  source ~/.config/kmp/gateway.env && export KMP_OCR_URL=… && uv run python -m tests.conformance.figure_numbers [標籤]
  uv run python -m tests.conformance.figure_numbers --offline out/figure-numbers-<標籤>.json   # 不重跑，用現在的核對重算

每張圖片的描述、OCR 文字、類型與 figure_number_unsupported 的內容寫到 out/figure-numbers-<標籤>.json，
被標示的清單由人對照 samples/gen_sample02.py、gen_sample03.py 裡圖片的已知內容判斷真錯或誤擋。
不經 Densify、Compose、檢索與問答。直接讀資料管理端的儲存，僅供開發時驗證。
"""
import json
import sys
import uuid

from kmp_platform import control, driver, pipeline, storage

from ..acceptance.helpers import REPO, SAMPLES

SAMPLES_USED = ["sample-02.pptx", "sample-03.pptx"]


def extract(label: str) -> list[dict]:
    system, rows = driver.make(), []
    for sample in SAMPLES_USED:
        name = f"dp-fignum-{label}-{uuid.uuid4().hex[:8]}"
        system.create_data_project(name, catalog_listed=False)
        system.upload(name, SAMPLES / sample, classification="C", owner="conformance")
        while todo := [k for k, st in pipeline.plan(name).items() if st == "pending" and pipeline._plugins[k[0]][0]["stage"] == "extract"]:
            for plugin, unit in todo:
                pipeline.run_unit(name, plugin, unit)
        key = control.data_project(name)["key"]
        nodes = storage.records(key, "extract")
        kind = lambda n: n["type"].split("@")[0].split(".")[-1]
        ocr = {n["payload"]["target"]: n["payload"]["text"] for n in nodes if kind(n) == "ocr"}
        checks = {c["target"]: c.get("detail", "") for r in storage.runs(key, "extract") for c in r["checks"] if c["code"] == "figure_number_unsupported"}
        print(f"== {sample}（{name}）")
        for n in nodes:
            if kind(n) == "figure" and n["payload"].get("figure_type") != "page":
                t = n["payload"]["target"]
                rows.append({"sample": sample, "page": n["lineage"]["locators"][0]["page"], "figure_type": n["payload"].get("figure_type"),
                             "text": n["payload"]["text"], "ocr": ocr.get(t, ""), "unsupported": n["payload"].get("unsupported", []),
                             "warning": checks.get(t)})
    return rows


def main(*args) -> int:
    _, module = pipeline.load_package(REPO / "plugins" / "extract_figure")
    if args[:1] == ("--offline",):
        path = REPO / args[1]
        rows = json.loads(path.read_text(encoding="utf-8"))
    else:
        rows = extract(args[0] if args else "new")
        path = REPO / "out" / f"figure-numbers-{args[0] if args else 'new'}.json"
    total = flagged = 0
    for r in rows:
        values = module.numbers(r["text"])
        miss = module.unsupported_numbers(r["text"], r["ocr"])
        total, flagged = total + len(values), flagged + len(miss)
        print(f"{r['sample']} 第 {r['page']} 頁 {r['figure_type']}：數值與代碼 {len(values)}，無依據 {len(miss)} {miss}"
              + (f"；payload {r['unsupported']}" if r["unsupported"] else ""))
    print(f"合計：圖片 {len(rows)} 張，數值與代碼 {total}，有依據 {total - flagged}（{(total - flagged) / max(total, 1):.1%}），"
          f"被標示 {flagged}；有 warning 的圖片 {sum(bool(r['warning']) for r in rows)}")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
