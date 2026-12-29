"""統一 Hybrid Search RAG Compose：讀同一個 project 中其他 Compose 的紀錄，只看部件型別、不看內容，切成檢索段落。
說明見 docs/engineering/04-artifacts-and-mcp.md。決策見 design-notes D205–D211。段落規則在 SDK 的 kmp.chunking。

設定 `conversions` 每一筆：一份來源成品的部件（與 core.compose.okf_any 的 sources 相同）→ 一批 `core/chunk@0`。
每段的 payload：text（一行脈絡標頭加內文）、key（穩定的段落鍵）、part（該筆的 label）、src（回指原紀錄）。
段落不帶 refs：帶了就要把目標部件一起發佈 [D206]。support 指向來源紀錄，locators 由框架算。
"""
from kmp import chunking
from kmp.contract import Record
from kmp.plugin import Check, Dropped, StageContext, StageResult

convert, drafts = chunking.convert, chunking.drafts
NAME, VERSION = "core.compose.rag_any", "0.1.0"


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
