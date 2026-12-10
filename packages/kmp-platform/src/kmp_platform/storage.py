"""資料管理 project 的儲存：每個 project 一個 PostgreSQL schema 與一個 MinIO bucket [D73, D106]。

`key` 來自 control.create_data_project，只含十六進位字元，所以可以直接組進識別字。
"""
import io

from psycopg.types.json import Jsonb

from .config import pg, s3


def create_project(key: str) -> None:
    pg().execute(f"""
        create schema dp_{key};
        create table dp_{key}.records (seq bigserial, id text not null, rev int not null, stage text not null, plugin text not null,
          unit text not null, live boolean not null default true, doc jsonb not null, primary key (id, rev));
        create table dp_{key}.runs (plugin text not null, unit text not null, stage text not null, input_fp text not null,
          status text not null, checks jsonb not null, at timestamptz not null default now(), primary key (plugin, unit));
        create table dp_{key}.call_cache (key text primary key, response jsonb not null, at timestamptz not null default now());
    """)
    s3().make_bucket(f"dp-{key}")


def drop_project(key: str) -> None:
    """刪掉 project 的工作區 schema 與 bucket（示範與測試的清除用）。"""
    pg().execute(f"drop schema if exists dp_{key} cascade")
    if s3().bucket_exists(f"dp-{key}"):
        for obj in s3().list_objects(f"dp-{key}", recursive=True):
            s3().remove_object(f"dp-{key}", obj.object_name)
        s3().remove_bucket(f"dp-{key}")


def put_blob(key: str, name: str, data: bytes, media_type: str) -> None:
    s3().put_object(f"dp-{key}", name, io.BytesIO(data), len(data), content_type=media_type)


def get_blob(key: str, name: str) -> bytes:
    resp = s3().get_object(f"dp-{key}", name)
    try:
        return resp.read()
    finally:
        resp.close()
        resp.release_conn()


def commit(key: str, stage: str, plugin: str, unit: str, records: list[dict], input_fp: str, status: str, checks: list[dict]) -> None:
    """一個 plugin 在一個處理單位的原子提交（A1 5.4 第 3 點）：輸出與檢查結果一起生效。

    同一個 id 已存在時保留原本的 record（id 終身不變，payload 不變）；這次沒有再產生的舊輸出改為非現行。
    """
    with pg().transaction():
        pg().execute(f"update dp_{key}.records set live = false where plugin = %s and unit = %s", (plugin, unit))
        for r in records:
            pg().execute(f"""insert into dp_{key}.records (id, rev, stage, plugin, unit, doc) values (%s, %s, %s, %s, %s, %s)
                             on conflict (id, rev) do update set live = true""",
                         (r["id"], r["version"]["rev"], stage, plugin, unit, Jsonb(r)))
        mark_run(key, stage, plugin, unit, input_fp, status, checks)


def mark_run(key: str, stage: str, plugin: str, unit: str, input_fp: str, status: str, checks: list[dict]) -> None:
    """只記執行狀態、不動 record：服務連不上時用（host-plugin-services design 6）。"""
    pg().execute(f"""insert into dp_{key}.runs (plugin, unit, stage, input_fp, status, checks) values (%s, %s, %s, %s, %s, %s)
                     on conflict (plugin, unit) do update set input_fp = excluded.input_fp, status = excluded.status,
                       checks = excluded.checks, at = now()""", (plugin, unit, stage, input_fp, status, Jsonb(checks)))


def retire(key: str, plugin: str) -> None:
    """被關閉的 plugin：既有輸出不再是現行輸出；清掉執行紀錄，重新開啟時會再執行。"""
    with pg().transaction():
        pg().execute(f"update dp_{key}.records set live = false where plugin = %s", (plugin,))
        pg().execute(f"delete from dp_{key}.runs where plugin = %s", (plugin,))


def records(key: str, stage: str, unit: str | None = None, plugin: str | None = None) -> list[dict]:
    """某階段現行的 record，依產生順序。"""
    q, args = f"select doc from dp_{key}.records where live and stage = %s", [stage]
    for col, value in (("unit", unit), ("plugin", plugin)):
        if value is not None:
            q, args = q + f" and {col} = %s", args + [value]
    return [r["doc"] for r in pg().execute(q + " order by seq", args)]


def get(key: str, record_id: str) -> dict | None:
    row = pg().execute(f"select doc from dp_{key}.records where id = %s order by rev desc limit 1", (record_id,)).fetchone()
    return row and row["doc"]


def runs(key: str, stage: str) -> list[dict]:
    return list(pg().execute(f"select * from dp_{key}.runs where stage = %s", (stage,)))


CACHE_MAX = 50000  # 每個 project 的快取筆數上限 [D125]


def cache_get(key: str, k: str):
    row = pg().execute(f"select response from dp_{key}.call_cache where key = %s", (k,)).fetchone()
    return row and row["response"]


def cache_put(key: str, k: str, response) -> None:
    pg().execute(f"""insert into dp_{key}.call_cache (key, response) values (%s, %s)
                     on conflict (key) do update set response = excluded.response, at = now()""", (k, Jsonb(response)))
    # ponytail: 每次寫入都掃一次來維持上限；筆數大到成為負擔時改成定期清理。
    pg().execute(f"delete from dp_{key}.call_cache where key in (select key from dp_{key}.call_cache order by at desc offset {CACHE_MAX})")
