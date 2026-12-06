"""連線設定，全部來自環境變數。儲存的預設值對應 deploy/compose.yaml；gateway 沒有預設值。"""
import os
from functools import cache


def env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if not value:
        raise RuntimeError(f"缺少環境變數 {name}")
    return value


@cache
def pg():
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(env("KMP_PG_DSN", "postgresql://kmp:kmp@127.0.0.1:55432/kmp"), autocommit=True, row_factory=dict_row)


@cache
def s3():
    from minio import Minio
    return Minio(env("KMP_S3_ENDPOINT", "127.0.0.1:59000"), access_key=env("KMP_S3_ACCESS_KEY", "kmp"),
                 secret_key=env("KMP_S3_SECRET_KEY", "kmp-dev-only"), secure=False)


@cache
def milvus():
    from pymilvus import MilvusClient
    return MilvusClient(env("KMP_MILVUS_URI", "http://127.0.0.1:19530"))
