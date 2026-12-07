"""重複執行驗收測試 1，彙整每題命中的次數，用來判斷改動前後的差異是否超過波動。

  KMP_DRIVER=kmp_platform.driver:make uv run python -m tests.acceptance.repeat 3 [標籤]   # 執行 3 次再彙整
  uv run python -m tests.acceptance.repeat 0 [標籤]                                        # 只彙整既有的結果

每次的逐題結果寫在 out/test1-<標籤>-<第幾次>.json。
"""
import glob
import json
import os
import subprocess
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "out"


def summary(label: str) -> str:
    runs = [json.loads(Path(f).read_text("utf-8")) for f in sorted(glob.glob(str(OUT / f"test1-{label}-*.json")))]
    lines = [f"{label}：{len(runs)} 次；命中率 " + "、".join(f"{r['hits']}/{r['scored']}" for r in runs)]
    for key in dict.fromkeys((r["sample"], r["question"]) for run in runs for r in run["rows"] if "question" in r):
        rows = [r for run in runs for r in run["rows"] if (r["sample"], r.get("question")) == key]
        got = "".join("○" if r["hit"] else "△" if r["hit_any"] else "×" for r in rows)  # △：引用了登記為可接受的其他頁
        why = "" if all(r["hit"] for r in rows) else "　" + "；".join(
            f"取回 {r['retrieved']} 引用 {r['cited']}" + ("" if r["slide"] in r["retrieved"] else "（檢索沒取回）") for r in rows if not r["hit"])
        lines.append(f"{got} {rows[0]['sample']} p{rows[0]['slide']:<2} {rows[0]['kind']:<10} {key[1][:28]}{why}")
    return "\n".join(lines + [f"{r['sample']} 沒有執行：{r['error']}" for run in runs for r in run["rows"] if "error" in r])


if __name__ == "__main__":
    n, label = int(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "run"
    for i in range(1, n + 1):
        subprocess.run([sys.executable, "-m", "pytest", "-m", "m1", "-q", "-s"], env=os.environ | {"KMP_RESULTS": str(OUT / f"test1-{label}-{i}.json")})
    print(summary(label))
