"""驗收測試的 driver：KMP_DRIVER=kmp_platform.driver:make。只呼叫各模組的公開函式。

M1 實作測試 1 用到的方法；其餘丟出標明里程碑的 NotImplementedError。
"""
from pathlib import Path

from . import access, agent_runtime, artifact, control, gateway, pipeline, services, storage

PLUGINS = Path(__file__).resolve().parents[4] / "plugins"  # repo 內建的 plugin


def _later(milestone: str):
    def method(self, *args, **kwargs):
        raise NotImplementedError(f"屬於 {milestone}，M1 尚未實作")
    return method


class Platform:
    create_user = staticmethod(control.create_user)
    grant = staticmethod(control.grant)
    upload = staticmethod(pipeline.upload)
    query = staticmethod(access.query)
    trace = staticmethod(access.trace)
    deploy_agent = staticmethod(agent_runtime.deploy)
    ask = staticmethod(agent_runtime.ask)
    access_audit = staticmethod(control.audit_log)
    create_access_project = staticmethod(control.create_access_project)

    def create_data_project(self, name, *, catalog_listed):
        storage.create_project(control.create_data_project(name, catalog_listed=catalog_listed))
        return name

    def publish(self, data_project, name):
        """驗收測試的 publish 是「發佈並讓取用方讀得到」：發佈後接著 release。"""
        return artifact.release(name, artifact.publish(data_project, name), by=data_project)

    def run_pipeline(self, data_project):
        """M1 以迴圈代替排程：每輪只跑最上游階段中可以執行的，因為它們的輸出會改變其餘的待處理清單。
        同一輪的項目彼此不相依，同時執行 [D151]。"""
        failed, stage_of = [], lambda name: pipeline.STAGES.index(pipeline._plugins[name][0]["stage"])
        while todo := [k for k, state in pipeline.plan(data_project).items() if state == "pending"]:
            first = min(stage_of(name) for name, _ in todo)
            done = pipeline.run_units(data_project, [(name, unit) for name, unit in todo if stage_of(name) == first])
            failed += [f"{r['plugin']}:{r['unit']}" for r in done if r["status"] != "ok"]
        return {"failed": failed, "conformance": {}}

    set_profile = staticmethod(pipeline.set_profile)
    rollback_profile = staticmethod(pipeline.rollback_profile)
    profile_status = staticmethod(pipeline.profile_status)
    trial = staticmethod(pipeline.trial)

    def refresh(self, data_project, plugin, unit):
        """強制重跑：這個 plugin 在這個處理單位的這一次執行不讀快取 [D125]。"""
        return pipeline.run_unit(data_project, plugin, unit, refresh=True)

    revoke = storage_locations = location_contains = forbidden_targets = gateway_log = _later("M2")
    install_plugin = use_plugin = list_records = correct = set_current = withdraw = platform_build_id = _later("M3")


def make() -> Platform:
    gateway.check_config()
    control.init()
    for path in sorted(PLUGINS.iterdir()):
        if (path / "manifest.yaml").exists():
            pipeline.install_plugin(path)
    services.load()  # 已註冊的服務型 plugin（host-plugin-services）
    return Platform()
