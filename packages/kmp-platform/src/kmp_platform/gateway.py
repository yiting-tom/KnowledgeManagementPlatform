"""Gateway：所有 model、OCR 與 embedding 呼叫的唯一出口 [D110, D117, D127]。
Model 送往 LiteLLM，OCR 送往 KMP_OCR_URL，embedding 送往 KMP_EMBED_URL。

呼叫結果以資料管理 project 為界快取 [D125]：同一 project、同一 model 或引擎、相同輸入與選項，不再對外送出。
M1 全平台共用一把 key，只記錄 {project, model, cached}。每個 project 一把 virtual key、內容紀錄依 project
分開存放 [D107] 屬於 M2。
"""
import hashlib
import json
import os
import time
import urllib.error
import urllib.request

from . import control, storage
from .config import env, pg


def check_config() -> None:
    env("KMP_GATEWAY_URL"), env("KMP_GATEWAY_KEY")


def _cached(project: str, name: str, key_parts: list[str], cache: bool, send):
    """回傳（結果, 是否命中）。呼叫方不是資料管理 project（例如 agent）時不快取。"""
    dp = control.data_project(project)
    k = hashlib.sha256("\x1f".join([name, *key_parts]).encode()).hexdigest()
    hit = storage.cache_get(dp["key"], k) if dp and cache else None
    result = hit if hit is not None else send()
    if dp and hit is None:
        storage.cache_put(dp["key"], k, result)  # cache=False 也寫回：強制重跑的結果覆寫舊的
    pg().execute("insert into control.gateway_log (project, model, cached) values (%s, %s, %s)", (project, name, hit is not None))
    return result, hit is not None


RETRY_WAITS = (2, 10)  # 秒；逾時、連不上、429、5xx 最多重試兩次（共三次嘗試），兩次之間依序等這兩個秒數


def _post(url: str, data: bytes, headers: dict) -> dict:
    """暫時性的失敗（逾時、連不上、429、5xx）重試；其餘的錯誤直接丟出。"""
    for wait in (*RETRY_WAITS, None):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=600) as resp:
                return json.load(resp)
        except (TimeoutError, urllib.error.URLError) as exc:
            if wait is None or (isinstance(exc, urllib.error.HTTPError) and exc.code != 429 and exc.code < 500):
                raise
            time.sleep(wait)


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def call(project: str, model: str, messages: list[dict], *, allowed: list[str], cache: bool = True, **options) -> tuple[str, str]:
    """回傳（回覆的文字, gateway 回報的 model 名稱）。`allowed` 是呼叫方 manifest 宣告的 models。"""
    if model not in allowed:
        raise PermissionError(f"manifest 未宣告的 model：{model}")

    def send():
        body = _post(env("KMP_GATEWAY_URL").rstrip("/") + "/v1/chat/completions",
                     json.dumps({"model": model, "messages": messages, **options}).encode(),
                     {"Authorization": f"Bearer {env('KMP_GATEWAY_KEY')}", "Content-Type": "application/json"})
        return [body["choices"][0]["message"]["content"] or "", body.get("model", model)]
    (text, reported), _ = _cached(project, model, [_dumps(messages), _dumps(options)], cache, send)
    return text, reported


def embed_model() -> str | None:
    """平台用的 embedding model 名稱；沒有設定 KMP_EMBED_URL 時為 None，檢索只用 BM25。"""
    return os.environ.get("KMP_EMBED_MODEL", "bge-m3") if os.environ.get("KMP_EMBED_URL") else None


def embed(project: str, model: str, texts: list[str]) -> list[list[float]]:
    """文字 -> 正規化的向量。由平台自己呼叫（發佈時建索引、查詢時轉換問句），不是 plugin 的 handle。"""
    def one(text):
        def send():
            body = _post(env("KMP_EMBED_URL").rstrip("/") + "/embed", json.dumps({"texts": [text]}).encode(), {"Content-Type": "application/json"})
            if body["model"] != model:
                raise RuntimeError(f"embedding 服務的 model 是 {body['model']}，不是 {model}")
            return body["vectors"][0]
        return _cached(project, model, [text], True, send)[0]
    return [one(t) for t in texts]


def _recognize(path: str, field: str, project: str, engine: str, image: bytes, media_type: str, allowed: list[str], cache: bool):
    """OCR 服務上的一個端點。引擎與 model 用同一份核准清單，依（引擎、影像內容）快取。"""
    if engine not in allowed:
        raise PermissionError(f"manifest 未宣告的 OCR 引擎：{engine}")
    def send():  # 重試後仍連不上、逾時、429 或 5xx：丟出 ServiceUnavailable，處理單位之後重試。4xx 照原樣丟出
        from .services import ServiceUnavailable  # 在函式內 import，避免 pipeline、services、gateway 循環 import
        try:
            return _post(env("KMP_OCR_URL").rstrip("/") + path, image, {"Content-Type": media_type, "X-Engine": engine})[field]
        except (TimeoutError, urllib.error.URLError) as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code != 429 and exc.code < 500:
                raise
            raise ServiceUnavailable("ocr 引擎", type(exc).__name__) from exc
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
