"""註冊、移除、檢查服務；成功後重新載入 Dagster 的 code location（run-on-dagster design 6）。

    python -m kmp_dagster register <url> --project <data project> [--timeout 600] [--by <名稱>]
    python -m kmp_dagster remove <plugin 名稱> [--by <名稱>]
    python -m kmp_dagster check <plugin 名稱>

KMP_DAGSTER_URL（預設 http://127.0.0.1:3000）、KMP_DAGSTER_LOCATION（預設 kmp_dagster.definitions）指定要重新載入的位置。
Dagster 沒有在跑時只完成平台端的動作，並印出提示。
"""
import argparse
import getpass
import os
import sys
from urllib.parse import urlsplit

from kmp_platform import services

from . import env_list, load_platform

parser = argparse.ArgumentParser(prog="python -m kmp_dagster")
sub = parser.add_subparsers(dest="cmd", required=True)
reg = sub.add_parser("register")
reg.add_argument("url")
reg.add_argument("--project", required=True)
reg.add_argument("--timeout", type=int, default=600)
for p in (reg, rm := sub.add_parser("remove")):
    p.add_argument("--by", default=getpass.getuser())
rm.add_argument("name")
sub.add_parser("check").add_argument("name")
args = parser.parse_args()

load_platform(env_list("KMP_PLUGINS"))
if args.cmd == "check":
    print(services.check_service(args.name))
    sys.exit(0)
try:
    if args.cmd == "register":
        print(f"已註冊 {services.register_service(args.url, project=args.project, timeout=args.timeout, by=args.by)}")
    else:
        services.remove_service(args.name, by=args.by)
        print(f"已移除 {args.name}")
except ValueError as exc:
    sys.exit(f"失敗：{exc}")

url = urlsplit(os.environ.get("KMP_DAGSTER_URL", "http://127.0.0.1:3000"))
location = os.environ.get("KMP_DAGSTER_LOCATION", "kmp_dagster.definitions")
try:
    from dagster_graphql import DagsterGraphQLClient
    info = DagsterGraphQLClient(url.hostname, port_number=url.port).reload_repository_location(location)
    print(f"重新載入 {location}：{info.status.value}" + (f"（{info.message}）" if info.message else ""))
    sys.exit(0 if info.status.value == "SUCCESS" else 1)
except Exception as exc:  # Dagster 沒在跑：平台端已完成，啟動 dagster dev 時會載入
    sys.exit(f"平台端已完成，但沒有重新載入 Dagster（{type(exc).__name__}）；dagster dev 啟動或在介面上按 Reload 後才看得到")
