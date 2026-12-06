"""OCR 服務：把 RapidOCR 包成一個 HTTP 端點，只由平台的 gateway 呼叫 [D117]。CPU 執行，不佔 GPU。

  POST /ocr   body 是影像的位元組。回傳 {"engine", "lines": [{"text", "bbox": [x0, y0, x1, y1], "confidence"}]}
              bbox 正規化到 0–1（相對於送入的影像）。帶 X-Engine 時必須與本服務的引擎名稱相同。
  GET  /      回傳 {"engine"}

不保存、不記錄影像與辨識出的文字。
"""
import io
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version

import numpy as np
from PIL import Image
from rapidocr import RapidOCR

ENGINE = f"rapidocr-{version('rapidocr')}"  # 名稱帶版本：換引擎或升版時，gateway 的快取與 plugin 的設定都會跟著換
_ocr, _lock = RapidOCR(), threading.Lock()  # ponytail: 一次辨識一張；吞吐不夠時改成多個行程


def read(data: bytes) -> list[dict]:
    img = Image.open(io.BytesIO(data)).convert("RGBA")
    img = Image.alpha_composite(Image.new("RGBA", img.size, "white"), img).convert("RGB")  # 透明背景當作白底
    w, h = img.size
    with _lock:
        res = _ocr(np.asarray(img)[:, :, ::-1])  # RGB -> BGR
    if res.txts is None:
        return []
    return [{"text": t, "confidence": round(float(s), 4),
             "bbox": [round(float(v), 4) for v in (b[:, 0].min() / w, b[:, 1].min() / h, b[:, 0].max() / w, b[:, 1].max() / h)]}
            for b, t, s in zip(np.asarray(res.boxes), res.txts, res.scores)]


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: dict) -> None:
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(200, {"engine": ENGINE})

    def do_POST(self):
        if self.path != "/ocr":
            return self._send(404, {"error": "只有 POST /ocr"})
        if self.headers.get("X-Engine", ENGINE) != ENGINE:
            return self._send(400, {"error": f"本服務的引擎是 {ENGINE}"})
        try:
            lines = read(self.rfile.read(int(self.headers["Content-Length"])))
        except Exception as exc:
            return self._send(400, {"error": f"{type(exc).__name__}: {exc}"})
        self._send(200, {"engine": ENGINE, "lines": lines})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"{ENGINE} listening on :{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
