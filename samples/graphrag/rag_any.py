"""示範：把已建好的 graphrag-demo 的 GraphRAG 與 AAS 兩份成品，經統一 Hybrid Search RAG Compose 各轉成一份檢索成品，再經 MCP 查。
說明見 docs/engineering/04-artifacts-and-mcp.md。要先跑過 `uv run python samples/graphrag/e2e.py build`。

    uv run python samples/graphrag/rag_any.py --fake   # 用假向量（fake-bigram-64），不連 embedding 服務
    uv run python samples/graphrag/rag_any.py          # 要設定 KMP_EMBED_URL：發佈時建真實向量

做的事：設定 core.compose.rag_any 的 conversions（保留 project 其他設定）→ 跑完 pending 的處理單位 → 發佈
graphrag-demo/rag-graphrag、graphrag-demo/rag-aas（每次執行發佈一個新版本；部件 chunks 加上原樣附上的來源部件。
平台另外產生 rag_chunks [D237]，內容涵蓋 chunks 與來源部件，只有它有向量，所以查詢都用它）→
印出段落數、略過的紀錄、一段圖的段落與一段表的列段落的全文 → 經 MCP 以 keyword、vector、hybrid 查，印出目標段落的名次 →
對每種來源型別的第一個命中，用段落的 src 經 follow／traverse／select／read 回到原紀錄。
不刪除、不覆蓋 graphrag-demo 既有的成品。
"""
import asyncio
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from samples.graphrag import rag  # noqa: E402
from samples.graphrag.e2e import PLUGINS, PROJECT, RAG_CONVERSIONS, _mcp, put, rag_any  # noqa: E402

# 每份成品查兩句：（查詢, 目標段落鍵）。目標是 None 時只看命中，不算名次
PROBES = {"graphrag": [("LT-24107", "entities/lot:LT-24107"), (rag.QUESTION, None)],
          "aas": [("aas:EX-06", "structure/aas:EX-06"), ("O-ring 更換週期", None)]}


async def back(call, artifact: str, src: dict) -> None:
    """命中段落的 src → 原紀錄。src.part 是同一份成品裡原樣附上的來源部件。"""
    a = {"artifact": artifact, "part": src["part"]}
    if src["type"] == "graph":
        await call("follow", **a, key=src["key"])
        await call("traverse", **a, start=src["key"], direction="out")
    elif src["type"] == "rdb":
        if "key" in src:
            await call("follow", **a, key=src["key"])
        await call("select", **a, table=src["table"], limit=3)
    elif src["type"] == "files":
        out = await call("read", **a, path=src["path"])
        if "span" in src and out.get("items"):
            s, e = src["span"]
            print(f"  span {s}–{e} 的原文：{out['items'][0]['content']['text'][s:e][:200]!r}")
    elif "key" in src:
        await call("follow", **a, key=src["key"])
    else:
        print(f"  {src['part']} 的這一段沒有鍵：以 src.id {src['id']} 對到原部件的 item_id。MCP 沒有依 item_id 取一筆的工具")


async def tour(artifact: str, probes, fake: bool, show=print) -> tuple[list, dict]:
    """三種 mode 查 rag_chunks，再對每種來源型別的第一個命中回到原紀錄。回傳 [(工具, 參數, 結果)]、{(查詢, mode): (目標的名次, 前 3 個鍵)}。"""
    steps, ranks = [], {}
    server = (str(REPO / "samples" / "graphrag" / "rag.py"), "serve-fake") if fake else ("-m", "kmp_platform.mcp_server")
    async with _mcp(steps, show, server) as call:
        await call("describe", artifact=artifact, part="rag_chunks")
        hits = []
        for text, target in probes:
            for mode in rag.MODES:
                out = await call("search", artifact=artifact, part="rag_chunks", text=text, top_k=10, mode=mode)
                keys = [i["content"]["key"] for i in out.get("items", [])]
                ranks[text, mode] = (keys.index(target) + 1 if target in keys else None, keys[:3])
                hits += out.get("items", [])
        seen = set()
        for i in hits:
            src = i["content"]["src"]
            if src["type"] not in seen:
                seen.add(src["type"])
                print(f"\n== 命中 {i['content']['key']}，src = {src}")
                await back(call, artifact, src)
    return steps, ranks


def main() -> None:
    fake = "--fake" in sys.argv[1:]
    if fake:
        rag.use_fake()
        print(f"使用假向量（{rag.FAKE_MODEL}）：只驗證流程，不評估檢索品質。真實向量沒有驗證")
    elif not os.environ.get("KMP_EMBED_URL"):
        sys.exit("沒有設定 KMP_EMBED_URL；要用假向量時加 --fake")
    from kmp_platform import artifact as registry, control, pipeline, storage
    control.init()
    if not control.data_project(PROJECT):
        sys.exit(f"沒有 data project {PROJECT}：先跑 uv run python samples/graphrag/e2e.py build")
    for name in [*PLUGINS, "compose_rag_any"]:
        pipeline.install_plugin(REPO / "plugins" / name)
    overrides = pipeline._overrides(PROJECT)
    if (overrides.get("core.compose.rag_any") or {}).get("conversions") != RAG_CONVERSIONS:
        pipeline.set_profile(PROJECT, overrides | {"core.compose.rag_any": {"conversions": RAG_CONVERSIONS}}, by="graphrag-demo")
    while todo := pipeline.pending(PROJECT):
        r = pipeline.run_unit(PROJECT, *todo[0])
        print(f"執行 {r['plugin']}：{r['status']}，{r['outputs']} 筆輸出，{r['checks']} 項檢查")
        if r["status"] != "ok":
            raise RuntimeError(r)

    records = storage.records(control.data_project(PROJECT)["key"], "compose")
    _, plugin = pipeline.load_package(REPO / "plugins" / "compose_rag_any")
    for (name, parts), conv in zip(rag_any(PROJECT).items(), RAG_CONVERSIONS):
        version = put(PROJECT, name, parts)  # 下面經 MCP 讀
        res = plugin.convert(records, conv)
        by = {}
        for c in res["chunks"]:
            by[f"{c['src']['part']}（{c['src']['type']}）"] = by.get(f"{c['src']['part']}（{c['src']['type']}）", 0) + 1
        print(f"\n==== 已發佈並 release {name}@{version}：{len(res['chunks'])} 段 {by}，略過 {len(res['skipped'])} 筆"
              + (f"（{sorted(set(res['skipped'].values()))}）" if res["skipped"] else ""))
        print(f"  部件：{'、'.join(p['name'] for p in parts)}，embed_model={registry.parts(name)['parts']['rag_chunks']['embed_model']}")
        for t in ("graph", "rdb"):
            c = next(c for c in res["chunks"] if c["src"]["type"] == t and ("id" in c["src"] or t == "graph"))
            print(f"---- {c['key']} ----\n{c['text']}\nsrc = {c['src']}")
        quiet = lambda s: None if s.startswith(("\n>>> search", "\n>>> describe")) else print(s)  # 回到原紀錄的呼叫才印
        _, ranks = asyncio.run(tour(name, PROBES[conv["label"]], fake, show=quiet))
        print("\n名次（top_k=10。目標不在前 10 時為 None）與前 3 個段落鍵：")
        for (text, mode), (n, top) in ranks.items():
            print(f"  {text[:20]:20} {mode:8} {n}  {top}")


if __name__ == "__main__":
    main()
