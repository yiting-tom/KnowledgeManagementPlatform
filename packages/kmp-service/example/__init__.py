"""範本的最小例子。提供者要寫的只有 run：收到輸入的紀錄，回傳輸出的紀錄（Draft）與依據（support）。"""
from kmp.plugin import Draft, StageResult


def run(ctx, inputs, prev, cfg):
    out = []
    for r in inputs:
        words = [w for w in r["payload"]["text"].split() if len(w) >= cfg["min_length"]]
        out.append(Draft("example/word_count@0", {"words": len(words)}, [{"id": r["id"], "rev": r["version"]["rev"]}]))
    return StageResult(outputs=out)
