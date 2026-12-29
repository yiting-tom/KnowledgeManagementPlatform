"""示範：把已建好的 graphrag-demo 的 GraphRAG 與 AAS 兩份成品，經通用 OKF Compose 各轉成一份 OKF 成品，再經 MCP 讀。
說明見 docs/engineering/04-artifacts-and-mcp.md。要先跑過 `uv run python samples/graphrag/e2e.py build`。

    uv run python samples/graphrag/okf_any.py

做的事：設定 core.compose.okf_any 的 conversions（保留 project 其他設定）→ 跑完 pending 的處理單位 → 發佈
graphrag-demo/okf-graphrag、graphrag-demo/okf-aas（每次執行發佈一個新版本）→ 印出頁數、附件數、四個部件的筆數、併入的葉子數、
段落的去處、OKF 檢查的違規數、表頁的欄序在平台上與在記憶體中是否相同、一張概念頁的全文 → 經 MCP 跑一輪 list／read／traverse／select。
不刪除、不覆蓋 graphrag-demo 既有的成品（graphrag、okf、aas、naive-rag、hybrid-rag）。
"""
import asyncio
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from samples.graphrag.e2e import CONVERSIONS, PLUGINS, PROJECT, okf_any, put, tour_okf_any  # noqa: E402

START = {"graphrag": "entities/lot/lot_LT-24107.md", "aas": "structure/shell/aas_EX-06.md"}  # 印出與 MCP 讀的概念頁


def main() -> None:
    from kmp import okf
    from kmp_platform import artifact as registry, control, pipeline, storage
    control.init()
    if not control.data_project(PROJECT):
        sys.exit(f"沒有 data project {PROJECT}：先跑 uv run python samples/graphrag/e2e.py build")
    for name in PLUGINS:
        pipeline.install_plugin(REPO / "plugins" / name)
    overrides = pipeline._overrides(PROJECT)
    if (overrides.get("core.compose.okf_any") or {}).get("conversions") != CONVERSIONS:
        pipeline.set_profile(PROJECT, overrides | {"core.compose.okf_any": {"conversions": CONVERSIONS}}, by="graphrag-demo")
    while todo := pipeline.pending(PROJECT):
        r = pipeline.run_unit(PROJECT, *todo[0])
        print(f"執行 {r['plugin']}：{r['status']}，{r['outputs']} 筆輸出，{r['checks']} 項檢查")
        if r["status"] != "ok":
            raise RuntimeError(r)

    records = storage.records(control.data_project(PROJECT)["key"], "compose")
    _, plugin = pipeline.load_package(REPO / "plugins" / "compose_okf_any")
    for (name, parts), conv in zip(okf_any(PROJECT).items(), CONVERSIONS):
        version = put(PROJECT, name, parts)  # 下面經 MCP 讀
        files = {r["payload"]["path"]: r["payload"].get("text") for r in registry._select(records, parts[0])}
        heads = {p: okf.parse(okf.split(t)[0] or "") for p, t in files.items() if p.endswith(".md") and not p.endswith("index.md")}
        print(f"\n==== 已發佈並 release {name}@{version}（來源：{'、'.join(s['name'] for s in conv['sources'])}）")
        print(f"概念頁 {len(heads)} 頁，附件 {sum(not p.endswith('.md') for p in files)} 個，index.md {sum(p.endswith('index.md') for p in files)} 個，"
              f"併入的葉子 {sum(len(h.get('x-kmp-merged') or []) for h in heads.values())} 個")
        for p in parts:
            print(f"  {p['name']:8} {p['type']:10} {len(registry._select(records, p)):4} 筆")
        violations = okf.check(files)
        print(f"OKF 檢查的違規：{len(violations)}" + "".join(f"\n  {v}" for v in violations[:10]))
        skipped = okf.parse(okf.split(files["index.md"])[0]).get("x-kmp-skipped")
        print(f"沒有轉換的部件：{skipped or '無'}")
        res = plugin.convert(records, conv)
        n = res["passages"]
        print(f"段落：併入 {n['merged']} 段，自成一頁 {n['own']} 段，依來源分組 {n['grouped']} 頁")
        # 在記憶體中，提供者寫出的 values 鍵順序可能與平台讀回（jsonb）的不同：把每列的鍵倒過來再轉一次，表頁要一字不差 [D193]
        flipped = [r | {"payload": r["payload"] | {"values": dict(reversed(r["payload"]["values"].items()))}} if r["type"] == "core/row@0" else r
                   for r in records]
        tables = [p for p, page in res["pages"].items() if page["type"] == "table"]
        mem = plugin.bundle(plugin.convert(flipped, conv))
        print(f"表頁 {len(tables)} 張，欄序在平台上與在記憶體中相同：{all(files[p] == mem[p] for p in tables)}")
        print(f"---- {START[conv['label']]} ----\n{files.get(START[conv['label']])}")
        asyncio.run(tour_okf_any(name, START[conv["label"]]))


if __name__ == "__main__":
    main()
