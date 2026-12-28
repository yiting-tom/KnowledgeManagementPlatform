"""Naive RAG 與 Hybrid Search RAG：同一個問題用 keyword、vector、hybrid 三種 mode 經 MCP 查詢，印出結果比較。
說明見 docs/interfaces/naive-and-hybrid-rag-artifacts.md。

    uv run python samples/graphrag/rag.py           # 內建 plugin 路徑：在 graphrag-demo 補發佈 naive-rag、hybrid-rag（已發佈就不動），再比較
    uv run python samples/graphrag/rag.py service   # 服務 + Dagster 路徑：跑 e2e_service（會清掉並重建 graphrag-svc-demo），再比較
    加 --fake：用假向量，不連 embedding 服務。沒加 --fake 時要設定 KMP_EMBED_URL。

內建路徑要先跑過 e2e.py build（兩份成品用的是 core.compose.chunks 與 core.compose.graphrag 已有的輸出）。
"""
import asyncio
import hashlib
import json
import math
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from samples.graphrag import e2e  # noqa: E402

QUESTION = "壓力上限警報要調成多少？"
MODES = ("keyword", "vector", "hybrid")
# FAKE_URL 不會真的連線（_post 被換掉）。用 IP 不用主機名稱：曾用 fake-embed.invalid 實測，
# 在 macOS 上註冊服務（會解析各端點）之後啟動的子行程都 segfault。原因沒有查明。
FAKE_MODEL, FAKE_URL, DIM = "fake-bigram-64", "http://127.0.0.1:9", 64


def fake_vector(text: str) -> list[float]:
    """假向量：字元二元組雜湊到 64 維，再正規化。決定性，只反映字面重疊。
    ponytail: 不是語意向量，只供示範與測試；真實向量來自 KMP_EMBED_URL 的 bge-m3。"""
    v = [0.0] * DIM
    for a, b in zip(text, text[1:]):
        v[hashlib.md5((a + b).encode()).digest()[0] % DIM] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def fake_post(data: bytes) -> dict:
    """embedding 服務 POST /embed 的假回應。"""
    return {"model": FAKE_MODEL, "vectors": [fake_vector(t) for t in json.loads(data)["texts"]]}


def use_fake() -> None:
    """這個行程的 embedding 呼叫改用假向量；其他對外呼叫照舊。"""
    from kmp_platform import gateway
    os.environ |= {"KMP_EMBED_URL": FAKE_URL, "KMP_EMBED_MODEL": FAKE_MODEL}
    real = gateway._post
    gateway._post = lambda url, data, headers, **kw: fake_post(data) if url.startswith(FAKE_URL) else real(url, data, headers, **kw)


def rag_artifacts(project: str) -> dict[str, list[dict]]:
    return {n: p for n, p in e2e.others(project).items() if n.endswith("-rag")}


async def tour_rag(project: str = e2e.PROJECT, show=print, fake: bool = False) -> list[tuple[str, dict, dict]]:
    """三種 mode 查 hybrid-rag，vector 查 naive-rag，再讀命中段落的來源檔。不給 part：查平台產生的 rag_chunks，只有它有向量 [D237]。回傳 [(工具, 參數, 結果)]。"""
    steps, naive, hybrid = [], f"{project}/naive-rag", f"{project}/hybrid-rag"
    server = (str(Path(__file__).resolve()), "serve-fake") if fake else ("-m", "kmp_platform.mcp_server")
    async with e2e._mcp(steps, show, server) as call:
        await call("describe", artifact=hybrid)
        hits = {mode: await call("search", artifact=hybrid, text=QUESTION, top_k=3, mode=mode) for mode in MODES}
        await call("search", artifact=naive, text=QUESTION, top_k=3, mode="vector")
        await call("search", artifact=naive, text=QUESTION, top_k=3)  # 不給 mode：rag_chunks 有向量，所以用向量 [D264]
        source = hits["keyword"]["items"][0]["locators"][0]["source"]
        await call("read", artifact=hybrid, part="sources", path=f"{source}.md")  # 段落出處的來源 id 就是 sources 的檔名
        await call("search", artifact=f"{project}/graphrag", part="passages", text=QUESTION, mode="vector")  # 第一階段的部件沒有向量：錯誤
    return steps


def compare(steps, show=print) -> None:
    show(f"\n問題：{QUESTION}")
    for tool, args, out in steps:
        if tool == "read":
            show(f"\n[{args['artifact']} {args['part']} read {args['path']}] {out['items'][0]['content']['total']} 字，"
                 f"第一行：{out['items'][0]['content']['text'].splitlines()[0]}")
        if tool != "search":
            continue
        show(f"\n[{args['artifact']} {args.get('part', 'rag_chunks')} mode={args.get('mode') or '（預設）' + out.get('mode', '')}]")
        if "error" in out:
            show(f"  {out['error']}")
        for n, i in enumerate(out.get("items", []), 1):
            loc = i["locators"][0]
            show(f"  {n}. score {i['score']:.4f}  {loc['source']} 第 {loc['page']} 頁  {i['content']['text'].splitlines()[0][:40]}")


def publish_builtin(project: str = e2e.PROJECT, show=print) -> None:
    from kmp_platform import artifact as registry, formats
    if not registry.parts(e2e.ARTIFACT, published=True):
        sys.exit("graphrag-demo 還沒建：先跑 uv run python samples/graphrag/e2e.py build")
    for name, parts in rag_artifacts(project).items():
        if found := registry.parts(name):
            show(f"{name}@{found['version']} 已 release，不重建")
        else:
            show(f"已發佈並 release {name}@{e2e.put(project, name, parts)}")
        for part, p in registry.parts(name)["parts"].items():
            show(f"  {part}（{p['type']}）：{p['location']}  embed_model={p['embed_model']}  {formats.describe(p['type'], p['location'], ())}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["serve-fake"]:  # tour_rag 以子行程啟動：接上假向量的同一個 MCP server
        use_fake()
        from kmp_platform.mcp_server import server
        server.run("stdio")
        sys.exit(0)
    fake = "--fake" in args
    if fake:
        use_fake()
        print(f"示範使用假向量（{FAKE_MODEL}），真實 Embedding 未驗證")
    elif not os.environ.get("KMP_EMBED_URL"):
        sys.exit("沒有設定 KMP_EMBED_URL；要用假向量時加 --fake")
    from kmp_platform import control
    control.init()
    if "service" in args:
        import dagster as dg
        from samples.graphrag import e2e_service
        e2e_service.clean()
        with dg.DagsterInstance.ephemeral() as instance:
            e2e_service.run(instance=instance)
        project = e2e_service.PROJECT
    else:
        project = e2e.PROJECT
        publish_builtin(project)
    compare(asyncio.run(tour_rag(project, show=lambda _: None, fake=fake)))
