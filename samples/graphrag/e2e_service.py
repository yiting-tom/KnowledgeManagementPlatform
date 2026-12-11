"""端到端（提供者的服務 + Dagster）：啟動 GraphRAG、OKF、AAS 三個服務 → 註冊 → 上傳樣本 → 以 Dagster materialize → 發佈五份成品 → 經 MCP 查詢。

與 e2e.py 的差別：三個 Compose 不是內建 plugin，而是以範本（packages/kmp-service）啟動的服務 graphrag.compose.graphrag、
graphrag.compose.okf、graphrag.compose.aas（程式是 plugins/ 下的同一份）；pipeline 由 Dagster 的 asset 執行，不是迴圈。
要 deploy/compose.yaml 起的三個儲存，不呼叫任何 model。

    uv run python samples/graphrag/e2e_service.py          # 全部跑一次；已存在時先清掉。結束時停掉服務並移除註冊
    uv run python samples/graphrag/e2e_service.py keep     # 同上，但結束時留下三個服務與註冊：重載 dagster dev 後 asset 圖有三個服務型 Compose
    uv run python samples/graphrag/e2e_service.py clean    # 刪掉示範的 data project、全部成品與服務註冊

DAGSTER_HOME 有設定時，執行紀錄寫進那個 instance，之後 dagster dev 看得到；沒有設定時用暫時的 instance。
"""
import asyncio
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from samples.graphrag import e2e  # noqa: E402
from samples.graphrag.e2e import SAMPLES, tour, tour_aas, tour_okf  # noqa: E402

PROJECT, ARTIFACT, SERVICE = "graphrag-svc-demo", "graphrag-svc-demo/graphrag", "graphrag.compose.graphrag"
BUILTIN = ["extract_pptx", "extract_blocks", "densify_basic", "compose_chunks"]  # 都不呼叫 model
SERVICE_DIR = REPO / "samples" / "graphrag" / "service"
# 服務目錄 -> 服務名稱；內建的 core.compose.<x> 換成服務 graphrag.compose.<x>
SERVICES = {SERVICE_DIR: SERVICE, REPO / "samples" / "graphrag" / "service_okf": "graphrag.compose.okf",
            REPO / "samples" / "graphrag" / "service_aas": "graphrag.compose.aas"}
_as_service = lambda parts: [p | {"composer": p["composer"].replace("core.", "graphrag.")} if p["composer"] != "core.compose.chunks" else p
                             for p in parts]
PARTS = _as_service(e2e.PARTS)


def others(project: str) -> dict[str, list[dict]]:
    return {name: _as_service(parts) for name, parts in e2e.others(project).items()}


def start_service(port: int = 0, path: Path = SERVICE_DIR, detach: bool = False) -> tuple[subprocess.Popen, str]:
    """以範本啟動一個服務（另一個行程），回傳（行程, 網址）。port 為 0 時找一個空的埠。detach 時另開 session，本行程結束後服務照跑。"""
    if not port:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, "-m", "kmp_service", str(path), "--port", str(port)],
                            stdout=subprocess.PIPE, text=True, cwd=REPO, start_new_session=detach)
    proc.stdout.readline()  # 「serving … on http://…」：印出後就在聽
    return proc, f"http://127.0.0.1:{port}"


def materialize(project: str, instance, show=print) -> list[tuple[str, str, str]]:
    """輪流評估觸發用的 sensor、執行它請求的 asset，直到沒有請求。回傳 [(asset, 分割, 狀態)]。"""
    import dagster as dg
    from kmp_dagster import PARTITIONS, definitions
    defs = definitions(BUILTIN, [project])
    trigger, done = defs.resolve_sensor_def("kmp_trigger"), []
    while True:
        result = trigger(dg.build_sensor_context(instance=instance))
        for req in result.dynamic_partitions_requests or []:
            instance.add_dynamic_partitions(PARTITIONS.name, list(req.partition_keys))
        if not result.run_requests:
            return done
        for req in result.run_requests:
            res = dg.materialize(defs.assets, selection=req.asset_selection, partition_key=req.partition_key, instance=instance,
                                 raise_on_error=False, run_config={"loggers": {"console": {"config": {"log_level": "WARNING"}}}})
            mat = [e.materialization.metadata for e in res.get_asset_materialization_events()]
            status = mat[0]["status"].value if mat else "failed"
            outputs = mat[0]["outputs"].value if mat else "-"
            done.append((req.asset_selection[0].to_user_string(), req.partition_key, status))
            show(f"  {req.asset_selection[0].to_user_string():34} {req.partition_key:40} {status:6} outputs={outputs}")


def run(project: str = PROJECT, artifact: str = ARTIFACT, show=print, instance=None, keep: bool = False) -> str:
    """服務 → 註冊 → 上傳 → Dagster → 發佈全部成品。回傳 GraphRAG 成品的版本。結束時停掉服務、移除註冊（成品與 project 留著）。
    keep 時服務與註冊都留著。"""
    import dagster as dg
    from kmp_dagster import load_platform
    from kmp_platform import artifact as registry, control, pipeline, services, storage
    from kmp_platform.config import pg

    base = int(os.environ.get("KMP_DEMO_PORT", "8091")) if project == PROJECT else 0
    procs = []
    try:
        for n, path in enumerate(SERVICES):
            procs.append(start_service(base + n if base else 0, path, detach=keep))
            show(f"[1] 服務已啟動：{procs[-1][1]}（python -m kmp_service {path.relative_to(REPO)}）")
        load_platform(BUILTIN)
        storage.create_project(control.create_data_project(project, catalog_listed=False))
        for _, url in procs:
            name = services.register_service(url, project=project, timeout=60, by="graphrag-demo")
            manifest = pipeline._plugins[name][0]
            show(f"[2] 已註冊 {name}：版本 {manifest['version']}、階段 {manifest['stage']}、處理單位 {manifest['unit_of_work']}、"
                 f"output_types {len(manifest['output_types'])} 種、project {project}、狀態 {services.status(name)['status']}")
        for s in SAMPLES:
            pipeline.upload(project, REPO / "samples" / s, classification="C", owner="graphrag-demo")
        show(f"[3] 已上傳 {'、'.join(SAMPLES)}")
        show("[4] Dagster materialize（asset、分割 <project>/<處理單位>、狀態）：")
        t = time.time()
        done = materialize(project, instance or dg.DagsterInstance.ephemeral(), show)
        if bad := [d for d in done if d[2] != "ok"]:
            raise RuntimeError(f"有 asset 沒有成功：{bad}")
        show(f"    共 {len(done)} 次執行，{time.time() - t:.1f} 秒")
        records = storage.records(control.data_project(project)["key"], "compose")
        for name, parts in [*others(project).items(), (artifact, PARTS)]:
            version = registry.publish_parts(project, name, parts)
            show(f"[5] 已發佈 {name}@{version}：")
            for p in parts:
                show(f"    {p['name']:12} {p['type']:10} {len(registry._select(records, p)):3} 筆  composer {p['composer']}")
        return version
    finally:
        if keep:
            show(f"    服務與註冊留著（pid {' '.join(str(p.pid) for p, _ in procs)}）。停掉：kill 這些 pid，再對每個服務跑 python -m kmp_dagster remove <名稱>")
        else:
            for proc, _ in procs:
                proc.terminate()
                proc.wait()
            for name in SERVICES.values():
                if services.status(name) and pg().execute("select 1 from control.services where name = %s and project = %s",
                                                          (name, project)).fetchone():
                    services.remove_service(name, by="graphrag-demo")  # 服務已停，註冊不留著；成品已寫進儲存，不受影響


def clean(project: str = PROJECT, artifact: str = ARTIFACT) -> None:
    from kmp_platform import artifact as registry, control, services, storage
    from kmp_platform.config import pg
    control.init()
    for name in [artifact, *others(project)]:
        registry.drop(name)
    if dp := control.data_project(project):
        storage.drop_project(dp["key"])
        pg().execute("delete from control.data_projects where name = %s", (project,))
    if row := pg().execute("select name from control.services where project = %s", (project,)).fetchall():
        for r in row:
            services.remove_service(r["name"], by="graphrag-demo")


if __name__ == "__main__":
    if sys.argv[1:] == ["clean"]:
        clean()
        print(f"已刪除 {ARTIFACT}、{'、'.join(others(PROJECT))}、data project {PROJECT} 與它註冊的服務")
        sys.exit(0)
    import dagster as dg
    clean()
    with dg.DagsterInstance.get() if os.environ.get("DAGSTER_HOME") else dg.DagsterInstance.ephemeral() as instance:
        run(instance=instance, keep=sys.argv[1:] == ["keep"])
    print("[6] 經 MCP 查詢（kmp_platform.mcp_server，stdio）：")
    asyncio.run(tour(ARTIFACT))
    asyncio.run(tour_okf(f"{PROJECT}/okf"))
    asyncio.run(tour_aas(f"{PROJECT}/aas"))
