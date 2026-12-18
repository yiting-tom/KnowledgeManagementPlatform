"""通用 OKF Compose 的產生器測試 [D187]：依平台的型別定義隨機產生「合法的」成品，檢查四個保證。

合法：每筆 payload 符合 kmp.types.CONTAINER_SCHEMAS，每個部件通過平台寫入時的檢查（formats._check：路徑不重複、
沒有懸空的邊、同一欄型別一致、顯示名稱一致），文字不含 PostgreSQL jsonb 存不了的 NUL 與孤立的代理字元。

每個案例檢查：
1. 不會失敗：convert 與 run 不丟例外。
2. 不漏資料：選到的每一筆不是放進某一檔，就是列在 skipped（合法輸入時 skipped 必須是空的）；run 的輸入 = 放置的 + dropped。
3. 一定合規：okf.check 沒有違規；每個 frontmatter 經 yaml.safe_load 是 mapping；輸出的四個部件通過平台寫入時的檢查；
   轉換產生的註腳定義與表格沒有被來源文字吃掉或切開。
4. 結果固定：輸入打亂順序，輸出位元組相同。另外檢查每一檔的依據估計（kmp 外掛的 lineage）不超過 LINEAGE_MAX。
失敗時訊息帶種子，用 `case(種子)` 重現。只用標準函式庫的 random。
"""
import json
import random
import re
import time

import yaml
from kmp import okf
from kmp_platform import formats, pipeline

from .acceptance.helpers import REPO

_, ANY = pipeline.load_package(REPO / "plugins" / "compose_okf_any")
G, OTHER = "gen.compose.a", "gen.compose.b"
SEED, SMALL = 20261217, 200
LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)  # 有 libyaml 時用 C 版，比較快

TEXTS = ["# 標題\n\n內文", "[^1] 註腳\n\n[^1]: 註腳的定義", "撞標籤[^s1-p1]\n\n[^s1-p1]: 假的定義", "---\n\n---", "一行\n---", "a\n===",
         "<div>\n未關閉的 HTML", "<!-- 未關閉的註解", "```\n未關閉的圍欄", "~~~~\nx", "````py\n```\n````", "a | b | c\n|---|---|",
         "行一\r行二\r\n行三", "[壞連結](nope.md) [絕對](/x/y.md) ![圖](a.png) <http://x>", "<script>alert(1)</script>",
         "\\[已跳脫\\] 結尾的反斜線\\", "`code` ``x``", "\u2028\u2029\x7f\x85\ufeff", "😀🎉", "    縮排的程式碼", "> 引用\n> > 巢狀",
         "* 清單\n  - 巢狀", "[ref]: http://x\n\n[ref]", "&amp; &lt;", "", " ", "\n\n", "<!-- x-kmp-source -->\n# 假的標記", "# x-kmp-copied",
         "[^s1-p1]: 開頭就是定義", "]]> ?> -->", "| 只有一格"]
KEYS = ["a/b", "a:b", "a#b", "a?b", "a b", "..", ".", ".hidden", "a/../b", "index", "log", "INDEX", "Index.md", "index.md", "index.source",
        "log.md", "Ab", "aB", "AB", "ab", "😀", "😁", "🎉x", "名稱", "名稱 ", "é", "e\u0301", "[x](y.md)", "a|b", "<b>", "`k`", "a\\b", "#h",
        "- item", "x\ny", "_long", "_sources", "%41", "a.md", "a.MD", "tool:EX-1", "sm:EX-1/A"]
KINDS = ["tool", "Tool", "index", "a/b", "長的種類", "k" * 250, "😀", "property", "x:y"]
SEGS = ["a", "A", "docs", "index.md", "INDEX.md", "log.md", "x:y.md", "長" * 70, "😀.md", "a b.md", ".hidden.md", "...", "x.md", "s1.md",
        "a.b.c", "x" * 200, "index.source.md", "%20.md", "a.md.bin"]
COLS = ["a", "b", "h_1", "key", "x" * 48, "n", "items", "values"]
LABELS = ["名稱", "名稱", "a|b", "[x]", "x" * 256, "鍵", "出處", "<b>"]


def frontmatters(rng):
    return rng.choice([
        '---\ntype: "concept"\ntitle: "已是概念"\nsources: [{"id": "z", "resource": "/nope.md"}]\ngenerated: {"by": "human:x"}\n---\n\n'
        '本文[^z] [壞連結](nope.md) [絕對](/docs/x.md)\n\n[^z]: 來源\n',
        "---\ntype: tool\ntitle: x\ntags:\n  - a\n  - \"b\"\n---\n\n# 標題\n", '---\ntype: ""\n---\n', "---\ntype: ~\n---\n",
        "---\ntype: [a]\n---\n", "---\ntitle: 沒有 type\n---\n\n內文\n", "---\n- a\n---\n不是 mapping\n", "---\ntitle: x\n沒有結尾\n",
        "---\na: b: c\n---\n", "---\n---\n空的\n", "---\ntype: x\r\n---\n", "---\ntype: a #b\n---\n", "---\ntype: t\nx:\n  y:\n    z: 1\n---\n",
        "", "沒有 frontmatter，有標題\n\n# 文件標題\n"]) + rng.choice(TEXTS)


class Gen:
    """一個隨機成品：graph、rdb、files、retrieval 部件，加上不在設定裡的紀錄。"""

    def __init__(self, seed: int, scale: int = 1):
        self.rng, self.n, self.records, self.scale = random.Random(seed), 0, [], scale

    def text(self):
        r = self.rng
        return r.choice(TEXTS) if r.random() < 0.8 else "".join(r.choice(TEXTS) for _ in range(r.randrange(1, 4))) + "x" * r.choice([0, 70000])

    def key(self):
        r = self.rng
        return r.choice([lambda: f"k{r.randrange(40)}", lambda: r.choice(KEYS), lambda: "x" * r.choice([150, 300, 600]),
                         lambda: "長" * r.choice([50, 100, 200]), lambda: r.choice(KEYS) + r.choice(KEYS)])()

    def value(self, depth=0):
        r = self.rng
        return r.choice([lambda: None, lambda: r.randrange(-5, 5), lambda: r.random(), lambda: r.random() < 0.5, lambda: self.text(),
                         lambda: [self.value(depth + 1) for _ in range(r.randrange(3))] if depth < 2 else "",
                         lambda: {r.choice(KEYS): self.value(depth + 1) for _ in range(r.randrange(3))} if depth < 2 else ""])()

    def rec(self, type_, payload, plugin=G, state="active"):
        r = self.rng
        self.n += 1
        locs = sorted({(r.choice(["s1", "s2", "doc-3", "v_25bc"]), r.randrange(1, 9)) for _ in range(r.choice([0, 1, 1, 2, 3]))})
        rec = {"id": f"{type_[5:9]}{self.n}", "type": type_, "payload": payload, "state": state,
               "version": {"rev": 1, "producer": {"plugin": plugin}},
               "lineage": {"support": [{"id": f"up:{r.randrange(60)}"} for _ in range(r.randrange(1, 4))],
                           "locators": [{"source": s, "page": p, "kind": "page"} for s, p in locs]}}
        self.records.append(rec)
        return rec

    def refs(self, keys):
        r = self.rng
        pool = [(p, k) for p, ks in keys.items() for k in ks] or [("g", "k1")]
        out = [dict(zip(("part", "key"), r.choice(pool))) for _ in range(r.choice([0, 0, 1, 1, 2, 3]))]
        if r.random() < 0.2:
            out.append({"part": r.choice(["nopart", "g", "t"]), "key": self.key()})  # 不在來源清單的部件、不存在的鍵
        return out

    def build(self):
        r, s = self.rng, self.scale
        keys = {}
        # 圖：環、自己連自己、重複的邊、孤立的點、很多線的點、多種 kind、同一個鍵多筆
        nodes = [self.key() for _ in range(r.randrange(0, 25) * s)]
        keys["g"] = sorted(set(nodes))
        # 表：零列、很多列、很多欄、欄名相撞（顯示名稱相同）
        tables, ctype, labels = {}, {}, {}
        for _ in range(r.randrange(0, 4)):
            t = r.choice(["props", "t2", "items_x", "a" * 48])
            tables[t] = r.choice([0, 1, 5, 60, 250]) * (s if s > 1 else 1)
        keys["t"] = [self.key() for _ in range(10)]
        # 檔案
        paths = set()
        for _ in range(r.randrange(0, 15) * s):
            depth = r.choice([1, 1, 2, 3, 12])
            path = "/".join(r.choice(SEGS) for _ in range(depth))[:512]
            if formats._PATH.fullmatch(path) and len(path) <= 512 and path != "index.json":
                paths.add(path)
        keys["f"] = sorted(paths)
        chunk_keys = [k for k in (self.key() for _ in range(r.randrange(0, 8))) if len(k.encode()) <= formats.VARCHAR_MAX]  # 檢索索引的 key 上限
        keys["p"] = chunk_keys

        for k in nodes:
            self.rec("core/graph.node@0", {"key": k, "kind": r.choice(KINDS), "props": {r.choice(KEYS + ["title", "name", "code"]): self.value()
                                                                                         for _ in range(r.randrange(4))}}
                     | ({"refs": self.refs(keys)} if r.random() < 0.3 else {}))
        if nodes:
            hub = r.choice(nodes)
            for _ in range(r.randrange(0, 40) * s + (r.random() < 0.2) * 80):
                a, b = (hub, r.choice(nodes)) if r.random() < 0.5 else (r.choice(nodes), r.choice(nodes))
                self.rec("core/graph.edge@0", {"from": a, "to": b, "kind": r.choice(KINDS), "props": {}})
            for k in nodes[:3]:
                self.rec("core/graph.edge@0", {"from": k, "to": k, "kind": "self", "props": {}})  # 自己連自己
            if len(nodes) > 2:
                self.rec("core/graph.edge@0", {"from": nodes[0], "to": nodes[1], "kind": "dup", "props": {}})
                self.rec("core/graph.edge@0", {"from": nodes[0], "to": nodes[1], "kind": "dup", "props": {}})  # 重複的邊
        for t, n in tables.items():
            cols = r.sample(COLS, r.randrange(1, len(COLS)))
            for c in cols:
                ctype.setdefault((t, c), r.choice([str, int, float, bool, dict, list]))
                if r.random() < 0.4:
                    labels.setdefault((t, c), r.choice(LABELS))
            for _ in range(n):
                vals = {c: (None if r.random() < 0.2 else self.typed(ctype[t, c])) for c in cols if r.random() < 0.9}
                self.rec("core/row@0", {"table": t, "values": vals, "labels": {c: labels[t, c] for c in vals if (t, c) in labels}}
                         | ({"key": r.choice(keys["t"] + keys["g"])} if r.random() < 0.8 else {})
                         | ({"refs": self.refs(keys)} if r.random() < 0.3 else {}))
        for path in sorted(paths):
            if path.endswith(".md") and r.random() < 0.85:
                self.rec("core/file@0", {"path": path, "media_type": "text/markdown", "text": frontmatters(r)}
                         | ({"refs": self.refs(keys)} if r.random() < 0.3 else {}))
            elif r.random() < 0.5:
                self.rec("core/file@0", {"path": path, "media_type": "application/octet-stream", "asset": "assets/" + "%064x" % r.getrandbits(256)})
            else:
                self.rec("core/file@0", {"path": path, "media_type": "text/plain", "text": self.text()})
        for _ in range(r.randrange(0, 12) * s):  # 段落：三種情況都有
            k = r.choice(chunk_keys) if chunk_keys and r.random() < 0.6 else None
            refs = r.choice([[], [{"part": "g", "key": r.choice(keys["g"])}] if keys["g"] else [], self.refs(keys)])
            self.rec("core/chunk@0", {"text": self.text()[:60000], "part": "p"}  # meta 上限 65536 位元組 [D194]
                     | ({"key": k} if k else {}) | ({"refs": refs} if refs else {}))
        # 不在設定裡的紀錄：別的 composer、不認得的型別、非現行
        self.rec("core/graph.node@0", {"key": "other", "kind": "x"}, plugin=OTHER)
        self.rec("core/chunk@0", {"text": "別的 composer", "part": "p"}, plugin=OTHER)
        if r.random() < 0.3:
            self.rec("gen/unknown@0", {"x": 1})
            self.rec("core/row@0", {"table": "props", "values": {}}, state="superseded")
        conv = {"label": "gen", "sources": [{"name": "g", "type": "graph", "composer": G}, {"name": "t", "type": "rdb", "composer": G},
                                            {"name": "f", "type": "files", "composer": G},
                                            {"name": "p", "type": "retrieval", "composer": G, "label": "p"},
                                            {"name": "e", "type": "graph", "composer": "gen.compose.empty"}]}
        if r.random() < 0.3:
            conv["title"] = ["idShort", "name"]
        return self.records, conv

    def typed(self, t):
        r = self.rng
        return {str: lambda: self.text(), int: lambda: r.randrange(-9, 9), float: lambda: r.random(), bool: lambda: r.random() < 0.5,
                dict: lambda: {"a": self.value(1)}, list: lambda: [self.value(1)]}[t]()


def _items(recs):
    return [{"rid": r["id"], "type": r["type"], "payload": r["payload"], "classification": "C", "review": "auto-passed", "state": "active",
             "locators": [], "lineage": {}, "lineage_ids": [r["id"]]} for r in recs]


def legal(records, conv):
    """輸入合法：每個來源部件的紀錄通過平台寫入時的檢查。"""
    for p in conv["sources"]:
        formats._check(p["type"], _items(ANY.select(records, p)))


def _tables_intact(prose: str) -> bool:
    """每個 Markdown 表格的每一列，沒有跳脫的 | 數目與表頭相同（來源文字沒有切開表格）。"""
    rows = [ln for ln in prose.split("\n") if ln.startswith("|")]
    count = lambda ln: len(re.findall(r"(?<!\\)\|", re.sub(r"\\\\", "", ln)))
    blocks, cur = [], []
    for ln in prose.split("\n"):
        if ln.startswith("|"):
            cur.append(count(ln))
        elif cur:
            blocks.append(cur)
            cur = []
    blocks += [cur] if cur else []
    return all(len(set(b)) == 1 for b in blocks) and (not rows or blocks)


def verify(records, conv, seed):
    res = ANY.convert(records, conv)
    files = ANY.bundle(res)
    # 2. 不漏資料
    chosen = {r["id"] for p in conv["sources"] for r in ANY.select(records, p)}
    assert res["skipped"] == {}, f"seed={seed} 選到卻沒放進任何一檔：{list(res['skipped'].items())[:3]}"
    assert chosen <= res["used"], f"seed={seed}"
    result = ANY.run(None, records, [], {"conversions": [conv]})
    dropped = {d.input_id for d in result.dropped}
    assert res["used"] | dropped == {r["id"] for r in records} and not res["used"] & dropped, f"seed={seed} 對帳不平"
    # 3. 一定合規
    assert okf.check(files) == [], f"seed={seed} {okf.check(files)[:3]}"
    for path, text in files.items():
        if text and path.endswith(".md") and text.startswith("---\n"):
            assert isinstance(yaml.load(okf.split(text)[0], Loader=LOADER), dict), f"seed={seed} {path}"
    for path, page in res["pages"].items():
        block, body = okf.split(files[path])
        if okf.COPIED in block.split("\n"):
            continue
        prose, ids = okf._prose(body), [e["id"] for e in okf.parse(block).get("sources") or []]
        if okf.SOURCE not in body:  # 轉換產生的註腳定義都還在：沒有被來源文字（未關閉的圍欄、HTML）吃掉
            assert all(re.search(rf"^\[\^{re.escape(i)}\]: ", prose, re.M) for i in ids), f"seed={seed} {path} 註腳定義被來源文字吃掉"
        assert _tables_intact(prose), f"seed={seed} {path} 表格被切開"
    out = {}
    for d in result.outputs:
        out.setdefault(d.type, []).append({"id": f"o{len(out.get(d.type, []))}", "type": d.type, "payload": d.payload})
    for kind, types in (("files", ["core/file@0"]), ("graph", ["core/graph.node@0", "core/graph.edge@0"]), ("retrieval", ["core/chunk@0"]),
                        ("rdb", ["core/row@0"])):
        items = _items([x | {"id": f"{t}{x['id']}"} for t in types for x in out.get(t, [])])
        formats._check(kind, items)  # 發佈時不會被平台拒絕
        if kind == "retrieval":
            # 檢索索引的 meta 裝整個 payload，最多 65536 位元組：文字編碼後要留空間給來源位置 [D192、D194]
            assert all(len(json.dumps(i["payload"]["text"], ensure_ascii=False).encode()) <= ANY.SEARCH_MAX for i in items), f"seed={seed}"
    assert all(d.support for d in result.outputs), f"seed={seed} 有一筆輸出沒有 support"
    assert max((ANY.lineage(f["support"]) for f in res["files"]), default=0) <= ANY.LINEAGE_MAX, f"seed={seed}"
    # 4. 結果固定：打亂輸入順序
    shuffled = records[:]
    random.Random(f"{seed}+").shuffle(shuffled)
    dump = lambda ds: json.dumps([(d.type, d.payload, d.support) for d in ds], ensure_ascii=False)
    assert dump(ANY.drafts(ANY.convert(shuffled, conv), "gen")) == dump(result.outputs), f"seed={seed} 打亂順序後輸出不同"
    return res


def case(seed, scale=1):
    records, conv = Gen(seed, scale).build()
    legal(records, conv)
    return verify(records, conv, seed)


def test_generated_artifacts():
    start, stats = time.time(), {"pages": 0, "files": 0, "merged": 0, "own": 0, "grouped": 0}
    for seed in range(SEED, SEED + SMALL):
        res = case(seed)
        stats["pages"] += len(res["pages"])
        stats["files"] += len(res["files"])
        for k in ("merged", "own", "grouped"):
            stats[k] += res["passages"][k]
    assert stats["merged"] and stats["own"] and stats["grouped"]  # 段落的三種去處都有走到
    print(f"\n{SMALL} 個小成品：{stats}，{time.time() - start:.1f} 秒")


def big(nodes=5000, rows=3000, files=6000, seed=SEED):
    """大的成品：一個圖（含一個有 3,000 條線的點）、一張表、一個目錄有很多檔的檔案部件、一批段落。"""
    g = Gen(seed)
    r = g.rng
    keys = [f"node-{i:05d}" for i in range(nodes)]
    for k in keys:
        g.rec("core/graph.node@0", {"key": k, "kind": f"kind{int(k[5:]) % 7}", "props": {"name": k, "v": r.randrange(100)}})
    for i in range(min(3000, nodes - 1)):
        g.rec("core/graph.edge@0", {"from": keys[0], "to": keys[i + 1], "kind": "has", "props": {}})  # 很多線的點，下面的點都是葉子
    for i in range(nodes // 2):
        g.rec("core/graph.edge@0", {"from": r.choice(keys), "to": r.choice(keys), "kind": "rel", "props": {}})
    for i in range(rows):
        g.rec("core/row@0", {"table": "big", "key": f"row-{i:05d}", "values": {"a": i, "b": g.text(), "c": None}, "labels": {"a": "編號"}})
    for i in range(files):
        g.rec("core/file@0", {"path": f"docs/f{i:05d}.md", "media_type": "text/markdown", "text": f"# 檔 {i}\n\n內文 {i}"})
    for i in range(500):
        g.rec("core/chunk@0", {"text": f"段落 {i}", "part": "p", "refs": [{"part": "g", "key": keys[1]}]})  # 併進同一頁，超過 BODY_MAX
    _, conv = Gen(seed).build()
    return g.records, conv


def test_big_artifact():
    start = time.time()
    records, conv = big()
    legal(records, conv)
    res = verify(records, conv, "big")
    files = ANY.bundle(res)
    assert "docs/index.md" not in files and "f/docs/index.md" in files
    assert "本目錄的 6000 個檔" in files["f/docs/index.md"] and "f00001" not in files["f/docs/index.md"]  # 大目錄只列摘要 [D190]
    assert "t/big.rows.15.csv" in files and "t/big.rows.16.csv" not in files  # 3,000 列，每檔 200 列 [D191]
    hub = "g/kind0/node-00000.md"
    assert re.search(r"這個清單共 30\d\d 筆", files[hub]) and "g/kind0/node-00000.links.15.csv" in files
    assert len(res["pages"]) > 5000
    print(f"\n大的成品：{len(res['files'])} 檔、{len(res['pages'])} 頁，{time.time() - start:.1f} 秒")


def test_paths_do_not_follow_size():
    """資料變多時，既有頁的路徑不變（決定 3）：在小成品上加很多列、很多邊、很多檔、很多段落後，原有的頁都還在。"""
    for seed in range(SEED, SEED + 40):
        records, conv = Gen(seed).build()
        before = set(ANY.convert(records, conv)["pages"])
        more, _ = big(nodes=300, rows=300, files=300, seed=seed)
        for r in more:  # 新鍵都以 zz- 開頭，不與既有的鍵相撞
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
        after = set(ANY.convert(records + more, conv)["pages"])
        assert before <= after, f"seed={seed} {sorted(before - after)[:3]}"
