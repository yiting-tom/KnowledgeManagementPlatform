"""統一 Hybrid Search RAG Compose（core.compose.rag_any）與 kmp.chunking 的單元測試：手寫的合成紀錄，不需儲存服務。
隨機產生的成品見 test_rag_any_gen.py。檢索檢查（發佈後三種 mode 的名次）見 test_rag_any_search.py。"""
import yaml

from kmp import chunking
from kmp_platform import pipeline

from .acceptance.helpers import REPO
from .test_okf_any import CONV, RECORDS, edge, node, rec

_, RAG = pipeline.load_package(REPO / "plugins" / "compose_rag_any")


def chunks(records=RECORDS, conv=CONV):
    return {c["key"]: c for c in RAG.convert(records, conv)["chunks"]}


def test_graph_rule():
    cs = chunks()
    tool = cs["graph/tool:EX-1"]
    assert tool["text"] == ("〔graph｜tool｜EX-1〕\n鍵：tool:EX-1\nkind：tool\ncode：EX-1\n參照 docs：s1.md\n"
                            "has_submodel → sm:EX-1/A\nrelated_to → el:EX-1/A/y")  # 標頭：部件、kind、標題（props.code）
    assert tool["src"] == {"part": "graph", "type": "graph", "key": "tool:EX-1", "ids": ["e:tool:EX-1>el:EX-1/A/y", "e:tool:EX-1>sm:EX-1/A", "n:tool:EX-1"]}
    assert [r["id"] for r in tool["support"]] == tool["src"]["ids"]  # support：點加列出的邊
    assert "sm:EX-1/A" not in cs["graph/el:EX-1%2FA%2Fx"]["text"]  # 往內的邊不另列
    # 同一個鍵兩筆紀錄合在一段；超過 30 條往外的邊時，其餘每 50 條一段
    recs = [node("hub", "tool", {"name": "樞紐"}), rec("n:hub2", "core/graph.node@0", {"key": "hub", "kind": "alias", "props": {"n": 2.5}})]
    recs += [node(f"t{i:03d}", "x") for i in range(100)] + [edge("hub", f"t{i:03d}", "has") for i in range(100)]
    conv = {"label": "g", "sources": [{"name": "g", "type": "graph", "composer": "demo.compose.g"}]}
    cs = chunks(recs, conv)
    hub = cs["g/hub"]
    assert "kind：tool\nname：樞紐\nkind：alias\nn：2.5\n" in hub["text"] and hub["text"].count("has → ") == 30
    assert "（另有 70 條往外的邊，在鍵 g/hub/e1 起的段落）" in hub["text"]
    assert {"n:hub", "n:hub2"} <= {r["id"] for r in hub["support"]} and len(hub["support"]) == 32
    groups = sorted(k for k in cs if k.startswith("g/hub/e"))
    assert groups == ["g/hub/e1", "g/hub/e2"]
    assert cs["g/hub/e2"]["text"].startswith("〔g｜tool｜樞紐｜往外的邊〕\nhub has → t080") and len(cs["g/hub/e2"]["support"]) == 20


def test_rdb_rule():
    cs = chunks()
    assert cs["table/props"]["text"] == "〔table｜表 props〕\n欄：asset、名稱（h_1）、n"  # 一張表一段欄位說明
    assert cs["table/props/EX-1%2FA%2Fz"]["text"] == "〔table｜表 props｜列 EX-1/A/z〕\nasset：EX-1\n名稱（h_1）：a|b\nn：3\n參照 graph：el:EX-1/A/z"
    assert "n：" not in cs["table/props/EX-1%2FA%2Fw"]["text"]  # 空值不寫
    assert cs["table/props/EX-1%2FA%2Fz"]["src"] == {"part": "table", "type": "rdb", "table": "props", "key": "EX-1/A/z", "id": "r1"}
    rows = [rec("a1", "core/row@0", {"table": "t", "key": "k", "values": {"v": 0.10}}), rec("a2", "core/row@0", {"table": "t", "key": "k", "values": {"v": 1}}),
            rec("a3", "core/row@0", {"table": "t", "values": {"v": True}}), rec("a4", "core/row@0", {"table": "t", "key": "u", "values": {"v": "08"}})]
    cs = chunks(rows, {"label": "r", "sources": [{"name": "t", "type": "rdb", "composer": "demo.compose.g"}]})
    assert sorted(cs) == ["t/t", "t/t//a3", "t/t/k/a1", "t/t/k/a2", "t/t/u"]  # 鍵重複或沒有鍵：加上紀錄 id
    assert cs["t/t/k/a1"]["text"].endswith("v：0.1") and cs["t/t//a3"]["text"].endswith("v：true") and cs["t/t/u"]["text"].endswith("v：08")


def test_files_rule():
    cs = chunks()
    assert cs["docs/s1.md/s1"]["text"] == "〔docs｜s1.md｜報告 一〕\n# 報告 一\n\n內文"
    assert cs["docs/pic:1.png/s1"]["text"] == "〔docs｜pic:1.png〕\n二進位檔，image/png，內容不在索引" and "span" not in cs["docs/pic:1.png/s1"]["src"]
    assert cs["docs/okf%2Ftool.md/s1"]["src"]["span"] == [0, 32] and cs["docs/okf%2Ftool.md/s2"]["src"]["span"] == [32, 39]  # frontmatter 自成一節
    md = "前言\n\n# 一\n\n```\n# 圍欄裡不是標題\n```\n\n## 一之一\n" + "長句。" * 400 + "\n# 二\n結尾"
    txt = "x" * 2500
    recs = [rec("f1", "core/file@0", {"path": "a/doc.md", "media_type": "text/markdown", "text": md}),
            rec("f2", "core/file@0", {"path": "b.txt", "media_type": "text/plain", "text": txt})]
    cs = chunks(recs, {"label": "f", "sources": [{"name": "f", "type": "files", "composer": "demo.compose.g"}]})
    heads = {k: c["text"].split("\n", 1)[0] for k, c in cs.items() if k.startswith("f/a%2Fdoc.md")}
    assert heads["f/a%2Fdoc.md/s1"] == "〔f｜a/doc.md〕" and heads["f/a%2Fdoc.md/s2"] == "〔f｜a/doc.md｜一〕"
    assert heads["f/a%2Fdoc.md/s3#1"] == heads["f/a%2Fdoc.md/s3#2"] == "〔f｜a/doc.md｜一｜一之一〕"  # 長的一節切成多段，每段重複標頭
    assert heads["f/a%2Fdoc.md/s4"] == "〔f｜a/doc.md｜二〕" and len(heads) == 5
    for path, text, rid in (("a%2Fdoc.md", md, "f1"), ("b.txt", txt, "f2")):  # span 的聯集等於全文；每段內文就是 span 那一段
        covered = set()
        for k, c in cs.items():
            if c["src"]["id"] == rid:
                a, b = c["src"]["span"]
                assert c["text"].split("\n", 1)[1] == text[a:b]
                covered.update(range(a, b))
        assert covered == set(range(len(text))), path
    assert [cs[f"f/b.txt/s1#{i}"]["src"]["span"] for i in (1, 2, 3)] == [[0, 1000], [900, 1900], [1800, 2500]]  # 沒有斷點：硬切，重疊 100 字


def test_retrieval_rule():
    cs = chunks()
    assert cs["desc/tool:EX-1"]["text"] == "〔desc｜tool:EX-1〕\n說明\n參照 graph：tool:EX-1"  # 原文加一行參照
    assert cs["desc//c4"]["text"] == "〔desc｜s1 第 1 頁〕\n第一頁的段落"  # 沒有鍵：加上紀錄 id，標頭用來源位置
    assert cs["desc//c5"]["text"].startswith("〔desc｜段落〕")
    dup = [rec(f"d{i}", "core/chunk@0", {"part": "desc", "key": "same", "text": "x"}) for i in (1, 2)]
    assert sorted(chunks(dup, CONV)) == ["desc/same/d1", "desc/same/d2"]  # 鍵重複：加上紀錄 id
    assert all("refs" not in d.payload and set(d.payload) == {"text", "key", "part", "src"} for d in RAG.run(None, RECORDS, [], {"conversions": [CONV]}).outputs)


def test_keys():
    assert chunking.key("p", "a/b#c%d", "s1") == "p/a%2Fb%23c%25d/s1"  # 每一節先編碼 % / #，所以 / 與 # 只當分隔
    assert chunking.key("p", "a/b") != chunking.key("p", "a", "b")
    long = chunking.key("p", "長" * 300)
    assert "~" in long and len((long + "#99").encode()) <= chunking.KEY_MAX  # 過長：前段加 ~ 加雜湊，加上 #n 仍不超過上限
    assert long != chunking.key("p", "長" * 300 + "x") and long == chunking.key("p", "長" * 300)  # 只由身分決定
    keys = list(chunks())
    assert len(keys) == len(set(keys)) == 23


def test_spans_breaks_and_overlap():
    text = "a" * 700 + "。" + "b" * 200 + "\n" + "c" * 50 + "\n\n" + "d" * 600
    sp = chunking.spans(text)
    assert sp[0] == (0, 954)  # 預算後半段內有空行：在空行後切（優先於換行與句末標點）
    assert sp[1][0] == 954 - chunking.OVERLAP and sp[-1][1] == len(text)
    assert chunking.spans("a" * 700 + "。" + "b" * 400)[0] == (0, 701)  # 只有句末標點
    assert chunking.spans("") == [(0, 0)] and chunking.spans("短") == [(0, 1)]
    for n in (999, 1000, 1001, 5432):
        covered = set()
        for a, b in chunking.spans("字" * n):
            assert b - a <= chunking.BUDGET
            covered.update(range(a, b))
        assert covered == set(range(n))
    secs = chunking.sections("````md\n```\n# 不是\n````\n# 是\n~~~\n# 不是\n")
    assert [p for _, _, p in secs] == [[], ["是"]]  # 圍欄要用同一種字元、至少一樣長才關閉


def test_skip_and_unknown():
    res = RAG.convert(RECORDS, CONV | {"skip": ["docs", "nope"]})
    assert not any(k.startswith("docs/") for k in (c["key"] for c in res["chunks"]))
    assert {why for rid, why in res["skipped"].items()} == {"docs：設定 skip 列出這個部件，不切段"} and len(res["skipped"]) == 7
    assert res["notes"] == ["nope：skip 列出的部件不在 sources"]
    conv = CONV | {"sources": CONV["sources"] + [{"name": "v", "type": "vector", "composer": "x"}]}
    assert RAG.convert(RECORDS, conv)["notes"] == ["v：不認得的部件型別 vector，不切段"]
    result = RAG.run(None, RECORDS + [rec("u1", "gen/unknown@0", {})], [], {"conversions": [CONV | {"skip": ["docs"]}]})
    assert ("rag_unknown_type", "gen/unknown@0") in [(c.code, c.target) for c in result.checks]
    why = {d.input_id: d.reason for d in result.dropped}
    assert why["u1"] == "不認得的紀錄型別 gen/unknown@0" and why["n:other"] == "不在任何一筆 conversions 的來源部件"
    assert why["f:s1.md"] == "docs：設定 skip 列出這個部件，不切段"
    assert ("rag_unplaced", "demo") in [(c.code, c.target) for c in result.checks]


def test_too_wide_locators_reported():
    """一個點的 locators 太寬，發佈後 meta 會超過上限：那一段不輸出，紀錄列為略過並寫明原因，其他段照常 [D209]。"""
    wide = node("wide", "tool", locs=[(f"doc-{i:04d}", p) for i in range(600) for p in range(1, 4)])
    conv = {"label": "g", "sources": [{"name": "g", "type": "graph", "composer": "demo.compose.g"}]}
    result = RAG.run(None, [wide, node("ok", "tool")], [], {"conversions": [conv]})
    assert [d.payload["key"] for d in result.outputs] == ["g/ok"]
    assert [c.code for c in result.checks] == ["rag_unplaced", "rag_too_big"] and "超過上限 65536" in result.checks[1].detail
    assert "meta 約" in {d.input_id: d.reason for d in result.dropped}["n:wide"]


def test_manifest_and_sources_schema():
    """sources 的寫法與 core.compose.okf_any 完全相同：同一份清單能同時用於兩者。"""
    load = lambda d: yaml.safe_load((REPO / "plugins" / d / "manifest.yaml").read_text(encoding="utf-8"))
    rag, okf = load("compose_rag_any"), load("compose_okf_any")
    assert (RAG.NAME, RAG.VERSION) == (rag["name"], rag["version"])
    item = lambda m: m["config_schema"]["properties"]["conversions"]["items"]["properties"]
    assert item(rag)["sources"] == item(okf)["sources"] and item(rag)["title"] == item(okf)["title"]
    assert chunking.TYPES == RAG.chunking.TYPES and chunking.TITLE == ["title", "name", "code"]


def test_chunk_header_place_follows_locator_kind():
    """locator 有 label 時標頭寫 label（txt、md 的「第 N 行起」）。pptx（slide）與 pdf（page）沒有 label，標頭不變（general-pipeline-formats design 6）。"""
    c4 = next(r for r in RECORDS if r["id"] == "c4")
    for extra, head in (({"kind": "document", "label": "第 1 行起", "page": 57}, "〔desc｜s1 第 1 行起〕"), ({"kind": "slide"}, "〔desc｜s1 第 1 頁〕"),
                        ({"kind": "page"}, "〔desc｜s1 第 1 頁〕")):
        r = c4 | {"lineage": {"locators": [{"source": "s1", "page": 1} | extra]}}
        assert chunks([r], CONV)["desc//c4"]["text"] == f"{head}\n第一頁的段落"
