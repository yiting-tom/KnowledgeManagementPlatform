"""MCP search 的三種 mode（keyword、vector、hybrid）與沒有給 mode 時的選擇（D264）：合成的段落與假向量，不連 embedding 服務。

對 deploy/compose.yaml 的 Milvus 執行，未啟動時略過（fixture loc 見 test_formats）。
"""
import socket
import time
import urllib.error

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from kmp_platform import formats, gateway, mcp_server
from samples.graphrag import rag

from .test_formats import SRC_A, item, loc  # noqa: F401（loc 是 fixture）

POST = gateway._post  # fixture art 換掉它之前的那一個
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
    monkeypatch.setattr(gateway, "_post", lambda url, data, headers, timeout=None: sent.append(data) or rag.fake_post(data))
    monkeypatch.setenv("KMP_EMBED_URL", rag.FAKE_URL)
    return sent


def ids(res):
    return [i["item_id"] for i in res["items"]]


def test_three_modes(art):
    sent = art
    keyword = mcp_server.search("t/rag", "O-ring 更換", part="chunks", top_k=3, mode="keyword")
    assert ids(keyword)[0] == "c/0" and not sent  # 關鍵字：不呼叫 embedding
    assert keyword["mode"] == "keyword" and "mode_reason" not in keyword  # 明確指定：沒有原因欄
    vector = mcp_server.search("t/rag", "腔體壓力上限", part="chunks", top_k=3, mode="vector")
    assert vector["mode"] == "vector" and "mode_reason" not in vector
    assert ids(vector)[0] == "c/1" and len(ids(vector)) == 3 and len(sent) == 1  # 向量查：全部都有分數，最近的在前
    hybrid = mcp_server.search("t/rag", "O-ring 更換", part="chunks", top_k=3, mode="hybrid")
    assert hybrid["mode"] == "hybrid" and ids(hybrid)[0] == "c/0" and all(i["artifact"]["part"] == "chunks" for i in hybrid["items"])  # 兩路都排第一：RRF 也第一
    assert len(ids(mcp_server.search("t/rag", "壓力", part="plain", top_k=3))) >= 1  # 沒有向量的部件：關鍵字照常


def test_vector_modes_need_vectors(art):
    for mode in ("vector", "hybrid"):
        with pytest.raises(ToolError, match="plain 沒有建向量"):
            mcp_server.search("t/rag", "壓力", part="plain", mode=mode)
        with pytest.raises(ToolError, match="plain"):
            mcp_server.search("t/rag", "壓力", mode=mode)  # 不給 part：全部檢索部件裡有一個沒有向量
    with pytest.raises(ToolError, match="bad_request: mode"):
        mcp_server.search("t/rag", "壓力", part="chunks", mode="dense")
    assert not art  # 都在呼叫 embedding 之前就拒絕


# ---- 沒有給 mode（D264）----

def test_default_is_vector_when_every_part_has_vectors(art):
    got = mcp_server.search("t/rag", "腔體壓力上限", part="chunks", top_k=3)
    assert got["mode"] == "vector" and "mode_reason" not in got and len(art) == 1
    assert got == mcp_server.search("t/rag", "腔體壓力上限", part="chunks", top_k=3, mode="vector")


def test_default_is_keyword_when_a_part_has_no_vectors(art):
    for part in ("plain", None):  # None：查全部檢索部件，其中一個沒有向量
        got = mcp_server.search("t/rag", "腔體壓力", part=part, top_k=3)
        assert got["mode"] == "keyword" and "plain" in got["mode_reason"] and "chunks" not in got["mode_reason"] and got["items"]
        want = mcp_server.search("t/rag", "腔體壓力", part=part, top_k=3, mode="keyword")
        assert got["items"] == want["items"]
    assert not art  # 不呼叫 embedding


@pytest.fixture
def silent():
    """接受連線但不回應的服務。"""
    with socket.create_server(("127.0.0.1", 0)) as s:
        yield f"http://127.0.0.1:{s.getsockname()[1]}"


@pytest.mark.parametrize("case", ["refused", "silent", "unset", "bad url", "wrong model", "rejected", "not json"])
def test_default_falls_back_to_keyword_when_embedding_is_down(art, silent, monkeypatch, case):
    """任何原因都用關鍵字回答，並寫原因。原因沒有網址。明確指定時照舊報錯。"""
    def reject(url, data, headers, timeout=None):
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
    def not_json(url, data, headers, timeout=None):
        raise ValueError(f"{url} 的回應不是 JSON")
    post = {"wrong model": lambda *a, **k: {"model": "other", "vectors": [[1.0]]}, "rejected": reject, "not json": not_json}.get(case, POST)
    monkeypatch.setattr(gateway, "_post", post)
    monkeypatch.setattr(gateway, "RETRY_WAITS", (3600, 3600))  # 查詢只試一次：重試就會卡住
    monkeypatch.setattr(gateway, "OUTAGE_WAITS", (3600,))
    monkeypatch.setattr(mcp_server, "EMBED_TIMEOUT", 0.3)
    urls = {"refused": "http://127.0.0.1:9", "silent": silent, "bad url": "secret-host/x"}
    monkeypatch.delenv("KMP_EMBED_URL") if case == "unset" else monkeypatch.setenv("KMP_EMBED_URL", urls.get(case, rag.FAKE_URL))
    start = time.monotonic()
    got = mcp_server.search("t/rag", "腔體壓力", part="chunks", top_k=3)
    assert got["mode"] == "keyword" and "embedding" in got["mode_reason"]
    assert not any(w in got["mode_reason"] for w in ("http", "127.0.0.1", "secret-host", "KMP_"))
    assert got["items"] == mcp_server.search("t/rag", "腔體壓力", part="chunks", top_k=3, mode="keyword")["items"]
    for mode in ("vector", "hybrid"):
        with pytest.raises(ToolError, match="^unavailable: 無法把問句轉成向量") as exc:
            mcp_server.search("t/rag", "腔體壓力", part="chunks", mode=mode)
        assert "secret-host" not in str(exc.value) and "http" not in str(exc.value).replace("HTTP", "")
    assert time.monotonic() - start < 5  # 三次查詢各最多等 0.3 秒


def test_query_timeout_is_five_seconds(art, monkeypatch):
    seen = []
    monkeypatch.setattr(gateway, "_post", lambda url, data, headers, timeout=None: seen.append(timeout) or rag.fake_post(data))
    for mode in (None, "vector", "hybrid"):
        mcp_server.search("t/rag", "壓力", part="chunks", mode=mode)
    assert seen == [5, 5, 5]
