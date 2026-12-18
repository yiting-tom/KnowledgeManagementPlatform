"""以 Dagster 排程、呼叫、監控 plugin（run-on-dagster）。

每個 plugin 一個 asset，key 為 [<階段>, <plugin 名稱的 . 換成 _>]；所有 asset 共用一個動態分割，分割鍵是 <project>/<處理單位>。
一次執行 ＝ 一個 plugin × 一個處理單位，呼叫平台的 pipeline.run_unit；服務型 plugin 由平台送 POST /run。
「要不要執行」由平台的 plan 決定，Dagster 只排程與呈現 [D112]。metadata 與失敗的描述只有名稱、狀態、筆數與 check 的 code。
"""
import os
from fnmatch import fnmatchcase
from pathlib import Path

import dagster as dg

from kmp_platform import control, driver, pipeline, services, storage

PARTITIONS = dg.DynamicPartitionsDefinition(name="kmp_units")
ACQUIRE = dg.AssetKey(["acquire", "core_acquire_upload"])


def load_platform(plugins: list[str] | None = None) -> None:
    """裝好 plugin 與已註冊的服務。plugins 是 plugins/ 下的目錄名稱；None 時與 driver.make() 相同（全部內建 plugin）。"""
    if plugins is None:
        driver.make()
        return
    control.init()
    for name in plugins:
        pipeline.install_plugin(Path(driver.PLUGINS) / name)
    services.load()


def asset_key(name: str) -> dg.AssetKey:
    return dg.AssetKey([pipeline._plugins[name][0]["stage"], name.replace(".", "_")])


def _upstream(name: str) -> list[dg.AssetKey]:
    """輸出與它的輸入 type 相符的 plugin：同階段的，加上框架交給它的上游階段（與 pipeline._inputs 相同：往前找到最近一個有 plugin
    的階段，Cluster、Synthesize 疊在單元之上所以繼續往前）。讀來源版本的是 Acquire。只用於畫圖。"""
    manifest = pipeline._plugins[name][0]
    ups = {asset_key(n) for n in pipeline._deps(manifest["stage"])[name]}
    for prev in reversed(pipeline.STAGES[1:pipeline.STAGES.index(manifest["stage"])]):
        here = [n for n, p in pipeline._plugins.items() if p[0]["stage"] == prev]
        ups |= {asset_key(n) for n in here if pipeline._matches(pipeline._plugins[n][0], manifest)}
        if here and prev not in ("cluster", "synthesize"):
            break
    if any(fnmatchcase("core/source@1", t) for t in manifest["input_types"]):
        ups.add(ACQUIRE)
    return sorted(ups, key=str) or [ACQUIRE]


def split(partition_key: str) -> tuple[str, str]:
    project, unit = partition_key.rsplit("/", 1)  # 處理單位的 id 不含 /
    return project, unit


def _asset(name: str) -> dg.AssetsDefinition:
    stage = pipeline._plugins[name][0]["stage"]

    @dg.asset(key=asset_key(name), deps=_upstream(name), partitions_def=PARTITIONS, group_name=stage,
              kinds={"service"} if getattr(pipeline._plugins[name][1], "service", None) else {"python"})
    def run(context: dg.AssetExecutionContext) -> dg.MaterializeResult:
        project, unit = split(context.partition_key)
        if (name, unit) not in pipeline.plan(project):  # 空格（例如文件分割上的 project 單位 plugin）：不執行
            return dg.MaterializeResult(metadata={"project": project, "plugin": name, "unit": unit, "status": "not_applicable"})
        try:
            res = pipeline.run_unit(project, name, unit)
        except services.ServiceUnavailable as exc:
            raise dg.Failure(description=f"ServiceUnavailable：{exc.name}（{exc.reason}）") from None
        except Exception as exc:  # 平台本身的錯誤：只留類別，訊息可能含內容
            raise dg.Failure(description=type(exc).__name__) from None
        meta = {"project": project} | {k: res[k] for k in ("plugin", "stage", "unit", "status", "outputs", "checks")}
        if res["status"] != "ok":
            key = control.data_project(project)["key"]
            codes = sorted({c["code"] for r in storage.runs(key, stage) if (r["plugin"], r["unit"]) == (name, unit) for c in r["checks"]
                            if c["level"] == "error"})
            raise dg.Failure(description=f"{name} {unit}：{'、'.join(codes)}", metadata=meta)
        return dg.MaterializeResult(metadata=meta)
    return run


def run_requests(projects: list[str] | None = None, keys: set | None = None) -> tuple[list[dg.RunRequest], list[str]]:
    """觸發用 sensor 的內容：（執行請求, 用到的分割鍵）。服務不在線的項目不回報（run-on-dagster design 4）。"""
    reqs, parts = [], []
    for project in control.data_projects() if projects is None else projects:
        for name, unit, token in pipeline.pending_runs(project):
            key, pk = asset_key(name), f"{project}/{unit}"
            if keys is not None and key not in keys:  # 註冊之後、重新載入之前：Dagster 還沒有它的 asset
                continue
            run_key = f"{key.to_user_string()}:{pk}:{token}"
            if getattr(pipeline._plugins[name][1], "service", None):
                st = services.status(name)
                if not st or st["status"] != "up":
                    continue
                run_key += f":{st['up_since'].isoformat()}"  # 恢復在線後 run key 改變，未提交的單位再觸發一次
            reqs.append(dg.RunRequest(run_key=run_key, partition_key=pk, asset_selection=[key]))
            parts.append(pk)
    return reqs, sorted(set(parts))


def definitions(plugins: list[str] | None = None, projects: list[str] | None = None) -> dg.Definitions:
    load_platform(plugins)
    names = sorted(pipeline._plugins, key=lambda n: (pipeline.STAGES.index(pipeline._plugins[n][0]["stage"]), n))
    assets = [_asset(n) for n in names]
    keys = {asset_key(n) for n in names}

    @dg.sensor(name="kmp_trigger", minimum_interval_seconds=30, asset_selection=sorted(keys, key=str))
    def trigger(context: dg.SensorEvaluationContext):
        reqs, parts = run_requests(projects, keys)
        new = [p for p in parts if not context.instance.has_dynamic_partition(PARTITIONS.name, p)]
        return dg.SensorResult(run_requests=reqs, dynamic_partitions_requests=[PARTITIONS.build_add_request(new)] if new else [])

    @dg.sensor(name="kmp_health", minimum_interval_seconds=60)
    def health(context: dg.SensorEvaluationContext):
        bad = [f"{n}: {s}" for n in services.names() if (s := services.check_service(n)) != "up"]
        return dg.SkipReason(("不在線或需重新註冊：" + "；".join(bad)) if bad else "全部在線")

    acquire = dg.AssetSpec(ACQUIRE, group_name="acquire", description="上傳由平台的 API 進行，不由 Dagster 執行")
    return dg.Definitions(assets=[acquire, *assets], sensors=[trigger, health])


def env_list(var: str) -> list[str] | None:
    return [x for x in os.environ[var].split(",") if x] if os.environ.get(var) else None
