"""Access layer（D1 的最小版本）：對已發佈內容的唯一讀取路徑，也是唯一的 PEP。

每次請求即時查成員資格與 grant，只讀 serving store（Milvus），每次呼叫都寫 audit（A1 7.2、7.3）。
"""
from pymilvus import AnnSearchRequest, RRFRanker

from . import artifact, control, gateway
from .config import milvus


def _is_caller(principal: str, access_project: str, on_behalf_of: str | None) -> bool:
    return control.is_member(access_project, principal) and (on_behalf_of is None or control.is_member(access_project, on_behalf_of))


def _search(access_project: str, found: dict, text: str, top_k: int) -> list[dict]:
    """該版本發佈時有建向量索引就做混合檢索（BM25 加向量，以 RRF 合併）[D127]，否則只用 BM25。"""
    if not found["embed_model"]:
        return milvus().search(found["collection"], data=[text], anns_field="sparse", limit=top_k, output_fields=["meta"])[0]
    vector = gateway.embed(access_project, found["embed_model"], [text])[0]  # 用建索引時的同一個 model
    wide = top_k * 4  # 兩路各取寬一點再合併
    return milvus().hybrid_search(found["collection"], [AnnSearchRequest([text], "sparse", {}, limit=wide),
                                                        AnnSearchRequest([vector], "dense", {}, limit=wide)],
                                  RRFRanker(), limit=top_k, output_fields=["meta"])[0]


def query(principal: str, access_project: str, artifacts: list[str], request: dict, *, on_behalf_of: str | None = None) -> dict:
    """回傳 {"status": "ok" | "no_grant" | "not_found", "items": [envelope…]}。

    `artifacts` 為空時，查詢這個調取 project 有 grant 的全部 artifact（A1 未定義，暫定）。
    """
    caller, granted = _is_caller(principal, access_project, on_behalf_of), control.grants(access_project)
    status, hits, top_k = "ok", [], int(request.get("top_k", 5))
    for ref in artifacts or (granted if caller else []):
        found = artifact.resolve(ref)
        if not found or not caller or found["name"] not in granted:
            # 不洩漏存在性（7.3 第 3 點）：未上 catalog 的 artifact 對沒有 grant 的人與「不存在」相同
            listed = found and control.data_project(found["project"])["catalog_listed"]
            status, hits = ("no_grant" if listed else "not_found"), []
            break
        if text := request.get("text"):
            for hit in _search(access_project, found, text, top_k):
                envelope = hit["entity"]["meta"]["envelope"]
                hits.append((hit["distance"], {**envelope, "artifact": {"name": found["name"], "version": found["version"]}}))
    items = [e for _, e in sorted(hits, key=lambda h: -h[0])[:top_k]]
    control.audit(principal, access_project, on_behalf_of, "query", status, [i["item_id"] for i in items])
    return {"status": status, "items": items}


def trace(principal: str, access_project: str, item_id: str) -> dict:
    """只讀隨 artifact version 發佈的 lineage，且只在呼叫者有 grant 的範圍內找 [D109]。"""
    lineage = None
    if control.is_member(access_project, principal):
        for name in control.grants(access_project):
            for v in artifact.versions(name):
                if rows := milvus().get(v["collection"], ids=[item_id], output_fields=["meta"]):
                    lineage = rows[0]["meta"]["lineage"]
    control.audit(principal, access_project, None, "trace", "ok" if lineage else "not_found", [item_id] if lineage else [])
    return lineage or {"records": [], "sources": []}
