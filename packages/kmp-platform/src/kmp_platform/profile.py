"""Project profile [D122–D124]：平台預設（plugin 的 defaults.yaml）加上資料管理 project 的覆蓋。

只存 project 改過的項目；每次修改是一個新版本，本身就是稽核紀錄（誰、何時、改了哪些項目）。
這個模組不認得 plugin registry，由呼叫者（pipeline）傳入 `plugins`：名稱 -> (manifest, run, defaults)。
"""
import hashlib
import json
import string

import jsonschema
from psycopg.types.json import Jsonb

from .config import pg


POLICY = "review_policy"  # overrides 裡唯一不是 plugin 名稱的鍵：project 的審核政策 [D291]。放在這裡就有版本、時間與修改的人


def digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def merge(base, over):
    """逐鍵合併。覆蓋值為 None 表示移除該鍵；list 整個取代。"""
    if not (isinstance(base, dict) and isinstance(over, dict)):
        return over
    out = dict(base)
    for k, v in over.items():
        if v is None:
            out.pop(k, None)
        else:
            out[k] = merge(base.get(k), v)
    return out


def leaves(tree, prefix: str = "") -> dict:
    """巢狀 dict -> {以點分隔的路徑: 值}。"""
    if not isinstance(tree, dict) or not tree:
        return {prefix: tree} if prefix else {}
    out = {}
    for k, v in tree.items():
        out |= leaves(v, f"{prefix}.{k}" if prefix else k)
    return out


def _lookup(tree, path: str, name: str):
    """路徑的第一段是 plugin 名稱（本身含點），所以先去掉它再逐段往下找。"""
    for part in path[len(name) + 1:].split("."):
        tree = tree.get(part) if isinstance(tree, dict) else None
    return tree


def effective(overrides: dict, manifest: dict, defaults: dict) -> tuple[dict, bool]:
    """（生效的設定, 是否啟用）。`enabled` 是平台的開關，不交給 plugin。"""
    over = dict(overrides.get(manifest["name"]) or {})
    enabled = over.pop("enabled", True)
    return merge(defaults, over), enabled is not False


def validate(manifest: dict, defaults: dict, override: dict) -> dict:
    name = manifest["name"]
    cfg, enabled = effective({name: override}, manifest, defaults)
    if not enabled and not manifest.get("optional"):
        raise ValueError(f"{name} 不是選用部件，不能關閉")
    try:
        jsonschema.validate(cfg, manifest.get("config_schema") or {})
    except jsonschema.ValidationError as exc:
        raise ValueError(f"{name} 的設定不符 config_schema：{'.'.join(map(str, exc.absolute_path)) or '（最上層）'}：{exc.message}") from None
    for k in ("model", "engine"):  # 只能用 manifest 列出的 [D122]
        if k in cfg and cfg[k] not in manifest["models"]:
            raise ValueError(f"{name}：{cfg[k]} 不在 manifest 的 models {manifest['models']} 之中")
    allowed = set(manifest.get("prompt_variables", []))
    for path, value in leaves(cfg).items():
        if path.split(".")[-1] != "prompt":
            continue
        try:
            used = {f for _, f, _, _ in string.Formatter().parse(value) if f is not None}
        except ValueError as exc:
            raise ValueError(f"{name}.{path}：提示詞格式錯誤（{exc}）；字面上的大括號要寫成 {{{{ }}}}") from None
        if used - allowed:
            raise ValueError(f"{name}.{path}：不認得的變數 {sorted(used - allowed)}，可用的變數：{sorted(allowed)}")
    return cfg


def current(project: str) -> dict | None:
    return pg().execute("select * from control.profiles where project = %s order by version desc limit 1", (project,)).fetchone()


def version(project: str, n: int) -> dict:
    row = pg().execute("select * from control.profiles where project = %s and version = %s", (project, n)).fetchone()
    if not row:
        raise ValueError(f"{project} 沒有第 {n} 版設定")
    return row


def _paths(overrides: dict) -> dict:
    """{路徑: (plugin 名稱, 值)}。"""
    return {p: (name, v) for name, over in overrides.items() for p, v in leaves(over or {}, name).items()}


def save(project: str, overrides: dict, by: str, plugins: dict, hint: dict | None = None) -> int:
    """驗證後存成新版本。`base` 記下每個被覆蓋的項目當時預設值的雜湊，供 stale() 比對 [D123]。"""
    prev = current(project) or {"version": 0, "overrides": {}, "base": {}}
    policy = {k: v for k, v in prev["overrides"].items() if k == POLICY}  # 改 plugin 的設定不會改變審核政策
    if POLICY in overrides and overrides[POLICY] != policy.get(POLICY):
        raise ValueError(f"{POLICY} 不是 plugin 的設定。請用 review.set_policy 修改")
    overrides = {k: v for k, v in overrides.items() if k != POLICY}
    for name, over in overrides.items():
        if name not in plugins:
            raise ValueError(f"未安裝的 plugin：{name}")
        validate(plugins[name][0], plugins[name][2], over or {})
    new, old, base = _paths(overrides), _paths({k: v for k, v in prev["overrides"].items() if k != POLICY}), {}
    for path, (name, value) in new.items():
        if path in prev["base"] and old.get(path, (None, None))[1] == value:
            base[path] = prev["base"][path]  # 沒動過的項目：沿用它當初依據的預設
        else:
            base[path] = (hint or {}).get(path) or digest(_lookup(plugins[name][2], path, name))
    return _insert(project, prev["version"] + 1, overrides | policy, base, sorted(p for p in new.keys() | old.keys() if new.get(p) != old.get(p)), by)


def _insert(project: str, n: int, overrides: dict, base: dict, changed: list[str], by: str) -> int:
    pg().execute("insert into control.profiles (project, version, overrides, base, changed, by) values (%s, %s, %s, %s, %s, %s)",
                 (project, n, Jsonb(overrides), Jsonb(base), Jsonb(changed), by))
    return n


def set_policy(project: str, policy: str, by: str) -> int:
    """只改審核政策，plugin 的設定不變，所以不會觸發重跑。不需要載入 plugin。"""
    prev = current(project) or {"version": 0, "overrides": {}, "base": {}}
    return _insert(project, prev["version"] + 1, prev["overrides"] | {POLICY: policy}, prev["base"], [POLICY], by)


def stale(project: str, plugins: dict) -> list[str]:
    """Project 覆蓋過、而它依據的預設已經改變的項目。"""
    row = current(project)
    if not row:
        return []
    return sorted(p for p, (name, _) in _paths(row["overrides"]).items()
                  if name in plugins and row["base"].get(p) != digest(_lookup(plugins[name][2], p, name)))
