"""知識 Compose [D197, D201]：把 Cluster 的群與 Synthesize 的知識排成三個部件的紀錄，供通用 OKF Compose 轉成主題頁。不呼叫 model。

| 部件 | 型別 | 紀錄 |
|---|---|---|
| topics | graph | 一群一點：key 是群的 label，kind 是 topic，props 是 title、description、members（成員數）、review |
| insights | retrieval（`part: insights`） | 一句知識一段，依 payload.topic 對到群，refs 指到該群的點。文字的標題標明「模型綜合，未經審核」，程式寫的標明「程式彙整，未經審核」 |
| evidence | retrieval（`part: evidence`） | 群裡的每個單元一段，refs 指到該群的點。Synthesize 失敗或被關閉時，主題頁仍列出依據 |

未經審核的標示：每個點的 props 帶 review: none，主題頁的欄位表看得到；每段知識的標題也標明。
取得方式：知識的 derived 含 figure 或 chart_estimate 時，標題另加「（含圖片判讀的數字）」；只含 ocr 時加「（含 OCR 讀取的文字）」。
部件名與 part 標籤（topics、insights、evidence）是給換掉 Cluster 或 Synthesize 的人的契約，不由設定改變。
"""
from kmp.contract import Record
from kmp.plugin import Draft, Dropped, StageContext, StageResult

TITLE = {"summary": "摘要", "point": "重點", "conflict": "衝突"}
REVIEW = "none"  # 這一版沒有審核流程 [D146]：發佈的綜合內容一律未經審核


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    sup = lambda r: [{"id": r["id"], "rev": r["version"]["rev"]}]
    rels = {r["id"]: r for r in inputs if r["type"] == "core/relation@1" and r["payload"].get("kind") == "related" and r["payload"].get("label")}
    units = {r["id"]: r for r in inputs if r["type"].startswith("core/unit.")}
    by_label = {r["payload"]["label"]: r for r in sorted(rels.values(), key=lambda r: r["id"], reverse=True)}  # label 重複時取 id 最小的
    out, used = [], set()
    for r in sorted(rels.values(), key=lambda r: r["payload"]["label"]):
        p, refs = r["payload"], [{"part": "topics", "key": r["payload"]["label"]}]
        out.append(Draft("core/graph.node@0", {"key": p["label"], "kind": "topic", "props": {
            "title": p["label"], "description": p.get("note", ""), "members": len(p["members"]), "review": REVIEW}}, sup(r)))
        used.add(r["id"])
        for m in p["members"]:
            if m in units:
                out.append(Draft("core/chunk@0", {"part": "evidence", "text": units[m]["payload"]["text"], "refs": refs}, sup(units[m])))
                used.add(m)
    for r in inputs:
        if r["type"] != "core/knowledge.insight@0":
            continue
        rel = by_label.get(r["payload"]["topic"])
        if rel is None:  # 群已經不在：知識跟著不出現
            continue
        p = r["payload"]
        how = set(p.get("derived", []))  # 取得方式（general-pipeline-formats design 7.4）：取用方從標題看得出數字的來源
        mark = "（含圖片判讀的數字）" if how & {"figure", "chart_estimate"} else "（含 OCR 讀取的文字）" if "ocr" in how else ""
        who = "程式彙整" if p["origin"] == "program" else "模型綜合"  # 程式寫的句子沒有經過 model [D248]
        text = f"# {TITLE[p['kind']]}（{who}，未經審核）{mark}\n\n{p['statement']}" + (f"\n\n說明：{p['note']}" if p.get("note") else "")
        out.append(Draft("core/chunk@0", {"part": "insights", "text": text, "refs": [{"part": "topics", "key": rel["payload"]["label"]}]}, sup(r)))
        used.add(r["id"])
    return StageResult(outputs=out, dropped=[Dropped(r["id"], "不屬於任何主題") for r in inputs if r["id"] not in used])
