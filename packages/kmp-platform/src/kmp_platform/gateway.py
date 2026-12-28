"""Gateway：所有 model、OCR 與 embedding 呼叫的唯一出口 [D110, D117, D127]。
Model 送往 LiteLLM，OCR 送往 KMP_OCR_URL，embedding 送往 KMP_EMBED_URL。

呼叫結果以資料管理 project 為界快取 [D125]：同一 project、同一 model 或引擎、相同輸入與選項，不再對外送出。
M1 全平台共用一把 key，只記錄 {project, model, cached}。每個 project 一把 virtual key、內容紀錄依 project
分開存放 [D107] 屬於 M2。

embedding 成批送出，快取仍是一段文字一筆 [D246]。三種服務中斷時的做法相同 [D247]：先短暫重試，資料管理 project 的呼叫再等服務恢復，
超過上限時丟出 services.ServiceUnavailable。查詢與 agent 的呼叫只做短暫重試，不等。MCP search 的問句只試一次 [D264]。
"""
import hashlib
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections import Counter

from . import control, storage
from .config import env, pg


def check_config() -> None:
    env("KMP_GATEWAY_URL"), env("KMP_GATEWAY_KEY")


def _key(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def _cached(project: str, name: str, key_parts: list[str], cache: bool, send):
    """回傳（結果, 是否命中）。呼叫方不是資料管理 project（例如 agent）時不快取。"""
    dp = control.data_project(project)
    k = _key(name, *key_parts)
    hit = storage.cache_get(dp["key"], k) if dp and cache else None
    result = hit if hit is not None else send()
    if dp and hit is None:
        storage.cache_put(dp["key"], k, result)  # cache=False 也寫回：強制重跑的結果覆寫舊的
    _log(project, name, hit is not None)
    return result, hit is not None


def _log(project: str, name: str, cached: bool, n: int = 1) -> None:
    pg().execute("insert into control.gateway_log (project, model, cached) select %s, %s, %s from generate_series(1, %s)", (project, name, cached, n))


RETRY_WAITS = (2, 10)  # 秒；逾時、連不上、429、5xx 最多重試兩次（共三次嘗試），兩次之間依序等這兩個秒數
# 資料管理 project 的呼叫：RETRY_WAITS 用完後再等服務恢復。每等一次，就再做一輪 _post。單次呼叫約 5 分鐘 [D247]
OUTAGE_WAITS = (20, 40, 60, 120)
OUTAGE_MAX = 300  # 秒：同一個服務從第一次失敗起算，超過後不再等。很多單位同時遇到長時間中斷時，不會每個單位各等一輪
_down: dict[str, float] = {}  # 服務名稱 -> 這次中斷第一次失敗的時間。呼叫成功時清掉
# ponytail: _down 只在這個行程內。等待時佔用 pipeline 的一個並行名額。要讓多個 Dagster 執行共用時，改存資料庫
OFFLINE = (TimeoutError, urllib.error.URLError, ConnectionError, http.client.HTTPException)  # 後兩種：送出請求後、讀完回應前斷線


def _post(url: str, data: bytes | None, headers: dict, timeout: float | None = None) -> dict:
    """暫時性的失敗（逾時、連不上、429、5xx）重試；其餘的錯誤直接丟出。給 timeout（秒）時只試一次。"""
    # ponytail: urllib 的 timeout 是連線與每次讀取各自的上限，不是總時間，也不含 DNS 查詢。服務斷斷續續回應時會更久。要限制總時間時改在另一個執行緒送出
    for wait in (*(() if timeout else RETRY_WAITS), None):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=timeout or 600) as resp:
                return json.load(resp)
        except OFFLINE as exc:
            if wait is None or _refused(exc):
                raise
            time.sleep(wait)


def _refused(exc: Exception) -> bool:
    """服務有回應而且拒絕這個請求（429 以外的 4xx）：重試也不會成功。"""
    return isinstance(exc, urllib.error.HTTPError) and exc.code != 429 and exc.code < 500


def _request(service: str, project: str, url: str, data: bytes | None, headers: dict, timeout: float | None = None) -> dict:
    """送出一個請求。逾時、連不上、429、5xx 在重試與等待後仍失敗時丟出 ServiceUnavailable，處理單位之後重試。其他 4xx 照原樣丟出。
    給 timeout（秒）時只試一次，也不等服務恢復。"""
    from .services import ServiceUnavailable  # 在函式內 import，避免 pipeline、services、gateway 循環 import
    for wait in (*OUTAGE_WAITS, None):
        start = time.monotonic()
        try:
            body = _post(url, data, headers, **({"timeout": timeout} if timeout else {}))
        except OFFLINE as exc:
            if _refused(exc):
                raise
            # 呼叫方不是資料管理 project（查詢、agent）：有人在等回答，不等服務恢復
            if wait is None or timeout or not control.data_project(project) or time.monotonic() - _down.setdefault(service, start) >= OUTAGE_MAX:
                raise ServiceUnavailable(service, type(exc).__name__) from exc
            print(f"{service} 暫時無法使用（{type(exc).__name__}），{wait} 秒後再試", file=sys.stderr, flush=True)  # stdout 可能是 MCP 的通道
            time.sleep(wait)
        else:
            _down.pop(service, None)
            return body


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def call(project: str, model: str, messages: list[dict], *, allowed: list[str], cache: bool = True, **options) -> tuple[str, str]:
    """回傳（回覆的文字, gateway 回報的 model 名稱）。`allowed` 是呼叫方 manifest 宣告的 models。"""
    if model not in allowed:
        raise PermissionError(f"manifest 未宣告的 model：{model}")

    def send():
        body = _request("LLM", project, env("KMP_GATEWAY_URL").rstrip("/") + "/v1/chat/completions",
                        json.dumps({"model": model, "messages": messages, **options}).encode(),
                        {"Authorization": f"Bearer {env('KMP_GATEWAY_KEY')}", "Content-Type": "application/json"})
        return [body["choices"][0]["message"]["content"] or "", body.get("model", model)]
    (text, reported), _ = _cached(project, model, [_dumps(messages), _dumps(options)], cache, send)
    return text, reported


def embed_model() -> str | None:
    """平台用的 embedding model 名稱；沒有設定 KMP_EMBED_URL 時為 None，檢索只用 BM25。"""
    return os.environ.get("KMP_EMBED_MODEL", "bge-m3") if os.environ.get("KMP_EMBED_URL") else None


EMBED_BATCH = 32  # 一次請求最多幾段文字 [D246]
# ponytail: 一次請求最多幾個字，固定值。實測 4 個請求同時各送 32 段 8,000 字，兩次要 149 與 566 秒，逾時是 600 秒。服務變快時重量再調
EMBED_CHARS = 16000


def _batches(texts: list[str]):
    """依序切批。單獨一段超過 EMBED_CHARS 時自己一批。"""
    batch, size = [], 0
    for t in texts:
        if batch and (len(batch) >= EMBED_BATCH or size + len(t) > EMBED_CHARS):
            yield batch
            batch, size = [], 0
        batch.append(t)
        size += len(t)
    if batch:
        yield batch


def embed(project: str, model: str, texts: list[str], *, timeout: float | None = None) -> list[list[float]]:
    """文字 -> 正規化的向量，順序和 texts 相同。平台自己呼叫（發佈時建索引、查詢時轉換問句），plugin 經 ctx.embed 呼叫。

    timeout：有人在等回答時給，每批只試一次，逾時是這個秒數 [D264]。沒有給時照平常重試與等待。
    快取與 gateway_log 都是一段文字一筆。只送沒有命中快取的文字，重複的只送一次。每批成功就寫快取：後面的批失敗時，重試不必重送前面的。"""
    dp, count = control.data_project(project), Counter(texts)  # Counter 依第一次出現的順序
    found = {t: hit for t in count if dp and (hit := storage.cache_get(dp["key"], _key(model, t))) is not None}
    todo = [t for t in count if t not in found]
    _log(project, model, True, sum(count[t] for t in found))
    for batch in _batches(todo):
        body = _request("embedding", project, env("KMP_EMBED_URL").rstrip("/") + "/embed", json.dumps({"texts": batch}).encode(),
                        {"Content-Type": "application/json"}, timeout)
        if body["model"] != model:
            raise RuntimeError(f"embedding 服務的 model 是 {body['model']}，不是 {model}")
        if len(body["vectors"]) != len(batch):
            raise RuntimeError(f"embedding 服務收到 {len(batch)} 段文字，回傳 {len(body['vectors'])} 個向量")
        for t, vector in zip(batch, body["vectors"]):
            found[t] = vector
            if dp:
                storage.cache_put(dp["key"], _key(model, t), vector)
        _log(project, model, False, len(batch))
        _log(project, model, True, sum(count[t] - 1 for t in batch))  # 重複的文字：沒有另外送出
    return [found[t] for t in texts]


OCR_ENGINES = {"/ocr": "engine", "/table": "table_engine", "/document": "document_engine"}  # 端點 -> OCR 服務 GET / 的欄位


def _served_engine(project: str, path: str) -> str | None:
    """OCR 服務在這個端點用的引擎。服務拒絕 GET /、回傳的不是 JSON 物件或沒有這個欄位時是 None：無法核對。"""
    try:
        info = _request("ocr 引擎", project, env("KMP_OCR_URL").rstrip("/") + "/", None, {})
    except (urllib.error.HTTPError, ValueError):  # ValueError：不是 JSON
        return None
    return info.get(OCR_ENGINES[path]) if isinstance(info, dict) else None


def _recognize(path: str, field: str, project: str, engine: str, image: bytes, media_type: str, allowed: list[str], cache: bool):
    """OCR 服務上的一個端點。引擎與 model 用同一份核准清單，依（引擎、影像內容）快取。

    服務在引擎不符與單張圖處理失敗時都回 400，plugin 把 4xx 當成這張圖的問題。所以收到 400 時先核對引擎：不符時每張圖都不會成功，
    丟出 plugin 不會攔下的 RuntimeError，處理單位記為失敗 [D263]。"""
    if engine not in allowed:
        raise PermissionError(f"manifest 未宣告的 OCR 引擎：{engine}")
    def send():
        try:
            return _request("ocr 引擎", project, env("KMP_OCR_URL").rstrip("/") + path, image, {"Content-Type": media_type, "X-Engine": engine})[field]
        except urllib.error.HTTPError as exc:
            if exc.code == 400 and (served := _served_engine(project, path)) not in (None, engine):
                raise RuntimeError(f"OCR 服務 {path} 的引擎是 {served}，plugin 要的是 {engine}。服務與 plugin 要用同一個引擎") from exc
            raise
    extra = [] if path == "/ocr" else [path]  # 端點也在鍵裡；/ocr 不加，既有的 OCR 快取仍有效
    return _cached(project, engine, [hashlib.sha256(image).hexdigest(), media_type, *extra], cache, send)[0]


def ocr(project: str, engine: str, image: bytes, media_type: str, *, allowed: list[str], cache: bool = True) -> list[dict]:
    """回傳文字行的清單：{text, bbox（0–1）, confidence}。"""
    return _recognize("/ocr", "lines", project, engine, image, media_type, allowed, cache)


def table(project: str, engine: str, image: bytes, media_type: str, *, allowed: list[str], cache: bool = True) -> list[dict]:
    """回傳影像中的表格清單（形狀見 OCR 服務的 /table）[D143]。"""
    return _recognize("/table", "tables", project, engine, image, media_type, allowed, cache)


def document(project: str, engine: str, data: bytes, media_type: str, *, allowed: list[str], cache: bool = True) -> dict:
    """單頁文件（PDF）的元素，依閱讀順序（形狀見 OCR 服務的 /document）[D153]。"""
    return _recognize("/document", "page", project, engine, data, media_type, allowed, cache)
