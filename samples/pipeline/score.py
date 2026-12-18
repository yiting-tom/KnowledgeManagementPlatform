"""分群的評分：BCubed precision、recall、F1，加上穩定度。只用標準函式庫。

    from samples.pipeline.score import bcubed, stability
    bcubed({"u1": "a", "u2": "a", "u3": None}, {"u1": "x", "u2": "x", "u3": "y"})

pred 與 gold 都是 {單元: 群}。群是 None 的單元自成一群（沒有成群的單元，A1 5.4）。
實跑時 pred 取自 core/relation@1 的 members 與 label，gold 由人依文件標註。
"""


def _clusters(assign: dict) -> dict:
    """{單元: 同群的單元集合}。None 自成一群。"""
    groups = {}
    for item, c in assign.items():
        groups.setdefault(("group", c) if c is not None else ("alone", item), set()).add(item)
    return {item: g for g in groups.values() for item in g}


def bcubed(pred: dict, gold: dict) -> dict:
    """BCubed（Bagga & Baldwin 1998）：對每個單元，precision = 同預測群中也同標準群的比例，recall 反之；再取平均。"""
    items = sorted(set(pred) & set(gold))
    if not items:
        return {"precision": 0.0, "recall": 0.0, "f1": 0.0, "n": 0}
    p, g = _clusters({i: pred[i] for i in items}), _clusters({i: gold[i] for i in items})
    precision = sum(len(p[i] & g[i]) / len(p[i]) for i in items) / len(items)
    recall = sum(len(p[i] & g[i]) / len(g[i]) for i in items) / len(items)
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4), "n": len(items)}


def stability(before: dict, after: dict) -> float:
    """加入文件前已成群的單元中，加入後仍在同名群的比例。"""
    old = [i for i, c in before.items() if c is not None]
    return round(sum(after.get(i) == before[i] for i in old) / len(old), 4) if old else 1.0


def from_relations(relations: list[dict]) -> dict:
    """core/relation@1 的紀錄 → {單元 id: label}。"""
    return {m: r["payload"]["label"] for r in relations for m in r["payload"]["members"]}


if __name__ == "__main__":
    s = bcubed({"a": 1, "b": 1, "c": 2, "d": None}, {"a": "x", "b": "x", "c": "x", "d": "y"})
    assert s["precision"] == 1.0 and s["recall"] == round((2 / 3 * 2 + 1 / 3 + 1) / 4, 4), s
    assert stability({"a": "t", "b": None}, {"a": "t", "b": "u"}) == 1.0
    print(s)
