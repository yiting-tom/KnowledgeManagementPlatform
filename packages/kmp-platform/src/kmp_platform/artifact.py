"""Artifact 與發佈（C2 的最小版本）：把 Compose 的現行輸出載入該版本專屬的 Milvus collection。

每個 artifact version 一個 collection，連同快照當下的 lineage 一起發佈 [D109]。
由部件組成的成品分兩層版本 [D235]：publish_parts 存內容版本（不可變的內容快照），build 從它做出加工版本（各部件的位置，含向量）。
build 另外從快照做出 unified OKF 與檢索段落，放在 DERIVED 的四個平台部件 [D237]。
取用方讀不到還沒有 release 的版本。資料提供者呼叫 release 選擇一個完成的加工版本，取用方才讀得到 [D236]。
有設定 embedding 服務時，除了 BM25 的稀疏向量，另建一個稠密向量的索引供混合檢索 [D127]；用的 model 記在加工版本的部件上。
"""
import hashlib
import json
import re
import warnings
from collections import Counter
from contextlib import contextmanager
from datetime import date
from functools import cache, lru_cache

from kmp import chunking, okf, okf_any
from kmp.contract import CLASSIFICATION_ORDER
from kmp.types import PART_NAME
from psycopg.types.json import Jsonb

from . import control, formats, gateway, pipeline, report, review, storage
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


UNREVIEWED, HUMAN_REVIEWED = "，未經審核）", "，已經人工審核）"


def _marked(record: dict, reviewed: bool) -> dict:
    """要發佈的 payload。知識 Compose 執行時還不知道審核結果，一律寫「未經審核」。人看過的在這裡改成「已經人工審核」[D292]。
    只改平台寫標示的固定位置（段落標題、說明的結尾、props.review），不改內文裡同樣的字。紀錄與它的 id 不變。"""
    p = record["payload"]
    if not reviewed or record["version"]["producer"]["plugin"] != "core.compose.knowledge":
        return p
    if p.get("part") == "insights":
        return p | {"text": re.sub(rf"\A(# [^（\n]+（[^（）\n]+){UNREVIEWED}", rf"\g<1>{HUMAN_REVIEWED}", p["text"])}
    if (props := p.get("props")) and props.get("review") == "none":
        about = {"description": re.sub(rf"{UNREVIEWED}(?=(（[^（）]*）)?\Z)", HUMAN_REVIEWED, props["description"])} if props.get("description") else {}
        return p | {"props": props | {"review": "human-reviewed"} | about}
    return p


def item(project: str, key: str, record: dict, get=None, view: "review.View | None" = None) -> dict:
    """把一筆已提交的 record 變成 formats 的 item：平台填的必備欄位（define-artifact-formats design 4）加上 type、payload。
    get：讀上游用的函式（見 _upstream），publish_parts 傳入一次發佈內的快取。上游只走訪一次。
    view：人的決定，發佈時傳入檢查當下讀的那一份 [D288]。"""
    upstream, retained = _upstream(key, record, get)
    lineage = _lineage(record, upstream)
    ids = [r["id"] for r in lineage["records"]]
    reviewed = (view or review.View(key)).reviewed(record, get)
    return {"rid": record["id"], "type": record["type"], "payload": _marked(record, reviewed), "classification": record["acl"]["classification"],
            "source_project": project, "state": record["state"],
            "review": "human-reviewed" if reviewed else "auto-passed",
            "locators": record["lineage"].get("locators", []), "lineage": lineage,
            "lineage_ids": ids + sorted({s["source"] for s in lineage["sources"]} - set(ids))} | ({"retained": retained} if retained else {})  # 標記不靠下游 plugin 傳遞 [D136]


def _next_version(project: str, artifact: str) -> str:
    """版本號取自計數器，不重複使用：發佈失敗時這個號碼就跳過。第一次發佈前先建成品的列，current 為 null。"""
    n = pg().execute("""insert into control.artifacts (name, project, last_version) values (%s, %s, 1)
                        on conflict (name) do update set last_version = artifacts.last_version + 1 returning last_version""",
                     (artifact, project)).fetchone()["last_version"]
    return f"{date.today().isoformat()}.{n}"


def _select(records: list[dict], part: dict) -> list[dict]:
    """部件取哪些紀錄（define-artifact-formats design 2，提案）：其 composer 現行、active、屬於該型別的紀錄；
    宣告了 label 時只取 payload 的 part 等於它的，沒有時只取不帶 part 的。"""
    return [r for r in records if r["state"] == "active" and r["version"]["producer"]["plugin"] == part["composer"]
            and r["type"] in formats.TYPES[part["type"]] and r["payload"].get("part") == part.get("label")]


def _one_version(key: str, records: list[dict]) -> None:
    """不發佈已被取代的舊版與已移除的來源：停用後，要等 Compose 重跑成功才發佈，否則它的內容還在 [D250, D254]。先讀 records 再呼叫。"""
    if old := sorted(pipeline.cited(records) & pipeline.inactive(key)):
        users = {r["version"]["producer"]["plugin"] for r in records if pipeline.cited([r]) & set(old)}
        bad = [f"{r['plugin']}（{'、'.join(sorted({c['code'] for c in r['checks'] if c['level'] == 'error'}))}）"
               for r in storage.runs(key, "compose") if r["plugin"] in users and r["status"] != "ok"]  # 只有代碼，沒有內容
        raise pipeline.VersionConflict(f"要發佈的內容仍含已被取代或移除的來源 {'、'.join(old)}，整次不發佈。已發佈的版本不變。"
                                       + (f"失敗的 plugin：{'、'.join(sorted(bad))}。" if bad else "") +
                                       "請先把 pipeline 跑完。有 plugin 失敗時，排除原因後重跑，或還原舊版")


def _composed(project: str, key: str, artifact: str, parts: list[dict]) -> tuple[list[list[dict]], review.View]:
    """（每個部件要發佈的 Compose 現行輸出, 人的決定）。上游還有服務斷線沒補完的單位時丟出 OutagePending [D253]。
    人的決定還沒有用在這些輸出、有待確認的決定 [D288]，或審核政策是 all 而有項目沒有人看過時 [D291]，丟出 ReviewPending。

    在同一個資料庫快照內讀紀錄與檢查：檢查的對象就是要發佈的內容，途中有單位完成或斷線都不影響。
    處理報告列出整個 project 的狀態，所以有它時檢查全部的 plugin。"""
    head, composers = f"{artifact} 沒有發佈，已發佈的版本不變。", list(dict.fromkeys(p["composer"] for p in parts))  # 只讀用到的 Compose
    with pg().transaction():
        pg().execute("set transaction isolation level repeatable read")
        records = [r for c in composers if c != report.COMPOSER for r in storage.records(key, "compose", plugin=c)]
        pipeline.require_finished(project, None if report.COMPOSER in composers else composers, head)
        view = review.require_applied(project, [c for c in composers if c != report.COMPOSER], head)
        chosen = [_select(records, p) for p in parts]
        review.require_reviewed(project, view, [r for rs in chosen for r in rs], head)
    _one_version(key, records)
    return chosen, view


def publish(project: str, artifact: str) -> str:
    """<project>/chunks 的一步做完：發佈時就建向量、寫好位置，登記成完成的加工版本 1。沒有內容快照，所以不能再 build。回傳 `<內容版本>-b1`。"""
    if artifact != f"{project}/chunks":
        raise ValueError("M1 只有 chunk set：<資料管理 project>/chunks")
    key = control.data_project(project)["key"]
    # <project>/chunks 即只有一個部件 chunks（core.compose.chunks、無 label）的成品（design 7，Q18）；同階段其他 Compose 的輸出不混進來
    [chunks], view = _composed(project, key, artifact, [{"type": "retrieval", "composer": "core.compose.chunks"}])
    version = _next_version(project, artifact)
    collection = f"dp_{key}_{hashlib.sha1(f'{artifact}@{version}'.encode()).hexdigest()[:10]}"
    items = [item(project, key, chunk, view=view) for chunk in chunks]
    model = gateway.embed_model() if items else None
    vectors = gateway.embed(project, model, [i["payload"]["text"] for i in items]) if model else None
    formats.write("retrieval", collection, items, dense=vectors)
    with pg().transaction():
        pg().execute("insert into control.artifact_versions (name, version, collection, embed_model) values (%s, %s, %s, %s)",
                     (artifact, version, collection, model))
        pg().execute("insert into control.artifact_builds values (%s, %s, 1, now(), now())", (artifact, version))
        pg().execute("""insert into control.artifacts values (%s, %s, %s)
                        on conflict (name) do update set current = excluded.current""", (artifact, project, version))
    return f"{version}-b1"


def _split(version: str) -> tuple[str, int | None]:
    """`<內容版本>-b<N>` -> (內容版本, N)；只有內容版本時 N 為 None。"""
    m = re.fullmatch(r"(.+)-b([0-9]{1,9})", version)
    return (m[1], int(m[2])) if m else (version, None)


def release(name: str, version: str, by: str) -> str:
    """把 released 指到一個完成的加工版本，並記一筆紀錄 [D236]。version 是 `<內容版本>-b<N>`，或只給內容版本（取它最新完成的加工版本）。
    回傳完整的版本。退回舊版：release 舊的版本。已經是這個版本時不做事。"""
    content, n = _split(version)
    with pg().transaction():
        row = pg().execute("""select a.released, a.released_build, b.build from control.artifacts a join control.artifact_builds b
                                on b.name = a.name and b.version = %(v)s and b.completed_at is not null and (%(n)s::int is null or b.build = %(n)s)
                              where a.name = %(name)s order by b.build desc limit 1 for update of a""", {"name": name, "v": content, "n": n}).fetchone()
        if not row:
            raise ValueError(f"沒有這個版本，或它沒有完成的加工版本：{name}@{version}")
        if (row["released"], row["released_build"]) != (content, row["build"]):
            pg().execute("update control.artifacts set released = %s, released_build = %s where name = %s", (content, row["build"], name))
            pg().execute("insert into control.artifact_releases (name, version, build, by) values (%s, %s, %s, %s)", (name, content, row["build"], by))
    return f"{content}-b{row['build']}"


def resolve(ref: str, *, published: bool = False) -> dict | None:
    """成品參照 -> {name, version, collection, project, embed_model}。version 是完整的 `<內容版本>-b<N>`，引用時鎖定到那個加工版本。
    - `name`：released 指到的加工版本。
    - `name@<內容版本>-b<N>`：那個加工版本，要 release 過。`name@<內容版本>`：該內容版本最近一次 release 的加工版本。
    不存在或沒有 release 過時為 None。published：給資料提供者檢查用，看完成的加工版本，不論有沒有 release 過。`name` 是 current 最新完成的。取用的路徑不用它。"""
    name, _, version = ref.partition("@")
    content, n = _split(version)
    if published:
        which = "b.version = coalesce(nullif(%(v)s, ''), a.current) order by b.build desc"
    elif version:
        which = "b.version = %(v)s and r.seq is not null order by r.seq desc"
    else:
        which = "b.version = a.released and b.build = a.released_build"
    return pg().execute(f"""select a.name, b.version || '-b' || b.build as version, v.collection, a.project, v.embed_model from control.artifacts a
                            join control.artifact_builds b on b.name = a.name and b.completed_at is not null and (%(n)s::int is null or b.build = %(n)s)
                            join control.artifact_versions v on v.name = b.name and v.version = b.version
                            left join control.artifact_releases r on r.name = b.name and r.version = b.version and r.build = b.build
                            where a.name = %(name)s and {which} limit 1""", {"name": name, "v": content, "n": n}).fetchone()


def versions(name: str) -> list[dict]:
    """release 過的加工版本。"""
    return list(pg().execute("""select b.name, b.version || '-b' || b.build as version, v.collection from control.artifact_builds b
                                join control.artifact_versions v on v.name = b.name and v.version = b.version where b.name = %s and exists
                                  (select 1 from control.artifact_releases r where r.name = b.name and r.version = b.version and r.build = b.build)
                                order by b.at""", (name,)))


# ---- 由部件組成的成品（D178）：最小的發佈、加工與解析 ----
# 只做：依部件清單選紀錄、部件間引用的存在性檢查、內容快照、每部件一個位置、記下「成品 → 加工版本 → 部件 → 位置」。
# 不做（define-artifact-formats design 7、8、11）：宣告表 artifact_parts、S1/S2 比對、跨成品一起換版、purge、撤回過濾。
# composer 只記名稱，不記 plugin_version 與 cfg。有設定 embedding 服務時，EMBEDDED 部件另建 dense 向量，model 記在加工版本的部件上。

# 平台加工時產生的部件 [D237]。每份成品都有這四個，名稱固定。不產生 OKF 的 search：全文檢索只用 rag_chunks
DERIVED = {"okf_bundle": "files", "okf_links": "graph", "okf_catalog": "rdb", "rag_chunks": "retrieval"}
RESERVED = ("okf_", "rag_")  # 部件名的這些開頭保留給平台
EMBEDDED = "rag_chunks"  # 只對這個部件建向量。第一階段的 retrieval 部件只有關鍵字索引
ROWS_MAX = 200  # 超過這個列數的表不逐列切段，只切一段欄位說明；列用 select 查。量測見 docs/experiments/rag-conversion.md@b7acd51 R6


def _key(kind: str, payload: dict) -> str | None:
    """部件內可被 refs 指到的鍵（design 13）：檔案是 path，其他是 payload 的 key（邊沒有鍵）。"""
    return payload["path"] if kind == "files" else payload.get("key")


def _bad_refs(kinds: dict[str, str], rows: dict[str, list[tuple[str, dict]]]) -> list[str]:
    """部件間指不到東西的 refs，一筆一句。kinds：{部件: 型別}。rows：{部件: [(id, payload)]}。"""
    keys = {n: {_key(kinds[n], p) for _, p in rs} - {None} for n, rs in rows.items()}
    return [f"{n} 的 {rid} 指到 {ref['part']} 的 {ref['key']}：{'沒有這個部件' if ref['part'] not in keys else '沒有這個鍵'}"
            for n, rs in rows.items() for rid, p in rs for ref in p.get("refs", []) if ref["key"] not in keys.get(ref["part"], ())]


def _reserved(names) -> None:
    if bad := [n for n in names if n.startswith(RESERVED)]:
        raise ValueError(f"部件名不能用 {'、'.join(RESERVED)} 開頭：{'、'.join(bad)}。這些開頭保留給平台加工時產生的部件（{'、'.join(DERIVED)}）。請改名再發佈")


def _empty_graph(part: str, declared: dict, items: list[dict]) -> list[str]:
    """提供者的圖部件沒有節點時的警告，零或一句 [D277]。只提醒，不擋發佈。有邊而沒有節點時，formats.check 已經拒絕發佈。"""
    if declared["type"] != "graph" or any(i["type"] == "core/graph.node@0" for i in items):
        return []
    label = f"，label 是 {declared['label']}" if declared.get("label") else ""
    return [f"警告：部件 {part} 的圖是空的，沒有節點。它的 composer 是 {declared['composer']}{label}。"
            "可能原因：composer 沒有輸入，或部件的 composer 或 label 寫錯"]


def publish_parts(project: str, name: str, parts: list[dict]) -> str:
    """存一個內容版本並移動 current [D235]。parts：[{name, type, composer, label?}]。回傳內容版本。
    只寫一份內容快照，不建位置、不算向量，那是 build 做的。引用或型別的檢查不過時整次拒絕，失敗時不留下快照。
    圖部件沒有節點時照常發佈，並以 warnings.warn 警告。build 把同一句記進 notes [D277]。"""
    names = [p["name"] for p in parts]
    if not name.startswith(f"{project}/") or not names or len(set(names)) != len(names) \
            or not all(re.fullmatch(PART_NAME, n) and p["type"] in formats.TYPES for n, p in zip(names, parts)):
        raise ValueError("成品名須為 <project>/<名稱>；部件至少一個、名稱合規則且不重複、型別為四種之一")
    _reserved(names)
    if len({(p["composer"], p["type"], p.get("label")) for p in parts}) != len(parts):
        raise ValueError("兩個部件的（composer、型別、label）相同，紀錄分不開")
    key = control.data_project(project)["key"]
    selected, view = _composed(project, key, name, parts)
    chosen, kind = dict(zip(names, selected)), {p["name"]: p["type"] for p in parts}
    bad = _bad_refs(kind, {n: [(r["id"], r["payload"]) for r in rs] for n, rs in chosen.items()})
    if bad:
        raise ValueError("部件間引用不存在，整次不發佈：\n" + "\n".join(bad))

    get = _cached(key)
    items = {p["name"]: report.items(project, key) if p["composer"] == report.COMPOSER else [item(project, key, r, get, view) for r in chosen[p["name"]]]
             for p in parts}
    for p in parts:
        formats.check(p["type"], items[p["name"]], f"dp-{key}")

    version = _next_version(project, name)
    snapshot = f"snapshots/{hashlib.sha1(f'{name}@{version}'.encode()).hexdigest()}.jsonl"  # 一行一個 item，part 是部件名
    data = "".join(json.dumps({"part": n} | i, ensure_ascii=False) + "\n" for n, its in items.items() for i in its)
    try:
        storage.put_blob(key, snapshot, data.encode(), "application/x-ndjson")
        with pg().transaction():
            pg().execute("insert into control.artifact_versions (name, version, snapshot) values (%s, %s, %s)", (name, version, snapshot))
            for p in parts:
                pg().execute("insert into control.artifact_part_versions (name, version, part, type, composer, label) values (%s, %s, %s, %s, %s, %s)",
                             (name, version, p["name"], p["type"], p["composer"], p.get("label")))
            pg().execute("""insert into control.artifacts values (%s, %s, %s)
                            on conflict (name) do update set current = excluded.current""", (name, project, version))
    except Exception:
        storage.drop_blob(key, snapshot)
        raise
    for w in (w for p in parts for w in _empty_graph(p["name"], p, items[p["name"]])):
        warnings.warn(f"{w}（{name}@{version}）", stacklevel=2)
    return version


BUILD_CODE = "1"  # 加工程式的版本，計入每一步的鍵。加工步驟或 formats.write 寫出的內容改變時加一，之前的步驟就不沿用


def _step_key(name: str, part: str, kind: str, model: str | None, items: list[dict], code: str = "") -> str:
    """code：平台部件另加轉換規則的版本。"""
    return hashlib.sha256(json.dumps([name, part, kind, BUILD_CODE + code, model, items]).encode()).hexdigest()


# 一個平台項目來自多筆時，各欄取排在最前的值：最嚴格的分級、最不可信的審核狀態
_STRICTEST = {"classification": CLASSIFICATION_ORDER, "review": ("flagged", "auto-passed", "human-reviewed"), "state": ("tombstoned", "stale", "active")}


def _derive(project: str, key: str, name: str, declared: list[dict], items: dict[str, list[dict]]) -> tuple[dict[str, list[dict]], list[str]]:
    """第一階段的部件 → 四個平台部件的 item，加上說明（沒有轉換的資料與原因、OKF 檢查的違規）。只讀 items，不讀儲存。

    declared：[{part, type, label}]，不含處理報告。同樣的輸入得到同樣的 item 與 rid。
    每個 item 的 lineage、locators、分級取自它的 support 與 copied（見 kmp.okf_any.convert）。"""
    source = {i["rid"]: i for p in declared for i in items.get(p["part"], [])}
    records = {i["rid"]: {"id": i["rid"], "type": i["type"], "payload": i["payload"],
                          # 轉換規則只選 active、producer 符合的紀錄。快照的內容全部要轉，所以這裡固定填 active 與部件名。item 自己的 state 在下面帶到結果
                          "state": "active", "version": {"rev": 1, "producer": {"plugin": p["part"]}},
                          "lineage": {"locators": i["locators"], "support": [{"id": r["id"]} for r in i["lineage"]["records"]]}}
               for p in declared for i in items.get(p["part"], [])}
    conv = {"label": name, "rows_max": ROWS_MAX,
            "sources": [{"name": p["part"], "type": p["type"], "composer": p["part"], "label": p["label"]} for p in declared]}
    pages = okf_any.convert(list(records.values()), conv, okf.actor("kmp.okf_any", okf_any.VERSION))
    segments = chunking.convert(list(records.values()), conv)
    copied = {("okf_bundle", f["path"]): f.get("copied", ()) for f in pages["files"]} | {("rag_chunks", c["key"]): c["copied"] for c in segments["chunks"]}
    part_of = {t: n for n, kind in DERIVED.items() if n != "rag_chunks" for t in formats.TYPES[kind]}
    drafts = [(part_of[d.type], d) for d in okf_any.drafts(pages, name) if d.type in part_of] + [("rag_chunks", d) for d in chunking.drafts(segments, name)]

    out, notes = {n: [] for n in DERIVED}, []
    for part, d in drafts:
        payload = {k: v for k, v in d.payload.items() if k != "part"}
        if "refs" in payload:  # 轉換規則的部件名是 bundle，這裡是 okf_bundle
            payload["refs"] = [r | {"part": f"okf_{r['part']}"} for r in payload["refs"]]
        elif (src := payload.get("src")) and (at := src.get("key") or src.get("path")):
            payload["refs"] = [{"part": src["part"], "key": at}]  # 命中的段落 → 第一階段的原項目，用 follow 走
        ids = sorted({s["id"] for s in d.support} | {r["id"] for r in copied.get((part, _key(DERIVED[part], payload)), ())})
        its = [source[i] for i in ids]
        rid = f"p_{key}/{part}-{pipeline.record_hash(d.type, payload, ids)[:16]}"
        upstream = {r["id"]: r for i in its for r in i["lineage"]["records"]}
        locators = pipeline._locators([{"id": i} for i in ids], records)
        retained = sorted({x for i in its for x in i.get("retained", [])})
        it = {"rid": rid, "type": d.type, "payload": payload, "source_project": project, "locators": locators,
              "lineage": _lineage({"lineage": {"locators": locators}}, [{"id": rid, "type": d.type, "rev": 1}, *(upstream[i] for i in sorted(upstream))]),
              "lineage_ids": [rid, *sorted({x for i in its for x in i["lineage_ids"]})]} \
            | {f: min((i[f] for i in its), key=order.index) for f, order in _STRICTEST.items()} | ({"retained": retained} if retained else {})
        if part == "rag_chunks" and (why := formats.too_big(it)):  # 轉換規則只估計大小。一段太大時只少那一段，不讓整次加工失敗 [D209]
            notes += [f"{part}：段落 {payload['key'][:80]} 不輸出，{w}" for w in why]
            continue
        out[part].append(it)
    for part, res in (("okf_bundle", pages), ("rag_chunks", segments)):
        notes += [f"{part}：{n}" for n in res["notes"]]
        notes += [f"{part}：{n} 筆沒有轉換：{why}" for why, n in sorted(Counter(w for i, w in res["skipped"].items() if i not in res["used"]).items())]
    return out, notes + [f"okf_bundle：{v}" for v in okf.check(okf_any.bundle(pages))]


@contextmanager
def _locked(name: str):
    """同一個成品的 build 與 drop 一次只有一個。鎖屬於這個執行緒的連線：跨多個交易有效，行程中斷時由 PostgreSQL 放開。"""
    key = f"kmp.artifact:{name}"
    pg().execute("select pg_advisory_lock(hashtextextended(%s, 0))", (key,))
    try:
        yield
    finally:
        pg().execute("select pg_advisory_unlock(hashtextextended(%s, 0))", (key,))


def build(name: str, version: str | None = None) -> str:
    """從一個內容版本（預設 current）做出加工版本，回傳 `<內容版本>-b<N>` [D235]。輸入只有發佈時存的內容快照，不讀 pipeline 的紀錄。

    第一階段的部件照原樣寫入。DERIVED 的四個部件由 _derive 從同一份快照轉換，沒有轉換的資料記在加工版本的 notes（見 notes）。
    每個部件一步。步驟的鍵由輸入、程式版本與 model 算出，位置名稱由鍵算出。鍵相同而且寫完的步驟，跨加工版本與內容版本沿用。
    中途失敗時這個加工版本沒有完成，讀不到也不能 release。再執行一次會用新的編號，接著沒有寫完的步驟做。
    和這個內容版本最新完成的加工版本比，每一步的鍵都沒變時，回傳那個加工版本。"""
    with _locked(name):
        row = pg().execute("""select a.project, v.version, v.snapshot from control.artifacts a
                              join control.artifact_versions v on v.name = a.name and v.version = coalesce(%s, a.current) where a.name = %s""",
                           (version, name)).fetchone()
        if not row:
            raise ValueError(f"沒有這個已發佈的內容版本：{name}" + (f"@{version}" if version else ""))
        project, version = row["project"], row["version"]
        if not row["snapshot"]:
            raise ValueError(f"{name}@{version} 沒有內容快照，不能加工。請重新發佈")
        key, items = control.data_project(project)["key"], {}
        for line in storage.get_blob(key, row["snapshot"]).splitlines():
            it = json.loads(line)
            items.setdefault(it.pop("part"), []).append(it)
        declared = pg().execute("select part, type, composer, label from control.artifact_part_versions where name = %s and version = %s order by part",
                                (name, version)).fetchall()
        _reserved(p["part"] for p in declared)
        made, notes = _derive(project, key, name, [p for p in declared if p["composer"] != report.COMPOSER], items)  # 處理報告由平台產生，不轉換
        notes = [w for p in declared for w in _empty_graph(p["part"], p, items.get(p["part"], []))] + notes
        if bad := _bad_refs(kinds := {p["part"]: p["type"] for p in declared} | DERIVED,
                            {n: [(i["rid"], i["payload"]) for i in (items | made).get(n, [])] for n in kinds}):
            raise ValueError("平台部件的引用不存在，不加工：\n" + "\n".join(bad))
        steps = []
        for part, kind in kinds.items():
            rows = (items | made).get(part, [])
            model = gateway.embed_model() if part == EMBEDDED and rows else None
            code = "" if part not in DERIVED else f"/{(chunking if part == 'rag_chunks' else okf_any).VERSION}"
            steps.append((part, kind, rows, model, _step_key(name, part, kind, model, rows, code)))

        builds = pg().execute("select build, completed_at from control.artifact_builds where name = %s and version = %s order by build desc",
                              (name, version)).fetchall()
        if newest := next((b["build"] for b in builds if b["completed_at"]), None):
            have = pg().execute("select part, step_key from control.artifact_build_parts where name = %s and version = %s and build = %s",
                                (name, version, newest)).fetchall()
            if {r["part"]: r["step_key"] for r in have} == {part: step for part, *_, step in steps}:
                return f"{version}-b{newest}"
        n = builds[0]["build"] + 1 if builds else 1  # 失敗的編號留著，不重複使用
        pg().execute("insert into control.artifact_builds (name, version, build, notes) values (%s, %s, %s, %s)", (name, version, n, Jsonb(notes)))
        for part, kind, rows, model, step in steps:
            loc = f"dp-{key}/artifacts/{step[:10]}" if kind == "files" else f"dp_{key}_{step[:10]}"
            used = pg().execute("select step_key, completed_at from control.artifact_build_parts where location = %s", (loc,)).fetchall()
            if any(r["step_key"] != step for r in used):
                raise RuntimeError(f"位置 {loc} 屬於另一個步驟（雜湊前 10 碼相同），不覆寫")
            # 寫完才記 completed_at。只看位置存不存在不夠：行程中斷會留下寫到一半的 collection
            done = any(r["completed_at"] for r in used) and formats.exists(kind, loc)
            pg().execute("insert into control.artifact_build_parts values (%s, %s, %s, %s, %s, %s, %s, %s, case when %s then now() end)",
                         (name, version, n, part, kind, loc, model, step, done))
            if not done:
                vectors = gateway.embed(project, model, [i["payload"]["text"] for i in rows]) if model else None
                formats.discard(kind, loc)
                formats.write(kind, loc, rows, dense=vectors)
                pg().execute("update control.artifact_build_parts set completed_at = now() where name = %s and version = %s and build = %s and part = %s",
                             (name, version, n, part))
        pg().execute("update control.artifact_builds set completed_at = now() where name = %s and version = %s and build = %s", (name, version, n))
        return f"{version}-b{n}"


def parts(ref: str, *, published: bool = False) -> dict | None:
    """成品參照（見 resolve）-> {name, version, project, parts: {部件: {type, location, embed_model}}}。
    沒有部件紀錄的版本（chunk set）為 None。embed_model 為 None 表示該部件沒有 dense 向量。published 見 resolve。"""
    found = resolve(ref, published=published)
    rows = found and list(pg().execute("select part, type, location, embed_model from control.artifact_build_parts "
                                       "where name = %s and version = %s and build = %s order by part", (found["name"], *_split(found["version"]))))
    return {"name": found["name"], "version": found["version"], "project": found["project"],
            "parts": {r["part"]: {"type": r["type"], "location": r["location"], "embed_model": r["embed_model"]} for r in rows}} if rows else None


LOCATORS_MAX, SOURCES_MAX = 20, 100  # trace：一份來源最多列幾個位置、一筆最多列幾份來源。另回總數 [D278]


def _filenames(found: dict, hidden) -> dict[str, str] | None:
    """來源編號 -> 檔名，讀自同一個版本的處理報告。沒有報告部件時為 None。部件名由提供者決定，所以用 composer 找。"""
    row = pg().execute("select part from control.artifact_part_versions where name = %s and version = %s and composer = %s order by part limit 1",
                       (found["name"], _split(found["version"])[0], report.COMPOSER)).fetchone()
    if not row:
        return None
    return _report_filenames(found["parts"][row["part"]]["location"], tuple(sorted(hidden)))


@lru_cache(maxsize=32)  # 位置的內容不會變。hidden 也是鍵，所以撤回報告後不會讀到舊的結果。呼叫方不能改回傳的 dict
def _report_filenames(location: str, hidden: tuple) -> dict[str, str]:
    text, total = "", 1
    while len(text) < total:  # read_file 一次最多回 READ_MAX 字元
        got = formats.read_file(location, "processing-report.json", hidden, len(text))["items"]
        if not got:  # 報告看不到
            return {}
        text, total = text + got[0]["content"]["text"], got[0]["content"]["total"]
    return {r["source"]: r["filename"] for r in json.loads(text)}


def trace(found: dict, names: list[str], rid: str, hidden, limit: int, offset: int) -> dict | None:
    """一筆項目的出處 [D278]。found：parts() 的結果。names：要找的部件。看不到與不存在時同為 None。
    只讀已發佈的 lineage 與處理報告，不讀 pipeline 的紀錄 [D109]。分頁套用在上游清單。"""
    limit, offset = formats._page(limit, offset)
    at = {n: l for n in names if (l := formats.trace(found["parts"][n]["type"], found["parts"][n]["location"], rid, hidden)) is not None}
    if not at:
        return None
    lineage = next(iter(at.values()))  # 同一筆紀錄可以在幾個部件，lineage 只由紀錄決定，都相同
    kind = next((r["type"] for r in lineage["records"] if r["id"] == rid), "core/file@0")  # 只有處理報告的 records 是空的
    upstream = [{"id": r["id"], "type": r["type"]} for r in lineage["records"] if r["id"] != rid and r["id"] not in hidden]
    places = {}
    for s in lineage["sources"]:
        if s["source"] not in hidden:  # 處理報告的 lineage_ids 不含來源，所以這裡要再過濾
            places.setdefault(s["source"], []).extend([s["locator"]] if s["locator"] else [])  # 依據整份檔案時沒有位置
    files = _filenames(found, hidden)
    sources = [{"source": s} | ({"filename": files[s]} if s in (files or {}) else {}) | {"locators": locs[:LOCATORS_MAX], "locators_count": len(locs)}
               for s, locs in list(places.items())[:SOURCES_MAX]]
    page = formats._paged(upstream[offset:offset + limit + 1], limit, offset)
    return {"items": [{"item_id": rid, "content": {"type": kind, "parts": list(at), "sources": sources, "sources_count": len(places),
                                                   "upstream": page.pop("items"), "total": len(upstream)}}]} | page \
        | ({"note": "這個版本沒有處理報告，所以沒有檔名。提供者加上報告部件並重新發佈後才有"} if files is None else {})


def notes(ref: str) -> list[str]:
    """一個加工版本的說明（見 _derive）：空的圖部件的警告 [D277]、沒有轉換的資料與原因。ref 見 resolve，給資料提供者看，不論有沒有 release 過。之前的加工版本沒有記，為空。"""
    found = resolve(ref, published=True)
    row = found and pg().execute("select notes from control.artifact_builds where name = %s and version = %s and build = %s",
                                 (found["name"], *_split(found["version"]))).fetchone()
    return (row and row["notes"]) or []


def catalog() -> list[dict]:
    """已 release、有部件紀錄的成品，各取 released 版本的部件名與型別。"""
    out = {}
    for r in pg().execute("""select a.name, a.released || '-b' || a.released_build as version, a.project, p.part, p.type from control.artifacts a
                             join control.artifact_build_parts p on p.name = a.name and p.version = a.released and p.build = a.released_build
                             order by a.name, p.part"""):
        out.setdefault(r["name"], {"artifact": r["name"], "version": r["version"], "source_project": r["project"], "parts": []})["parts"].append(
            {"name": r["part"], "type": r["type"]})
    return list(out.values())


def drop(name: str) -> None:
    """刪掉成品的全部版本、內容快照、位置（含沒有完成的加工版本留下的）與 release 紀錄。
    示範與測試的清除用，不是 design 11 的 purge（那個不清 current、會記 purged_at）。"""
    with _locked(name):
        for r in pg().execute("""select type, location from control.artifact_build_parts where name = %(n)s
                                 union select type, location from control.artifact_part_versions where name = %(n)s and location is not null
                                 union select 'retrieval', collection from control.artifact_versions where name = %(n)s and collection is not null""",
                              {"n": name}).fetchall():
            formats.discard(r["type"], r["location"])
        for r in pg().execute("""select p.key, v.snapshot from control.artifact_versions v join control.artifacts a on a.name = v.name
                                 join control.data_projects p on p.name = a.project where v.name = %s and v.snapshot is not null""", (name,)).fetchall():
            storage.drop_blob(r["key"], r["snapshot"])  # project 已刪掉時，快照跟著 bucket 一起刪掉了
        with pg().transaction():
            for table in ("artifact_build_parts", "artifact_builds", "artifact_part_versions", "artifact_versions", "artifact_releases", "artifacts"):
                pg().execute(f"delete from control.{table} where name = %s", (name,))
