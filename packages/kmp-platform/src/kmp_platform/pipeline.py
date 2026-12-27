"""Pipeline runtime（B1、B2 的最小版本）。

沒有「從頭跑到尾」的流程 [D113]。只有兩個函式：pending() 列出上游已變化、尚未處理的
（plugin, 處理單位），run_unit() 執行其中一個。M2 由 Dagster 的 sensor 與 asset 呼叫它們 [D112]。

同一階段可以有多個 plugin，以 type 串接 [D118]：甲的 output_types 與乙的 input_types 相符，乙就排在甲之後，
並讀得到甲的輸出。沒有另外的流程定義。

提交前框架替每筆 record 做三件事 [D130, D133, D135]：以 SDK 的 schema 驗證共用 type 的 payload、檢查 origin 是否屬實、
算出 lineage.locators（沿 support 走到來源版本所得的位置）。
"""
import hashlib
import importlib.util
import json
import os
import re
import threading
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from fnmatch import fnmatchcase
from functools import cache
from graphlib import CycleError, TopologicalSorter
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import yaml
from jsonschema import Draft202012Validator

from kmp.contract import CLASSIFICATION_ORDER
from kmp.types import SCHEMAS

from . import control, gateway, profile, services, storage

STAGES = ["acquire", "extract", "densify", "cluster", "synthesize", "compose"]
LAYER = {"extract": "n", "densify": "u", "cluster": "r", "synthesize": "k", "compose": "a"}  # A1 1.1 第 2 點

_plugins: dict[str, tuple[dict, object, dict]] = {}  # 名稱 -> (manifest, run, 預設設定)。單一行程內的 registry
_validators = {t: Draft202012Validator(schema) for t, schema in SCHEMAS.items()}


def sha(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def canonical(obj) -> str:
    # ponytail: 近似 RFC 8785。payload 出現浮點數時兩者的數字格式可能不同，屆時改用 JCS 的實作。
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def record_hash(type_: str, payload: dict, support_ids: list[str]) -> str:
    """A1 1.1 第 3 點：id 用的雜湊，對 plugin 的原始輸出計算。"""
    return sha(type_, canonical(payload), *sorted(support_ids))


def fingerprint(type_: str, payload: dict, support_fingerprints: list[str]) -> str:
    """A1 1.2：不含位置，也不含指向來源版本的 support（由呼叫者先濾掉）。"""
    return "sha256:" + sha(canonical(payload), *sorted(support_fingerprints), type_)


def load_package(path) -> tuple[dict, object]:
    """讀入一個 plugin 或 agent 套件：manifest.yaml 加上 __init__.py（A1 5.1、8.1）。"""
    path = Path(path)
    spec = importlib.util.spec_from_file_location(f"_kmp_ext_{uuid.uuid4().hex}", path / "__init__.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return yaml.safe_load((path / "manifest.yaml").read_text(encoding="utf-8")), module


def _matches(a: dict, b: dict) -> bool:
    """甲的輸出是不是乙的輸入。"""
    return any(fnmatchcase(o, i) for o in a["output_types"] for i in b["input_types"])


def _deps(stage: str) -> dict[str, set[str]]:
    """同階段每個 plugin 要等哪些 plugin：type 相符的上游。

    Plugin 讀不到自己的輸出（見 _inputs），所以輸入與輸出是同一個 type 不算循環 [D138]：
    整頁解讀讀程式劃出的關係，再輸出同一個 type 的關係。兩個 plugin 互相讀對方輸出的 type 時，由 manifest 的
    before 決定誰在前 [D145]：甲列出乙，甲就在乙之前，乙的輸出不算甲的上游（甲重跑時仍讀得到乙上一次的輸出）。
    """
    ms = {n: p[0] for n, p in sorted(_plugins.items()) if p[0]["stage"] == stage}
    deps = {b: {a for a in ms if a != b and _matches(ms[a], ms[b])} for b in ms}
    for a, m in ms.items():
        for b in m.get("before", []):
            if b in deps:
                deps[b].add(a)
                deps[a].discard(b)
    return deps


def _order(stage: str) -> list[str]:
    """同階段 plugin 的執行順序。有循環時丟出 CycleError。"""
    return list(TopologicalSorter(_deps(stage)).static_order())


def _check_internal(manifests: dict[str, dict]) -> None:
    """階段內部 type [D130]：必須是自己的輸出；其他階段的 plugin 不得宣告要讀。"""
    for a, ma in manifests.items():
        internal = ma.get("internal_types", [])
        if extra := [t for t in internal if t not in ma["output_types"]]:
            raise ValueError(f"{a} 的 internal_types 必須也列在 output_types：{'、'.join(extra)}")
        for b, mb in manifests.items():
            if mb["stage"] != ma["stage"] and (hit := [t for t in internal if any(fnmatchcase(t, i) for i in mb["input_types"])]):
                raise ValueError(f"{hit[0]} 是 {a} 的階段內部 type，{mb['stage']} 階段的 {b} 不能讀取")


def install_plugin(path) -> str:
    manifest, module = load_package(path)
    defaults = Path(path) / "defaults.yaml"
    return install(manifest, module.run, yaml.safe_load(defaults.read_text(encoding="utf-8")) if defaults.exists() else {})


def install(manifest: dict, run, defaults: dict) -> str:
    """裝進 registry：內建 plugin 與服務型 plugin（run 是代理，見 services）用同一組檢查。"""
    name = manifest["name"]
    profile.validate(manifest, defaults, {})  # 預設值本身也要通過 config_schema 與樣板變數的檢查
    _check_internal({n: p[0] for n, p in _plugins.items()} | {name: manifest})
    old = _plugins.get(name)
    _plugins[name] = (manifest, run, defaults)
    try:
        _order(manifest["stage"])
    except CycleError as exc:
        _plugins.pop(name) if old is None else _plugins.update({name: old})
        raise ValueError(f"同階段的 type 相符關係形成循環，不能安裝：{' → '.join(exc.args[1])}") from None
    return name


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class VersionConflict(ValueError):
    """同一份文件的新舊版本要由人處理。訊息說明原因與選項 [D250]。"""


def older(srcs: dict[str, dict], sid: str) -> list[dict]:
    """sid 取代的全部舊版，近的在前。srcs：{來源 id: record}。"""
    out = []
    while (sid := srcs[sid]["payload"].get("supersedes")) in srcs:
        out.append(srcs[sid])
    return out


def _sources(key: str) -> dict[str, dict]:
    return {r["id"]: r for r in storage.records(key, "acquire")}


def inactive(key: str) -> set[str]:
    """內容不進 project 層的來源：已被取代的舊版（stale），以及舊版還沒停用的新版 [D250]。
    「新版等待中」由紀錄推算，所以舊版改成 stale 的那一次寫入就同時換掉兩版。"""
    srcs = _sources(key)
    return {i for i, r in srcs.items() if r["state"] != "active" or any(o["state"] == "active" for o in older(srcs, i))}


def cited(records: list[dict]) -> set[str]:
    """這些 record 的出處指到的來源。"""
    return {loc["source"] for r in records for loc in r["lineage"].get("locators", [])}


def _latest(srcs: dict[str, dict]) -> list[dict]:
    """每份文件最後上傳的那一版，不論處理完了沒有。"""
    replaced = {r["payload"].get("supersedes") for r in srcs.values()}
    return [r for i, r in srcs.items() if r["state"] == "active" and i not in replaced]


def same_name(project: str, filename: str) -> list[dict]:
    """檔名相同的文件，各取最後上傳的那一版。改過名的文件也比對它的舊檔名。"""
    srcs = _sources(control.data_project(project)["key"])
    return [r for r in _latest(srcs) if filename in {v["payload"]["filename"] for v in [r, *older(srcs, r["id"])]}]


def upload(project: str, path, *, classification: str, owner: str, supersedes: str | None = None, keep_both: bool = False) -> str:
    """Acquire：手動上傳。副本逐位元保存；classification 與 owner 必填 [D80]。

    supersedes：取代這個來源。新版的 document 層處理成功、沒有 error 後，舊版才停用（見 _switch、accept）[D250]。
    keep_both：和已上傳的檔同名、內容不同，兩份都有效。同名、內容不同而兩個都沒有給時，丟出 VersionConflict。"""
    if classification not in CLASSIFICATION_ORDER:
        raise ValueError(f"classification 必填，且須為 {CLASSIFICATION_ORDER} 之一")
    if not owner:
        raise ValueError("owner 必填")
    return _add(project, Path(path).name, Path(path).read_bytes(), classification, owner, supersedes, keep_both)


def restore(project: str, source: str) -> str:
    """還原舊版：把它的副本當成新的一版上傳，取代最後上傳的那一版。規則和一般的取代相同 [D251]。回傳新的來源 id。"""
    key = control.data_project(project)["key"]
    srcs = _sources(key)
    now = next((r["id"] for r in _latest(srcs) if source in {o["id"] for o in older(srcs, r["id"])}), None)
    if not now:
        raise VersionConflict(f"project {project} 沒有被取代的來源 {source}，不能還原")
    old = srcs[source]
    return _add(project, old["payload"]["filename"], storage.get_blob(key, old["payload"]["blob"]), old["acl"]["classification"],
                old["payload"]["owner"], now)


def _add(project: str, filename: str, data: bytes, classification: str, owner: str, supersedes: str | None, keep_both: bool = False) -> str:
    key, sid, digest = control.data_project(project)["key"], f"v_{uuid.uuid4().hex[:12]}", hashlib.sha256(data).hexdigest()
    with storage.locked(key):  # 檢查與寫入之間不能插進另一次上傳：一版只能被一個新版取代
        if supersedes:
            srcs = _sources(key)
            if supersedes not in {r["id"] for r in _latest(srcs)}:
                newer = next((i for i, r in srcs.items() if r["payload"].get("supersedes") == supersedes), None)
                raise VersionConflict(f"來源 {supersedes} 已經有新版 {newer}。請改成取代 {newer}" if newer else
                                      f"project {project} 沒有來源 {supersedes}，不能取代")
        elif not keep_both and (same := [r["id"] for r in same_name(project, filename) if r["payload"]["sha256"] != digest]):
            raise VersionConflict(f"{filename} 和已上傳的 {'、'.join(same)} 同名、內容不同，沒有上傳。請選一個："
                                  f"取代舊版（supersedes=來源 id），或兩份都有效（keep_both=True）")
        storage.put_blob(key, f"sources/{sid}", data, "application/octet-stream")
        record = {
            "id": sid, "type": "core/source@1",
            "payload": {"blob": f"sources/{sid}", "filename": filename, "sha256": digest, "owner": owner, "supersedes": supersedes},
            "lineage": {"support": [], "inputs": []},
            "acl": {"project": project, "classification": classification},
            "version": {"rev": 1, "at": _now(), "producer": {"plugin": "core.acquire.upload", "plugin_version": "0"},
                        "fingerprint": f"sha256:{digest}"},
            "state": "active"}
        storage.commit(key, "acquire", "core.acquire.upload", sid, [record], digest, "ok", [])
        return sid


def _overrides(project: str) -> dict:
    row = profile.current(project)
    return row["overrides"] if row else {}


def _effective(project: str, overrides: dict, name: str) -> tuple[dict, bool]:
    """（生效的設定, 是否啟用）。服務型 plugin 只在註冊它的 project 預設啟用，其他 project 要明確啟用（D158）。"""
    manifest, run, defaults = _plugins[name]
    cfg, enabled = profile.effective(overrides, manifest, defaults)
    if (svc := getattr(run, "service", None)) and svc["project"] != project:
        enabled = (overrides.get(name) or {}).get("enabled") is True
    return cfg, enabled


def _inputs(key: str, manifest: dict, unit: str) -> list[dict]:
    """上游階段的現行輸出，加上同階段其他 plugin 的現行輸出，取這個 plugin 認領的 type。

    沒有 plugin 的階段原樣通過，所以往前找到最近一個有輸出的階段 [D33]。自己的輸出不在其中。
    Cluster 與 Synthesize 的輸出疊在單元之上：讀到它們之後繼續往前讀，下游同時讀得到關係、知識與單元 [D144, D198]。
    上游階段的階段內部 type 不交給這個階段 [D130]。
    project 層讀不到已被取代的舊版與還在等待的新版（見 inactive）[D250]。
    """
    stage, scope = manifest["stage"], unit if manifest["unit_of_work"] == "document" else None
    if scope and manifest.get("formats"):  # 只處理宣告的格式：其他格式的文件整份沒有輸入，因此不執行 [D153]
        src = storage.get(key, unit)
        if not src or Path(src["payload"]["filename"]).suffix.lower().lstrip(".") not in manifest["formats"]:
            return []
    recs = [r for r in storage.records(key, stage, scope) if r["version"]["producer"]["plugin"] != manifest["name"]]
    for prev in reversed(STAGES[:STAGES.index(stage)]):
        if prev == "acquire" or any(p[0]["stage"] == prev for p in _plugins.values()):
            internal = {t for p in _plugins.values() if p[0]["stage"] == prev for t in p[0].get("internal_types", [])}
            recs = [r for r in storage.records(key, prev, scope) if r["type"] not in internal] + recs
            if prev not in ("cluster", "synthesize"):
                break
    out = set() if scope else inactive(key)
    return [r for r in recs if r["state"] == "active" and r["id"].split("/")[0] not in out and any(fnmatchcase(r["type"], t) for t in manifest["input_types"])]


def _input_fp(manifest: dict, cfg: dict, inputs: list[dict]) -> str:
    return sha(manifest["name"], manifest["version"], profile.digest(cfg),
               *sorted(f"{r['id']}@{r['version']['rev']}:{r['version']['fingerprint']}" for r in inputs))


def obstacles(key: str, sid: str, states: dict[tuple[str, str], str]) -> tuple[list[str], list[str]]:
    """新版還不能取代舊版的原因：（一定要排除的, 人看過處理報告後可以接受的）。states 是 _plan 的結果。只有 plugin 名稱、代碼與數量，沒有內容 [D250]。

    只看這個來源自己的 document 層：每個 plugin 都要是 ok，沒有 error 級的 check，最後一個 document 層階段有輸出。warning 與 info 不擋。"""
    mine = {name: state for (name, unit), state in states.items() if unit == sid}
    if not mine:
        return ["沒有 document 層 plugin 的狀態（沒有載入 plugin，或都關閉了）"], []
    hard, soft = [], []
    checks = {r["plugin"]: r["checks"] for stage in STAGES[1:] for r in storage.runs(key, stage) if r["unit"] == sid}
    for name, state in mine.items():
        codes = "、".join(f"{c} {n}" for c, n in sorted(Counter(c["code"] for c in checks.get(name, []) if c["level"] == "error").items()))
        if state in ("pending", "wait"):
            hard.append(f"{name} 還沒處理完")
        elif state != "ok":
            (soft if _plugins[name][0].get("optional") else hard).append(f"{name} 失敗" + (f"（{codes}）" if codes else ""))
        elif codes:
            soft.append(f"{name} 有 error（{codes}）")
    if not storage.records(key, stage := max((_plugins[n][0]["stage"] for n in mine), key=STAGES.index), sid):
        hard.append(f"{stage} 階段沒有輸出")
    return hard, soft


def waiting_for(srcs: dict[str, dict], sid: str) -> list[dict]:
    """sid 等著取代、現在還有效的舊版，近的在前。不是等待中的新版時是空的。"""
    return [o for o in older(srcs, sid) if o["state"] == "active"] if srcs[sid]["state"] == "active" else []


def _retire_versions(key: str, old: list[dict], checks: list[dict]) -> None:
    """舊版各寫入一個 stale 的 rev。近的先寫：中途中斷時，最舊的那一版仍有效，新版仍在等待。checks 記在舊版的 runs 列。"""
    for o in old:
        rec = o | {"state": "stale", "version": o["version"] | {"rev": o["version"]["rev"] + 1, "at": _now()}}
        storage.commit(key, "acquire", "core.acquire.upload", o["id"], [rec], o["payload"]["sha256"], "ok", checks)


def _switch(key: str, states: dict[tuple[str, str], str]) -> bool:
    """沒有 obstacles 的新版取代它的舊版。回傳有沒有換 [D250]。
    換過之後不會換回來：新版因為 plugin 或設定改變而重跑、失敗或出現 error 時，舊版仍是 stale。"""
    srcs, done = _sources(key), False
    for sid in srcs:
        if (old := waiting_for(srcs, sid)) and obstacles(key, sid, states) == ([], []):
            _retire_versions(key, old, [])
            done = True
    return done


def accept(project: str, source: str) -> list[str]:
    """人看過處理報告後接受這一個新版，立刻取代舊版 [D250]。回傳放行的原因：error 級的 check、選用 plugin 的失敗。
    必要的 plugin 失敗、還沒處理完、沒有輸出、不是等待中的新版時，丟出 VersionConflict。放行的原因記成舊版那一列的 info check supersede_accepted。"""
    key = control.data_project(project)["key"]
    srcs = _sources(key)
    old = waiting_for(srcs, source) if source in srcs else []
    if not old:
        raise VersionConflict(f"來源 {source} 不是等待取代舊版的新版，不能接受")
    hard, soft = obstacles(key, source, _plan(project, None))  # 不用 plan()：它可能先自己換掉
    if hard:
        raise VersionConflict(f"來源 {source} 還不能接受：{'；'.join(hard)}。舊版維持有效")
    _retire_versions(key, old, [{"level": "info", "code": "supersede_accepted", "target": source, "detail": "；".join(soft)}])
    return soft


def plan(project: str, overrides: dict | None = None) -> dict[tuple[str, str], str]:
    """每個（plugin, 處理單位）的狀態，依執行順序（見 _plan）。新版已處理成功時，先讓它取代舊版。

    在這裡換，不在提交時換：關閉失敗的選用 plugin、程式在提交後中斷，都不會再有一次提交，而每個執行的迴圈與 Dagster 都會呼叫 plan。
    overrides：呼叫者已經讀出的現行設定，不是候選設定。"""
    out = _plan(project, overrides)
    return _plan(project, overrides) if _switch(control.data_project(project)["key"], out) else out


def _plan(project: str, overrides: dict | None) -> dict[tuple[str, str], str]:
    """每個（plugin, 處理單位）的狀態，依執行順序。

    ok：輸入與設定都沒變。pending：可以執行。wait：同階段在前的 plugin 還沒跑完。failed：上次以同樣的輸入失敗。
    dead：同階段在前的非選用 plugin 失敗。上游階段有非選用的 plugin 不是 ok 的單位不列入：下游不執行，免得讀到不完整的結果。
    """
    key = control.data_project(project)["key"]
    overrides = _overrides(project) if overrides is None else overrides
    docs = [r["id"] for r in storage.records(key, "acquire") if r["state"] == "active"]
    out, blocked, waiting = {}, set(), False
    for stage in STAGES[1:]:
        last = {(r["plugin"], r["unit"]): r for r in storage.runs(key, stage)}
        order, stage_deps = _order(stage), _deps(stage)
        for name in order:
            manifest = _plugins[name][0]
            cfg, enabled = _effective(project, overrides, name)
            if not enabled:
                continue
            by_doc = manifest["unit_of_work"] == "document"
            deps = stage_deps[name]
            # ponytail: 只有 document 與 project 兩種單位；group 等 Cluster 有 plugin 時再做 [D114]。
            for unit in docs if by_doc else [] if waiting else [f"p_{key}"]:
                if unit in blocked:
                    continue
                up = {st for (d, u), st in out.items() if d in deps and (u == unit or not by_doc)}
                # 選用的 plugin 失敗時，在它之後的 plugin 照常執行，只是讀不到它的輸出（與它被關閉時相同）
                hard = {st for (d, u), st in out.items() if d in deps and (u == unit or not by_doc) and not _plugins[d][0].get("optional")}
                if up & {"pending", "wait"}:
                    out[name, unit] = "wait"
                elif hard & {"failed", "dead"}:
                    out[name, unit] = "dead"
                else:
                    inputs, run = _inputs(key, manifest, unit), last.get((name, unit))
                    # ponytail: 輸入變成空的時候不執行，舊輸出會留著。目前只有關閉上游部件時會遇到。
                    # 例外：舊輸出指到被取代的來源時要執行，把它清掉（例如新版沒有表格）[D250]
                    keep = not inputs and (by_doc or not cited(storage.records(key, stage, unit, name)) & inactive(key))
                    # 服務連不上（unavailable）沒有提交，同樣的輸入仍待處理（host-plugin-services design 6）
                    if keep or (run and run["input_fp"] == _input_fp(manifest, cfg, inputs) and run["status"] != "unavailable"):
                        out[name, unit] = "failed" if run and run["status"] != "ok" else "ok"
                    else:
                        out[name, unit] = "pending"
        for (name, unit), state in out.items():
            if _plugins[name][0]["stage"] == stage and state != "ok" and not _plugins[name][0].get("optional"):
                blocked.add(unit)
                waiting |= state in ("pending", "wait")
    return out


def pending(project: str) -> list[tuple[str, str]]:
    """上游已變化、尚未處理的（plugin, 處理單位），依執行順序；第一筆一定可以立刻執行。"""
    return [k for k, state in plan(project).items() if state in ("pending", "wait")]


def pending_runs(project: str) -> list[tuple[str, str, str]]:
    """plan 中可以立刻執行的（plugin, 處理單位, 記號）；記號是輸入指紋，Dagster 的 run key 用它去重（run-on-dagster design 3）。"""
    # ponytail: 每次算整個 project 的 plan，再為 pending 的項目重算一次指紋；文件多時改成只算需要的部分。
    key, overrides = control.data_project(project)["key"], _overrides(project)
    return [(name, unit, _input_fp(_plugins[name][0], _effective(project, overrides, name)[0], _inputs(key, _plugins[name][0], unit)))
            for (name, unit), state in plan(project, overrides).items() if state == "pending"]


def _locators(support: list[dict], by_id: dict) -> list[dict]:
    """沿 support 走到來源版本所得的位置。輸入的 record 已經帶著自己的 locators，所以只需要往上一層。

    同一來源、同一容器有多個不同區域時只留容器：這筆 record 涵蓋的不只一個區域。support 帶 within 時位置縮小到它指的部分。
    """
    found = {}
    for s in support:
        for loc in [{"source": s["id"], **s["locator"]}] if "locator" in s else by_id[s["id"]]["lineage"].get("locators", []):
            if "within" in s:  # 位置縮小到上游 record 的一部分，例如表格的一列 [D139]
                # 內建 plugin 不檢查 within 是否落在上游的範圍內；服務型 plugin 在 _execute 先檢查（_inside）。
                loc = {k: v for k, v in loc.items() if k != "grid"} | s["within"]
            found.setdefault((loc["source"], loc["page"]), {})[canonical(loc)] = loc
    return [next(iter(locs.values())) if len(locs) == 1 else
            {"source": source, "page": page} | {k: v for k, v in next(iter(locs.values())).items() if k == "kind"}
            | next(({"label": x["label"]} for x in locs.values() if x.get("label")), {})  # 頁層級的顯示說明，同一頁的 node 都相同
            for (source, page), locs in sorted(found.items())]


def _cells(r: str) -> tuple[tuple[int, int], tuple[int, int]]:
    """"B2:D9" -> ((欄, 列), (欄, 列))。"""
    def cell(c):
        m = re.fullmatch(r"([A-Z]+)(\d+)", c)
        col = 0
        for ch in m[1]:
            col = col * 26 + ord(ch) - 64
        return col, int(m[2])
    a, _, b = r.partition(":")
    return cell(a), cell(b or a)


def _inside(s: dict, upstream: dict) -> bool:
    """服務型 plugin 的 support：within 的 region、range 要落在上游 record 每個 locator 的範圍內（threat-model T10）。"""
    w = s.get("within") or {}
    for loc in upstream["lineage"].get("locators", []):
        if "region" in w and "region" in loc:
            (a0, b0, a1, b1), (x0, y0, x1, y1) = w["region"], loc["region"]
            if not (x0 <= a0 <= a1 <= x1 and y0 <= b0 <= b1 <= y1):
                return False
        if "range" in w and "range" in loc:
            ((c0, r0), (c1, r1)), ((d0, s0), (d1, s1)) = _cells(w["range"]), _cells(loc["range"])
            if not (d0 <= c0 <= c1 <= d1 and s0 <= r0 <= r1 <= s1):
                return False
    return True


def _execute(project: str, name: str, unit: str, overrides: dict, refresh: bool, trial: bool = False) -> dict:
    """執行一個 plugin 的一個處理單位，不提交。回傳 {status, records, checks, input_fp}。trial：服務連不上時也不記執行狀態。"""
    key = control.data_project(project)["key"]
    manifest, run, defaults = _plugins[name]
    stage, (cfg, _) = manifest["stage"], profile.effective(overrides, manifest, defaults)
    inputs = _inputs(key, manifest, unit)
    by_id = {r["id"]: r for r in inputs}
    input_fp, models, checks = _input_fp(manifest, cfg, inputs), [], []
    prev = storage.records(key, stage, unit, name)
    if not inputs:  # 沒有東西可處理：不呼叫 plugin，清掉之前的輸出
        return {"status": "ok", "records": [], "input_fp": input_fp, "checks": []}

    used = lambda: getattr(_item, "models", models)  # ctx.map 之內記在該項自己的清單，結束後依項目順序併入

    def call_model(model, messages, *, cache=True, **options):
        with _calls:
            text, reported = gateway.call(project, model, messages, allowed=manifest["models"], cache=cache and not refresh, **options)
        used().append(reported)
        return text

    def recognize(fn):  # ctx.ocr.read 與 ctx.ocr.table：經 gateway，並記下引擎供 origin 的核對
        def call(engine, image, media_type):
            with _calls:
                result = fn(project, engine, image, media_type, allowed=manifest["models"], cache=not refresh)
            used().append(engine)
            return result
        return call

    embed_model = gateway.embed_model()

    def embed(texts):  # ctx.embed：用平台的 embedding model，和發佈時共用快取
        # ponytail: 輸入指紋不含 embedding model。換 model 時已執行的單位不會自動重跑，要重跑時改 plugin 的設定或版本。
        with _calls:
            vectors = gateway.embed(project, embed_model, list(texts))
        used().append(embed_model)
        return vectors

    def pmap(fn, items):  # ctx.map：同時處理多個項目，結果依項目順序 [D151]
        items = list(items)
        if threading.current_thread().name.startswith("kmp-map") or len(items) < 2:  # 巢狀呼叫時逐一執行，免得佔滿執行緒而卡住
            return [fn(i) for i in items]

        def one(item):
            _item.models = mine = []
            try:
                return fn(item), mine
            finally:
                del _item.models
        out = list(_pool(WORKERS, "kmp-map").map(one, items))
        for _, mine in out:
            models.extend(mine)
        return [r for r, _ in out]

    def read_blob(name):  # 只能讀本次輸入的來源副本，或 asset
        if name not in by_id and not name.startswith("assets/"):
            raise PermissionError(f"不在本次輸入中：{name}")
        return storage.get_blob(key, by_id[name]["payload"]["blob"] if name in by_id else name)

    def put_blob(data, media_type):
        name = f"assets/{hashlib.sha256(data).hexdigest()}"
        storage.put_blob(key, name, data, media_type)
        return name

    ctx = SimpleNamespace(model=SimpleNamespace(call=call_model), ocr=SimpleNamespace(read=recognize(gateway.ocr), table=recognize(gateway.table),
                                                                                 document=recognize(gateway.document)),
                          blob=SimpleNamespace(read=read_blob, put=put_blob), map=pmap, embed=embed if embed_model else None,
                          log=lambda message, **fields: None, metric=lambda name, value: None)
    svc = getattr(run, "service", None)
    try:
        result = run(ctx, inputs, prev, cfg)
        models += getattr(result, "models", [])  # 服務自填、平台不核對（host-plugin-services design 4）
    except services.ServiceUnavailable as exc:  # 不提交、不動 record；同一指紋連不上滿 MAX_UNAVAILABLE 次才記為失敗
        if trial:
            raise
        last = next((r for r in storage.runs(key, stage) if (r["plugin"], r["unit"]) == (name, unit)), None)
        n = 1 + ((last["checks"] or [{}])[0].get("count", 0) if last and last["status"] == "unavailable" and last["input_fp"] == input_fp else 0)
        if n < services.MAX_UNAVAILABLE:
            storage.mark_run(key, stage, name, unit, input_fp, "unavailable",
                             [{"level": "error", "code": "ServiceUnavailable", "target": unit, "count": n}])
            raise
        return {"status": "failed", "records": prev, "input_fp": input_fp,
                "checks": [{"level": "error", "code": "ServiceUnavailable", "target": unit, "detail": exc.reason}]}
    except Exception as exc:  # 一個單位失敗不影響其他單位（A1 5.4 第 2 點）；記下輸入指紋，避免同樣的輸入反覆重跑
        code = exc.code if isinstance(exc, services.ServiceError) else type(exc).__name__
        return {"status": "failed", "records": prev, "input_fp": input_fp,
                "checks": [{"level": "error", "code": code, "target": unit, "detail": str(exc)[:500]}]}

    checks += [{"level": c.level, "code": c.code, "target": c.target} | ({"detail": c.detail} if c.detail else {}) for c in result.checks]
    producer = {"plugin": name, "plugin_version": manifest["version"], "cfg": profile.digest(cfg)} | ({"model": models[-1]} if models else {})
    classification = min((r["acl"]["classification"] for r in inputs), key=CLASSIFICATION_ORDER.index)  # 最高者（A1 1.4）
    records, seen, used = [], {}, {d.input_id for d in result.dropped}
    ids = [r["id"] for r in inputs]
    inputs_fp = sha(*ids)  # 輸入 id 清單（含順序）的雜湊；清單本身每次執行只存一份 [D195]
    drafts = []
    for draft in result.outputs:
        support = [s for s in draft.support if s["id"] in by_id]  # 出處不變量（A1 3.1）
        if len(support) < len(draft.support):
            checks.append({"level": "warning", "code": "support_not_in_inputs", "target": unit})
        if svc:  # 服務型 plugin 另做兩項檢查（host-plugin-services design 11）
            if draft.type not in manifest["output_types"]:
                checks.append({"level": "error", "code": "undeclared_output_type", "target": unit, "detail": draft.type[:100]})
                continue
            if len(kept := [s for s in support if _inside(s, by_id[s["id"]])]) < len(support):
                checks.append({"level": "warning", "code": "within_out_of_range", "target": unit})
                support = kept
        if not support:
            checks.append({"level": "error", "code": "empty_support", "target": unit})
            continue
        used |= {s["id"] for s in support}
        if draft.type in _validators:  # 共用 type：payload 要符合 schema，origin 要屬實；不符的不提交
            if error := next(iter(_validators[draft.type].iter_errors(draft.payload)), None):
                checks.append({"level": "error", "code": "payload_schema", "target": unit,
                               "detail": f"{draft.type} {'.'.join(map(str, error.absolute_path))}：{error.message}"[:300]})
                continue
            origin = draft.payload["origin"]
            if (origin == "native" and not all("locator" in s for s in support)) or (origin in ("ocr", "model") and not models):
                checks.append({"level": "error", "code": "origin_mismatch", "target": unit, "detail": f"{draft.type} 自稱 {origin}"})
                continue
        h = record_hash(draft.type, draft.payload, [s["id"] for s in support])[:8]
        seen[h] = seen.get(h, 0) + 1
        rid = f"{unit}/{LAYER[stage]}-{h}" + (f".{seen[h]}" if seen[h] > 1 else "")  # 內容完全相同時加序號
        lineage = {"support": support, "inputs_fp": inputs_fp, "locators": _locators(support, by_id)}
        drafts.append((rid, draft, support, lineage))
    acl = {"project": project, "classification": classification}
    olds = storage.latest(key, [rid for rid, *_ in drafts])  # 一次讀全部的舊紀錄
    for rid, draft, support, lineage in drafts:
        old = olds.get(rid)
        if old and "inputs" in old["lineage"]:  # 舊紀錄帶整份清單：換成雜湊再比，輸入集合沒變時原樣保留，不遷移 [D195]
            was = {k: v for k, v in old["lineage"].items() if k != "inputs"} | {"inputs_fp": sha(*old["lineage"]["inputs"])}
        else:
            was = old and old["lineage"]
        if old and (was, old["acl"], old["version"]["producer"]) == (lineage, acl, producer):
            records.append(old)  # 重跑得到同一筆：原樣保留
            continue
        upstream = [by_id[s["id"]] for s in support]
        records.append({  # 同一個 id 的 lineage、acl、producer 任一改變時寫入新的 rev（A1 1.5 第 2 點）
            "id": rid, "type": draft.type, "payload": draft.payload, "lineage": lineage, "acl": acl,
            "version": {"rev": old["version"]["rev"] + 1 if old else 1, "at": _now(), "producer": producer,
                        "fingerprint": fingerprint(draft.type, draft.payload, [r["version"]["fingerprint"] for r in upstream
                                                                               if not r["type"].startswith("core/source")])},
            "state": "active"})
    if stage != "cluster":  # 交代不變量（A1 3.2）
        checks += [{"level": "warning", "code": "input_unaccounted", "target": i} for i in by_id if i not in used]
    # ponytail: 內容不變量（3.3 數字比對）與「未通過時重試一次」（3.5）尚未實作，M3 與 conformance suite 一起做。
    return {"status": "ok", "records": records, "input_fp": input_fp, "checks": checks, "input_set": (inputs_fp, ids)}


def run_unit(project: str, plugin: str, unit: str, *, refresh: bool = False) -> dict:
    """執行一個 plugin 的一個處理單位並原子提交。回傳值只有 id 與計數，不含內容 [D112]。

    refresh：這一次執行不讀 gateway 的快取，結果寫回快取 [D125]。
    """
    return _commit(project, plugin, unit, _execute(project, plugin, unit, _overrides(project), refresh))


def _commit(project: str, plugin: str, unit: str, res: dict) -> dict:
    stage = _plugins[plugin][0]["stage"]
    storage.commit(control.data_project(project)["key"], stage, plugin, unit, res["records"], res["input_fp"], res["status"], res["checks"],
                   res.get("input_set"))
    return {"plugin": plugin, "stage": stage, "unit": unit, "status": res["status"], "outputs": len(res["records"]), "checks": len(res["checks"])}


# 並行度 [D151]：同時執行的處理單位數、ctx.map 同時處理的項目數，以及整個行程同時對外（model、OCR）的呼叫數，都不超過它
WORKERS = int(os.environ.get("KMP_WORKERS", "4"))
_calls = threading.BoundedSemaphore(WORKERS)
_item = threading.local()  # ctx.map 正在處理的項目所用的 model 與引擎


@cache
def _pool(workers: int, prefix: str = "kmp-unit") -> ThreadPoolExecutor:  # 行程內共用，執行緒（與各自的資料庫連線）不隨每一輪重建
    return ThreadPoolExecutor(workers, thread_name_prefix=prefix)


def run_units(project: str, todo: list[tuple[str, str]], *, workers: int | None = None) -> list[dict]:
    """同時執行多個（plugin, 處理單位），依 todo 的順序逐一提交；回傳值與逐一呼叫 run_unit 相同 [D151]。

    todo 必須彼此不相依：plan() 中同一輪狀態為 pending 的項目。提交順序與逐一執行時相同，所以 record 的
    產生順序（下游讀到的輸入順序）也相同。框架本身的錯誤（例如儲存連不上）在其餘單位都提交後才丟出，並註明是哪個單位。
    """
    overrides, pool = _overrides(project), _pool(workers or WORKERS)
    futures = [pool.submit(_execute, project, plugin, unit, overrides, False) for plugin, unit in todo]
    out, error = [], None
    for (plugin, unit), future in zip(todo, futures):
        try:
            out.append(_commit(project, plugin, unit, future.result()))
        except Exception as exc:
            exc.add_note(f"處理單位：{plugin}:{unit}")
            error = error or exc
    if error:
        raise error
    return out


def set_profile(project: str, overrides: dict, *, by: str, _hint: dict | None = None) -> int:
    """存成新版本並回傳版本號。被關閉的選用部件，既有輸出立刻不再是現行輸出。"""
    version = profile.save(project, overrides, by, _plugins, _hint)
    for name in _plugins:
        if not _effective(project, overrides, name)[1]:
            storage.retire(control.data_project(project)["key"], name)
    return version


def rollback_profile(project: str, version: int, *, by: str) -> int:
    old = profile.version(project, version)
    return set_profile(project, old["overrides"], by=by, _hint=old["base"])


def profile_status(project: str) -> list[str]:
    """Project 覆蓋過、而平台之後更新了預設的項目 [D123]。"""
    return profile.stale(project, _plugins)


def trial(project: str, overrides: dict, documents: list[str]) -> dict:
    """以候選設定執行設定有變的 plugin，不提交 [D124]。回傳每個 plugin 新增、消失、改變的 record id。

    改變：同一個 type、同一組 support 的 record，內容不同。Model 呼叫照常進快取，確認後正式執行不會重複花費。
    """
    # ponytail: 只跑設定有變的 plugin，輸入是現行的 record；它的下游要等正式套用後才看得到變化。
    key, now, out = control.data_project(project)["key"], _overrides(project), {}
    for name, (manifest, _, defaults) in _plugins.items():
        profile.validate(manifest, defaults, overrides.get(name) or {})
        cfg, enabled = _effective(project, overrides, name)
        if not enabled or (cfg, enabled) == _effective(project, now, name):
            continue
        slot = lambda r: (r["type"], tuple(sorted(s["id"] for s in r["lineage"]["support"])))
        added, removed, status = [], [], "ok"
        for unit in documents if manifest["unit_of_work"] == "document" else [f"p_{key}"]:
            res = _execute(project, name, unit, overrides, False, True)
            old, new = {r["id"]: r for r in storage.records(key, manifest["stage"], unit, name)}, {r["id"]: r for r in res["records"]}
            added += [new[i] for i in new.keys() - old.keys()]
            removed += [old[i] for i in old.keys() - new.keys()]
            status = res["status"] if res["status"] != "ok" else status
        was = {slot(r): r["id"] for r in removed}
        changed = sorted((was[slot(r)], r["id"]) for r in added if slot(r) in was)
        gone, fresh = {a for a, _ in changed}, {b for _, b in changed}
        out[name] = {"status": status, "changed": changed, "added": sorted(r["id"] for r in added if r["id"] not in fresh),
                     "removed": sorted(r["id"] for r in removed if r["id"] not in gone)}
    return out
