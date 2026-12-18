"""通用 OKF Compose（core.compose.okf_any）與 kmp.okf 的單元測試：手寫的合成紀錄，不需儲存服務、不呼叫 model。
隨機產生的成品見 test_okf_any_gen.py。"""
import yaml

from kmp import okf
from kmp_platform import pipeline

from .acceptance.helpers import REPO

_, ANY = pipeline.load_package(REPO / "plugins" / "compose_okf_any")
G = "demo.compose.g"  # 合成的提供者 Compose


def rec(rid, type_, payload, locs=(("s1", 1),), plugin=G):
    return {"id": rid, "type": type_, "payload": payload, "state": "active", "version": {"rev": 1, "producer": {"plugin": plugin}},
            "lineage": {"locators": [{"source": s, "page": p, "kind": "slide"} for s, p in locs]}}


def node(key, kind, props=None, refs=None, locs=(("s1", 1),)):
    return rec(f"n:{key}", "core/graph.node@0", {"key": key, "kind": kind, "props": props or {}} | ({"refs": refs} if refs else {}), locs)


def edge(a, b, kind, locs=(("s1", 2),)):
    return rec(f"e:{a}>{b}", "core/graph.edge@0", {"from": a, "to": b, "kind": kind, "props": {}}, locs)


def file(path, text=None, asset=None, media="text/markdown", refs=None):
    return rec(f"f:{path}", "core/file@0", {"path": path, "media_type": media} | ({"text": text} if text is not None else {"asset": asset})
               | ({"refs": refs} if refs else {}))


RECORDS = [
    # 圖：tool:EX-1 → sm:EX-1/A（子模型）→ el:EX-1/A/x（葉子）；el:EX-1/A/y 有兩條邊指進來；el:EX-1/A/z 被列參照
    node("tool:EX-1", "tool", {"code": "EX-1"}, [{"part": "docs", "key": "s1.md"}], locs=(("s1", 1), ("s1", 3))),
    node("sm:EX-1/A", "submodel", {"idShort": "A"}),
    node("el:EX-1/A/x", "property", {"idShort": "x", "value": "1.0"}),
    node("el:EX-1/A/y", "property", {"idShort": "y"}),
    node("el:EX-1/A/z", "property", {"idShort": "z"}),
    node("lone", "note", {"name": "孤立的點"}),  # 沒有任何邊：不是葉子，自成一頁，資料不丟
    node("index", "note", {"title": "名為 index 的點"}),  # 鍵與保留檔名相同
    edge("tool:EX-1", "sm:EX-1/A", "has_submodel"),
    edge("sm:EX-1/A", "el:EX-1/A/x", "has_element"),
    edge("sm:EX-1/A", "el:EX-1/A/y", "has_element"),
    edge("tool:EX-1", "el:EX-1/A/y", "related_to"),
    edge("sm:EX-1/A", "el:EX-1/A/z", "has_element"),
    # 表
    rec("r1", "core/row@0", {"table": "props", "key": "EX-1/A/z", "values": {"asset": "EX-1", "h_1": "a|b", "n": 3},
                             "labels": {"h_1": "名稱"}, "refs": [{"part": "graph", "key": "el:EX-1/A/z"}]}, (("s1", 4),)),
    rec("r2", "core/row@0", {"table": "props", "key": "EX-1/A/w", "values": {"asset": "EX-1", "h_1": "[c]", "n": None}}, (("s2", 1),)),
    # 檔
    file("s1.md", "# 報告 一\n\n內文"),  # 檔名等於來源 id：來源文件頁
    file("assets/EX-1.md", "沒有標題的說明", refs=[{"part": "graph", "key": "tool:EX-1"}]),
    file("okf/tool.md", '---\ntype: tool\ntitle: 已是概念\n---\n\n# 已是概念\n'),
    file("okf/index.md", "# 別人的目錄\n"),
    file("logs/log.md", "# 紀錄\n"),
    file("aas.json", '{"a": 1}', media="application/json"),
    file("pic:1.png", asset="assets/" + "0" * 64, media="image/png"),
    # 段落 [D192]：只指到一個有自己一頁的目標 → 併入；有鍵但指到多個目標 → 自己一頁；沒有鍵 → 依來源分組
    rec("c1", "core/chunk@0", {"part": "desc", "key": "tool:EX-1", "text": "說明", "refs": [{"part": "graph", "key": "tool:EX-1"}]}),
    rec("c2", "core/chunk@0", {"part": "desc", "key": "比較", "text": "# 兩個比較\n\n```\n未關閉", "refs": [
        {"part": "graph", "key": "tool:EX-1"}, {"part": "table", "key": "EX-1/A/z"}]}),
    rec("c3", "core/chunk@0", {"part": "desc", "text": "第三頁的段落 [^1]\n\n[^1]: 原文的註腳"}, (("s1", 3),)),
    rec("c4", "core/chunk@0", {"part": "desc", "text": "第一頁的段落"}, (("s1", 1),)),
    rec("c5", "core/chunk@0", {"part": "desc", "text": "沒有來源位置"}, ()),
    # 不在設定裡的 Compose
    rec("n:other", "core/graph.node@0", {"key": "other", "kind": "x"}, plugin="demo.compose.other"),
]
CONV = {"label": "demo", "sources": [{"name": "graph", "type": "graph", "composer": G}, {"name": "table", "type": "rdb", "composer": G},
                                     {"name": "docs", "type": "files", "composer": G},
                                     {"name": "desc", "type": "retrieval", "composer": G, "label": "desc"}]}


def _run():
    res = ANY.convert(RECORDS, CONV)
    return res, ANY.bundle(res)


def _frontmatters_are_yaml(files):
    for text in files.values():
        if text and text.startswith("---\n"):
            assert isinstance(yaml.safe_load(text.split("\n---\n")[0][4:]), dict)


def test_bundle_is_okf():
    res, files = _run()
    assert okf.check(files) == []
    _frontmatters_are_yaml(files)
    assert ANY.convert(RECORDS, CONV) == res  # 決定性


def test_leaf_rules_and_page_paths():
    res, files = _run()
    graph = sorted(p for p in files if p.startswith("graph/") and not p.endswith("index.md"))
    assert graph == ["graph/note/index.source.md", "graph/note/lone.md", "graph/property/el_EX-1_A_y.md", "graph/property/el_EX-1_A_z.md",
                     "graph/submodel/sm_EX-1_A.md", "graph/tool/tool_EX-1.md"]  # 路徑安全化：: 與 / 換成 _；保留檔名改名
    sm = files["graph/submodel/sm_EX-1_A.md"]
    assert "### el:EX-1/A/x（property）" in sm and 'x-kmp-merged: ["el:EX-1/A/x"]' in sm  # 葉子併進唯一的上層頁
    assert "- [el:EX-1/A/y](../property/el_EX-1_A_y.md)" in sm  # 兩條邊指進來：不是葉子
    assert "- [el:EX-1/A/z](../property/el_EX-1_A_z.md)" in sm  # 被列參照：不是葉子
    assert res["merged"] == 1
    tool = files["graph/tool/tool_EX-1.md"]
    assert tool.startswith('---\ntype: "tool"\ntitle: "EX-1"\n')  # type 取 kind，標題取 props.code
    assert '"x-kmp-relations": ' not in tool and 'x-kmp-relations: [{"kind": "has_submodel", "to": "sm:EX-1/A"}' in tool
    assert "## has_submodel\n\n- [sm:EX-1/A](../submodel/sm_EX-1_A.md)[^s1-p2]" in tool  # 連結文字是目標的鍵 [D185]
    assert "## docs\n\n- [s1.md](../../docs/s1.md)" in tool  # 跨部件的 refs → 連結，文字是鍵
    assert files["graph/note/index.source.md"].startswith('---\ntype: "note"\ntitle: "名為 index 的點"')
    assert files["graph/note/lone.md"].startswith('---\ntype: "note"\ntitle: "孤立的點"')  # 標題依序找 title、name、code


def test_title_hint():
    files = ANY.bundle(ANY.convert(RECORDS, CONV | {"title": ["idShort"]}))
    assert files["graph/submodel/sm_EX-1_A.md"].startswith('---\ntype: "submodel"\ntitle: "A"\n')
    assert "### x（property）" in files["graph/submodel/sm_EX-1_A.md"]  # 併進來的葉子也照提示取標題
    assert '---\ntype: "tool"\ntitle: "tool:EX-1"\n' in files["graph/tool/tool_EX-1.md"]  # 找不到時用鍵


def test_rdb_and_files():
    _, files = _run()
    table = files["table/props.md"]
    assert "| 鍵 | n | 名稱 | asset | 出處 |" in table  # 表頭用顯示名稱；欄依 jsonb 的鍵順序（先比長度）[D193]
    assert "| EX-1/A/w |   | \\[c\\] | EX-1 | [^s2-p1] |\n| EX-1/A/z | 3 | a\\|b | EX-1 | [^s1-p4] |" in table  # 列依鍵排序
    assert "- [el:EX-1/A/z](../graph/property/el_EX-1_A_z.md)" in table
    assert '{"id": "s1-p4", "resource": "/docs/s1.md"' in table and '{"id": "s2-p1", "resource": "kmp:source/s2"' in table  # [D186]
    doc = files["docs/s1.md"]
    assert doc.startswith('---\ntype: "document"\ntitle: "報告 一"\n') and doc.endswith(f"{okf.SOURCE}\n# 報告 一\n\n內文")  # 原文在最後
    assert "[^" not in doc.split("---\n", 2)[2]  # 含原文的頁不用註腳 [D188]
    assert files["docs/assets/EX-1.md"].startswith('---\ntype: "document"\ntitle: "EX-1"\n')  # 沒有標題時用檔名
    assert "- [tool:EX-1](../../graph/tool/tool_EX-1.md)" in files["docs/assets/EX-1.md"]
    assert files["docs/okf/tool.md"] == f'---\ntype: tool\ntitle: 已是概念\n{okf.COPIED}\n---\n\n# 已是概念\n'  # 已有 type：原樣帶入，加一行註解
    assert "docs/okf/index.source.md" in files and "docs/logs/log.source.md" in files  # 保留檔名改名
    assert files["docs/aas.json"] == '{"a": 1}' and files["docs/pic_1.png"] is None  # 附件原樣帶入
    assert not files["docs/index.md"].startswith("---") and "* [aas.json](aas.json) - application/json" in files["docs/index.md"]


def test_support_follows_copy_rule():
    res, _ = _run()
    sup = lambda path: {r["id"] for r in next(f for f in res["files"] if f["path"] == path)["support"]}
    assert sup("graph/submodel/sm_EX-1_A.md") == {"n:sm:EX-1/A", "e:sm:EX-1/A>el:EX-1/A/x", "e:sm:EX-1/A>el:EX-1/A/y",
                                                  "e:sm:EX-1/A>el:EX-1/A/z", "n:el:EX-1/A/x"}  # 自己、往外的邊、併進來的葉子
    assert sup("table/props.md") == {"r1", "r2"}
    assert sup("graph/property/index.md") == {"n:el:EX-1/A/y", "n:el:EX-1/A/z"}  # 抄了標題
    assert sup("index.md") == {"c5", "f:aas.json", "n:index", "r1"}  # 根目錄：每個部件第一頁的主要紀錄 [D190]
    assert "n:other" not in res["used"] and {"c1", "c2", "c3", "c4", "c5"} <= res["used"]


def test_passages_three_routes():
    res, files = _run()
    tool = files["graph/tool/tool_EX-1.md"]
    assert "## 段落\n\n### tool:EX-1\n\n```text\n說明\n```\n\n出處：[^s1-p1]" in tool  # 併進唯一目標的頁
    own = files["desc/比較.md"]
    assert own.startswith('---\ntype: "passage"\ntitle: "兩個比較"') and "````text\n# 兩個比較\n\n```\n未關閉\n````" in own
    assert "- [tool:EX-1](../graph/tool/tool_EX-1.md)" in own and "- [EX-1/A/z](../table/props.md)" in own  # 指到列：連到表頁
    group = files["desc/_sources/s1.md"]
    assert group.index("第一頁的段落") < group.index("第三頁的段落")  # 依頁碼排序
    assert "[^1]" in group and "[^1]" not in okf._prose(okf.split(group)[1])  # 原文的註腳在圍欄裡，不算違規
    assert "沒有來源位置" in files["desc/_sources/_none.md"]
    assert res["passages"] == {"merged": 1, "own": 1, "grouped": 2, "leaves": 1} and res["skipped"] == {}
    assert "x-kmp-skipped" not in files["index.md"]
    result = ANY.run(None, RECORDS + [rec("u1", "gen/unknown@0", {})], [], {"conversions": [CONV]})
    assert [(c.code, c.target) for c in result.checks] == [("okf_unknown_type", "gen/unknown@0")]
    assert {d.input_id: d.reason for d in result.dropped} == {"n:other": "不在任何一筆 conversions 的來源部件",
                                                               "u1": "不認得的紀錄型別 gen/unknown@0"}


def test_source_text_isolation_and_check():
    """來源內容（圍欄裡、SOURCE 之後、COPIED 的整份檔）的連結與註腳不檢查；轉換產生的照常檢查 [D188]。"""
    head = '---\ntype: "t"\nsources: [{"id": "s-p1", "resource": "kmp:source/s"}]\n---\n\n'
    base = {"index.md": '---\nokf_version: "0.3"\n---\n\n# 部件\n'}
    ok = {"a.md": head + "x[^s-p1]\n\n" + okf.fence("[壞](nope.md)[^9]\n````") + "\n\n[^s-p1]: s\n",
          "b.md": head + okf.SOURCE + "\n[壞](nope.md) [^9] ```",
          "c.md": f'---\ntype: t\nsources: [{{"id": "z", "resource": "/nope.md"}}]\n{okf.COPIED}\n---\n\n[壞](nope.md)[^q]\n',
          "d.md": head + okf.text("[^s-p9] [x](nope.md) a|b \\[^1]") + "\n"}
    assert okf.check(base | ok) == []
    bad = {"a.md": head + "[壞](nope.md)[^9]\n" + okf.SOURCE + "\n"}
    assert okf.check(base | bad) == ["a.md：註腳 [^9] 對不到 sources[].id", "a.md：連結指到不存在的檔：nope.md"]
    assert okf.fence("a ```` b").startswith("`````text\n")


def test_paths_rules():
    """路徑：大小寫、清理後相撞、保留檔名、過長。只由身分的集合決定 [D189、D193]。"""
    cands = {("g", "p", "A"): "p/x/A.md", ("g", "p", "a"): "p/x/a.md", ("g", "p", "a:b"): "p/x/a_b.md", ("g", "p", "a/b"): "p/x/a_b.md",
             ("g", "p", "INDEX"): "p/x/INDEX.md", ("g", "p", "d"): "p/X/d.md", ("f", "p", "x"): "p/x"}
    out = ANY.allocate(cands)
    assert out == ANY.allocate(dict(reversed(cands.items())))
    assert out["g", "p", "A"] == "p/X/A.md" and out["g", "p", "a"].startswith("p/X/a_")  # 只差大小寫：排序最前的保留原名
    assert out["g", "p", "d"] == "p/X/d.md"  # 只差大小寫的目錄併成一個
    assert out["g", "p", "a/b"] == "p/X/a_b.md" and out["g", "p", "a:b"].startswith("p/X/a_b_")
    assert out["g", "p", "INDEX"] == "p/X/INDEX.source.md" and out["f", "p", "x"].startswith("p/x_")  # 檔名與目錄同名
    long = ANY._candidate("p", ["長" * 100] * 3, "鍵" * 300, ".md")
    assert long.startswith("p/_long/") and long.endswith(".md") and len(long.encode()) <= ANY.PATH_MAX
    assert len(okf.safe("長" * 300).encode()) <= okf.SEGMENT_BYTES
    assert ANY.keyorder(["values", "b", "h_1", "a", "id"]) == ["a", "b", "id", "h_1", "values"]  # 與 jsonb 相同


def test_drafts_for_four_parts():
    result = ANY.run(None, RECORDS, [], {"conversions": [CONV]})
    out = result.outputs
    assert {d.payload["part"] for d in out} == {"demo"}  # 發佈時四個部件都以 label 選
    by = lambda t: [d.payload for d in out if d.type == t]
    paths = {f["path"] for f in by("core/file@0")}
    pages = {n["key"]: n for n in by("core/graph.node@0")}
    assert "graph/tool/tool_EX-1" in pages and pages["graph/tool/tool_EX-1"]["refs"] == [{"part": "bundle", "key": "graph/tool/tool_EX-1.md"}]
    edges = {(e["from"], e["to"], e["kind"]) for e in by("core/graph.edge@0")}
    assert ("graph/tool/tool_EX-1", "graph/submodel/sm_EX-1_A", "has_submodel") in edges
    assert ("table/props", "graph/property/el_EX-1_A_z", "links_to") in edges
    assert all(e[0] in pages and e[1] in pages for e in edges)  # 沒有懸空的邊
    assert {c["key"] for c in by("core/chunk@0")} == set(pages) == {r["key"] for r in by("core/row@0")}  # 一頁一點、一段、一列
    assert all(r["key"] in paths for d in out for r in d.payload.get("refs", []))  # refs 只指到 bundle 有的檔
    assert all(d.support for d in out)
    row = next(r for r in by("core/row@0") if r["key"] == "graph/tool/tool_EX-1")["values"]
    assert row == {"id": "graph/tool/tool_EX-1", "path": "graph/tool/tool_EX-1.md", "type": "tool", "title": "EX-1", "source_part": "graph",
                   "sources": 3, "links": 3}


def test_check_reports_violations():
    good = {"index.md": '---\nokf_version: "0.3"\n---\n\n# 部件\n\n* [a](a/index.md)\n', "a/index.md": "# a\n\n* [x](x.md)\n",
            "a/x.md": '---\ntype: "t"\nsources: [{"id": "s-p1", "resource": "kmp:source/s"}]\ngenerated: {"by": "p/1"}\n---\n\nx[^s-p1]\n\n[^s-p1]: s\n'}
    assert okf.check(good) == []
    bad = {"index.md": "---\ntitle: x\n---\n", "a/index.md": '---\ntitle: "a"\n---\n', "a/log.md": "---\na: 1\n---\n",
           "a/x.md": '---\ntype: "t"\nsources: [{"id": "s-p1"}]\ngenerated: {"by": "p"}\n---\n\nx[^s-p2] [y](nope.md)\n',
           "a/y.md": "---\n- a\n---\n", "a/z.md": "沒有 frontmatter\n", "a/w.md": '---\ntype: ""\n---\n',
           "a/v.md": '---\ntype: "t"\nsources: [{"id": "s", "resource": "/nope.md"}]\n---\n'}
    errors = "\n".join(okf.check(bad))
    for expected in ["index.md：根目錄的 index.md 沒有 okf_version", "a/index.md：子目錄的 index.md 不能有 frontmatter",
                     "a/log.md：log.md 不能有 frontmatter", "a/x.md：sources[] 有一筆沒有 resource", "a/x.md：註腳 [^s-p2] 對不到 sources[].id",
                     "a/x.md：generated.by 要寫成 <producer>/<version>", "a/x.md：連結指到不存在的檔：nope.md",
                     "a/y.md：frontmatter 不能確定是 YAML mapping", "a/z.md：不是概念頁", "a/w.md：不是概念頁",
                     "a/v.md：sources[] 的 resource 指到不存在的檔：/nope.md"]:
        assert expected in errors, expected
    assert okf.check({}) == ["index.md：根目錄沒有 index.md"]


def test_writer_helpers():
    assert okf.safe("lot:LT-24107") == "lot_LT-24107" and okf.safe(".hidden") == "_hidden" and okf.safe("批號 A/B") == "批號_A_B"
    assert okf.unreserve("a/index.md") == "a/index.source.md" and okf.unreserve("a/log.md") == "a/log.source.md"
    assert okf.unreserve("a/indexes.md") == "a/indexes.md"
    assert okf.href("a/b/x.md", "c/批號.md") == "../../c/%E6%89%B9%E8%99%9F.md"
    assert okf.actor("core.compose.okf_any", "0.2.0") == "core.compose.okf_any/0.2.0"
    manifest = yaml.safe_load((REPO / "plugins" / "compose_okf_any" / "manifest.yaml").read_text(encoding="utf-8"))
    assert (ANY.NAME, ANY.VERSION) == (manifest["name"], manifest["version"])
