"""驗收測試的 driver：KMP_DRIVER=kmp_platform.driver:make。只呼叫各模組的公開函式。

M1 實作測試 1 用到的方法；其餘丟出標明里程碑的 NotImplementedError。
"""
from pathlib import Path

from . import access, agent_runtime, artifact, control, gateway, pipeline, review, services, storage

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
        """M1 以迴圈代替排程（見 pipeline.run_rounds）。同一輪的項目彼此不相依，同時執行 [D151]。"""
        return {"failed": [f"{r['plugin']}:{r['unit']}" for _, done, _ in pipeline.run_rounds(data_project) for r in done if r["status"] != "ok"],
                "conformance": {}}

    set_profile = staticmethod(pipeline.set_profile)
    rollback_profile = staticmethod(pipeline.rollback_profile)
    profile_status = staticmethod(pipeline.profile_status)
    trial = staticmethod(pipeline.trial)

    def refresh(self, data_project, plugin, unit):
        """強制重跑：這個 plugin 在這個處理單位的這一次執行不讀快取 [D125]。"""
        return pipeline.run_unit(data_project, plugin, unit, refresh=True)

    def list_records(self, data_project, *, stage=None):
        """某階段（沒有給時是全部階段）的現行紀錄，已合併人的決定，另加 review 狀態。"""
        key = control.data_project(data_project)["key"]
        view = review.View(key)
        return [r | {"review": "human-reviewed" if view.reviewed(r) else "auto-passed"} for st in ([stage] if stage else pipeline.STAGES) for r in view.apply(storage.records(key, st))]

    def correct(self, data_project, record_id, value, reviewer):
        """人工修改 [D288]。測試的介面沒有 fingerprint 與 reason，所以用現在的 fingerprint 與固定的理由。"""
        rec = storage.get(control.data_project(data_project)["key"], record_id)
        review.submit(data_project, record_id, "correct", value=value, fingerprint=rec["version"]["fingerprint"] if rec else "", reason="驗收測試的修改", reviewer=reviewer)

    revoke = storage_locations = location_contains = forbidden_targets = gateway_log = _later("M2")
    install_plugin = use_plugin = set_current = withdraw = platform_build_id = _later("M3")


def make() -> Platform:
    gateway.check_config()
    control.init()
    for path in sorted(PLUGINS.iterdir()):
        if (path / "manifest.yaml").exists():
            pipeline.install_plugin(path)
    services.load()  # 已註冊的服務型 plugin（host-plugin-services）
    return Platform()
