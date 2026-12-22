"""統一 Hybrid Search RAG Compose 的產生器測試 [D209]：重用 test_okf_any_gen 的 Gen、big、legal，檢查四個保證（RAG 版）。

每個案例檢查：
1. 不會失敗：convert 與 run 不丟例外。
2. 不漏資料：選到的每一筆在某一段的 support 裡，否則列在 skipped 並寫明原因（合法輸入時只有 skip 列出的部件）。
   每個有文字的檔，各段 span 的聯集等於全文。run 的輸入 = 放進段落的 + dropped。
3. 一定合規：每段通過 formats._check("retrieval")（鍵 512 位元組、meta 65,536 位元組、依據數 4,096），文字小於 TEXT_LIMIT 位元組。
4. 結果固定：輸入打亂順序，輸出位元組相同。資料增加時，原有段落的鍵不變（test_keys_do_not_follow_size）。
失敗時訊息帶種子，用 `case(種子)` 重現。
"""
import json
import random
import statistics
import time

from kmp import chunking
from kmp_platform import formats, pipeline

from .acceptance.helpers import REPO
from .test_okf_any_gen import SEED, SMALL, Gen, big, legal

_, RAG = pipeline.load_package(REPO / "plugins" / "compose_rag_any")


def items(drafts, res):
    """輸出 → 發佈時的 item：locators 與依據用外掛的估計。"""
    sup = {c["key"]: c["support"] for c in res["chunks"]}
    return [{"rid": f"c{n}", "type": d.type, "payload": d.payload, "classification": "C", "review": "auto-passed", "state": "active",
             "locators": chunking.locators(sup[d.payload["key"]]), "lineage": {},
             "lineage_ids": [f"c{n}", *(s["id"] for s in d.support)]} for n, d in enumerate(drafts)]


def verify(records, conv, seed):
    res = RAG.convert(records, conv)
    # 2. 不漏資料
    chosen = {r["id"] for p in conv["sources"] for r in chunking.select(records, p)}
    skip = set(conv.get("skip") or ())
    assert all(why.endswith("不切段") and why.split("：")[0] in skip for why in res["skipped"].values()), \
        f"seed={seed} {list(res['skipped'].items())[:3]}"
    assert chosen == res["used"] | set(res["skipped"]) and not res["used"] & set(res["skipped"]), f"seed={seed}"
    assert res["too_big"] == [], f"seed={seed} {res['too_big'][:3]}"
    for p in conv["sources"]:
        if p["type"] == "files" and p["name"] not in skip:
            for r in chunking.select(records, p):
                if "text" in r["payload"]:
                    covered = set()
                    for c in res["chunks"]:
                        if c["src"].get("id") == r["id"]:
                            covered.update(range(*c["src"]["span"]))
                    assert covered == set(range(len(r["payload"]["text"]))), f"seed={seed} {r['payload']['path']}"
    result = RAG.run(None, records, [], {"conversions": [conv]})
    dropped = {d.input_id for d in result.dropped}
    assert res["used"] | dropped == {r["id"] for r in records} and not res["used"] & dropped, f"seed={seed} 對帳不平"
    # 3. 一定合規
    out = items(result.outputs, res)
    formats._check("retrieval", out)
    assert all(len(i["payload"]["text"].encode()) < formats.TEXT_LIMIT for i in out), f"seed={seed}"
    assert len({i["payload"]["key"] for i in out}) == len(out), f"seed={seed} 段落鍵重複"
    assert all(d.support and "refs" not in d.payload for d in result.outputs), f"seed={seed}"
    # 4. 結果固定：打亂輸入順序
    shuffled = records[:]
    random.Random(f"{seed}+").shuffle(shuffled)
    dump = lambda ds: json.dumps([(d.type, d.payload, d.support) for d in ds], ensure_ascii=False)
    assert dump(RAG.drafts(RAG.convert(shuffled, conv), conv["label"])) == dump(result.outputs), f"seed={seed} 打亂順序後輸出不同"
    return res, out


def case(seed, scale=1):
    records, conv = Gen(seed, scale).build()
    rng = random.Random(f"{seed}skip")
    if rng.random() < 0.2:
        conv["skip"] = rng.sample(["g", "t", "f", "p"], rng.randrange(1, 3))
    legal(records, conv)
    return verify(records, conv, seed)


def test_generated_artifacts():
    start, n, kinds = time.time(), 0, {}
    for seed in range(SEED, SEED + SMALL):
        res, _ = case(seed)
        n += len(res["chunks"])
        for c in res["chunks"]:
            kinds[c["src"]["type"]] = kinds.get(c["src"]["type"], 0) + 1
    assert set(kinds) == {"graph", "rdb", "files", "retrieval"}
    print(f"\n{SMALL} 個小成品：{n} 段 {kinds}，{time.time() - start:.1f} 秒")


def test_big_artifact():
    """大的成品：量轉換時間、段數、每段字數分布、meta 最大值、依據數最大值（在記憶體中，不發佈）。"""
    records, conv = big()
    legal(records, conv)
    start = time.time()
    res = RAG.convert(records, conv)
    took = time.time() - start
    res, out = verify(records, conv, "big")
    lens = sorted(len(c["text"]) for c in res["chunks"])
    meta = max(formats._size(formats._meta(i)) for i in out)
    lin = max(chunking.lineage(c["support"]) for c in res["chunks"])
    by = {}
    for c in res["chunks"]:
        by[c["src"]["type"]] = by.get(c["src"]["type"], 0) + 1
    hub = [c for c in res["chunks"] if c["src"].get("key") == "node-00000"]
    n_out = sum(r["type"] == "core/graph.edge@0" and r["payload"]["from"] == "node-00000" for r in records)
    groups = {c["key"].split("#")[0] for c in hub if c["key"] != "g/node-00000"}
    assert len(groups) == -(-(n_out - chunking.EDGES_INLINE) // chunking.EDGE_GROUP)  # 很多線的點：其餘的邊每 50 條一組
    q = lambda p: lens[min(len(lens) - 1, int(len(lens) * p))]
    print(f"\n大的成品：{len(records)} 筆紀錄 → {len(res['chunks'])} 段 {by}，轉換 {took:.1f} 秒；"
          f"每段字數 中位 {statistics.median(lens):.0f}、p90 {q(0.9)}、p99 {q(0.99)}、最大 {lens[-1]}；"
          f"meta 最大 {meta} 位元組；依據估計最多 {lin}；很多線的點 {len(hub)} 段")


def test_keys_do_not_follow_size():
    """資料變多時，原有段落的鍵不變：在小成品上加很多點、邊、列、檔、段落後，原有的鍵都還在。
    新加的鍵都以 zz- 開頭，不與既有的鍵相撞，也不加在既有的點上（已知例外：重複鍵出現、檔案前段加標題、邊落在哪一組）。"""
    for seed in range(SEED, SEED + 40):
        records, conv = Gen(seed).build()
        before = {c["key"] for c in RAG.convert(records, conv)["chunks"]}
        more, _ = big(nodes=300, rows=300, files=300, seed=seed)
        for r in more:
            r["id"] = "zz" + r["id"]
            p = r["payload"]
            for f in ("key", "from", "to"):
                if f in p:
                    p[f] = "zz-" + p[f]
            if "path" in p:
                p["path"] = "zz-" + p["path"]
            if "table" in p:
                p["table"] = "props"
                p["values"] = {}
                p.pop("labels")
        after = {c["key"] for c in RAG.convert(records + more, conv)["chunks"]}
        assert before <= after, f"seed={seed} {sorted(before - after)[:3]}"
