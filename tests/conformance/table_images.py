"""以實際系統只跑 Extract，逐格核對 sample-02、sample-03 裡每張貼圖表格的還原結果 [D143]。

  source ~/.config/kmp/gateway.env && export KMP_OCR_URL=… && uv run python -m tests.conformance.table_images          # 辨識引擎
  …                                                                         uv run python -m tests.conformance.table_images old      # 改動前：VLM 轉表格

old 改用 git HEAD 的 core.extract.figure（0.4.0，由視覺 model 轉表格），並移除 core.extract.table_image。
不經 Densify、Compose、檢索與問答。直接讀資料管理端的儲存，僅供開發時驗證。
"""
import base64
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import time
import uuid

from kmp_platform import control, driver, gateway, pipeline, storage

from ..acceptance.helpers import REPO, SAMPLES

# 答案：產生器裡寫進截圖的內容（第 0 列是表頭）與被標色的格。
TRUTH = [
    ("sample-02.pptx", 2, "FDC Dashboard 網頁截圖裡的表（gen_sample02.py 的 img_web；OOC 列的淡紅底近乎無彩，不算標色）",
     [["Time", "Lot / Wafer", "SVID", "Value", "USL", "Status", "ALM"],
      ["14:20", "LT-24107 / #05", "CH_PRESS", "78 mTorr", "85", "OK", ""], ["14:26", "LT-24107 / #06", "CH_PRESS", "84 mTorr", "85", "OK", ""],
      ["14:32", "LT-24107 / #07", "CH_PRESS", "92 mTorr", "85", "OOC", "ALM-2031"], ["14:35", "LT-24107 / #07", "TV_POS", "78 %", "70", "OOC", "ALM-2032"],
      ["14:38", "LT-24107 / #07", "CH_PRESS", "88 mTorr", "85", "OOC", "ALM-2031"], ["14:44", "— (idle)", "CH_PRESS", "71 mTorr", "85", "OK", ""],
      ["14:50", "— (idle)", "CH_PRESS", "64 mTorr", "85", "OK", ""]], set()),
    ("sample-03.pptx", 9, "表格的截圖（gen_sample03.py 的 shot）",
     [["Lot IMGTBL-45", "Defect", "Result"], ["A1001", "12", "OK"], ["A1002", "87", "NG"], ["A1003", "9", "OK"]], {(2, 2)}),
    ("sample-02.pptx", 5, "recipe_PLY-ET-03_v7.xlsx（gen_sample02.py 的 img_excel，hi_row=1）",
     [["Step", "Press (mTorr)", "TCP RF (W)", "Bias RF (W)", "Cl2 / HBr / O2 (sccm)", "Time (s)"],
      ["BT", "20", "400", "80", "50 / 0 / 0", "10"], ["ME", "65", "800", "120", "80 / 120 / 4", "EPD"], ["OE", "80", "600", "60", "0 / 150 / 6", "40"]],
     {(2, c) for c in range(6)}),
    ("sample-02.pptx", 6, "leak_check_log.xlsx（gen_sample02.py 的 img_excel，hi_row=0）",
     [["Date", "Tool", "O-ring age (mo)", "Leak rate", "Result"], ["10/09", "EX-07", "5.5", "8.2", "NG"], ["10/09 (post-PM)", "EX-07", "0", "1.2", "OK"],
      ["10/12", "EX-05", "3.0", "1.4", "OK"], ["10/12", "EX-06", "4.5", "2.9", "OK"], ["11/06", "EX-07", "1.0", "1.3", "OK"]],
     {(1, c) for c in range(5)}),
]
squash = lambda text: re.sub(r"\s+", "", str(text))


def score(truth: list[list[str]], fills: set, p: dict) -> dict:
    """答案的每一格對到表格的哪一格：截圖上多出的列號欄、欄名列以位移吸收，取對上最多格的位移。"""
    grid = {(r + dr, c + dc): d for d in p["cells"] for r in range(d.get("rowspan", 1)) for c in range(d.get("colspan", 1))
            for dr, dc in [(d["row"], d["col"])]}
    text = lambda r, c: grid[r, c]["text"] if (r, c) in grid else ""  # 空白格引擎不輸出
    hits = lambda o: {(r, c) for r, row in enumerate(truth) for c, v in enumerate(row) if squash(text(r + o[0], c + o[1])) == squash(v)}
    o = max(((dr, dc) for dr in range(p["rows"]) for dc in range(p["cols"])), key=lambda o: len(hits(o)))
    filled = {(d["row"] - o[0], d["col"] - o[1]): d["fill"]["name"] for d in p["cells"] if "fill" in d}
    wrong = [f"({r},{c}) 應為 {v!r}，實際 {text(r + o[0], c + o[1])!r}" for r, row in enumerate(truth) for c, v in enumerate(row) if (r, c) not in hits(o)]
    return {"size": f"{p['rows']}x{p['cols']}", "header_rows": p["header_rows"], "offset": o, "correct": len(hits(o)), "total": sum(map(len, truth)),
            "merged": sum(d.get("rowspan", 1) > 1 or d.get("colspan", 1) > 1 for d in p["cells"]),
            "fills_ok": set(filled) == fills, "fills": filled, "wrong": wrong}


def main(mode: str = "new") -> int:
    system, seconds = driver.make(), {}
    if mode == "old":
        tmp = tempfile.mkdtemp()
        subprocess.run(f"git -C {REPO} archive HEAD plugins/extract_figure | tar x -C {tmp}", shell=True, check=True)
        pipeline._plugins.pop("core.extract.table_image", None)
        pipeline.install_plugin(f"{tmp}/plugins/extract_figure")

    def timed(fn, key):  # 每張圖片的辨識（或 VLM 轉表格）耗時，以影像內容的雜湊對到圖片的 asset
        def wrapper(*args, **kwargs):
            t = time.time()
            result = fn(*args, **kwargs)
            if (k := key(*args, **kwargs)) is not None:
                seconds[k] = seconds.get(k, 0) + time.time() - t
            return result
        return wrapper
    gateway.table = timed(gateway.table, lambda project, engine, image, *a, **k: hashlib.sha256(image).hexdigest())
    image_of = lambda messages: base64.b64decode(messages[0]["content"][1]["image_url"]["url"].split(",", 1)[1])
    gateway.call = timed(gateway.call, lambda project, model, messages, **k: hashlib.sha256(image_of(messages)).hexdigest()
                         if k.get("response_format", {}).get("json_schema", {}).get("name") == "table" else None)

    report, problems = [], 0
    for sample in dict.fromkeys(t[0] for t in TRUTH):
        name = f"dp-tbl-{mode}-{uuid.uuid4().hex[:8]}"
        system.create_data_project(name, catalog_listed=False)
        system.upload(name, SAMPLES / sample, classification="C", owner="conformance")
        while todo := [k for k, st in pipeline.plan(name).items() if st == "pending" and pipeline._plugins[k[0]][0]["stage"] == "extract"]:
            for plugin, unit in todo:
                pipeline.run_unit(name, plugin, unit)
        key = control.data_project(name)["key"]
        nodes = storage.records(key, "extract")
        by_id = {n["id"]: n for n in nodes}
        page = lambda n: n["lineage"]["locators"][0]["page"]
        kind = lambda n: n["type"].split("@")[0].split(".")[-1]
        shots = [n for n in nodes if kind(n) == "table" and n["payload"]["origin"] != "native"]
        types = {n["payload"]["target"]: n["payload"]["figure_type"] for n in nodes if kind(n) == "figure_type"}
        checks = [c for r in storage.runs(key, "extract") for c in r["checks"] if c["code"].startswith("table_")]
        print(f"== {sample}（{name}）：貼圖表格 {len(shots)} 張；表格相關檢查 {[(c['code'], page(by_id[c['target']]) if c['target'] in by_id else c['target']) for c in checks]}")
        print("   被分類為 table 的圖片在第 " + "、".join(str(page(by_id[p])) for p, t in types.items() if t == "table" and p in by_id) + " 頁")
        for _, slide, title, truth, fills in [t for t in TRUTH if t[0] == sample]:
            here = [n for n in shots if page(n) == slide]
            if not here:
                problems += 1
                pics = [n for n in nodes if kind(n) == "picture" and page(n) == slide]
                print(f"   第 {slide} 頁 {title}：沒有表格；該頁圖片的類型 {[types.get(p['id']) for p in pics]}")
                continue
            for n in here:
                s = score(truth, fills, n["payload"])
                pic = by_id[n["lineage"]["support"][0]["id"]]
                sec = seconds.get(pic["payload"]["asset"].removeprefix("assets/"))
                problems += s["correct"] < s["total"] or not s["fills_ok"]
                print(f"   第 {slide} 頁 {title}：origin {n['payload']['origin']}，{s['size']}（表頭 {s['header_rows']} 列，位移 {s['offset']}），"
                      f"正確 {s['correct']}/{s['total']} 格，合併格 {s['merged']}，底色{'相符' if s['fills_ok'] else '不符'} {s['fills']}，"
                      f"耗時 {'—' if sec is None else f'{sec:.1f}s'}")
                print("".join(f"      {w}\n" for w in s["wrong"]), end="")
                report.append({"sample": sample, "slide": slide, "mode": mode, "seconds": sec, **{k: v for k, v in s.items() if k != "fills"}})
        others = [page(n) for n in shots if page(n) not in [t[1] for t in TRUTH if t[0] == sample]]
        if others:
            print(f"   答案以外的頁也有貼圖表格：第 {others} 頁")
    (REPO / "out").mkdir(exist_ok=True)
    (REPO / "out" / f"table-images-{mode}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:2]))
