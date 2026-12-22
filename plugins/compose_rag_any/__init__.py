"""統一 Hybrid Search RAG Compose：讀同一個 project 中其他 Compose 的紀錄，只看部件型別、不看內容，切成檢索段落。
說明見 docs/interfaces/generic-rag-compose.md。決策見 design-notes D205–D211。段落規則在 SDK 的 kmp.chunking。

設定 `conversions` 每一筆：一份來源成品的部件（與 core.compose.okf_any 的 sources 相同）→ 一批 `core/chunk@0`。
每段的 payload：text（一行脈絡標頭加內文）、key（穩定的段落鍵）、part（該筆的 label）、src（回指原紀錄）。
段落不帶 refs：帶了就要把目標部件一起發佈 [D206]。support 指向來源紀錄，locators 由框架算。
"""
from kmp import chunking
from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult

NAME, VERSION = "core.compose.rag_any", "0.1.0"


def convert(records: list[Record], conv: dict) -> dict:
    """chunking.chunk 加上平台上限的檢查。發佈後 meta 或依據數會超過上限的段落不輸出，
    只在那一段的紀錄列為略過並寫明原因，不讓整次發佈失敗 [D209]。回傳 chunk 的結果加 too_big: [(鍵, 說明)]。"""
    res = chunking.chunk(records, conv)
    keep, too_big = [], []
    for c in res["chunks"]:
        payload = {"text": c["text"], "key": c["key"], "part": conv["label"], "src": c["src"]}
        if (n := chunking.meta_size(payload, c["support"])) > chunking.META_MAX:
            too_big.append((c["key"], f"meta 約 {n} 位元組，超過上限 {chunking.META_MAX}"))
        elif (n := chunking.lineage(c["support"])) > chunking.LINEAGE_MAX:
            too_big.append((c["key"], f"依據約 {n} 筆，超過上限 {chunking.LINEAGE_MAX}"))
        else:
            keep.append(c)
    if too_big:
        used = {r["id"] for c in keep for r in c["support"]}
        bad = dict(too_big)
        for c in res["chunks"]:
            for r in c["support"]:
                if c["key"] in bad and r["id"] not in used:
                    res["skipped"].setdefault(r["id"], f"段落 {c['key'][:80]} 的{bad[c['key']]}，不輸出")
        res["used"] = used
    return res | {"chunks": keep, "too_big": too_big}


def drafts(res: dict, label: str) -> list[Draft]:
    """一份轉換結果 → core/chunk@0。順序固定：依段落鍵。"""
    return [Draft("core/chunk@0", {"text": c["text"], "key": c["key"], "part": label, "src": c["src"]},
                  [{"id": r["id"], "rev": r["version"]["rev"]} for r in c["support"]]) for c in res["chunks"]]


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out, checks, used, skipped, labels = [], [], set(), {}, set()
    known = {t for ts in chunking.TYPES.values() for t in ts}
    for conv in cfg.get("conversions", []):
        if conv["label"] in labels:
            checks.append(Check("error", "rag_duplicate_label", conv["label"], "兩筆 conversions 的 label 相同，後一筆不轉換"))
            continue
        labels.add(conv["label"])
        res = convert(inputs, conv)
        out += drafts(res, conv["label"])
        used |= res["used"]
        skipped |= {k: v for k, v in res["skipped"].items() if k not in res["used"]}
        checks += [Check("warning", "rag_skipped", conv["label"], s[:300]) for s in res["notes"]]
        checks += [Check("warning", "rag_unplaced", conv["label"], f"{n} 筆：{why}"[:300])
                   for why, n in sorted(_count(res["skipped"].values()).items())]
        checks += [Check("warning", "rag_too_big", conv["label"], f"{k}：{why}"[:300]) for k, why in res["too_big"]]
        if not res["chunks"]:
            checks.append(Check("warning", "rag_empty", conv["label"], "來源部件沒有任何可切段的紀錄"))
    unknown = _count(r["type"] for r in inputs if r["type"] not in known)
    checks += [Check("warning", "rag_unknown_type", t, f"{n} 筆，不切段") for t, n in sorted(unknown.items())]
    dropped = [Dropped(r["id"], f"不認得的紀錄型別 {r['type']}" if r["type"] not in known else skipped.get(r["id"], "不在任何一筆 conversions 的來源部件"))
               for r in sorted(inputs, key=lambda r: r["id"]) if r["id"] not in used]
    return StageResult(outputs=out, checks=checks, dropped=dropped)


def _count(xs) -> dict:
    out = {}
    for x in xs:
        out[x] = out.get(x, 0) + 1
    return out
