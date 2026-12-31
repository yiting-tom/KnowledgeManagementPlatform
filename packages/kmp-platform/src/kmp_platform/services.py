"""服務型 plugin（host-plugin-services）：註冊表、代理 run、健康檢查、移除。

服務由 data project 的負責人以範本（packages/kmp-service）host。平台只呼叫兩個端點：GET /manifest 與 POST /run。
服務的回應是信任邊界：先核對形狀、版本與建置、blob 的雜湊，再把紀錄交給 pipeline._execute 照常驗證後提交。
平台呼叫服務時一律不跟隨轉址。
"""
import base64
import binascii
import hashlib
import http.client
import json
import os
import re
import socket
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator
from psycopg.types.json import Jsonb

from kmp.plugin import Check, Draft, Dropped, Proposal, StageResult

from . import control, pipeline, profile, storage
from .config import DEFAULTS, pg

MAX_RESPONSE = 64 * 2**20  # ponytail: 平台常數，先定 64 MB；量到實際請求與回應的大小後調整（design 1）
# 秒：同一單位、同一指紋第 1、2 次斷線之後，Dagster 隔多久自動再觸發 [D256]。加上第一次共 AUTO_RETRIES 次，之後由人重跑。單位仍是待處理 [D253]
# ponytail: 平台常數，三種斷線共用。LLM 不在線時每個單位各試 3 次，每次最多等約 5 分鐘。單位很多而且常長時間中斷時，改成先試一個單位
RETRY_AFTER = (600, 3600)
AUTO_RETRIES = len(RETRY_AFTER) + 1
CHECK_TIMEOUT = 5  # 秒：GET /manifest（註冊與健康檢查）


class ServiceUnavailable(Exception):
    """連不上服務，或服務太慢（slow）：該單位不提交、維持待處理。訊息只有名稱與原因，不含內容。"""
    slow = False  # 連得上，但超過註冊的逾時 [D255]

    def __init__(self, name: str, reason: str, slow: bool = False):
        super().__init__(f"{name}：{reason}")
        self.name, self.reason, self.slow = name, reason, slow


class OutagePending(ServiceUnavailable):
    """還有單位因服務斷線沒有補完，所以不發佈 [D253]。訊息寫出服務、單位數、檔案與補跑的方法。只給資料提供者看。"""
    def __init__(self, message: str):
        Exception.__init__(self, message)
        self.name, self.reason = "", type(self).__name__


class ServiceError(Exception):
    """服務有回應，但這個回應使該單位失敗；code 記進 check（design 6）。"""
    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail)
        self.code = code


_draft = {"type": "object", "additionalProperties": False, "required": ["type", "payload", "support"], "properties": {
    "type": {"type": "string"}, "payload": {"type": "object"},
    "support": {"type": "array", "items": {"type": "object", "required": ["id"], "properties": {
        "id": {"type": "string"},
        "locator": {"type": "object", "required": ["page"]},  # 少了 page 時平台算不出位置，整輪執行會中斷 [D295]
        "within": {"type": "object", "properties": {
            "region": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
            "range": {"type": "string", "pattern": "^[A-Z]+[0-9]+(:[A-Z]+[0-9]+)?$"}}}}}}}}
_strs = {"type": "array", "items": {"type": "string"}}
RESPONSE = Draft202012Validator({"type": "object", "required": ["version", "build", "outputs", "dropped", "proposals", "checks", "metrics",
                                                                "models", "blobs"], "properties": {
    "version": {"type": "string"}, "build": {"type": "string"}, "outputs": {"type": "array", "items": _draft},
    "dropped": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["input_id", "reason"],
                                           "properties": {"input_id": {"type": "string"}, "reason": {"type": "string"}}}},
    "proposals": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["replaces_id", "draft"],
                                             "properties": {"replaces_id": {"type": "string"}, "draft": _draft}}},
    "checks": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["level", "code", "target"],
                                          "properties": {"level": {"enum": ["error", "warning", "info"]}, "code": {"type": "string"},
                                                         "target": {"type": "string"}, "detail": {"type": "string"}}}},
    "metrics": {"type": "object"}, "models": _strs, "blobs": {"type": "object", "additionalProperties": {"type": "string"}}}})
MANIFEST = Draft202012Validator({"type": "object", "required": ["manifest", "defaults", "build"], "properties": {
    "build": {"type": "string", "pattern": "^[0-9A-Za-z.-]+$"}, "defaults": {"type": "object"},
    "manifest": {"type": "object", "required": ["name", "version", "stage", "input_types", "output_types", "deterministic", "models",
                                                "unit_of_work"], "properties": {
        "name": {"type": "string", "pattern": "^[0-9A-Za-z_.-]+$"}, "version": {"type": "string"},
        "stage": {"enum": ["extract", "densify", "cluster", "synthesize", "compose"]},  # acquire 不行：上傳由平台進行，服務拿不到 ctx.source
        "input_types": _strs, "output_types": _strs, "models": _strs, "unit_of_work": {"enum": ["document", "project"]},
        "check_notes": {"type": "object", "additionalProperties": {"type": "string", "maxLength": 200}}}}}})


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):  # 不跟隨轉址：3xx 以 HTTPError 交回（threat-model T15）
        return None


_open = urllib.request.build_opener(_NoRedirect).open


def _http(url: str, body: bytes | None = None, timeout: float = CHECK_TIMEOUT) -> tuple[int, bytes]:
    """（狀態碼, 本文）。本文最多讀 MAX_RESPONSE + 1 位元組，讀到上限即停止。"""
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"} if body is not None else {})
    try:
        with _open(req, timeout=timeout) as resp:
            return resp.status, resp.read(MAX_RESPONSE + 1)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(MAX_RESPONSE + 1)


def _row(name: str) -> dict | None:
    return pg().execute("select * from control.services where name = %s", (name,)).fetchone()


def names() -> list[str]:
    return [r["name"] for r in pg().execute("select name from control.services order by name")]


def status(name: str) -> dict:
    """{status, up_since}：由資料庫讀，健康檢查可能在別的行程。"""
    return pg().execute("select status, up_since from control.services where name = %s", (name,)).fetchone()


def _set_status(name: str, value: str) -> None:
    pg().execute("update control.services set status = %s where name = %s", (value, name))


def _install(row: dict) -> None:
    """裝進 pipeline 的 registry：版本記為 <version>+<build>，run 是送 POST /run 的代理。"""
    manifest = row["manifest"] | {"version": f"{row['manifest']['version']}+{row['build']}"}

    def run(ctx, inputs, prev, cfg):
        return _call(row, ctx, inputs, prev, cfg)
    run.service = row
    pipeline.install(manifest, run, row["defaults"])


def load() -> list[str]:
    """把註冊表中的服務都裝進 registry。每個平台行程（driver.make()、Dagster 的每次執行）啟動時呼叫。"""
    rows = list(pg().execute("select * from control.services order by name"))
    for row in rows:
        _install(row)
    return [r["name"] for r in rows]


def _upstream_down(data: bytes) -> bool:
    """503 的本文是 {"error": "ServiceUnavailable"}：服務說它自己呼叫的 model 或 OCR 斷線（範本 kmp_service 的約定）[D255]。本文的其他內容不採用。"""
    try:
        body = json.loads(data)
    except ValueError:
        return False
    return isinstance(body, dict) and body.get("error") == "ServiceUnavailable"


def _call(row: dict, ctx, inputs: list[dict], prev: list[dict], cfg: dict) -> StageResult:
    name = row["name"]
    # 請求帶的 blob：輸入中每筆來源的副本，加上每筆輸入 payload 的 asset 所指的檔案（design 2）
    wanted = {r["id"] for r in inputs if r["type"].startswith("core/source")} | {
        r["payload"]["asset"] for r in inputs if isinstance(r["payload"].get("asset"), str)}
    # ponytail: 請求一次帶齊 blob，大小與來源檔成正比；大型 PDF 量到成本時改成分段或回呼（design 1）
    body = json.dumps({"inputs": inputs, "prev": prev, "cfg": cfg,
                       "blobs": {n: base64.b64encode(ctx.blob.read(n)).decode() for n in sorted(wanted)}}, ensure_ascii=False).encode()
    try:
        code, data = _http(row["url"] + "/run", body, row["timeout"])
    except TimeoutError:  # 讀取逾時 [D255]。連線逾時由 urllib 包成 URLError，走下一段。不設 down：服務可能只對這份輸入慢，其他單位照常送
        raise ServiceUnavailable(name, f"太慢，超過註冊的逾時 {row['timeout']} 秒", slow=True) from None
    except (urllib.error.URLError, ConnectionError, http.client.HTTPException) as exc:  # 連線被拒、連線逾時、中途斷線
        _set_status(name, "down")
        raise ServiceUnavailable(name, f"連不上（{type(getattr(exc, 'reason', exc)).__name__}）") from None
    if code == 503 and _upstream_down(data):  # 服務本身在線，所以不設 down
        raise ServiceUnavailable(name, "它使用的 model 或 OCR 斷線")
    if code in (502, 503, 504):
        _set_status(name, "down")
        raise ServiceUnavailable(name, f"連不上（HTTP {code}）")
    if code not in (200, 500):  # 含 3xx：不跟隨轉址
        raise ServiceError("unexpected_status", f"HTTP {code}")
    if len(data) > MAX_RESPONSE:
        raise ServiceError("response_too_large")
    try:
        body = json.loads(data)
    except ValueError:
        raise ServiceError("bad_response", "本文不是 JSON") from None
    if code == 500:  # plugin 的例外
        if not (isinstance(body, dict) and isinstance(body.get("error"), str)):
            raise ServiceError("bad_response", "500 的本文沒有 error")
        raise ServiceError(body["error"][:100], str(body.get("detail", ""))[:500])
    if error := next(iter(RESPONSE.iter_errors(body)), None):
        raise ServiceError("bad_response", f"{'.'.join(map(str, error.absolute_path))}：{error.message}"[:300])
    if (body["version"], body["build"]) != (row["manifest"]["version"], row["build"]):
        check_service(name)  # 建置真的換了時更新註冊，指紋改變，該單位重新待處理
        raise ServiceError("build_mismatch", f"{body['version']}+{body['build']}"[:100])

    outputs = [Draft(**d) for d in body["outputs"]]
    # 只存被本次輸出引用的 blob，先全部核對雜湊再存（design 2、threat-model T12）
    media = {d.payload["asset"]: d.payload.get("media_type", "application/octet-stream")
             for d in outputs if isinstance(d.payload.get("asset"), str) and d.payload["asset"] in body["blobs"]}
    try:
        blobs = {n: base64.b64decode(body["blobs"][n], validate=True) for n in media}
    except binascii.Error:
        raise ServiceError("bad_response", "blob 不是 base64") from None
    if any(n != f"assets/{hashlib.sha256(b).hexdigest()}" for n, b in blobs.items()):
        raise ServiceError("blob_name_mismatch")
    for n, b in blobs.items():
        ctx.blob.put(b, media[n] if isinstance(media[n], str) else "application/octet-stream")
    result = StageResult(outputs=outputs, dropped=[Dropped(**d) for d in body["dropped"]],
                         proposals=[Proposal(p["replaces_id"], Draft(**p["draft"])) for p in body["proposals"]],
                         checks=[Check(**c) for c in body["checks"]], metrics=body["metrics"])
    result.models = body["models"]  # 服務自填，平台不核對（design 4）
    return result


def _addresses(url: str, default_port: int) -> set[tuple[str, int]]:
    parts = urlsplit(url if "//" in url else "//" + url)
    try:
        port = parts.port or default_port
        return {(a[4][0], port) for a in socket.getaddrinfo(parts.hostname, port)} if parts.hostname else set()
    except (OSError, ValueError):
        return set()


def _platform_addresses() -> set[tuple[str, int]]:
    """平台自己的端點：gateway、OCR、embedding、PostgreSQL、MinIO、Milvus、Dagster 的介面。"""
    out = set()
    for var, default, port in [("KMP_GATEWAY_URL", None, 80), ("KMP_OCR_URL", None, 80), ("KMP_EMBED_URL", None, 80),
                               ("KMP_PG_DSN", DEFAULTS["KMP_PG_DSN"], 5432), ("KMP_S3_ENDPOINT", DEFAULTS["KMP_S3_ENDPOINT"], 80),
                               ("KMP_MILVUS_URI", DEFAULTS["KMP_MILVUS_URI"], 19530), ("KMP_DAGSTER_URL", "http://127.0.0.1:3000", 80)]:
        if url := os.environ.get(var, default):
            out |= _addresses(url, port)
    return out


def _fetch_manifest(url: str) -> dict | None:
    """GET /manifest；連不上、非 200、形狀不對時為 None。"""
    try:
        code, data = _http(url + "/manifest")
        got = json.loads(data) if code == 200 else None
    except (OSError, ValueError, http.client.HTTPException):
        return None
    return got if got is not None and MANIFEST.is_valid(got) else None


def _enabled_by(project: str, name: str) -> bool:
    row = profile.current(project)
    return bool(row) and (row["overrides"].get(name) or {}).get("enabled") is True


def register_service(url: str, *, project: str, timeout: int = 600, by: str) -> str:
    """註冊或更新一個服務，回傳 plugin 名稱。檢查不過時丟出 ValueError，註冊表與 registry 都不變（design 8）。"""
    url = url.rstrip("/")
    if not control.data_project(project):
        raise ValueError(f"沒有這個 data project：{project}")
    if _addresses(url, 80) & _platform_addresses():
        raise ValueError("服務位址與平台自己的端點相同，不能註冊")
    try:
        code, data = _http(url + "/manifest")
    except (OSError, http.client.HTTPException) as exc:
        raise ValueError(f"連不上服務：{type(getattr(exc, 'reason', exc)).__name__}") from None
    if code != 200:
        raise ValueError(f"GET /manifest 回 {code}，不能註冊（平台不跟隨轉址）")
    try:
        got = json.loads(data)
    except ValueError:
        raise ValueError("GET /manifest 的本文不是 JSON") from None
    if error := next(iter(MANIFEST.iter_errors(got)), None):
        raise ValueError(f"GET /manifest 不合規：{'.'.join(map(str, error.absolute_path))}：{error.message}"[:300])
    manifest, name = got["manifest"], got["manifest"]["name"]
    old = _row(name)
    if old and old["project"] != project:
        raise ValueError(f"name_taken：{name} 已由其他 project 註冊")
    if not old and name in pipeline._plugins:
        raise ValueError(f"{name} 與內建 plugin 同名")
    if clash := [n for n in pipeline._plugins if n != name and n.replace(".", "_") == name.replace(".", "_")]:
        raise ValueError(f"{name} 的 . 換成 _ 後與 {clash[0]} 相同（Dagster 的 asset 名稱）")
    if old and old["url"] != url and (users := [p for p in control.data_projects() if p != project and _enabled_by(p, name)]):
        raise ValueError(f"consent_required：已啟用的 project {users} 同意的是原來的位址")
    row = {"name": name, "url": url, "project": project, "timeout": timeout, "manifest": manifest, "defaults": got["defaults"],
           "build": got["build"], "status": "up", "up_since": storage.clock(), "by": by}
    _install(row)  # 與 install_plugin 相同的檢查；不過時 registry 不變
    pg().execute("""insert into control.services (name, url, project, timeout, manifest, defaults, build, status, up_since, by)
                    values (%(name)s, %(url)s, %(project)s, %(timeout)s, %(m)s, %(d)s, %(build)s, %(status)s, %(up_since)s, %(by)s)
                    on conflict (name) do update set url = excluded.url, timeout = excluded.timeout, manifest = excluded.manifest,
                      defaults = excluded.defaults, build = excluded.build, status = excluded.status, up_since = excluded.up_since,
                      by = excluded.by, at = now()""", row | {"m": Jsonb(manifest), "d": Jsonb(got["defaults"])})
    return name


def check_service(name: str) -> str:
    """健康檢查（design 9）：up、down、changed。只換版本或建置時更新註冊（處理單位隨之重新待處理）。"""
    row = _row(name)
    got = _fetch_manifest(row["url"])
    same = lambda m: {k: v for k, v in m.items() if k != "version"}
    if got is None:
        new = "down"
    elif same(got["manifest"]) != same(row["manifest"]) or got["defaults"] != row["defaults"]:
        new = "changed"  # type、階段、設定的形狀可能都變了，要重新註冊
    else:
        new = "up"
        row |= {"manifest": got["manifest"], "build": got["build"]}
    up_since = storage.clock() if new == "up" and row["status"] != "up" else row["up_since"]
    pg().execute("update control.services set status = %s, up_since = %s, manifest = %s, build = %s where name = %s",
                 (new, up_since, Jsonb(row["manifest"]), row["build"], name))
    if new == "up" and name in pipeline._plugins:
        _install(row | {"status": new, "up_since": up_since})
    return new


def remove_service(name: str, *, by: str) -> None:
    """同一個交易內：各 project 的輸出不再是現行輸出、從各 project 的現行設定刪除這個名稱、刪除註冊（design 8）。"""
    row = _row(name)
    with pg().transaction():
        # 只有註冊者與設定中提到它的 project 可能有它的輸出
        touched = {r["project"] for r in pg().execute("select distinct project from control.profiles where overrides ? %s", (name,))}
        for project in sorted(touched | ({row["project"]} if row else set())):
            if dp := control.data_project(project):
                storage.retire(dp["key"], name)
            if (cur := profile.current(project)) and name in cur["overrides"]:
                profile.save(project, {k: v for k, v in cur["overrides"].items() if k != name}, by, pipeline._plugins)
        pg().execute("delete from control.services where name = %s", (name,))
    pipeline._plugins.pop(name, None)
