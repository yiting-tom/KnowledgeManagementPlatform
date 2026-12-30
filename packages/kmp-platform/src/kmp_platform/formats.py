"""成品部件的四種型別（define-artifact-formats、access-four-formats 的型別層）：以「一個位置」為單位的寫入、固定查法、刪除。

不含組合層：部件宣告、快照、一起換版、引用的存在性檢查、grant、取用紀錄、位置命名都不在這裡。
位置由呼叫者給：`retrieval` 為 Milvus collection 名稱（lineage 另存在同名的 PostgreSQL schema，D194）；`rdb`、`graph` 為 PostgreSQL schema 名稱；`files` 為 `<bucket>/<前綴>`。
寫入只建新位置（更新＝寫到新位置），不覆寫既有的；讀取都收 `hidden`（已撤回的 lineage id），排除 `lineage_ids` 與它有交集的資料。

寫入的每一筆是一個 item：平台填的必備欄位（REQUIRED，見 artifact.item）加上紀錄的 `type` 與 `payload`。
回傳的項目是 A1 7.1 的 envelope：`retrieval` 的 `key`、`refs` 在 `content`（＝payload）裡；其他三型的 `content` 形狀固定，
`key`、`refs` 放在項目頂層，原樣回傳。合成項目（分組、目錄）只帶 `content`、`based_on`、`based_on_count`，其餘由取用層補。
"""
import io
import json
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from jsonschema import Draft202012Validator
from kmp.types import CONTAINER_SCHEMAS, IDENT, PATH
from minio.commonconfig import CopySource
from psycopg import sql
from psycopg.types.json import Jsonb
from pymilvus import AnnSearchRequest, DataType, Function, FunctionType, RRFRanker

from .config import milvus, pg, s3

TYPES = {"retrieval": ("core/chunk@0",), "rdb": ("core/row@0",), "files": ("core/file@0",),
         "graph": ("core/graph.node@0", "core/graph.edge@0")}
REQUIRED = ("rid", "classification", "review", "state", "locators", "lineage", "lineage_ids")  # design 4；另可帶 source_project、retained
LIMIT, LIMIT_MAX, TOP_K_MAX = 20, 100, 50  # access-four-formats design 7
TRAVERSE_MAX, READ_MAX, BASED_ON_MAX = 200, 100_000, 1000
NEAR_MAX, ECHO_MAX = 5, 100  # hint 最多列幾個相近的 key、回顯輸入的字元數 [D275]
NAMES_MAX, NAMES_CHARS = 50, 1000  # 錯誤訊息最多列幾個正確的名稱、共幾個字元 [D285]
LINEAGE_MAX = 4096  # Milvus ARRAY 的容量上限
TEXT_LIMIT = 60000  # Milvus VARCHAR 上限 65535 bytes。ponytail: 過長的 chunk 只索引前段，內容完整存在 meta（受 META_MAX 限制）。
META_MAX = 65536  # Milvus JSON 欄位的上限（位元組）。meta 只裝 envelope；lineage 存在同名的 PostgreSQL schema [D194]
VARCHAR_MAX = 512  # retrieval 的 id、key、lineage_ids 每個元素的上限（位元組）
INSERT_BYTES = 16 * 2**20  # Milvus 一次寫入的位元組數。一則訊息的上限是 64 MiB。一列最多約 2 MiB，所以留有餘量 [D286]
UPLOADS = 8  # 同時上傳幾個檔案。MinIO client 的連線池是 10 條
SCAN_MAX = 16384  # Milvus query 一次的上限。ponytail: describe 檢索索引只掃這麼多筆；更大時改用 query_iterator。

_LOCATION = re.compile(r"[a-z][a-z0-9_]{0,62}")  # Milvus collection、PostgreSQL schema（63 bytes）
_BUCKET = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")
_IDENT, _PATH = re.compile(IDENT.strip("^$")), re.compile(PATH[1:-1])
_validators = {t: Draft202012Validator(s) for t, s in CONTAINER_SCHEMAS.items()}
_JSON_TYPE = {str: "text", int: "bigint", float: "double precision", bool: "boolean", dict: "jsonb", list: "jsonb"}
_PY_TYPE = {"text": (str,), "bigint": (int,), "double precision": (int, float), "boolean": (bool,)}


# ---- 共通：驗證、envelope、可見 ----

def _check(kind: str, items: list[dict]) -> None:
    """全部檢查完才寫：任一筆不合格就整次拒絕，錯誤逐筆列出。"""
    if kind not in TYPES:
        raise ValueError(f"沒有這種型別：{kind}")
    errors = []
    for n, it in enumerate(items):
        who = f"第 {n} 筆（{it.get('rid')}）"
        if missing := [f for f in (*REQUIRED, "type", "payload") if f not in it]:
            errors.append(f"{who}缺少 {missing}")
            continue
        if it["type"] not in TYPES[kind]:
            errors.append(f"{who}的 type {it['type']} 不屬於 {kind}")
            continue
        if error := next(iter(_validators[it["type"]].iter_errors(it["payload"])), None):
            errors.append(f"{who} payload {'.'.join(map(str, error.absolute_path))}：{error.message}"[:300])
        ids = it["lineage_ids"]
        if not (isinstance(it["rid"], str) and it["rid"] and isinstance(ids, list) and all(isinstance(i, str) for i in ids)
                and it["rid"] in ids):
            errors.append(f"{who}的 lineage_ids 須為字串陣列、含 rid")
        elif kind == "retrieval" and len(ids) > LINEAGE_MAX:  # 只有 Milvus 有這個上限。OKF 的目錄頁可能涵蓋上萬筆上游 [D237]
            errors.append(f"{who}的 lineage_ids 有 {len(ids)} 個，超過上限 {LINEAGE_MAX}")
        elif kind == "retrieval" and not error:
            errors += _check_entity(who, it)
    errors += [f"rid 重複：{r}" for r, c in Counter(it.get("rid") for it in items).items() if c > 1]
    if not errors:
        errors += {"rdb": _check_rows, "files": _check_files, "graph": _check_edges}.get(kind, lambda _: [])(items)
    if errors:
        raise ValueError("\n".join(errors))


def check(kind: str, items: list[dict], bucket: str) -> None:
    """write 會做的內容檢查，不寫入。發佈時用：不合格就在發佈時失敗，不等到加工 [D235]。bucket：files 的 asset 所在的 bucket。"""
    _check(kind, items)
    if kind == "files":
        _check_assets(bucket, items)


def _check_assets(bucket, items):
    if missing := [it["payload"]["asset"] for it in items if "asset" in it["payload"] and not _stat(bucket, it["payload"]["asset"])]:
        raise ValueError(f"asset 不存在：{missing}")


def _meta(it: dict) -> dict:
    return {"envelope": _envelope(it, it["payload"])}


def _size(obj) -> int:
    """與 pymilvus 送出的 JSON 相同的位元組數（orjson：UTF-8、無空白）。"""
    return len(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode())


def _check_entity(who, it):
    """一筆 Milvus entity 的大小上限：寫入前擋下，不讓 Milvus 的錯誤冒出來 [D194]。"""
    errors = [f"{who}的 {name} 是 {n} 位元組，超過上限 {VARCHAR_MAX}"
              for name, v in (("rid", it["rid"]), ("key", it["payload"].get("key")), *(("lineage_ids 的元素", i) for i in it["lineage_ids"]))
              if isinstance(v, str) and (n := len(v.encode())) > VARCHAR_MAX]
    if (n := _size(_meta(it))) > META_MAX:
        errors.append(f"{who}的 meta（整個 payload 與 locators）是 {n} 位元組，超過 Milvus JSON 欄位上限 {META_MAX}")
    return errors


def too_big(it: dict) -> list[str]:
    """一筆 retrieval item 超過的 Milvus 上限。空清單表示寫得進去。"""
    n = len(it["lineage_ids"])
    return _check_entity("它", it) + ([f"lineage_ids 有 {n} 個，超過上限 {LINEAGE_MAX}"] if n > LINEAGE_MAX else [])


def _check_rows(items):
    seen, labels, errors = {}, {}, []
    for it in items:
        p = it["payload"]
        for col, v in p["values"].items():
            if v is not None:
                seen.setdefault((p["table"], col), {}).setdefault(_JSON_TYPE[type(v)], it["rid"])
        if extra := set(p.get("labels", {})) - set(p["values"]):
            errors.append(f"{it['rid']} 的 labels 有 values 沒有的欄：{sorted(extra)}")
        for col, label in p.get("labels", {}).items():
            labels.setdefault((p["table"], col), set()).add(label)
    errors += [f"表 {t} 的欄 {c} 型別不一致：{sorted(ts)}" for (t, c), ts in seen.items() if len(ts) > 1]
    return errors + [f"表 {t} 的欄 {c} 顯示名稱不一致：{sorted(ls)}" for (t, c), ls in labels.items() if len(ls) > 1]


def _check_files(items):
    return [f"路徑重複：{p}" for p, c in Counter(it["payload"]["path"] for it in items).items() if c > 1]


def _check_edges(items):
    keys = {it["payload"]["key"] for it in items if it["type"] == "core/graph.node@0"}
    return [f"懸空的邊 {it['rid']}：{end} {it['payload'][end]} 沒有節點" for it in items if it["type"] == "core/graph.edge@0"
            for end in ("from", "to") if it["payload"][end] not in keys]


def _envelope(it: dict, content) -> dict:
    """A1 7.1；artifact 的名稱、版本、部件由組合層補。"""
    return ({"item_id": it["rid"], "content": content, "classification": it["classification"]}
            | ({"source_project": it["source_project"]} if it.get("source_project") is not None else {})
            | {"review": it["review"], "state": it["state"], "locators": it["locators"]}
            | ({"retained": it["retained"]} if it.get("retained") else {}))


def _with_refs(it: dict, content) -> dict:
    return _envelope(it, content) | {"key": it.get("key"), "refs": it.get("refs") or []}


def _visible(it: dict, hidden) -> bool:
    return not set(it["lineage_ids"]) & set(hidden)


def _cut(v) -> str:
    s = str(v)
    return s if len(s) <= ECHO_MAX else s[:ECHO_MAX] + "…"


def _missing(what: str, wrong, scope: str, names: list[str]) -> str:
    """名稱寫錯時的說明，列出正確的名稱 [D285]。names 只能含看得到的。含有寫錯的字的名稱排在前面，才不會被上限截掉。"""
    out, size = [], 0
    for n in sorted(names, key=lambda n: str(wrong).lower() not in n.lower())[:NAMES_MAX]:
        if size + len(n) <= NAMES_CHARS:
            out.append(n)
            size += len(n) + 1
    if more := len(names) - len(out):
        out.append(f"另有 {more} 個，請用 describe 看全部")
    return f"沒有這個{what}：{_cut(wrong)}。{scope}的{what}：{'、'.join(out) or '沒有'}"


def _page(limit, offset) -> tuple[int, int]:
    if not (isinstance(limit, int) and 1 <= limit <= LIMIT_MAX and isinstance(offset, int) and offset >= 0):
        raise ValueError(f"limit 須為 1–{LIMIT_MAX}、offset 須 ≥ 0")
    return limit, offset


def _paged(items: list, limit: int, offset: int) -> dict:
    """items 多取一筆，用來判斷有沒有下一頁。"""
    return {"items": items[:limit]} | ({"next_offset": offset + limit} if len(items) > limit else {})


def _location(kind: str, location: str) -> str:
    if kind == "files":
        bucket, _, prefix = location.partition("/")
        if not (_BUCKET.fullmatch(bucket) and _PATH.fullmatch(prefix)):
            raise ValueError(f"檔案目錄的位置須為 <bucket>/<相對路徑>：{location}")
    elif kind not in TYPES or not _LOCATION.fullmatch(location):
        raise ValueError(f"位置名稱不合規則：{kind} {location}")
    return location


def _marked(kind: str, location: str) -> bool:
    """位置存在且是這個模組以該型別建的。刪除、讀取只對這種位置動作，避免清到工作區 schema 或來源檔。"""
    _location(kind, location)
    if kind == "retrieval":
        return milvus().has_collection(location) and milvus().describe_collection(location).get("description") == "kmp:retrieval"
    if kind == "files":
        bucket, _, prefix = location.partition("/")
        return s3().bucket_exists(bucket) and next(iter(s3().list_objects(bucket, f"{prefix}/index.json")), None) is not None
    row = pg().execute("select obj_description(oid, 'pg_namespace') as d from pg_namespace where nspname = %s", (location,)).fetchone()
    return bool(row) and row["d"] == f"kmp:{kind}"


exists = _marked


def _require(kind: str, location: str) -> str:
    if not _marked(kind, location):
        raise LookupError(f"沒有這個 {kind} 位置：{location}")
    return location


# ---- C：寫入 ----

def write(kind: str, location: str, items: list[dict], *, dense: list[list[float]] | None = None) -> int:
    """建立位置並寫入全部 item；驗證不過時什麼都不建。位置已存在時拒絕。`dense` 只用於 retrieval（與 items 同序的向量）。"""
    _location(kind, location)
    _check(kind, items)
    if dense is not None and (kind != "retrieval" or len(dense) != len(items)):
        raise ValueError("dense 只用於 retrieval，且要與 items 一樣多")
    if kind == "retrieval":
        _write_retrieval(location, items, dense)
    elif kind == "files":
        _write_files(location, items)
    else:
        with pg().transaction():  # 失敗時整個 schema 一起回復，不留半成品
            pg().execute(f'create schema "{location}"')
            pg().execute(f"comment on schema \"{location}\" is 'kmp:{kind}'")
            _write_items(location, items)
            (_write_rows if kind == "rdb" else _write_graph)(location, items)
    return len(items)


def _write_retrieval(location, items, dense):
    if milvus().has_collection(location):
        raise ValueError(f"位置已存在：{location}")
    schema = milvus().create_schema(description="kmp:retrieval")
    schema.add_field("id", DataType.VARCHAR, max_length=512, is_primary=True)
    schema.add_field("text", DataType.VARCHAR, max_length=65535, enable_analyzer=True, analyzer_params={"type": "chinese"})
    schema.add_field("sparse", DataType.SPARSE_FLOAT_VECTOR)
    schema.add_field("meta", DataType.JSON)
    schema.add_field("lineage_ids", DataType.ARRAY, element_type=DataType.VARCHAR, max_capacity=LINEAGE_MAX, max_length=512)
    schema.add_field("key", DataType.VARCHAR, max_length=512, nullable=True)
    if dense:
        schema.add_field("dense", DataType.FLOAT_VECTOR, dim=len(dense[0]))
    schema.add_function(Function(name="bm25", function_type=FunctionType.BM25, input_field_names=["text"], output_field_names=["sparse"]))
    index = milvus().prepare_index_params()
    index.add_index("sparse", index_type="SPARSE_INVERTED_INDEX", metric_type="BM25")
    if dense:
        index.add_index("dense", index_type="AUTOINDEX", metric_type="IP")  # 向量已正規化，內積即 cosine
    rows = [{"id": it["rid"], "text": it["payload"]["text"].encode()[:TEXT_LIMIT].decode(errors="ignore"), "meta": _meta(it),
             "lineage_ids": it["lineage_ids"], "key": it["payload"].get("key")} | ({"dense": dense[n]} if dense else {})
            for n, it in enumerate(items)]
    try:
        with pg().transaction():  # lineage 存在同名 schema（與 rdb、graph 的 items 表同樣的存法）[D194]；Milvus 失敗時一起回復
            pg().execute(f'create schema "{location}"')
            pg().execute(f"comment on schema \"{location}\" is 'kmp:retrieval'")
            pg().execute(f'create table "{location}".lineage (rid text primary key, lineage jsonb not null, lineage_ids text[] not null)')
            with pg().cursor() as cur:
                cur.executemany(f'insert into "{location}".lineage values (%s, %s, %s)',
                                [(it["rid"], Jsonb(it["lineage"]), it["lineage_ids"]) for it in items])
            milvus().create_collection(location, schema=schema, index_params=index, consistency_level="Strong")
            for batch in _batches(rows):  # 任一批失敗時，下面刪掉整個 collection
                milvus().insert(location, batch)
    except Exception:
        if milvus().has_collection(location):
            milvus().drop_collection(location)
        raise


def _row_size(row: dict) -> int:
    """一列送給 Milvus 的位元組數：向量一維 4 位元組，其他欄位以 JSON 計。"""
    return 4 * len(row.get("dense", ())) + _size({k: v for k, v in row.items() if k != "dense"})


def _batches(rows: list[dict], limit: int = INSERT_BYTES):
    """依序分批，每批不超過 limit 位元組。一列就超過時自己一批。"""
    batch, size = [], 0
    for row in rows:
        n = _row_size(row)
        if batch and size + n > limit:
            yield batch
            batch, size = [], 0
        batch.append(row)
        size += n
    if batch:
        yield batch


def _side(location) -> bool:
    """retrieval 位置有沒有存 lineage 的 PostgreSQL schema。D194 之前建的 collection 沒有（lineage 在 meta）。"""
    row = pg().execute("select obj_description(oid, 'pg_namespace') as d from pg_namespace where nspname = %s", (location,)).fetchone()
    return bool(row) and row["d"] == "kmp:retrieval"


def lineage(location: str, rid: str) -> dict | None:
    """一筆 entity 的 lineage（供 trace）；entity 不存在時為 None。新舊兩種 collection 都能讀 [D194]。"""
    rows = milvus().get(_location("retrieval", location), ids=[rid], output_fields=["meta"])
    if not rows:
        return None
    if "lineage" in rows[0]["meta"]:  # 舊格式
        return rows[0]["meta"]["lineage"]
    row = _side(location) and pg().execute(f'select lineage from "{location}".lineage where rid = %s', (rid,)).fetchone()
    return row["lineage"] if row else None


def _write_items(loc, items):
    pg().execute(f'''create table "{loc}".items (rid text primary key, key text, refs jsonb not null, classification text,
                     source_project text, review text not null, state text not null, locators jsonb not null, lineage jsonb not null,
                     lineage_ids text[] not null, retained jsonb)''')
    with pg().cursor() as cur:
        cur.executemany(f'insert into "{loc}".items values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)', [
            (it["rid"], it["payload"].get("key"), Jsonb(it["payload"].get("refs", [])), it["classification"], it.get("source_project"),
             it["review"], it["state"], Jsonb(it["locators"]), Jsonb(it["lineage"]), it["lineage_ids"],
             Jsonb(it["retained"]) if it.get("retained") else None) for it in items])


def _write_rows(loc, items):
    tables = {}  # 表 -> {欄: 型別}，依首次出現的順序
    for it in items:
        cols = tables.setdefault(it["payload"]["table"], {})
        for col, v in it["payload"]["values"].items():
            if v is not None or col not in cols:
                cols[col] = _JSON_TYPE[type(v)] if v is not None else cols.get(col)
    for table, cols in tables.items():
        cols = {c: t or "text" for c, t in cols.items()}  # 全為 null 的欄當作 text
        pg().execute(f'create table "{loc}"."t_{table}" (rid text primary key references "{loc}".items on delete cascade'
                     + "".join(f', "{c}" {t}' for c, t in cols.items()) + ")")
        rows = [it for it in items if it["payload"]["table"] == table]
        labels = {c: l for it in rows for c, l in it["payload"].get("labels", {}).items()}
        for c, label in labels.items():  # 顯示名稱存成欄的註解；名稱照原樣，以字面值帶入（COMMENT 不收參數）
            pg().execute(sql.SQL("comment on column {}.{}.{} is {}").format(
                sql.Identifier(loc), sql.Identifier(f"t_{table}"), sql.Identifier(c), sql.Literal(label)))
        with pg().cursor() as cur:
            names = "".join(f', "{c}"' for c in cols)
            cur.executemany(f'insert into "{loc}"."t_{table}" (rid{names}) values (%s{", %s" * len(cols)})',
                            [(it["rid"], *(_param(it["payload"]["values"].get(c)) for c in cols)) for it in rows])


def _param(v):
    return Jsonb(v) if isinstance(v, (dict, list)) else v


def _write_graph(loc, items):
    pg().execute(f'''create table "{loc}".nodes (rid text primary key references "{loc}".items on delete cascade,
                     key text not null, kind text not null, props jsonb not null);
                     create table "{loc}".edges (rid text primary key references "{loc}".items on delete cascade,
                     "from" text not null, "to" text not null, kind text not null, props jsonb not null)''')
    with pg().cursor() as cur:
        cur.executemany(f'insert into "{loc}".nodes values (%s, %s, %s, %s)', [
            (it["rid"], it["payload"]["key"], it["payload"]["kind"], Jsonb(it["payload"].get("props", {})))
            for it in items if it["type"] == "core/graph.node@0"])
        cur.executemany(f'insert into "{loc}".edges values (%s, %s, %s, %s, %s)', [
            (it["rid"], it["payload"]["from"], it["payload"]["to"], it["payload"]["kind"], Jsonb(it["payload"].get("props", {})))
            for it in items if it["type"] == "core/graph.edge@0"])


def _write_files(location, items):
    bucket, _, prefix = location.partition("/")
    if not s3().bucket_exists(bucket):
        raise ValueError(f"沒有這個 bucket：{bucket}")
    _check_assets(bucket, items)
    if next(iter(s3().list_objects(bucket, f"{prefix}/")), None) is not None:
        raise ValueError(f"位置已存在：{location}")

    def upload(it) -> dict:
        """上傳一個檔案，回傳它在 index.json 的一筆。"""
        p, name = it["payload"], f"{prefix}/{it['payload']['path']}"
        if "asset" in p:
            s3().copy_object(bucket, name, CopySource(bucket, p["asset"]))  # 複製到版本前綴下，版本可獨立清除
            size = _stat(bucket, p["asset"]).size
        else:
            data = p["text"].encode()
            s3().put_object(bucket, name, io.BytesIO(data), len(data), content_type=p["media_type"])
            size = len(data)
        return {k: it[k] for k in (*REQUIRED, "source_project", "retained") if k in it} \
            | {"path": p["path"], "media_type": p["media_type"], "size": size, "binary": "asset" in p, "key": p["path"], "refs": p.get("refs", [])}

    try:
        with ThreadPoolExecutor(UPLOADS) as pool:  # 逐檔上傳時，幾千個檔要幾十秒。失敗時等上傳中的檔案結束，才往下清除
            index = list(pool.map(upload, sorted(items, key=lambda i: i["payload"]["path"])))
        _put_index(bucket, prefix, index)  # 最後寫 index.json：有它才算位置存在
    except Exception:
        _remove(bucket, prefix)
        raise


def _stat(bucket, name):
    try:
        return s3().stat_object(bucket, name)
    except Exception:
        return None


def _put_index(bucket, prefix, index):
    data = json.dumps({"files": index}, ensure_ascii=False).encode()
    s3().put_object(bucket, f"{prefix}/index.json", io.BytesIO(data), len(data), content_type="application/json")


def _index(location) -> tuple[str, str, list[dict]]:
    bucket, _, prefix = _require("files", location).partition("/")
    resp = s3().get_object(bucket, f"{prefix}/index.json")
    try:
        return bucket, prefix, json.loads(resp.read())["files"]
    finally:
        resp.close()
        resp.release_conn()


def _remove(bucket, prefix):
    for obj in s3().list_objects(bucket, f"{prefix}/", recursive=True):
        s3().remove_object(bucket, obj.object_name)


# ---- D：刪除 ----

def drop(kind: str, location: str) -> None:
    """清掉整個位置。"""
    _require(kind, location)
    if kind == "retrieval":
        milvus().drop_collection(location)
        if _side(location):
            pg().execute(f'drop schema "{location}" cascade')
    elif kind == "files":
        _remove(*location.split("/", 1))
    else:
        pg().execute(f'drop schema "{location}" cascade')


def discard(kind: str, location: str) -> None:
    """清掉一個位置留下的任何東西，包括沒有寫完的（drop 只認寫完的位置）。沒有東西時不做事。只用於平台自己算出或登記的位置。"""
    _location(kind, location)
    if kind == "files":
        bucket, _, prefix = location.partition("/")
        if s3().bucket_exists(bucket):
            _remove(bucket, prefix)
        return
    if kind == "retrieval" and milvus().has_collection(location):
        milvus().drop_collection(location)
    pg().execute(f'drop schema if exists "{location}" cascade')


def erase(kind: str, location: str, lineage_ids) -> int:
    """實際刪掉 lineage_ids 與 ids 有交集的資料（安全性撤回）；回傳刪掉的筆數。Milvus 的實體清除要等 compaction。"""
    ids = sorted(set(lineage_ids))
    _require(kind, location)
    if not ids:
        return 0
    if kind == "retrieval":
        if _side(location):
            pg().execute(f'delete from "{location}".lineage where lineage_ids && %s::text[]', (ids,))
        return milvus().delete(location, filter="ARRAY_CONTAINS_ANY(lineage_ids, {ids})", filter_params={"ids": ids})["delete_count"]
    if kind == "files":
        bucket, prefix, index = _index(location)
        gone = [f for f in index if not _visible(f, ids)]
        for f in gone:
            s3().remove_object(bucket, f"{prefix}/{f['path']}")
        _put_index(bucket, prefix, [f for f in index if _visible(f, ids)])
        return len(gone)
    return pg().execute(f'delete from "{location}".items where lineage_ids && %s::text[]', (ids,)).rowcount  # 資料表的列跟著 cascade


# ---- R：讀取（共通）----

_VIS = "not (i.lineage_ids && %(hidden)s::text[])"
_ENV = "i.rid, i.key, i.refs, i.classification, i.source_project, i.review, i.state, i.locators, i.retained"


def _mfilter(hidden, extra: str = "", **params) -> tuple[str, dict]:
    """Milvus 的可見條件；hidden 為空時不加，舊 collection 沒有 lineage_ids 也能查。"""
    parts = ([extra] if extra else []) + (["not ARRAY_CONTAINS_ANY(lineage_ids, {hidden})"] if hidden else [])
    return " and ".join(parts), params | ({"hidden": sorted(hidden)} if hidden else {})


def describe(kind: str, location: str, hidden) -> dict:
    """「裡面有什麼」，只由看得到的資料算出（access-four-formats design 2）。"""
    _require(kind, location)
    h = {"hidden": sorted(hidden)}
    if kind == "retrieval":
        expr, params = _mfilter(hidden)
        rows = milvus().query(location, filter=expr, filter_params=params, output_fields=["meta"], limit=SCAN_MAX)
        return {"items": len(rows), "keys": sorted({k for r in rows for k in r["meta"]["envelope"]["content"]} - {"text"})}
    if kind == "files":
        return {"files": sum(_visible(f, hidden) for f in _index(location)[2])}
    if kind == "rdb":
        return {"tables": _table_shapes(location, _tables(location), h)}
    edges = pg().execute(f'''select e.kind, count(distinct e.rid) as count, array_agg(distinct f.kind order by f.kind) as from_kinds,
                             array_agg(distinct t.kind order by t.kind) as to_kinds from ({_ve(location)}) e
                             join ({_vn(location)}) f on f.key = e."from" join ({_vn(location)}) t on t.key = e."to"
                             group by e.kind order by e.kind''', h)
    return {"node_kinds": _node_kinds(location, h), "edge_kinds": list(edges)}


def get(kind: str, location: str, key: str, hidden) -> dict:
    """依鍵取看得到的項目（供日後 follow）：段落與列的 key、檔案的 path、節點的 key。同一鍵可有多筆。"""
    _require(kind, location)
    if kind == "retrieval":
        expr, params = _mfilter(hidden, "key == {key}", key=key)
        rows = milvus().query(location, filter=expr, filter_params=params, output_fields=["meta"], limit=SCAN_MAX)
        return {"items": sorted((r["meta"]["envelope"] for r in rows), key=lambda e: e["item_id"])}
    if kind == "files":
        return {"items": [_file_item(f) for f in _index(location)[2] if f["path"] == key and _visible(f, hidden)]}
    h = {"hidden": sorted(hidden), "key": key}
    if kind == "graph":
        return {"items": [_with_refs(r, {"key": r["key"], "kind": r["kind"], "props": r["props"]})
                          for r in pg().execute(f"select n.kind, n.props, {_ENV} from \"{location}\".nodes n join \"{location}\".items i "
                                                f"using (rid) where i.key = %(key)s and {_VIS} order by i.rid", h)]}
    items = []
    for table, cols in _tables(location).items():
        sel = "".join(f't."{c}" as "c_{c}", ' for c in cols)
        for r in pg().execute(f'select {sel}{_ENV} from "{location}"."t_{table}" t join "{location}".items i using (rid) '
                              f"where i.key = %(key)s and {_VIS} order by i.rid", h):
            items.append(_with_refs(r, {"table": table, "values": {c: r[f"c_{c}"] for c in cols}}))
    return {"items": items}


def refs_of(kind: str, location: str, rid: str, hidden) -> list[dict] | None:
    """一筆看得到的項目的 refs（供 follow 沿引用走，access-four-formats design 10）；看不到與不存在時同為 None。"""
    _require(kind, location)
    if kind == "retrieval":
        expr, params = _mfilter(hidden, "id == {rid}", rid=rid)
        rows = milvus().query(location, filter=expr, filter_params=params, output_fields=["meta"], limit=1)
        return rows[0]["meta"]["envelope"]["content"].get("refs", []) if rows else None
    if kind == "files":
        f = next((f for f in _index(location)[2] if f["rid"] == rid and _visible(f, hidden)), None)
        return f["refs"] if f else None
    r = pg().execute(f'select i.refs from "{location}".items i where i.rid = %(rid)s and {_VIS}', {"rid": rid, "hidden": sorted(hidden)}).fetchone()
    return r["refs"] if r else None


def trace(kind: str, location: str, rid: str, hidden) -> dict | None:
    """一筆看得到的項目的 lineage，四種型別都能讀 [D278]；看不到與不存在時同為 None。"""
    _require(kind, location)
    if kind == "retrieval":
        return None if refs_of(kind, location, rid, hidden) is None else lineage(location, rid)
    if kind == "files":
        return next((f["lineage"] for f in _index(location)[2] if f["rid"] == rid and _visible(f, hidden)), None)
    shown = f"and i.rid in (select rid from ({_vn(location)}) n union all select rid from ({_ve(location)}) v)" if kind == "graph" else ""  # 一端看不到的邊也看不到
    r = pg().execute(f'select i.lineage from "{location}".items i where i.rid = %(rid)s and {_VIS} {shown}', {"rid": rid, "hidden": sorted(hidden)}).fetchone()
    return r["lineage"] if r else None


# ---- R：檢索索引 ----

def search(location: str, text: str, hidden, top_k: int = 5, *, vector: list[float] | None = None, keyword: bool = True) -> dict:
    """BM25；給了查詢向量（且位置有建 dense）時與向量檢索以 RRF 合併 [D127]；另給 keyword=False 時只用向量。每筆另帶 `score`。"""
    _location("retrieval", location)
    if not (isinstance(top_k, int) and 1 <= top_k <= TOP_K_MAX):
        raise ValueError(f"top_k 須為 1–{TOP_K_MAX}")
    expr, params = _mfilter(hidden)
    if vector is None:
        hits = milvus().search(location, data=[text], anns_field="sparse", limit=top_k, output_fields=["meta"],
                               filter=expr, filter_params=params)[0]
    elif not keyword:
        hits = milvus().search(location, data=[vector], anns_field="dense", limit=top_k, output_fields=["meta"],
                               filter=expr, filter_params=params)[0]
    else:
        wide = top_k * 4  # 兩路各取寬一點再合併
        hits = milvus().hybrid_search(location, [AnnSearchRequest([text], "sparse", {}, limit=wide, expr=expr, expr_params=params),
                                                 AnnSearchRequest([vector], "dense", {}, limit=wide, expr=expr, expr_params=params)],
                                      RRFRanker(), limit=top_k, output_fields=["meta"])[0]
    return {"items": [h["entity"]["meta"]["envelope"] | {"score": h["distance"]} for h in hits]}


# ---- R：表格 ----

_OPS = {"=": "=", "!=": "<>", "<": "<", "<=": "<=", ">": ">", ">=": ">="}
_FNS = ("count", "sum", "avg", "min", "max")


def _tables(location) -> dict[str, dict[str, str]]:
    """表 -> {欄: 型別}，取自 schema 的實際欄位。"""
    out = {}
    for r in pg().execute("""select table_name, column_name, data_type from information_schema.columns
                             where table_schema = %s and table_name like 't\\_%%' and column_name <> 'rid' order by table_name, ordinal_position""",
                          (location,)):
        out.setdefault(r["table_name"][2:], {})[r["column_name"]] = r["data_type"]
    return out


def _table_shapes(location, tables: dict[str, dict[str, str]], h) -> list[dict]:
    """tables 中有看得到的列的表，各取有看得到的值的欄。describe 與錯誤訊息共用，所以兩者看得到的相同 [D285]。"""
    out = []
    for table, cols in tables.items():
        counts = "".join(f', count(t."{c}") as "c_{c}"' for c in cols)
        r = pg().execute(f'select count(*) as __n{counts} from "{location}"."t_{table}" t join "{location}".items i using (rid) '
                         f'where {_VIS}', h).fetchone()
        labels = {x["attname"]: x["label"] for x in pg().execute(
            "select attname, col_description(attrelid, attnum) as label from pg_attribute where attrelid = %s::regclass and attnum > 0",
            (sql.SQL("{}.{}").format(sql.Identifier(location), sql.Identifier(f"t_{table}")).as_string(pg()),))}
        if r["__n"]:
            out.append({"table": table, "rows": r["__n"], "columns": [{"name": c, "type": t} | (
                {"label": labels[c]} if labels.get(c) else {}) for c, t in cols.items() if r[f"c_{c}"]]})
    return out


def select(location: str, request: dict, hidden) -> dict:
    """{table, columns?, where?: [[欄, 運算子, 值]…], group_by?, aggregate?: [{fn, column?, as}…], order_by?: [[名, asc|desc]…], limit?, offset?}。
    名稱以位置的實際欄位驗證，值一律以參數帶入；撤回過濾與條件在同一個 WHERE，所以聚合只看得到可見的列。"""
    _require("rdb", location)
    if extra := set(request) - {"table", "columns", "where", "group_by", "aggregate", "order_by", "limit", "offset"}:
        raise ValueError(f"不支援的參數：{sorted(extra)}")
    table = request.get("table")
    tables, h = _tables(location), {"hidden": sorted(hidden)}
    cols = tables.get(table) if isinstance(table, str) else None

    def no_table():
        return ValueError(_missing("表", table, "這個部件", [t["table"] for t in _table_shapes(location, tables, h)]))

    if cols is None:
        raise no_table()

    def col(c, *, numeric=False, plain=False):
        if not isinstance(c, str) or c not in cols:
            shape = _table_shapes(location, {table: cols}, h)
            if not shape:  # 全部撤回的表與不存在的表，訊息相同
                raise no_table()
            raise ValueError(_missing("欄", c, "這個表", [x["name"] + (f"（{_cut(x['label'])}）" if x.get("label") else "") for x in shape[0]["columns"]]))
        if (numeric and cols[c] not in ("bigint", "double precision")) or (plain and cols[c] == "jsonb"):
            raise ValueError(f"欄 {c} 的型別 {cols[c]} 不能這樣用")
        return f't."{c}"'

    def value(c, v):
        if not (isinstance(v, _PY_TYPE.get(cols[c], ())) and (cols[c] == "boolean" or not isinstance(v, bool))):
            raise ValueError(f"欄 {c}（{cols[c]}）的值型別不符：{_cut(repr(v))}")
        return v

    params, conds = dict(h), []
    for n, cond in enumerate(request.get("where") or []):
        if not (isinstance(cond, (list, tuple)) and len(cond) == 3):
            raise ValueError(f"條件要是 [欄, 運算子, 值]：{_cut(cond)}")
        c, op, v = cond
        col(c)  # 先查欄名：欄名與其他地方都錯時，先列出正確的欄
        if op == "is_null":
            if not isinstance(v, bool):
                raise ValueError("is_null 的值要是布林")
            conds.append(f"{col(c)} is {'' if v else 'not '}null")
            continue
        p = f"w{n}"
        if op in _OPS:
            conds.append(f"{col(c, plain=True)} {_OPS[op]} %({p})s")
            params[p] = value(c, v)
        elif op == "in":
            if not isinstance(v, list):
                raise ValueError("in 的值要是陣列")
            conds.append(f"{col(c, plain=True)} = any(%({p})s)")
            params[p] = [value(c, x) for x in v]
        elif op == "contains":
            if cols[c] != "text" or not isinstance(v, str):
                raise ValueError("contains 只用於文字欄，值要是字串")
            params[p] = "%" + v.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            conds.append(f"{col(c)} ilike %({p})s")
        else:
            raise ValueError(f"不支援的運算子：{_cut(op)}")
    limit, offset = _page(request.get("limit", LIMIT), request.get("offset", 0))
    where = " and ".join([_VIS, *conds])
    src = f'from "{location}"."t_{table}" t join "{location}".items i using (rid) where {where}'
    group, aggs = request.get("group_by") or [], request.get("aggregate") or []

    def order(names: list, tail: list[str], ref: str = "") -> str:
        out = []
        for o in request.get("order_by") or []:
            if not (isinstance(o, (list, tuple)) and len(o) == 2 and o[1] in ("asc", "desc")):
                raise ValueError(f'排序的每一項要是 [名稱, "asc" 或 "desc"]，例如 [["c1", "desc"]]：{_cut(o)}')
            if o[0] not in names:
                if not group and not aggs:
                    col(o[0])
                raise ValueError(_missing("排序名稱", o[0], "分組或聚合後可用", names))
            out.append(f'{ref}"{o[0]}" {o[1]}')
        return " order by " + ", ".join(out + tail) if out or tail else ""

    if not group and not aggs:
        chosen = request.get("columns") or list(cols)
        sel = "".join(f'{col(c)} as "c_{c}", ' for c in chosen)  # 加前綴：欄名可能與 items 的欄同名
        rows = list(pg().execute(f"select {sel}{_ENV} {src}{order(list(cols), ['i.rid'], 't.')} limit {limit + 1} offset {offset}", params))
        return _paged([_with_refs(r, {"table": table, "values": {c: r[f"c_{c}"] for c in chosen}}) for r in rows], limit, offset)

    if request.get("columns"):
        raise ValueError("分組或聚合時不能指定 columns")
    sel, aliases = [f'{col(g)} as "{g}"' for g in group], []
    for a in aggs:
        fn, alias = a.get("fn"), a.get("as")
        if (fn not in _FNS or not (isinstance(alias, str) and _IDENT.fullmatch(alias)) or alias in aliases or alias in group
                or set(a) - {"fn", "column", "as"}):
            raise ValueError('聚合的每一項要像 {"fn": "avg", "column": "c1", "as": "mean"}。'
                             f"fn 須為 {'、'.join(_FNS)}。as 是小寫英文字母開頭的名稱，不能重複：{_cut(a)}")
        if fn == "count":
            expr = f"count({col(a['column'])})" if a.get("column") else "count(*)"
        elif fn == "sum":
            c = col(a.get("column"), numeric=True)
            expr = f"sum({c})" + ("::bigint" if cols[a["column"]] == "bigint" else "")
        elif fn == "avg":
            expr = f"avg({col(a.get('column'), numeric=True)})::double precision"
        else:
            expr = f"{fn}({col(a.get('column'), plain=True)})"
        sel.append(f'{expr} as "{alias}"')
        aliases.append(alias)
    sel += ["count(*) as __n", f"(array_agg(i.rid order by i.rid))[1:{BASED_ON_MAX}] as __b"]
    group_sql = " group by " + ", ".join(f't."{g}"' for g in group) if group else ""
    tail = [f'"{g}"' for g in group]
    rows = list(pg().execute(f"select {', '.join(sel)} {src}{group_sql}{order(group + aliases, tail)} "
                             f"limit {limit + 1} offset {offset}", params))
    return _paged([{"content": {"table": table, "group": {g: r[g] for g in group}, "values": {a: _num(r[a]) for a in aliases}, "rows": r["__n"]},
                    "based_on": r["__b"] or [], "based_on_count": r["__n"]} for r in rows if r["__n"] or not group], limit, offset)


def _num(v):
    return float(v) if isinstance(v, Decimal) else v


# ---- R：檔案目錄 ----

def _file_item(f: dict) -> dict:
    return _with_refs(f, {"path": f["path"], "media_type": f["media_type"], "size": f["size"]})


def list_files(location: str, hidden, prefix: str = "", limit: int = LIMIT, offset: int = 0) -> dict:
    """一層：該目錄的檔案各一筆、子目錄各一筆合成項目。目錄只由看得到的路徑推得。"""
    if prefix and not _PATH.fullmatch(prefix):
        raise ValueError(f"prefix 不合規則：{prefix}")
    limit, offset = _page(limit, offset)
    base, entries, dirs = prefix + "/" if prefix else "", [], {}
    for f in _index(location)[2]:
        if _visible(f, hidden) and f["path"].startswith(base):
            rest = f["path"][len(base):]
            if "/" in rest:
                dirs.setdefault(base + rest.split("/")[0], []).append(f["rid"])
            else:
                entries.append(_file_item(f))
    entries += [{"content": {"path": d, "kind": "dir", "files": len(rids)}, "based_on": sorted(rids)[:BASED_ON_MAX],
                 "based_on_count": len(rids)} for d, rids in dirs.items()]
    entries.sort(key=lambda e: e["content"]["path"])
    return _paged(entries[offset:offset + limit + 1], limit, offset)


def read_file(location: str, path: str, hidden, offset: int = 0) -> dict:
    """看不到的路徑與不存在的路徑回應相同（沒有項目）。文字一次最多 READ_MAX 字元；asset 只回中繼資料。"""
    if not _PATH.fullmatch(path) or not (isinstance(offset, int) and offset >= 0):
        raise ValueError(f"路徑或 offset 不合規則：{path} {offset}")
    bucket, prefix, index = _index(location)
    f = next((f for f in index if f["path"] == path and _visible(f, hidden)), None)
    if not f:
        return {"items": []}
    if f["binary"]:
        return {"items": [_with_refs(f, {"path": path, "media_type": f["media_type"], "size": f["size"], "binary": True})]}
    resp = s3().get_object(bucket, f"{prefix}/{path}")
    try:
        text = resp.read().decode()
    finally:
        resp.close()
        resp.release_conn()
    return {"items": [_with_refs(f, {"path": path, "media_type": f["media_type"], "text": text[offset:offset + READ_MAX],
                                     "offset": offset, "total": len(text)})]}


# ---- R：關係圖 ----

def _vn(loc):
    """看得到的節點列。"""
    return f'select n.*, i.lineage_ids from "{loc}".nodes n join "{loc}".items i using (rid) where {_VIS}'


def _ve(loc):
    """看得到、且兩端都有看得到的節點的邊（否則邊上的 key 會透露被撤回的節點）。"""
    return (f'select e.* from "{loc}".edges e join "{loc}".items i using (rid) where {_VIS} '
            f'and e."from" in (select key from ({_vn(loc)}) a) and e."to" in (select key from ({_vn(loc)}) b)')


def _node_kinds(location, h) -> list[dict]:
    return list(pg().execute(f'''select n.kind, count(distinct n.rid) as count, min(n.key) as example_key, array_remove(array_agg(distinct k order by k), null) as props
                                 from ({_vn(location)}) n left join lateral jsonb_object_keys(n.props) k on true group by n.kind order by n.kind''', h))


_EMPTY = "這個圖是空的，沒有節點。請用 describe 看其他部件"  # 全部撤回與沒有寫入節點，說明相同


def _match_hint(location, h, kind, props) -> str:
    """match 沒有結果時的說明。種類或屬性名寫錯時，列出看得到的名稱 [D285]。"""
    kinds = {k["kind"]: k["props"] for k in _node_kinds(location, h)}
    if not kinds:
        return _EMPTY
    out = [_missing("節點種類", kind, "這個圖", list(kinds))] if kind is not None and kind not in kinds else []
    names = kinds[kind] if kind in kinds else sorted({p for ps in kinds.values() for p in ps})
    if wrong := [p for p in props or {} if p not in names]:
        out.append(_missing("屬性", wrong[0], "這種節點" if kind in kinds else "這個圖", names))
    return "。".join(out) or "沒有符合的節點。kind 與 props 的值要完全相同，包含大小寫。請用 describe 看種類、屬性名與 key 的例子"


def _kinds_hint(location, h, edge_kinds, node_kinds) -> str:
    """traverse 沒有走到任何邊時，列出寫錯的種類與看得到的種類 [D285]。種類都存在時為空字串。"""
    out = []
    for what, wanted, view in (("邊的種類", edge_kinds, _ve), ("節點種類", node_kinds, _vn)):
        names = wanted and [r["kind"] for r in pg().execute(f"select distinct kind from ({view(location)}) x order by kind", h)]
        if wrong := [k for k in wanted or [] if k not in names]:
            out.append(_missing(what, wrong[0], "這個圖", names))
    return "。".join(out)


def _start_hint(location, h) -> str:
    """traverse 找不到起點時的說明，只由看得到的節點產生 [D275]。相近：不分大小寫相同，兩邊都可以去掉第一個冒號以前的字。"""
    if not pg().execute(f"{_vn(location)} limit 1", h).fetchone():
        return _EMPTY
    # ponytail: 找不到起點時掃一次全部節點。圖很大而且常常查錯時，再加 lower(key) 的索引
    near = [r["key"] for r in pg().execute(f"""select distinct key from ({_vn(location)}) n, (select lower(%(start)s::text) as s) q
        where lower(key) in (s, substr(s, strpos(s, ':') + 1)) or lower(substr(key, strpos(key, ':') + 1)) in (s, substr(s, strpos(s, ':') + 1))
        order by key limit {NEAR_MAX}""", h)]
    start = _cut(h["start"])
    if near:
        return f"沒有 key 是「{start}」的節點。相近的 key：{'、'.join(near)}。start 要與 key 完全相同"
    return f"沒有 key 是「{start}」的節點。請先用 match 找節點的 key"


def match(location: str, hidden, kind: str | None = None, props: dict | None = None, limit: int = LIMIT, offset: int = 0) -> dict:
    """依 kind 與 props（包含比對）找節點。第一頁就沒有結果時另帶 hint [D275]。"""
    _require("graph", location)
    if props is not None and not isinstance(props, dict):
        raise ValueError("props 要是物件")
    limit, offset = _page(limit, offset)
    h = {"hidden": sorted(hidden)}
    rows = pg().execute(f'''select n.key as nkey, n.kind, n.props, {_ENV} from "{location}".nodes n join "{location}".items i using (rid)
                            where {_VIS} and (%(kind)s::text is null or n.kind = %(kind)s) and n.props @> %(props)s
                            order by i.rid limit {limit + 1} offset {offset}''',
                        h | {"kind": kind, "props": Jsonb(props or {})}).fetchall()
    if not rows and not offset:
        return {"items": [], "hint": _match_hint(location, h, kind, props)}
    return _paged([_with_refs(r, {"key": r["nkey"], "kind": r["kind"], "props": r["props"]}) for r in rows], limit, offset)


_STEP = {"out": ('e."from" = w.key', 'e."to"'), "in": ('e."to" = w.key', 'e."from"'),
         "both": ('w.key in (e."from", e."to")', 'case when e."from" = w.key then e."to" else e."from" end')}


def traverse(location: str, start: str, hidden, direction: str = "out", edge_kinds: list[str] | None = None,
             node_kinds: list[str] | None = None, depth: int = 1) -> dict:
    """由 key 為 start 的全部可見節點出發，沿可見的邊走 1–5 步。node_kinds 限制走到的節點（不限起點）。
    回傳走到的節點與邊（各帶 depth），最多 TRAVERSE_MAX 個，超過時 truncated。深度有上限，成環也會結束。
    找不到起點時 items 是空的，另帶 hint [D275]。找到起點時 items 至少有起點。
    這時只有沒走到邊、且 edge_kinds 或 node_kinds 有不存在的種類，才帶 hint [D285]。"""
    _require("graph", location)
    if direction not in _STEP or not (isinstance(depth, int) and 1 <= depth <= 5):
        raise ValueError("direction 須為 out、in、both，depth 須為 1–5")
    on, nxt = _STEP[direction]
    p = {"hidden": sorted(hidden), "start": start, "depth": depth, "ek": edge_kinds, "nk": node_kinds}
    walk = list(pg().execute(f'''with recursive vn as ({_vn(location)}), ve as ({_ve(location)}),
        walk(key, d, erid) as (
          select key, 0, null::text from vn where key = %(start)s
          union
          select {nxt}, w.d + 1, e.rid from walk w join ve e on {on}
          where w.d < %(depth)s and (%(ek)s::text[] is null or e.kind = any(%(ek)s))
            and (%(nk)s::text[] is null or exists (select 1 from vn where vn.key = {nxt} and vn.kind = any(%(nk)s))))
        select key, min(d) as d, array_remove(array_agg(erid), null) as erids from walk group by key''', p))
    if not walk:
        return {"items": [], "hint": _start_hint(location, {"hidden": p["hidden"], "start": start})}
    depth_of = {w["key"]: w["d"] for w in walk}
    edge_depth = {e: w["d"] for w in walk for e in w["erids"]}
    nodes = pg().execute(f'''select n.key as nkey, n.kind, n.props, {_ENV} from "{location}".nodes n join "{location}".items i using (rid)
                             where {_VIS} and n.key = any(%(keys)s)''', {"hidden": p["hidden"], "keys": list(depth_of)})
    edges = pg().execute(f'''select e."from", e."to", e.kind, e.props, {_ENV} from "{location}".edges e join "{location}".items i using (rid)
                             where e.rid = any(%(rids)s)''', {"rids": list(edge_depth)})
    out = [_with_refs(r, {"key": r["nkey"], "kind": r["kind"], "props": r["props"]}) | {"depth": depth_of[r["nkey"]]}
           for r in nodes if depth_of[r["nkey"]] == 0 or not node_kinds or r["kind"] in node_kinds]
    out += [_with_refs(r, {"from": r["from"], "to": r["to"], "kind": r["kind"], "props": r["props"]}) | {"depth": edge_depth[r["rid"]]}
            for r in edges]
    out.sort(key=lambda i: (i["depth"], i["item_id"]))
    hint = "" if edge_depth else _kinds_hint(location, {"hidden": p["hidden"]}, edge_kinds, node_kinds)
    return {"items": out[:TRAVERSE_MAX]} | ({"truncated": True} if len(out) > TRAVERSE_MAX else {}) | ({"hint": hint} if hint else {})
