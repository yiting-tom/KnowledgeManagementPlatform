"""資料管理 project 的儲存：每個 project 一個 PostgreSQL schema 與一個 MinIO bucket [D73, D106]。

`key` 來自 control.create_data_project，只含十六進位字元，所以可以直接組進識別字。
"""
import io
from contextlib import contextmanager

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
        {INPUT_SETS.format(schema=f"dp_{key}")};
    """)
    s3().make_bucket(f"dp-{key}")


# 一次執行的輸入 id 清單只存一份，紀錄的 lineage.inputs_fp 指到它 [D87, D195]
INPUT_SETS = "create table if not exists {schema}.input_sets (fp text primary key, ids jsonb not null)"
# 人的決定，doc 是 ReviewRecord（A1 第 4 節）。只新增，不改也不刪。同一個目標以 seq 最大的為準 [D288]
# 第一次提交決定時才建表，新舊 project 都一樣。表不存在就是沒有決定。不放進 UPGRADE：一個交易內為幾千個 project 建表會用完 PostgreSQL 的鎖
REVIEWS = "create table if not exists {schema}.reviews (seq bigserial primary key, doc jsonb not null)"
# 既有的 project 沒有 input_sets 時補上（control.init 執行）。只認有 records 表的 schema：retrieval 等部件的同名 schema 不算
UPGRADE = """do $$ declare s text; begin
  for s in select n.nspname from pg_namespace n join pg_class c on c.relnamespace = n.oid and c.relname = 'records'
           where n.nspname like 'dp\\_%' and not exists (select 1 from pg_class i where i.relnamespace = n.oid and i.relname = 'input_sets')
  loop execute format('""" + INPUT_SETS.replace("{schema}", "%I") + """', s); end loop; end $$"""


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


def drop_blob(key: str, name: str) -> None:
    s3().remove_object(f"dp-{key}", name)


@contextmanager
def locked(key: str):
    """同一個 project 的上傳一次只有一個。鎖隨交易結束放開。"""
    with pg().transaction():
        pg().execute("select pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"kmp.upload:{key}",))
        yield


def commit(key: str, stage: str, plugin: str, unit: str, records: list[dict], input_fp: str, status: str, checks: list[dict],
           input_set: tuple[str, list[str]] | None = None, at=None) -> None:
    """一個 plugin 在一個處理單位的原子提交（A1 5.4 第 3 點）：輸出與檢查結果一起生效。

    同一個 id 已存在時保留原本的 record（id 終身不變，payload 不變）；這次沒有再產生的舊輸出改為非現行。
    input_set：（inputs_fp, 輸入 id 清單），與紀錄一起寫入；同一份清單已存在時不重寫 [D195]。at 見 mark_run。
    """
    with pg().transaction():
        pg().execute(f"update dp_{key}.records set live = false where plugin = %s and unit = %s", (plugin, unit))
        if input_set and records:
            pg().execute(f"insert into dp_{key}.input_sets values (%s, %s) on conflict (fp) do nothing", (input_set[0], Jsonb(input_set[1])))
        with pg().cursor() as cur:  # 一次送出全部列，不逐筆往返
            cur.executemany(f"""insert into dp_{key}.records (id, rev, stage, plugin, unit, doc) values (%s, %s, %s, %s, %s, %s)
                                on conflict (id, rev) do update set live = true""",
                            [(r["id"], r["version"]["rev"], stage, plugin, unit, Jsonb(r)) for r in records])
        mark_run(key, stage, plugin, unit, input_fp, status, checks, at)


def append(key: str, stage: str, plugin: str, unit: str, record: dict, input_set: tuple[str, list[str]]) -> None:
    """加一筆不是由執行產生的紀錄（人補上的內容）[D288]。不動同一個單位的其他紀錄，也不寫執行狀態。"""
    pg().execute(f"insert into dp_{key}.input_sets values (%s, %s) on conflict (fp) do nothing", (input_set[0], Jsonb(input_set[1])))
    pg().execute(f"insert into dp_{key}.records (id, rev, stage, plugin, unit, doc) values (%s, %s, %s, %s, %s, %s)",
                 (record["id"], record["version"]["rev"], stage, plugin, unit, Jsonb(record)))


def add_reviews(key: str, docs: list[dict]) -> None:
    """呼叫者持有 locked，所以多個行程同時第一次提交時，也只有一個建表。"""
    if not _has_reviews(key):
        pg().execute(REVIEWS.format(schema=f"dp_{key}"))
    with pg().cursor() as cur:
        cur.executemany(f"insert into dp_{key}.reviews (doc) values (%s)", [(Jsonb(d),) for d in docs])


def _has_reviews(key: str) -> bool:
    return pg().execute("select to_regclass(%s) is not null as ok", (f"dp_{key}.reviews",)).fetchone()["ok"]


def reviews(key: str) -> list[dict]:
    """全部的決定，依提交順序：{review, unit, plugin, live, stage, type, noop}。後面六個欄位取自目標紀錄最新的 rev。
    noop：修改的值和原始 payload 相同，效果等於核准。"""
    if not _has_reviews(key):
        return []
    return list(pg().execute(f"""select v.doc as review, r.* from dp_{key}.reviews v cross join lateral
                                   (select unit, plugin, live, stage, doc->>'type' as type, coalesce(v.doc->'value' = doc->'payload', false) as noop
                                    from dp_{key}.records where id = v.doc->>'target_id' order by rev desc limit 1) r order by v.seq"""))


def contents(key: str, unit: str) -> list[dict]:
    """一個處理單位可以由人修改的階段的現行紀錄：{id, type}，依產生順序。不讀內容。"""
    return list(pg().execute(f"""select id, doc->>'type' as type from dp_{key}.records
                                 where live and unit = %s and stage not in ('acquire', 'compose') order by seq""", (unit,)))


def mark_run(key: str, stage: str, plugin: str, unit: str, input_fp: str, status: str, checks: list[dict], at=None) -> None:
    """只記執行狀態、不動 record：服務連不上時用（host-plugin-services design 6）。at：讀輸入的時間，預設是現在。"""
    pg().execute(f"""insert into dp_{key}.runs (plugin, unit, stage, input_fp, status, checks, at) values (%s, %s, %s, %s, %s, %s, coalesce(%s, clock_timestamp()))
                     on conflict (plugin, unit) do update set input_fp = excluded.input_fp, status = excluded.status,
                       checks = excluded.checks, at = excluded.at""", (plugin, unit, stage, input_fp, status, Jsonb(checks), at))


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


def latest(key: str, record_ids: list[str]) -> dict[str, dict]:
    """多個 id 各自的最新 rev，一次讀：結果與逐一呼叫 get 相同。不存在的 id 不在結果中。"""
    rows = pg().execute(f"select distinct on (id) id, doc from dp_{key}.records where id = any(%s) order by id, rev desc", (record_ids,))
    return {r["id"]: r["doc"] for r in rows}


def links(key: str, record_ids: list[str]) -> dict[str, dict]:
    """和 latest 相同，但只有走訪出處要用的欄位：id、type、lineage 的 support 與 locators、version 的 fingerprint 與 producer。不讀 payload。"""
    rows = pg().execute(f"""select distinct on (id) id, doc->>'type' as type, doc->'lineage'->'support' as support, doc->'lineage'->'locators' as locators,
                              doc->'version'->>'fingerprint' as fp, doc->'version'->'producer' as producer from dp_{key}.records where id = any(%s) order by id, rev desc""", (record_ids,))
    return {r["id"]: {"id": r["id"], "type": r["type"], "lineage": {"support": r["support"], "locators": r["locators"] or []},
                      "version": {"fingerprint": r["fp"], "producer": r["producer"]}} for r in rows}


def input_ids(key: str, record: dict) -> list[str]:
    """紀錄的實際輸入集合（D87）：這次執行交給 plugin 的全部輸入的 id，依交給 plugin 的順序。
    舊紀錄的 lineage 直接帶清單（inputs）；新紀錄只帶雜湊（inputs_fp），清單在 input_sets [D195]。"""
    lineage = record["lineage"]
    if "inputs_fp" not in lineage:
        return lineage.get("inputs", [])
    return pg().execute(f"select ids from dp_{key}.input_sets where fp = %s", (lineage["inputs_fp"],)).fetchone()["ids"]


def runs(key: str, stage: str) -> list[dict]:
    return list(pg().execute(f"select * from dp_{key}.runs where stage = %s", (stage,)))


def run(key: str, plugin: str, unit: str) -> dict | None:
    return pg().execute(f"select * from dp_{key}.runs where plugin = %s and unit = %s", (plugin, unit)).fetchone()


def clock():
    """資料庫的時間。執行紀錄的時間都用它，不受各台機器的時鐘影響。"""
    return pg().execute("select clock_timestamp() as t").fetchone()["t"]


CACHE_MAX = 50000  # 每個 project 的快取筆數上限 [D125]


def cache_get(key: str, k: str):
    row = pg().execute(f"select response from dp_{key}.call_cache where key = %s", (k,)).fetchone()
    return row and row["response"]


def cache_put(key: str, k: str, response) -> None:
    pg().execute(f"""insert into dp_{key}.call_cache (key, response) values (%s, %s)
                     on conflict (key) do update set response = excluded.response, at = now()""", (k, Jsonb(response)))
    # ponytail: 每次寫入都掃一次來維持上限；筆數大到成為負擔時改成定期清理。
    pg().execute(f"delete from dp_{key}.call_cache where key in (select key from dp_{key}.call_cache order by at desc offset {CACHE_MAX})")
