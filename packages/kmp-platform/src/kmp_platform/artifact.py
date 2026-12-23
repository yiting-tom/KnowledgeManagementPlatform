"""Artifact 與發佈（C2 的最小版本）：把 Compose 的現行輸出載入該版本專屬的 Milvus collection。

每個 artifact version 一個 collection，連同快照當下的 lineage 一起發佈 [D109]。
有設定 embedding 服務時，除了 BM25 的稀疏向量，另建一個稠密向量的索引供混合檢索 [D127]；用的 model 記在該版本上。
"""
import hashlib
import re
from datetime import date
from functools import cache

from kmp.types import PART_NAME

from . import control, formats, gateway, report, storage
from .config import pg


def _upstream(key: str, record: dict, get=None) -> tuple[list[dict], list[str]]:
    """沿 support 追回上游：（每筆 record 的 id、type、rev，途中遇到的 retained_as）。get：id -> 最新 rev 的 record，預設逐次讀儲存。"""
    get = get or (lambda rid: storage.get(key, rid))
    records, retained, stack = {}, set(), [record]
    while stack:
        r = stack.pop()
        records[r["id"]] = {"id": r["id"], "type": r["type"], "rev": r["version"]["rev"]}
        if r["payload"].get("visibility") == "retained":
            retained.add(r["payload"]["retained_as"])
        stack += [get(s["id"]) for s in r["lineage"]["support"] if "locator" not in s and s["id"] not in records]
    return list(records.values()), sorted(retained)


def _cached(key: str):
    """一次發佈內共用的 get：每個 id 只讀一次。只活在呼叫者的一次發佈內，不跨發佈共用 [D109, D196]。"""
    # ponytail: 快取放在記憶體，大小隨這次發佈的不同上游 id 數增加（graphrag-demo 約 500 個）。上游多到放不下時改成分批讀。
    return cache(lambda rid: storage.get(key, rid))


def lineage_of(key: str, record: dict) -> dict:
    """上游 record 與來源位置，不含上游的 payload。來源位置是框架在提交時算好的 lineage.locators。"""
    return _lineage(record, _upstream(key, record)[0])


def _lineage(record: dict, upstream: list[dict]) -> dict:
    return {"records": upstream,
            "sources": [{"source": l["source"], "locator": {k: v for k, v in l.items() if k != "source"}} for l in record["lineage"].get("locators", [])]}


def item(project: str, key: str, record: dict, get=None) -> dict:
    """把一筆已提交的 record 變成 formats 的 item：平台填的必備欄位（define-artifact-formats design 4）加上 type、payload。
    get：讀上游用的函式（見 _upstream），publish_parts 傳入一次發佈內的快取。上游只走訪一次。"""
    upstream, retained = _upstream(key, record, get)
    lineage = _lineage(record, upstream)
    ids = [r["id"] for r in lineage["records"]]
    return {"rid": record["id"], "type": record["type"], "payload": record["payload"], "classification": record["acl"]["classification"],
            "source_project": project, "review": "auto-passed", "state": record["state"],  # M1 沒有審核
            "locators": record["lineage"].get("locators", []), "lineage": lineage,
            "lineage_ids": ids + sorted({s["source"] for s in lineage["sources"]} - set(ids))} | ({"retained": retained} if retained else {})  # 標記不靠下游 plugin 傳遞 [D136]


def _next_version(artifact: str) -> str:
    n = pg().execute("select count(*) as n from control.artifact_versions where name = %s", (artifact,)).fetchone()["n"] + 1
    return f"{date.today().isoformat()}.{n}"


def _select(records: list[dict], part: dict) -> list[dict]:
    """部件取哪些紀錄（define-artifact-formats design 2，提案）：其 composer 現行、active、屬於該型別的紀錄；
    宣告了 label 時只取 payload 的 part 等於它的，沒有時只取不帶 part 的。"""
    return [r for r in records if r["state"] == "active" and r["version"]["producer"]["plugin"] == part["composer"]
            and r["type"] in formats.TYPES[part["type"]] and r["payload"].get("part") == part.get("label")]


def publish(project: str, artifact: str) -> str:
    if artifact != f"{project}/chunks":
        raise ValueError("M1 只有 chunk set：<資料管理 project>/chunks")
    key = control.data_project(project)["key"]
    version = _next_version(artifact)
    collection = f"dp_{key}_{hashlib.sha1(f'{artifact}@{version}'.encode()).hexdigest()[:10]}"

    # <project>/chunks 即只有一個部件 chunks（core.compose.chunks、無 label）的成品（design 7，Q18）；同階段其他 Compose 的輸出不混進來
    chunks = _select(storage.records(key, "compose"), {"type": "retrieval", "composer": "core.compose.chunks"})
    items = [item(project, key, chunk) for chunk in chunks]
    model = gateway.embed_model() if items else None
    vectors = gateway.embed(project, model, [i["payload"]["text"] for i in items]) if model else None
    formats.write("retrieval", collection, items, dense=vectors)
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


# ---- 由部件組成的成品（D178）：最小的發佈與解析 ----
# 只做：依部件清單選紀錄、部件間引用的存在性檢查、每部件一個位置、記下「成品 → 部件 → 位置」。
# 不做（define-artifact-formats design 7、8、11）：宣告表 artifact_parts、快照與 S1/S2 比對、跨成品一起換版、purge、撤回過濾。
# composer 只記名稱，不記 plugin_version 與 cfg。有設定 embedding 服務時，retrieval 部件另建 dense 向量，model 記在部件上。

def _key(kind: str, payload: dict) -> str | None:
    """部件內可被 refs 指到的鍵（design 13）：檔案是 path，其他是 payload 的 key（邊沒有鍵）。"""
    return payload["path"] if kind == "files" else payload.get("key")


def publish_parts(project: str, name: str, parts: list[dict]) -> str:
    """parts：[{name, type, composer, label?}]。引用檢查不過時整次拒絕、不建任何位置；寫入中途失敗時刪掉已建的位置。回傳版本。"""
    names = [p["name"] for p in parts]
    if not name.startswith(f"{project}/") or not names or len(set(names)) != len(names) \
            or not all(re.fullmatch(PART_NAME, n) and p["type"] in formats.TYPES for n, p in zip(names, parts)):
        raise ValueError("成品名須為 <project>/<名稱>；部件至少一個、名稱合規則且不重複、型別為四種之一")
    if len({(p["composer"], p["type"], p.get("label")) for p in parts}) != len(parts):
        raise ValueError("兩個部件的（composer、型別、label）相同，紀錄分不開")
    key = control.data_project(project)["key"]
    records = [r for c in dict.fromkeys(p["composer"] for p in parts) for r in storage.records(key, "compose", plugin=c)]  # 只讀用到的 Compose
    chosen, kind = {p["name"]: _select(records, p) for p in parts}, {p["name"]: p["type"] for p in parts}
    keys = {n: {_key(kind[n], r["payload"]) for r in rs} - {None} for n, rs in chosen.items()}
    bad = [f"{n} 的 {r['id']} 指到 {ref['part']} 的 {ref['key']}：{'沒有這個部件' if ref['part'] not in keys else '沒有這個鍵'}"
           for n, rs in chosen.items() for r in rs for ref in r["payload"].get("refs", []) if ref["key"] not in keys.get(ref["part"], ())]
    if bad:
        raise ValueError("部件間引用不存在，整次不發佈：\n" + "\n".join(bad))

    version = _next_version(name)
    h = {n: hashlib.sha1(f"{name}@{version}/{n}".encode()).hexdigest()[:10] for n in names}
    loc = {n: f"dp-{key}/artifacts/{h[n]}" if kind[n] == "files" else f"dp_{key}_{h[n]}" for n in names}
    done, model, get = [], {}, _cached(key)
    try:
        for p in parts:
            items = report.items(project, key) if p["composer"] == report.COMPOSER else [item(project, key, r, get) for r in chosen[p["name"]]]
            model[p["name"]] = gateway.embed_model() if p["type"] == "retrieval" and items else None
            vectors = gateway.embed(project, model[p["name"]], [i["payload"]["text"] for i in items]) if model[p["name"]] else None
            formats.write(p["type"], loc[p["name"]], items, dense=vectors)
            done.append(p["name"])
        with pg().transaction():
            pg().execute("insert into control.artifact_versions (name, version, collection) values (%s, %s, null)", (name, version))
            for p in parts:
                pg().execute("insert into control.artifact_part_versions values (%s, %s, %s, %s, %s, %s, %s, %s)",
                             (name, version, p["name"], p["type"], loc[p["name"]], p["composer"], p.get("label"), model[p["name"]]))
            pg().execute("""insert into control.artifacts values (%s, %s, %s)
                            on conflict (name) do update set current = excluded.current""", (name, project, version))
    except Exception:
        for n in done:
            formats.drop(kind[n], loc[n])
        raise
    return version


def parts(ref: str) -> dict | None:
    """`name` 或 `name@version` -> {name, version, project, parts: {部件: {type, location, embed_model}}}。
    沒有部件紀錄的版本（chunk set）為 None。embed_model 為 None 表示該部件沒有 dense 向量。"""
    found = resolve(ref)
    rows = found and list(pg().execute("select part, type, location, embed_model from control.artifact_part_versions "
                                       "where name = %s and version = %s order by part", (found["name"], found["version"])))
    return {"name": found["name"], "version": found["version"], "project": found["project"],
            "parts": {r["part"]: {"type": r["type"], "location": r["location"], "embed_model": r["embed_model"]} for r in rows}} if rows else None


def catalog() -> list[dict]:
    """有部件紀錄的成品，各取 current 版本的部件名與型別。"""
    out = {}
    for r in pg().execute("""select a.name, a.current, a.project, p.part, p.type from control.artifacts a join control.artifact_part_versions p
                             on p.name = a.name and p.version = a.current order by a.name, p.part"""):
        out.setdefault(r["name"], {"artifact": r["name"], "version": r["current"], "source_project": r["project"], "parts": []})["parts"].append(
            {"name": r["part"], "type": r["type"]})
    return list(out.values())


def drop(name: str) -> None:
    """刪掉成品的全部版本與部件位置。示範與測試的清除用，不是 design 11 的 purge（那個不清 current、會記 purged_at）。"""
    for r in pg().execute("select type, location from control.artifact_part_versions where name = %s", (name,)).fetchall():
        if formats.exists(r["type"], r["location"]):
            formats.drop(r["type"], r["location"])
    with pg().transaction():
        for table, col in (("artifact_part_versions", "name"), ("artifact_versions", "name"), ("artifacts", "name")):
            pg().execute(f"delete from control.{table} where {col} = %s", (name,))
