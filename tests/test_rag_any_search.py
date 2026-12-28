"""檢索檢查 [D209]：統一 Hybrid Search RAG Compose 的段落寫進檢索索引後，已知答案在 keyword、vector、hybrid 三種 mode 的名次。

合成成品放進三個已知答案：一個點的鍵、一列的值、長 .md 後段的一句，加上相近的干擾項。段落經 formats.write 寫進 Milvus，
經 MCP 的 search 查。向量用 samples/graphrag/rag.py 的假向量（fake-bigram-64，只反映字面重疊）：只驗證流程，不評估品質。
通過條件：keyword 第 1，hybrid 前 3。vector 只記錄名次。對 deploy/compose.yaml 的 Milvus 執行，未啟動時略過。

    uv run pytest -q -s tests/test_rag_any_search.py   # -s 印出名次
"""
import random

import pytest

from kmp import chunking
from kmp_platform import formats, gateway, mcp_server, pipeline
from samples.graphrag import rag

from .acceptance.helpers import REPO
from .test_formats import loc  # noqa: F401 （fixture）

_, RAG = pipeline.load_package(REPO / "plugins" / "compose_rag_any")
P = "demo.compose.provider"
SENTENCE = "真空泵的保養間隔由十二週改為十八週"
QUERIES = {"node": "tool:QX-7781", "row": "ZK-55023", "md": "真空泵保養間隔改為十八週"}


def rec(rid, type_, payload, page=1):
    return {"id": rid, "type": type_, "payload": payload, "state": "active", "version": {"rev": 1, "producer": {"plugin": P}},
            "lineage": {"locators": [{"source": "v_rag0000000a", "page": page, "kind": "slide"}]}}


def corpus():
    """合成成品：graph（設備）、rdb（批號）、files（長的 .md）。每個答案都有字面相近的干擾項。
    .md 的填充句只用與查詢無關的詞，干擾句「真空泵的保養紀錄每月檢查一次」放在其他五份的同一個位置。"""
    rng = random.Random(7)
    words = ["腔體", "壓力", "晶圓", "蝕刻", "溫度", "警報", "檢查", "更換", "流量", "良率", "氣體", "電極", "配方", "製程"]
    filler = lambda n: "".join("".join(rng.sample(words, 3)) + "。" for _ in range(n))
    out = []
    for i in range(1, 21):
        k = f"tool:QX-77{80 + i:02d}"
        out.append(rec(f"n{i}", "core/graph.node@0", {"key": k, "kind": "tool", "props": {"name": f"蝕刻機 QX-77{80 + i:02d}", "bay": f"B{i % 4}"}}))
        if i > 1:
            out.append(rec(f"e{i}", "core/graph.edge@0", {"from": k, "to": "tool:QX-7781", "kind": "backup_of", "props": {}}))
    for i in range(40):
        out.append(rec(f"r{i}", "core/row@0", {"table": "lots", "key": f"LT-{1000 + i}",
                                               "values": {"batch": f"ZK-{55000 + i:05d}", "yield": round(90 + i / 10, 1), "tool": f"QX-77{81 + i % 20}"},
                                               "labels": {"batch": "批次", "yield": "良率"}}))
    for i in range(6):
        body = f"# 保養手冊 {i}\n\n" + filler(150) + "\n\n## 真空泵\n\n" + filler(120)
        if i == 3:
            body += SENTENCE + "。" + filler(40)
        else:
            body += "真空泵的保養紀錄每月檢查一次。" + filler(40)
        out.append(rec(f"f{i}", "core/file@0", {"path": f"manuals/m{i}.md", "media_type": "text/markdown", "text": body}))
    conv = {"label": "probe", "sources": [{"name": "eq", "type": "graph", "composer": P}, {"name": "lots", "type": "rdb", "composer": P},
                                          {"name": "manuals", "type": "files", "composer": P}]}
    return out, conv


def targets(res):
    """每個答案的目標段落鍵（.md 的那一句可能落在兩段的重疊裡，兩段都算）。"""
    md = {c["key"] for c in res["chunks"] if SENTENCE in c["text"]}
    return {"node": {"eq/tool:QX-7781"}, "row": {"lots/lots/LT-1023"}, "md": md}


@pytest.fixture
def indexed(loc, monkeypatch):  # noqa: F811
    records, conv = corpus()
    res = RAG.convert(records, conv)
    out = RAG.drafts(res, conv["label"])
    sup = {c["key"]: c["support"] for c in res["chunks"]}
    items = [{"rid": f"c{n:05d}", "type": d.type, "payload": d.payload, "classification": "C", "source_project": "t", "review": "auto-passed",
              "state": "active", "locators": chunking.locators(sup[d.payload["key"]]), "lineage": {},
              "lineage_ids": [f"c{n:05d}", *(s["id"] for s in d.support)]} for n, d in enumerate(out)]
    where = loc("retrieval")
    formats.write("retrieval", where, items, dense=[rag.fake_vector(i["payload"]["text"]) for i in items])
    parts = {"chunks": {"type": "retrieval", "location": where, "embed_model": rag.FAKE_MODEL}}
    monkeypatch.setattr(mcp_server.registry, "parts", lambda ref: {"name": "t/rag-probe", "version": "1", "project": "t", "parts": parts}
                        if ref == "t/rag-probe" else None)
    monkeypatch.setattr(gateway, "_post", lambda url, data, headers, timeout=None: rag.fake_post(data))
    monkeypatch.setenv("KMP_EMBED_URL", rag.FAKE_URL)
    return res


def rank(res, want: set) -> int | None:
    keys = [i["content"]["key"] for i in res["items"]]
    return next((n for n, k in enumerate(keys, 1) if k in want), None)


def test_known_answers_rank(indexed):
    want, ranks = targets(indexed), {}
    assert len(want["md"]) >= 1 and all(k.startswith("manuals/manuals%2Fm3.md/s2") for k in want["md"])  # 後段那一節
    for name, q in QUERIES.items():
        for mode in rag.MODES:
            ranks[name, mode] = rank(mcp_server.search("t/rag-probe", q, part="chunks", top_k=10, mode=mode), want[name])
    print("\n" + "\n".join(f"{n:5} {m:8} " + (f"第 {r} 名" if r else "未進前 10 名") for (n, m), r in ranks.items()))
    for name in QUERIES:
        assert ranks[name, "keyword"] == 1, (name, ranks)
        assert ranks[name, "hybrid"] is not None and ranks[name, "hybrid"] <= 3, (name, ranks)
    hit = mcp_server.search("t/rag-probe", QUERIES["row"], part="chunks", top_k=1)["items"][0]["content"]
    assert hit["src"] == {"part": "lots", "type": "rdb", "table": "lots", "key": "LT-1023", "id": "r23"}  # 命中後用 src 回到原紀錄
