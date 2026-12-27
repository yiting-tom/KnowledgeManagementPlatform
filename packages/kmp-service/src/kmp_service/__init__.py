"""Plugin 服務範本：把一個 plugin 目錄（manifest.yaml、__init__.py 的 run、選填的 defaults.yaml）啟動成 HTTP 服務。

    python -m kmp_service <plugin 目錄> [--host 127.0.0.1] [--port 8080]

協定（host-plugin-services design 第 1 節）只有兩個端點，服務不回呼平台：
    GET  /manifest → {manifest, defaults, build}
    POST /run      ← {inputs, prev, cfg, blobs}  → {version, build, outputs, dropped, proposals, checks, metrics, models, blobs}
                   plugin 丟出例外時回 500 {error, detail}
                   ctx.model、ctx.ocr 呼叫的服務斷線時回 503 {error: "ServiceUnavailable", detail}：平台保留等待，之後再送

只相依 kmp-sdk 與 pyyaml，HTTP 用標準函式庫。不依賴 kmp-platform：載入 plugin 與 ctx.map 和平台各寫一份。
"""
import base64
import dataclasses
import hashlib
import http.client
import importlib.util
import json
import os
import re
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import yaml

WORKERS = int(os.environ.get("KMP_WORKERS", "4"))
_item = threading.local()  # ctx.map 正在處理的項目所用的 model 與引擎


def build_id(path: Path) -> str:
    """KMP_SVC_BUILD；沒有設定時為目錄內所有檔案（依相對路徑排序）內容雜湊的前 12 碼。只能含英數、-、.。"""
    if build := os.environ.get("KMP_SVC_BUILD"):
        if not re.fullmatch(r"[0-9A-Za-z.-]+", build):
            raise ValueError("KMP_SVC_BUILD 只能含英數、-、.")
        return build
    h = hashlib.sha256()
    for f in sorted(p for p in path.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        h.update(str(f.relative_to(path)).encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()[:12]


def load(path) -> tuple[dict, dict, object]:
    """(manifest, defaults, run)。"""
    path = Path(path)
    spec = importlib.util.spec_from_file_location("kmp_service_plugin", path / "__init__.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    read = lambda name: yaml.safe_load((path / name).read_text(encoding="utf-8")) if (path / name).exists() else {}
    return read("manifest.yaml"), read("defaults.yaml") or {}, module.run


class ServiceUnavailable(Exception):
    """範本呼叫的 model 或 OCR 服務斷線。訊息只有環境變數名稱與原因，沒有網址。"""


def _post(endpoint: str, path: str, data: bytes, headers: dict) -> dict:
    """送到環境變數 endpoint 指的服務。逾時、連不上、429、5xx 算斷線，其他錯誤照原樣丟出（規則和平台的 gateway 相同，但不重試）。"""
    if not (url := os.environ.get(endpoint)):
        raise RuntimeError(f"沒有設定 {endpoint}")
    try:
        with urllib.request.urlopen(urllib.request.Request(url.rstrip("/") + path, data=data, headers=headers), timeout=600) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as exc:
        if exc.code != 429 and exc.code < 500:
            raise
        raise ServiceUnavailable(f"{endpoint}：HTTP {exc.code}") from exc
    except (TimeoutError, urllib.error.URLError, ConnectionError, http.client.HTTPException) as exc:
        raise ServiceUnavailable(f"{endpoint}：{type(exc).__name__}") from exc


def _ctx(blobs_in: dict[str, bytes], blobs_out: dict[str, bytes], models: list[str]) -> SimpleNamespace:
    used = lambda: getattr(_item, "models", models)  # ctx.map 之內記在該項自己的清單，結束後依項目順序併入

    def call_model(model, messages, *, cache=True, **options):  # 預設送往 OpenAI 相容端點；要用別的方法時改這裡
        headers = {"Content-Type": "application/json"} | (
            {"Authorization": f"Bearer {k}"} if (k := os.environ.get("KMP_SVC_MODEL_KEY")) else {})
        body = _post("KMP_SVC_MODEL_URL", "/v1/chat/completions",
                     json.dumps({"model": model, "messages": messages, **options}).encode(), headers)
        used().append(body.get("model", model))
        return body["choices"][0]["message"]["content"] or ""

    def recognize(path, field):  # 與平台現用的 OCR 服務同形狀
        def call(engine, image, media_type):
            out = _post("KMP_SVC_OCR_URL", path, image, {"Content-Type": media_type, "X-Engine": engine})[field]
            used().append(engine)
            return out
        return call

    def pmap(fn, items):  # 結果依項目順序；巢狀呼叫逐一執行
        items = list(items)
        if threading.current_thread().name.startswith("kmp-map") or len(items) < 2:
            return [fn(i) for i in items]

        def one(item):
            _item.models = mine = []
            try:
                return fn(item), mine
            finally:
                del _item.models
        with ThreadPoolExecutor(WORKERS, thread_name_prefix="kmp-map") as pool:
            out = list(pool.map(one, items))
        for _, mine in out:
            models.extend(mine)
        return [r for r, _ in out]

    def read_blob(name):  # 只讀請求帶來的 blob
        if name not in blobs_in:
            raise PermissionError(f"不在本次請求中：{name}")
        return blobs_in[name]

    def put_blob(data, media_type):
        name = f"assets/{hashlib.sha256(data).hexdigest()}"
        blobs_out[name] = data
        return name

    return SimpleNamespace(model=SimpleNamespace(call=call_model),
                           ocr=SimpleNamespace(read=recognize("/ocr", "lines"), table=recognize("/table", "tables"),
                                               document=recognize("/document", "page")),
                           blob=SimpleNamespace(read=read_blob, put=put_blob), map=pmap,
                           log=lambda message, **fields: None, metric=lambda name, value: None)


def app(path) -> type[BaseHTTPRequestHandler]:
    """回傳處理兩個端點的 handler 類別。"""
    path = Path(path).resolve()
    manifest, defaults, run = load(path)
    build = build_id(path)

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, obj: dict) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path != "/manifest":
                return self._send(404, {"error": "not_found"})
            self._send(200, {"manifest": manifest, "defaults": defaults, "build": build})

        def do_POST(self):
            if self.path != "/run":
                return self._send(404, {"error": "not_found"})
            try:
                req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                if not (isinstance(req, dict) and isinstance(req.get("inputs"), list) and isinstance(req.get("prev"), list)
                        and isinstance(req.get("cfg"), dict) and isinstance(req.get("blobs"), dict)):
                    raise ValueError("請求須為 {inputs: [...], prev: [...], cfg: {...}, blobs: {...}}")
                blobs_in = {k: base64.b64decode(v) for k, v in req["blobs"].items()}
                blobs_out, models = {}, []
                result = run(_ctx(blobs_in, blobs_out, models), req["inputs"], req["prev"], req["cfg"])
            except ServiceUnavailable as exc:  # 不是這份輸入的錯：回 503，平台不記為失敗
                return self._send(503, {"error": "ServiceUnavailable", "detail": str(exc)})
            except Exception as exc:  # plugin 的例外（含壞輸入）：回 500，平台記為該單位失敗
                return self._send(500, {"error": type(exc).__name__, "detail": str(exc)[:500]})
            self._send(200, {"version": manifest["version"], "build": build, **dataclasses.asdict(result), "models": models,
                             "blobs": {k: base64.b64encode(v).decode() for k, v in blobs_out.items()}})

        def log_message(self, *args):  # 不寫存取紀錄：路徑以外沒有內容，但服務端的日誌由負責人決定
            pass

    return Handler


def serve(path, host: str = "127.0.0.1", port: int = 8080) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), app(path))
