"""連線設定，全部來自環境變數。儲存的預設值對應 deploy/compose.yaml；gateway 沒有預設值。"""
import os
import threading
from functools import cache


def env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if not value:
        raise RuntimeError(f"缺少環境變數 {name}")
    return value


# 儲存的預設位址，對應 deploy/compose.yaml；services 也用它們拒絕以平台自己的端點註冊服務
DEFAULTS = {"KMP_PG_DSN": "postgresql://kmp:kmp@127.0.0.1:55432/kmp", "KMP_S3_ENDPOINT": "127.0.0.1:59000",
            "KMP_MILVUS_URI": "http://127.0.0.1:19530"}
_local = threading.local()


def pg():
    """每個執行緒一條連線 [D151]：共用一條時，別的執行緒的語句會落進提交中的交易。"""
    if not hasattr(_local, "pg"):
        import psycopg
        from psycopg.rows import dict_row
        _local.pg = psycopg.connect(env("KMP_PG_DSN", DEFAULTS["KMP_PG_DSN"]), autocommit=True, row_factory=dict_row)
    return _local.pg


@cache
def s3():
    from minio import Minio
    return Minio(env("KMP_S3_ENDPOINT", DEFAULTS["KMP_S3_ENDPOINT"]), access_key=env("KMP_S3_ACCESS_KEY", "kmp"),
                 secret_key=env("KMP_S3_SECRET_KEY", "kmp-dev-only"), secure=False)


@cache
def milvus():
    from pymilvus import MilvusClient
    return MilvusClient(env("KMP_MILVUS_URI", DEFAULTS["KMP_MILVUS_URI"]))
