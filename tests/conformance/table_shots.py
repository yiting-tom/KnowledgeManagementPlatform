"""表格辨识的範圍：把 samples/table-shots/ 的合成截圖直接送到 OCR 服務的 /table，逐格比對答案 [D149]。

  uv run python -m tests.conformance.table_shots [服務位址]      # 預設 $KMP_OCR_URL

只測服務，不經平台與 plugin。每張答案的表對到範圍重疊最多的那張辨識結果，報告列欄數、多出的列欄、正確格數、
範圍的上下緣與答案的差，以及沒有對到任何答案的多餘表格。結果寫到 out/table-shots.json。
"""
import json
import os
import sys
import time
import urllib.request

from ..acceptance.helpers import REPO, SAMPLES
from .table_images import score

SHOTS = SAMPLES / "table-shots"


def overlap(a, b) -> float:
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    return max(w, 0) * max(h, 0)


def main(url: str = "") -> int:
    url = (url or os.environ["KMP_OCR_URL"]).rstrip("/")
    report, total = [], {"correct": 0, "cells": 0, "extra_rows": 0, "extra_cols": 0, "extra_tables": 0}
    for answer in sorted(SHOTS.glob("*.json")):
        a = json.loads(answer.read_text(encoding="utf-8"))
        t = time.time()
        req = urllib.request.Request(url + "/table", data=(SHOTS / a["file"]).read_bytes(), headers={"Content-Type": "image/png"})
        with urllib.request.urlopen(req, timeout=600) as resp:
            found = json.load(resp)["tables"]
        sec, used = time.time() - t, set()
        print(f"== {a['file']}（{a['note']}）：{len(found)} 張表，{sec:.1f}s")
        for truth in a["tables"]:
            i = max(range(len(found)), key=lambda i: overlap(truth["bbox"], found[i]["bbox"]), default=None)
            rows, cols = len(truth["rows"]), len(truth["rows"][0])
            if i is None or overlap(truth["bbox"], found[i]["bbox"]) == 0:
                print(f"   {rows}x{cols} 的表：沒有辨識到")
                total["cells"] += rows * cols
                report.append({"file": a["file"], "missing": True})
                continue
            used.add(i)
            p = found[i] | {"cells": [{k: v for k, v in c.items() if k != "fill"} for c in found[i]["cells"]]}  # 底色不在這裡比
            s = score(truth["rows"], set(), p)
            extra = (p["rows"] - rows, p["cols"] - cols)
            dy = (round(p["bbox"][1] - truth["bbox"][1], 3), round(p["bbox"][3] - truth["bbox"][3], 3))
            total["correct"] += s["correct"]
            total["cells"] += s["total"]
            total["extra_rows"] += abs(extra[0])
            total["extra_cols"] += abs(extra[1])
            print(f"   答案 {rows}x{cols}，辨識 {s['size']}（多 {extra[0]} 列 {extra[1]} 欄，位移 {s['offset']}），正確 {s['correct']}/{s['total']}，"
                  f"合併格 {s['merged']}，上下緣差 {dy}")
            print("".join(f"      {w}\n" for w in s["wrong"]), end="")
            report.append({"file": a["file"], "bbox": p["bbox"], "extra_rows": extra[0], "extra_cols": extra[1], "dy": dy, "seconds": round(sec, 1),
                           **{k: s[k] for k in ("size", "offset", "correct", "total", "merged", "wrong")}})
        for i in set(range(len(found))) - used:
            total["extra_tables"] += 1
            print(f"   多出的表：{found[i]['rows']}x{found[i]['cols']}，範圍 {found[i]['bbox']}")
    print(f"合計：正確 {total['correct']}/{total['cells']} 格，多出的列 {total['extra_rows']}、欄 {total['extra_cols']}、表 {total['extra_tables']}")
    (REPO / "out").mkdir(exist_ok=True)
    (REPO / "out" / "table-shots.json").write_text(json.dumps({"total": total, "shots": report}, ensure_ascii=False, indent=1), encoding="utf-8")
    return int(total["correct"] < total["cells"] or total["extra_rows"] or total["extra_cols"] or total["extra_tables"])


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:2]))
