import argparse
import signal

from . import serve

parser = argparse.ArgumentParser(prog="python -m kmp_service", description="把一個 plugin 目錄啟動成 HTTP 服務")
parser.add_argument("plugin", help="plugin 目錄：manifest.yaml、__init__.py（run）、選填的 defaults.yaml")
parser.add_argument("--host", default="127.0.0.1")
parser.add_argument("--port", type=int, default=8080)
args = parser.parse_args()
# 父行程可能忽略 SIGTERM（例如在 bash 腳本裡以 & 啟動的 Dagster），子行程會繼承。恢復預設，terminate() 才關得掉服務
signal.signal(signal.SIGTERM, signal.SIG_DFL)
server = serve(args.plugin, args.host, args.port)
print(f"serving {args.plugin} on http://{args.host}:{server.server_port}", flush=True)
server.serve_forever()
