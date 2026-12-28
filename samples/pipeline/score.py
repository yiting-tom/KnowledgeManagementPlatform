"""分群的評分：BCubed precision、recall、F1、穩定度，加上 general-pipeline-formats design 11.1 的 Cluster 指標
（單一來源主題的比例、各來源佔擬主題批次的比例、兩次執行的 ARI）。只用標準函式庫。

    from samples.pipeline.score import bcubed, stability
    bcubed({"u1": "a", "u2": "a", "u3": None}, {"u1": "x", "u2": "x", "u3": "y"})

pred 與 gold 都是 {單元: 群}。群是 None 的單元自成一群（沒有成群的單元，A1 5.4）。
「其他內容」和一般的主題一樣算成一群。core.cluster.topics 0.6.0 起，歸類失敗的單元也在裡面 [D258]，之前它們各自一群，所以分數不能直接比。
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


def single_source(relations: list[dict], source_of: dict) -> float:
    """成員全部來自同一個來源的主題的比例。source_of 是 {單元 id: 來源 id}。"""
    spread = [len({source_of[m] for m in r["payload"]["members"]}) for r in relations]
    return round(spread.count(1) / len(spread), 4) if spread else 0.0


def propose_share(checks: list[dict]) -> dict:
    """Cluster 的 info propose_share → {來源: 佔擬主題批次的比例}。前 10 個來源以外的合計在「其他 N 個來源」。"""
    detail = next((c["detail"] for c in checks if c["code"] == "propose_share"), "")
    items = (i.rsplit(" ", 1) for i in detail.split("：", 1)[-1].split("、") if " " in i)
    return {name: float(v) for name, v in items}


def ari(a: dict, b: dict) -> float:
    """兩次分群的 Adjusted Rand Index（Hubert & Arabie 1985）。群是 None 的單元自成一群。只比兩邊都有的單元。"""
    from collections import Counter
    from math import comb
    items = sorted(set(a) & set(b))
    key = lambda d, i: ("group", d[i]) if d[i] is not None else ("alone", i)
    pairs = lambda counts: sum(comb(n, 2) for n in counts)
    joint = pairs(Counter((key(a, i), key(b, i)) for i in items).values())
    sa, sb, total = pairs(Counter(key(a, i) for i in items).values()), pairs(Counter(key(b, i) for i in items).values()), comb(len(items), 2)
    expected = sa * sb / total if total else 0.0
    top = (sa + sb) / 2
    return round((joint - expected) / (top - expected), 4) if top != expected else 1.0


def from_relations(relations: list[dict]) -> dict:
    """core/relation@1 的紀錄 → {單元 id: label}。"""
    return {m: r["payload"]["label"] for r in relations for m in r["payload"]["members"]}


if __name__ == "__main__":
    s = bcubed({"a": 1, "b": 1, "c": 2, "d": None}, {"a": "x", "b": "x", "c": "x", "d": "y"})
    assert s["precision"] == 1.0 and s["recall"] == round((2 / 3 * 2 + 1 / 3 + 1) / 4, 4), s
    assert stability({"a": "t", "b": None}, {"a": "t", "b": "u"}) == 1.0
    assert ari({"a": 1, "b": 1, "c": 2}, {"a": "x", "b": "x", "c": "y"}) == 1.0
    print(s)
