"""量測：大的合成成品經通用 OKF Compose 在平台上的轉換與發佈。結果記在 docs/experiments/okf-conversion.md@b7acd51。

    uv run python samples/graphrag/okf_bench.py [small|big|large] [--mcp N] [--dump 檔名]

規模（合成資料，tests/test_okf_any_gen.py 的產生器，種子固定）：
  small  約 5,000 筆來源紀錄
  big    20,292 筆（5,000 點、3,000 列、6,000 檔、500 段，加一份刁鑽的小成品）
  large  約 50,000 筆

做的事：建測試 project okf-bench-<規模> → 放進 60 筆上游紀錄與產生器的紀錄 → 跑 core.compose.okf_any（轉換）→
發佈 okf-bench-<規模>/okf-gen 的四個部件（發佈）→ 經 MCP 各跑 N 次 list、read、search → 刪掉成品與 project。
印出：時間與分段、storage.get 次數、PostgreSQL 增加的大小、記憶體峰值、四個部件的筆數與內容的雜湊。
--dump 把交給 formats.write 的 item（四個部件的內容與每筆的 lineage_ids）寫成 JSON，供修改前後逐位元組比對。
需要三個儲存服務。不呼叫 model，不用 embedding。
"""
import asyncio
import hashlib
import json
import resource
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from kmp_platform import artifact as registry, control, formats, pipeline, storage  # noqa: E402
from kmp_platform.config import pg  # noqa: E402
from samples.graphrag.e2e import _mcp, okf_any_parts  # noqa: E402
import tests.test_okf_any_gen as gen  # noqa: E402

SCALES = {"small": dict(nodes=1000, rows=700, files=1400), "big": {}, "large": dict(nodes=14000, rows=8500, files=17000)}
PLUGIN = "core.compose.okf_any"
T, N = defaultdict(float), defaultdict(int)


def timed(mod, fn, label):
    orig = getattr(mod, fn, None)
    if orig is None:  # 修改前的程式沒有這個函式
        return

    def wrap(*a, **k):
        s = time.perf_counter()
        try:
            return orig(*a, **k)
        finally:
            T[label] += time.perf_counter() - s
            N[label] += 1
    setattr(mod, fn, wrap)
    return orig


def maxrss_mb() -> float:
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return r / 1e6 if sys.platform == "darwin" else r / 1e3  # macOS 以位元組、Linux 以 KB 回報


def db_size() -> int:
    return pg().execute("select pg_database_size(current_database()) as n").fetchone()["n"]


def schema_size(prefix: str) -> int:
    return int(pg().execute("""select coalesce(sum(pg_total_relation_size(c.oid)), 0) as n from pg_class c join pg_namespace s
                           on s.oid = c.relnamespace where c.relkind = 'r' and s.nspname like %s""", (prefix + "%",)).fetchone()["n"])


def records_for(scale: str) -> tuple[list[dict], dict]:
    big, conv = gen.big(**SCALES[scale])
    small, _ = gen.Gen(gen.SEED + 7).build()
    for r in big:
        r["id"] = "b-" + r["id"]
    for r in small:
        r["id"] = "s-" + r["id"]
    return big + small, conv


def shape(r: dict, plugin: str, project: str) -> dict:
    """產生器的紀錄 → 已提交的紀錄的形狀（id 沿用，rev 1）。"""
    fp = "sha256:" + hashlib.sha256(json.dumps([r["type"], r["payload"]], sort_keys=True).encode()).hexdigest()
    return {"id": r["id"], "type": r["type"], "payload": r["payload"], "state": r["state"],
            "lineage": {"support": r["lineage"]["support"], "locators": r["lineage"]["locators"]},
            "acl": {"project": project, "classification": "C"},
            "version": {"rev": 1, "at": "2026-12-18T00:00:00Z", "producer": {"plugin": plugin, "plugin_version": "0", "cfg": "x"},
                        "fingerprint": fp}}


def cleanup(project: str, name: str) -> None:
    registry.drop(name)
    if dp := control.data_project(project):
        storage.drop_project(dp["key"])
        pg().execute("delete from control.data_projects where name = %s", (project,))


def main() -> None:
    args = sys.argv[1:]
    scale = args[0] if args and not args[0].startswith("--") else "big"
    rounds = int(args[args.index("--mcp") + 1]) if "--mcp" in args else 5
    dump = args[args.index("--dump") + 1] if "--dump" in args else None
    project = f"okf-bench-{scale}"
    name = f"{project}/okf-gen"
    control.init()
    pipeline.install_plugin(REPO / "plugins" / "compose_okf_any")
    cleanup(project, name)
    db0 = db_size()
    key = control.create_data_project(project, catalog_listed=False)
    storage.create_project(key)
    try:
        records, conv = records_for(scale)
        gen.legal(records, conv)
        ups = [{"id": f"up:{n}", "type": "gen/up@0", "payload": {}, "state": "active",
                "lineage": {"support": [{"id": "doc-1", "locator": {"page": n % 9 + 1}}], "locators": [{"source": "doc-1", "page": n % 9 + 1}]}}
               for n in range(60)]
        storage.commit(key, "extract", "gen.extract", "u", [shape(r, "gen.extract", project) for r in ups], "fp", "ok", [])
        by_plugin = defaultdict(list)
        for r in records:
            by_plugin[r["version"]["producer"]["plugin"]].append(r)
        for plugin, rs in by_plugin.items():
            storage.commit(key, "compose", plugin, f"p_{plugin}", [shape(r, plugin, project) for r in rs], "fp", "ok", [])
        for a in sorted({r["payload"]["asset"] for r in records if "asset" in r["payload"]}):
            storage.put_blob(key, a, a.encode(), "application/octet-stream")
        pipeline.set_profile(project, {PLUGIN: {"conversions": [conv]}}, by="okf-bench")
        seeded = schema_size(f"dp_{key}")
        print(f"規模 {scale}：來源紀錄 {len(records)} 筆，上游 {len(ups)} 筆，記憶體峰值（建資料後）{maxrss_mb():.0f} MB")

        # ---- 轉換
        m, run, d = pipeline._plugins[PLUGIN]

        def plugin_run(*a, **k):
            s = time.perf_counter()
            try:
                return run(*a, **k)
            finally:
                T["轉換：plugin 本身"] += time.perf_counter() - s
        pipeline._plugins[PLUGIN] = (m, plugin_run, d)
        undo = [(storage, f, timed(storage, f, f"轉換：storage.{f}")) for f in ("records", "get", "latest", "commit")]
        s = time.perf_counter()
        res = pipeline.run_unit(project, PLUGIN, f"p_{key}")
        t_run = time.perf_counter() - s
        pipeline._plugins[PLUGIN] = (m, run, d)
        for mod, f, orig in undo:
            if orig:
                setattr(mod, f, orig)
        rss_run = maxrss_mb()
        converted = schema_size(f"dp_{key}")
        print(f"轉換：{res['status']}，{res['outputs']} 筆輸出，{res['checks']} 項檢查，{t_run:.1f} 秒，記憶體峰值 {rss_run:.0f} MB")

        # ---- 發佈
        for f in ("records", "get"):
            timed(storage, f, f"發佈：storage.{f}")
        timed(registry, "item", "發佈：artifact.item")
        timed(formats, "_check", "發佈：formats._check")
        orig_write, captured = formats.write, {}

        def write(kind, location, items, **k):
            captured[kind] = items
            s = time.perf_counter()
            try:
                return orig_write(kind, location, items, **k)
            finally:
                T[f"發佈：formats.write {kind}"] += time.perf_counter() - s
        formats.write = write
        s = time.perf_counter()
        version = registry.build(name, registry.publish_parts(project, name, okf_any_parts("gen")))  # 發佈的時間含做加工版本
        t_pub = time.perf_counter() - s
        registry.release(name, version, by=project)  # 下面經 MCP 讀
        formats.write = orig_write
        rss_pub = maxrss_mb()
        published = schema_size(f"dp_{key}")
        db1 = db_size()
        print(f"發佈：{name}@{version}，{t_pub:.1f} 秒，記憶體峰值 {rss_pub:.0f} MB")
        print("分段（秒，有重疊）：")
        for k, v in sorted(T.items()):
            print(f"  {k}: {v:.1f}" + (f"（{N[k]} 次）" if N[k] else ""))
        lineage_max = max(len(i["lineage_ids"]) for items in captured.values() for i in items)
        print(f"四個部件的筆數：{ {k: len(v) for k, v in captured.items()} }，lineage_ids 最多 {lineage_max} 個")
        blob = {k: v for k, v in sorted(captured.items())}
        for k, v in blob.items():
            print(f"  {k} 內容的 sha256：{hashlib.sha256(json.dumps(v, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]}")
        if dump:
            Path(dump).write_text(json.dumps(blob, ensure_ascii=False))
        n_sets = pg().execute(f"select count(*) as n from pg_tables where schemaname = 'dp_{key}' and tablename = 'input_sets'").fetchone()["n"]
        sets = pg().execute(f"select count(*) as n from dp_{key}.input_sets").fetchone()["n"] if n_sets else "（沒有這張表）"
        print(f"PostgreSQL：project schema 放入來源後 {seeded / 1e6:.1f} MB，轉換後 {converted / 1e6:.1f} MB（增加 {(converted - seeded) / 1e6:.1f} MB），"
              f"發佈後 {published / 1e6:.1f} MB。整個資料庫增加 {(db1 - db0) / 1e6:.1f} MB。input_sets {sets} 列")

        # ---- MCP
        times = defaultdict(list)

        async def tour():
            async with _mcp([], lambda _: None) as call:
                a = {"artifact": name}
                for _ in range(rounds):
                    for tool, kw in (("list", {"part": "bundle", "prefix": "f/docs"}), ("read", {"part": "bundle", "path": "g/kind0/node-00000.md"}),
                                     ("search", {"part": "search", "text": "段落 42"})):
                        s = time.perf_counter()
                        out = await call(tool, **a, **kw)
                        times[tool].append(time.perf_counter() - s)
                        assert out.get("items"), (tool, out)
        asyncio.run(tour())
        for tool, ts in times.items():
            print(f"MCP {tool}：{len(ts)} 次，中位數 {statistics.median(ts) * 1e3:.0f} ms，最短 {min(ts) * 1e3:.0f} ms，最長 {max(ts) * 1e3:.0f} ms")
    finally:
        cleanup(project, name)
        print(f"清除：{control.data_project(project) is None and registry.parts(name, published=True) is None}，"
              f"資料庫比開始時多 {(db_size() - db0) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
