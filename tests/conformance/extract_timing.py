"""以實際系統只跑 Extract，量測每個 plugin、每個處理單位的耗時與對外呼叫，並核對平行與逐一執行的輸出相同 [D151]。

  source ~/.config/kmp/gateway.env && export KMP_OCR_URL=… && uv run python -m tests.conformance.extract_timing 1 4 1 4 [sample-02.pptx] [plugin 目錄]

每個數字是一次全新的資料管理 project（gateway 快取是空的）：1 是逐一呼叫 run_unit（改動前的做法），其餘是 run_units 的並行度。
每次跑完後清掉該 project 的 record 與執行紀錄（保留快取），以另一種方式在同一個 project 重跑：model 的回覆全部來自快取，
兩次的 record（id、payload、lineage、version 去掉時間）與 checks 必須逐筆相同、順序相同。不同 project 之間的差異另外列出
（model 回覆本身不一定逐字重現）。給了目錄時，以其中的 plugin 取代同名的內建 plugin（試驗改用 ctx.map 的版本）。不經 Densify、Compose、檢索與問答。直接讀資料管理端的儲存，僅供開發時驗證。
"""
import json
import sys
import threading
import time
import uuid
from collections import defaultdict
from pathlib import Path

from kmp_platform import control, driver, gateway, pipeline, storage
from kmp_platform.config import pg

from ..acceptance.helpers import REPO, SAMPLES

here = threading.local()  # 目前執行緒在跑哪個 plugin
units, calls = defaultdict(list), defaultdict(lambda: [0, 0, 0.0])  # (plugin, unit) -> 每次執行的秒數；(plugin, 引擎) -> [次數, 命中快取, 秒]


def _instrument():
    execute, cached = pipeline._execute, gateway._cached

    def timed_execute(project, name, unit, *args):
        here.plugin, t = name, time.time()
        try:
            return execute(project, name, unit, *args)
        finally:
            units[name, unit].append(time.time() - t)

    def timed_cached(project, name, key_parts, cache, send):
        t, sent = time.time(), []
        result = cached(project, name, key_parts, cache, lambda: sent.append(1) or send())
        c = calls[getattr(here, "plugin", "?"), name]
        c[0], c[1], c[2] = c[0] + 1, c[1] + (not sent), c[2] + time.time() - t
        return result
    pipeline._execute, gateway._cached = timed_execute, timed_cached


def extract(project: str, workers: int) -> list[tuple[list[str], float]]:
    """只跑 Extract，回傳每一輪的（plugin, 秒數）。workers 為 1 時逐一呼叫 run_unit。"""
    rounds = []
    while todo := [k for k, st in pipeline.plan(project).items() if st == "pending" and pipeline._plugins[k[0]][0]["stage"] == "extract"]:
        t = time.time()
        if workers == 1:
            for plugin, unit in todo:
                pipeline.run_unit(project, plugin, unit)
        else:
            pipeline.run_units(project, todo, workers=workers)
        rounds.append(([p.removeprefix("core.extract.") for p, _ in todo], time.time() - t))
    return rounds


def dump(project: str, sid: str) -> list[str]:
    """依產生順序的 record 與執行紀錄；來源版本的 id 換成 SRC，供跨 project 比較。"""
    key = control.data_project(project)["key"]
    recs = [{k: v for k, v in r.items() if k != "version"} | {"version": {k: v for k, v in r["version"].items() if k != "at"}}
            for r in storage.records(key, "extract")]
    runs = sorted((r["plugin"], r["unit"], r["status"], r["input_fp"], json.dumps(r["checks"], ensure_ascii=False, sort_keys=True))
                  for r in storage.runs(key, "extract"))
    return [json.dumps(x, ensure_ascii=False, sort_keys=True).replace(sid, "SRC") for x in recs + runs]


def wipe(project: str) -> None:
    key = control.data_project(project)["key"]
    pg().execute(f"delete from dp_{key}.records where stage = 'extract'; delete from dp_{key}.runs where stage = 'extract'")


def diff(a: list[str], b: list[str]) -> str:
    if a == b:
        return "逐筆相同"
    if sorted(a) == sorted(b):
        return f"內容相同但順序不同（{sum(x != y for x, y in zip(a, b))} 處）"
    return f"不同：只在前者 {len(set(a) - set(b))} 筆、只在後者 {len(set(b) - set(a))} 筆（共 {len(a)}／{len(b)} 筆）"


def main(*args: str) -> int:
    sample = next((a for a in args if a.endswith(".pptx")), "sample-02.pptx")
    plan_ = [int(a) for a in args if a.isdigit()] or [1, 4]
    driver.make()
    for path in (Path(a) for a in args if "/" in a and not a.endswith(".pptx")):  # 以另一版 plugin 取代內建的，例如改用 ctx.map 的版本
        for d in sorted(p for p in path.iterdir() if (p / "manifest.yaml").exists()):
            print(f"改用 {pipeline.install_plugin(d)}：{d}")
    _instrument()
    report, dumps, problems = [], {}, 0
    for i, workers in enumerate(plan_):
        units.clear(), calls.clear()
        name = f"dp-par-{workers}-{uuid.uuid4().hex[:8]}"
        system = driver.Platform()
        system.create_data_project(name, catalog_listed=False)
        sid = system.upload(name, SAMPLES / sample, classification="C", owner="conformance")
        t = time.time()
        rounds = extract(name, workers)
        wall = time.time() - t
        fresh = dump(name, sid)
        print(f"\n== 第 {i + 1} 次：並行度 {workers}（{name}）：牆鐘 {wall:.1f}s，{len(rounds)} 輪 {"、".join(f"{'+'.join(p)} {r:.1f}s" for p, r in rounds)}，record 與執行紀錄 {len(fresh)} 筆")
        for (plugin, unit), secs in sorted(units.items(), key=lambda x: -sum(x[1])):
            sec = " + ".join(f"{x:.1f}" for x in secs) + "s"
            used = "；".join(f"{m} {n} 次（快取 {h}）{s:.1f}s" for (p, m), (n, h, s) in calls.items() if p == plugin)
            print(f"   {sec:>14s}  {plugin:28s} {unit}  {used}")
        print(f"   plugin 執行時間合計 {sum(map(sum, units.values())):.1f}s；對外呼叫合計 {sum(c[2] for c in calls.values()):.1f}s")
        report.append({"workers": workers, "project": name, "wall": wall, "rounds": rounds,
                       "units": {f"{p}:{u}": s for (p, u), s in units.items()},
                       "calls": {f"{p}:{m}": c for (p, m), c in calls.items()}})
        # 同一個 project、全部吃快取，換另一種方式重跑：輸出必須逐筆相同
        other = 4 if workers == 1 else 1
        wipe(name)
        t = time.time()
        extract(name, other)
        replay = dump(name, sid)
        verdict = diff(fresh, replay)
        problems += verdict != "逐筆相同"
        print(f"   同一 project 以並行度 {other} 重跑（全部吃快取，{time.time() - t:.1f}s）：{verdict}")
        if fresh != replay:
            for x, y in zip(fresh, replay):
                if x != y:
                    print(f"      前：{x[:300]}\n      後：{y[:300]}")
                    break
        report[-1]["replay"] = verdict
        if dumps:
            first = next(iter(dumps.values()))
            # id 的雜湊含來源版本的 id，跨 project 只比內容（type 與 payload）
            content = lambda d: sorted(json.dumps([(x := json.loads(r)).get("type"), x.get("payload")], ensure_ascii=False, sort_keys=True)
                                       for r in d if r.startswith("{"))
            print(f"   與第 1 次（不同 project，model 重新回答）比內容：{diff(content(first), content(fresh))}")
        dumps[name] = fresh
    (REPO / "out").mkdir(exist_ok=True)
    (REPO / "out" / "extract-timing.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
