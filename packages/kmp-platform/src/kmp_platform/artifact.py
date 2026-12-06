"""Artifact 與發佈（C2 的最小版本）：把 Compose 的現行輸出載入該版本專屬的 Milvus collection。

每個 artifact version 一個 collection，連同快照當下的 lineage 一起發佈 [D109]。
有設定 embedding 服務時，除了 BM25 的稀疏向量，另建一個稠密向量的索引供混合檢索 [D127]；用的 model 記在該版本上。
"""
import hashlib
from datetime import date

from pymilvus import DataType, Function, FunctionType

from . import control, gateway, storage
from .config import milvus, pg

TEXT_LIMIT = 60000  # Milvus VARCHAR 上限 65535 bytes。ponytail: 過長的 chunk 只索引前段，內容仍完整保存在 meta。


def _upstream(key: str, record: dict) -> tuple[list[dict], list[str]]:
    """沿 support 追回上游：（每筆 record 的 id、type、rev，途中遇到的 retained_as）。"""
    records, retained, stack = {}, set(), [record]
    while stack:
        r = stack.pop()
        records[r["id"]] = {"id": r["id"], "type": r["type"], "rev": r["version"]["rev"]}
        if r["payload"].get("visibility") == "retained":
            retained.add(r["payload"]["retained_as"])
        stack += [storage.get(key, s["id"]) for s in r["lineage"]["support"] if "locator" not in s and s["id"] not in records]
    return list(records.values()), sorted(retained)


def lineage_of(key: str, record: dict) -> dict:
    """上游 record 與來源位置，不含上游的 payload。來源位置是框架在提交時算好的 lineage.locators。"""
    return {"records": _upstream(key, record)[0],
            "sources": [{"source": l["source"], "locator": {k: v for k, v in l.items() if k != "source"}} for l in record["lineage"].get("locators", [])]}


def publish(project: str, artifact: str) -> str:
    if artifact != f"{project}/chunks":
        raise ValueError("M1 只有 chunk set：<資料管理 project>/chunks")
    key = control.data_project(project)["key"]
    n = pg().execute("select count(*) as n from control.artifact_versions where name = %s", (artifact,)).fetchone()["n"] + 1
    version = f"{date.today().isoformat()}.{n}"
    collection = f"dp_{key}_{hashlib.sha1(f'{artifact}@{version}'.encode()).hexdigest()[:10]}"

    rows = []
    for chunk in storage.records(key, "compose"):
        if chunk["state"] != "active":
            continue
        lineage, retained = lineage_of(key, chunk), _upstream(key, chunk)[1]
        envelope = {  # A1 7.1；artifact 的名稱與版本在查詢時補上
            "item_id": chunk["id"], "content": chunk["payload"], "classification": chunk["acl"]["classification"],
            "source_project": project, "review": "auto-passed", "state": chunk["state"],  # M1 沒有審核
            "locators": chunk["lineage"].get("locators", [])} | ({"retained": retained} if retained else {})  # 標記不靠下游 plugin 傳遞 [D136]
        text = chunk["payload"]["text"].encode()[:TEXT_LIMIT].decode(errors="ignore")
        rows.append({"id": chunk["id"], "text": text, "meta": {"envelope": envelope, "lineage": lineage}})
    chunks = [r["meta"]["envelope"]["content"]["text"] for r in rows]
    model = gateway.embed_model() if rows else None
    vectors = gateway.embed(project, model, chunks) if model else []
    for row, vector in zip(rows, vectors):
        row["dense"] = vector

    schema = milvus().create_schema()
    schema.add_field("id", DataType.VARCHAR, max_length=512, is_primary=True)
    schema.add_field("text", DataType.VARCHAR, max_length=65535, enable_analyzer=True, analyzer_params={"type": "chinese"})
    schema.add_field("sparse", DataType.SPARSE_FLOAT_VECTOR)
    schema.add_field("meta", DataType.JSON)
    if model:
        schema.add_field("dense", DataType.FLOAT_VECTOR, dim=len(vectors[0]))
    schema.add_function(Function(name="bm25", function_type=FunctionType.BM25, input_field_names=["text"], output_field_names=["sparse"]))
    index = milvus().prepare_index_params()
    index.add_index("sparse", index_type="SPARSE_INVERTED_INDEX", metric_type="BM25")
    if model:
        index.add_index("dense", index_type="AUTOINDEX", metric_type="IP")  # 向量已正規化，內積即 cosine
    milvus().create_collection(collection, schema=schema, index_params=index, consistency_level="Strong")
    if rows:
        milvus().insert(collection, rows)
    with pg().transaction():
        pg().execute("insert into control.artifact_versions (name, version, collection, embed_model) values (%s, %s, %s, %s)",
                     (artifact, version, collection, model))
        pg().execute("""insert into control.artifacts values (%s, %s, %s)
                        on conflict (name) do update set current = excluded.current""", (artifact, project, version))
    return version


def resolve(ref: str) -> dict | None:
    """`name`（跟隨 current）或 `name@version` -> {name, version, collection, project, embed_model}。不存在時為 None。"""
    name, _, version = ref.partition("@")
    return pg().execute("""select a.name, v.version, v.collection, a.project, v.embed_model from control.artifacts a
                           join control.artifact_versions v on v.name = a.name and v.version = coalesce(nullif(%s, ''), a.current)
                           where a.name = %s""", (version, name)).fetchone()


def versions(name: str) -> list[dict]:
    return list(pg().execute("select name, version, collection from control.artifact_versions where name = %s order by at", (name,)))
