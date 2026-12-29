"""通用 OKF Compose：讀同一個 project 中其他 Compose 的紀錄，只看部件型別、不看內容，排成一份 OKF 成品的部件紀錄。
說明見 docs/engineering/04-artifacts-and-mcp.md。決策見 design-notes D181–D193。轉換規則在 SDK 的 kmp.okf_any，平台加工時用同一份 [D237]。

設定 `conversions` 每一筆：一份來源成品的部件（與 publish_parts 的 parts 同形）→ 一份 OKF 成品。輸出紀錄的 payload.part 是該筆的 label。
"""
from kmp import okf, okf_any
from kmp.contract import Record
from kmp.okf_any import LINEAGE_MAX, PATH_MAX, SEARCH_MAX, TYPES, _candidate, allocate, bundle, drafts, keyorder, lineage, select  # noqa: F401（測試與示範由這裡取用）
from kmp.plugin import Check, Dropped, StageContext, StageResult

NAME, VERSION = "core.compose.okf_any", "0.2.0"
BY = okf.actor(NAME, VERSION)


def convert(records: list[Record], conv: dict) -> dict:
    """見 kmp.okf_any.convert。頁的 generated.by 是這個 plugin。"""
    return okf_any.convert(records, conv, BY)


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out, checks, used, skipped, labels = [], [], set(), {}, set()
    known = {t for ts in TYPES.values() for t in ts}
    for conv in cfg.get("conversions", []):
        if conv["label"] in labels:
            checks.append(Check("error", "okf_duplicate_label", conv["label"], "兩筆 conversions 的 label 相同，後一筆不轉換"))
            continue
        labels.add(conv["label"])
        res = convert(inputs, conv)
        out += drafts(res, conv["label"])
        used |= res["used"]
        skipped |= {k: v for k, v in res["skipped"].items() if k not in res["used"]}
        checks += [Check("warning", "okf_skipped", conv["label"], s) for s in res["notes"]]
        checks += [Check("warning", "okf_unplaced", conv["label"], f"{n} 筆：{why}"[:300])
                   for why, n in sorted(_count(res["skipped"].values()).items())]
        checks += [Check("warning", "okf_violation", conv["label"], v[:300]) for v in okf.check(bundle(res))]
        checks += [Check("warning", "okf_lineage", conv["label"], f"{f['path']} 的依據約 {n} 筆，可能超過平台上限 {LINEAGE_MAX}"[:300])
                   for f in res["files"] if (n := lineage(f["support"])) > LINEAGE_MAX]
        if not res["files"]:
            checks.append(Check("warning", "okf_empty", conv["label"], "來源部件沒有任何紀錄"))
    unknown = _count(r["type"] for r in inputs if r["type"] not in known)
    checks += [Check("warning", "okf_unknown_type", t, f"{n} 筆，不轉換") for t, n in sorted(unknown.items())]
    dropped = [Dropped(r["id"], f"不認得的紀錄型別 {r['type']}" if r["type"] not in known else skipped.get(r["id"], "不在任何一筆 conversions 的來源部件"))
               for r in sorted(inputs, key=lambda r: r["id"]) if r["id"] not in used]
    return StageResult(outputs=out, checks=checks, dropped=dropped)


def _count(xs) -> dict:
    out = {}
    for x in xs:
        out[x] = out.get(x, 0) + 1
    return out
