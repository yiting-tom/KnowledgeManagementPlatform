"""Embedding 服務：bge-m3（ONNX）包成一個 HTTP 端點，只由平台的 gateway 呼叫。CPU 執行，不佔 GPU。

  POST /embed   body 是 JSON {"texts": [...]}。回傳 {"model", "vectors": [[...]]}，向量已正規化（長度 1）。
  GET  /        回傳 {"model", "dim"}

不保存、不記錄送來的文字。
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

MODEL = "bge-m3"
MAX_TOKENS = 2048  # ponytail: 超過的部分不進向量（模型上限 8192，CPU 上太慢）。Densify 改成原子事實後 chunk 會短得多。
DIR = Path(__file__).parent / MODEL
_tok = Tokenizer.from_file(str(DIR / "tokenizer.json"))
_tok.enable_truncation(MAX_TOKENS)
_tok.no_padding()
_session = ort.InferenceSession(str(DIR / "model.onnx"), providers=["CPUExecutionProvider"])
_inputs = {i.name for i in _session.get_inputs()}


def embed(text: str) -> list[float]:
    # ponytail: 一次一段，不組 batch；吞吐不夠時改成依長度分組再一起算。
    ids = np.array([_tok.encode(text).ids], dtype=np.int64)
    feed = {"input_ids": ids, "attention_mask": np.ones_like(ids)}
    out = _session.run(None, {k: v for k, v in feed.items() if k in _inputs})[0]
    vec = out[0, 0] if out.ndim == 3 else out[0]  # 輸出是逐 token 的向量時取 CLS
    return [round(float(v), 6) for v in vec / np.linalg.norm(vec)]


DIM = len(embed("ok"))


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(200, {"model": MODEL, "dim": DIM})

    def do_POST(self):
        if self.path != "/embed":
            return self._send(404, {"error": "只有 POST /embed"})
        try:
            texts = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["texts"]
            self._send(200, {"model": MODEL, "vectors": [embed(t) for t in texts]})
        except Exception as exc:
            self._send(400, {"error": f"{type(exc).__name__}: {exc}"})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8766
    print(f"{MODEL} dim={DIM} listening on :{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
