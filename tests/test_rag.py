"""MCP search 的三種 mode（keyword、vector、hybrid）：合成的段落與假向量，不連 embedding 服務。

對 deploy/compose.yaml 的 Milvus 執行，未啟動時略過（fixture loc 見 test_formats）。
"""
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from kmp_platform import formats, gateway, mcp_server
from samples.graphrag import rag

from .test_formats import SRC_A, item, loc  # noqa: F401（loc 是 fixture）

TEXTS = ["O-ring 更換週期由 6 個月縮短為 4 個月", "腔體壓力超過上限 85 mTorr", "批號 LT-24107 良率 88.5%"]


@pytest.fixture
def art(loc, monkeypatch):
    """一份成品，兩個 retrieval 部件：chunks 有假向量，plain 沒有。"""
    items = lambda p: [item(f"{p}/{n}", "core/chunk@0", {"text": t}, SRC_A) for n, t in enumerate(TEXTS)]
    chunks, plain = loc("retrieval"), loc("retrieval")
    formats.write("retrieval", chunks, items("c"), dense=[rag.fake_vector(t) for t in TEXTS])
    formats.write("retrieval", plain, items("p"))
    parts = {"chunks": {"type": "retrieval", "location": chunks, "embed_model": rag.FAKE_MODEL},
             "plain": {"type": "retrieval", "location": plain, "embed_model": None}}
    monkeypatch.setattr(mcp_server.registry, "parts", lambda ref: {"name": "t/rag", "version": "1", "project": "t", "parts": parts}
                        if ref == "t/rag" else None)
    sent = []
    monkeypatch.setattr(gateway, "_post", lambda url, data, headers: sent.append(data) or rag.fake_post(data))
    monkeypatch.setenv("KMP_EMBED_URL", rag.FAKE_URL)
    return sent


def ids(res):
    return [i["item_id"] for i in res["items"]]


def test_three_modes(art):
    sent = art
    default = mcp_server.search("t/rag", "O-ring 更換", part="chunks", top_k=3)
    assert default == mcp_server.search("t/rag", "O-ring 更換", part="chunks", top_k=3, mode="keyword") and not sent  # 預設照舊：關鍵字，不呼叫 embedding
    assert ids(default)[0] == "c/0"
    vector = mcp_server.search("t/rag", "腔體壓力上限", part="chunks", top_k=3, mode="vector")
    assert ids(vector)[0] == "c/1" and len(ids(vector)) == 3 and len(sent) == 1  # 向量查：全部都有分數，最近的在前
    hybrid = mcp_server.search("t/rag", "O-ring 更換", part="chunks", top_k=3, mode="hybrid")
    assert ids(hybrid)[0] == "c/0" and all(i["artifact"]["part"] == "chunks" for i in hybrid["items"])  # 兩路都排第一：RRF 也第一
    assert len(ids(mcp_server.search("t/rag", "壓力", part="plain", top_k=3))) >= 1  # 沒有向量的部件：關鍵字照常


def test_vector_modes_need_vectors(art):
    for mode in ("vector", "hybrid"):
        with pytest.raises(ToolError, match="plain 發佈時沒有建向量"):
            mcp_server.search("t/rag", "壓力", part="plain", mode=mode)
        with pytest.raises(ToolError, match="plain"):
            mcp_server.search("t/rag", "壓力", mode=mode)  # 不給 part：全部檢索部件裡有一個沒有向量
    with pytest.raises(ToolError, match="bad_request: mode"):
        mcp_server.search("t/rag", "壓力", part="chunks", mode="dense")
    assert not art  # 都在呼叫 embedding 之前就拒絕
