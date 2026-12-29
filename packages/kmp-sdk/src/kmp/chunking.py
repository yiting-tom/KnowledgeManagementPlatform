"""讀部件的紀錄，切成檢索段落。只看部件型別、不看內容。只用標準函式庫。

統一 Hybrid Search RAG Compose（core.compose.rag_any）與平台的加工（kmp_platform.artifact.build，D237）都用它。
說明見 docs/engineering/04-artifacts-and-mcp.md。決策見 design-notes D205–D211。

- 共用的讀取：`TYPES`（部件型別 → 紀錄型別）、`select`（與 publish_parts 相同的選法）、`TITLE` 與 `title`（標題欄位順序）。
- 段落規則：`chunk(records, conv)`。一段是 {key, text, src, support}：text 是一行脈絡標頭加內文，
  key 是穩定的段落鍵，src 回指原紀錄，support 是來源紀錄。
- 輸出：`convert`（段落加上平台上限的檢查）、`drafts`（`core/chunk@0` 的草稿）。
- 工具：`key`（段落鍵）、`spans`（依預算切文字）、`sections`（Markdown 依標題切節）。
"""
import hashlib
import json
import re

from kmp.okf import place
from kmp.plugin import Draft

VERSION = "1"  # 段落規則的版本。輸出的內容改變時加一：平台把它計入加工步驟的鍵 [D235]
TYPES = {"retrieval": ("core/chunk@0",), "rdb": ("core/row@0",), "files": ("core/file@0",),
         "graph": ("core/graph.node@0", "core/graph.edge@0")}  # 與平台的 formats.TYPES 相同；SDK 不能 import 平台
TITLE = ["title", "name", "code"]
# ponytail: 暫定值，沒有量過檢索品質。量測後再調 [D207]
BUDGET, OVERLAP = 1000, 100        # 一段內文的字數預算與重疊
EDGES_INLINE, EDGE_GROUP = 30, 50  # 點的段落列前幾條往外的邊；其餘每幾條一段
HEAD_MAX = 200                     # 標頭每項最多幾個字
KEY_MAX, KEY_ROOM = 512, 12        # 平台的鍵上限（位元組）；留給 #n 的空間
META_MAX, LINEAGE_MAX = 65536, 4096  # 與平台 formats 相同
_BREAKS = ("\n\n", "\n", "。", "！", "？", ". ", "! ", "? ")  # 斷點依序找：空行、換行、句末標點
_HEAD = re.compile(r"(#{1,6})(?:[ \t]+(.*?))?[ \t]*")
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")


def select(records: list[dict], part: dict) -> list[dict]:
    """與 publish_parts 的選法相同：composer 的現行紀錄、屬於該型別、payload.part 等於 label（沒有 label 時不帶 part）。"""
    return [r for r in records if r.get("state", "active") == "active" and r["version"]["producer"]["plugin"] == part["composer"]
            and r["type"] in TYPES.get(part["type"], ()) and r["payload"].get("part") == part.get("label")]


def title(recs: list[dict], order: list[str], fallback: str) -> str:
    """依 order 找第一個有值的 props 欄位，找不到時用 fallback。"""
    return next((str(r["payload"]["props"][f]) for f in order for r in recs
                 if isinstance(r["payload"].get("props"), dict) and r["payload"]["props"].get(f) not in (None, "")), fallback)


def clip(s, n: int = HEAD_MAX) -> str:
    """標頭的一項：空白併成一個，最多 n 個字。"""
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n - 1] + "…"


def val(v) -> str:
    """值寫成一行文字：字串原樣，其他寫成 JSON（鍵排序）。"""
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, sort_keys=True)


def key(*segs) -> str:
    """段落鍵：每一節先對 % / # 做百分比編碼，再以 / 相接。只由身分決定。
    超過 KEY_MAX - KEY_ROOM 位元組時改成「前 400 位元組 + ~ + 雜湊前 16 碼」，加上 #n 仍不超過平台上限。"""
    k = "/".join(re.sub(r"[%/#]", lambda m: f"%{ord(m[0]):02X}", str(s)) for s in segs)
    if len(k.encode()) <= KEY_MAX - KEY_ROOM:
        return k
    return k.encode()[:400].decode(errors="ignore") + "~" + hashlib.sha1(k.encode()).hexdigest()[:16]


def spans(text: str, budget: int = BUDGET, overlap: int = OVERLAP) -> list[tuple[int, int]]:
    """把文字切成區間，聯集是全文，相鄰兩段重疊 overlap 字。斷點在預算的後半段內依 _BREAKS 的順序找，都找不到時硬切。"""
    out, pos, n = [], 0, len(text)
    while True:
        end = min(n, pos + budget)
        if end < n:
            win = text[pos + budget // 2:end]
            for sep in _BREAKS:
                if (i := win.rfind(sep)) >= 0:
                    end = pos + budget // 2 + i + len(sep)
                    break
        out.append((pos, end))
        if end >= n:
            return out
        pos = end - overlap  # 斷點至少在預算的一半之後，所以一定前進


def sections(text: str) -> list[tuple[int, int, list[str]]]:
    """Markdown 依 ATX 標題切節，圍欄程式碼區塊裡的標題不算。回傳 [(起, 迄, 標題路徑)]，區間相接、聯集是全文。"""
    cuts, path, fence, pos = [(0, [])], [], None, 0
    for line in text.splitlines(keepends=True):
        bare = line.rstrip("\r\n")
        if m := _FENCE.match(bare):
            run = m[1]
            if fence is None:
                fence = run
            elif run[0] == fence[0] and len(run) >= len(fence) and not bare[m.end():].strip():
                fence = None
        elif fence is None and (h := _HEAD.fullmatch(bare)):
            lvl = len(h[1])
            path = [p for p in path if p[0] < lvl] + [(lvl, clip(h[2] or ""))]
            if pos:
                cuts.append((pos, [t for _, t in path]))
            else:
                cuts[0] = (0, [t for _, t in path])
        pos += len(line)
    return [(a, cuts[i + 1][0] if i + 1 < len(cuts) else len(text), p) for i, (a, p) in enumerate(cuts)]


def locators(support: list[dict]) -> list[dict]:
    """框架沿 support 算出的位置的估計：每個（來源、頁）一個。"""
    found = {}
    for r in support:
        for loc in r.get("lineage", {}).get("locators", []):
            found.setdefault((loc["source"], loc["page"]), {k: loc[k] for k in ("source", "page", "kind") if k in loc})
    return [found[k] for k in sorted(found)]


def lineage(support: list[dict]) -> int:
    """一段的依據數的估計：自己、support、support 各自的 support、來源。平台實際沿 support 一路追到來源，可能更多。"""
    ids = {r["id"] for r in support} | {s["id"] for r in support for s in r.get("lineage", {}).get("support", [])}
    return 1 + len(ids | {loc["source"] for loc in locators(support)})


def meta_size(payload: dict, support: list[dict]) -> int:
    """發佈後檢索索引一筆 meta 的位元組數的估計：payload 與位置，加上 envelope 其他欄位的 512 位元組餘量。"""
    env = {"content": payload, "locators": locators(support)}
    return len(json.dumps(env, ensure_ascii=False, separators=(",", ":")).encode()) + 512


def chunk(records: list[dict], conv: dict) -> dict:
    """一筆 conversions → {chunks: [{key, text, src, support, copied}], skipped: {紀錄 id: 原因}, notes: [說明], used: {紀錄 id}}。

    純函式。輸出只由輸入紀錄的集合決定，與順序無關。chunks 依鍵排序。support 是來源紀錄（字典），依 id 排序。
    copied：標頭或顯示名稱抄自這些紀錄，但它們不在 support。plugin 的輸出不用它，平台把它算進 lineage 與分級 [D237]。
    conv：{label, title?, skip?, rows_max?, sources: [{name, type, composer, label?}]}。
    rows_max：超過這個列數的表只切一段欄位說明，不逐列切段。沒有給時每一列都切。
    """
    parts = {p["name"]: p for p in conv["sources"]}
    order = conv.get("title") or TITLE
    skip = set(conv.get("skip") or ())
    chunks, skipped = [], {}
    notes = [f"{n}：不認得的部件型別 {p['type']}，不切段" for n, p in parts.items() if p["type"] not in TYPES]
    notes += [f"{n}：skip 列出的部件不在 sources" for n in sorted(skip - set(parts))]

    def emit(segs, head, body, support, src, base=None, copied=()):
        """一個單位 → 一或多段。內文超過預算時切段，每段重複同一行標頭。base 是內文在原文中的起點：有它時 src 帶 span。"""
        pieces = spans(body)
        support = sorted({r["id"]: r for r in support}.values(), key=lambda r: r["id"])
        for i, (a, b) in enumerate(pieces):
            chunks.append({"key": key(*segs) + (f"#{i + 1}" if len(pieces) > 1 else ""), "text": f"{head}\n{body[a:b]}",
                           "src": src | ({"span": [base + a, base + b]} if base is not None else {}), "support": support,
                           "copied": list(copied)})

    for name, p in parts.items():
        rs = sorted(select(records, p), key=lambda r: r["id"])
        if name in skip:
            skipped |= {r["id"]: f"{name}：設定 skip 列出這個部件，不切段" for r in rs}
            continue
        if p["type"] == "graph":
            nodes, out = {}, {}
            for r in rs:
                if r["type"] == "core/graph.node@0":
                    nodes.setdefault(r["payload"]["key"], []).append(r)
            for r in rs:
                if r["type"] == "core/graph.edge@0":
                    if r["payload"]["from"] not in nodes:  # 平台的寫入規則不允許，但不丟例外
                        skipped[r["id"]] = f"{name}：邊的起點 {r['payload']['from']} 不是這個部件的點"
                        continue
                    out.setdefault(r["payload"]["from"], []).append(r)
            for k, recs in nodes.items():
                head = f"〔{clip(name)}｜{clip(recs[0]['payload']['kind'])}｜{clip(title(recs, order, k))}〕"
                lines = [f"鍵：{k}"]
                for r in recs:  # 同一個鍵有多筆紀錄：合在同一段
                    q = r["payload"]
                    lines.append(f"kind：{q['kind']}")
                    lines += [f"{pk}：{val(v)}" for pk, v in sorted((q.get("props") or {}).items()) if v not in (None, "")]
                    lines += [f"參照 {x['part']}：{x['key']}" for x in q.get("refs", [])]
                es = sorted(out.get(k, []), key=lambda e: (e["payload"]["kind"], e["payload"]["to"], e["id"]))
                inline, rest = es[:EDGES_INLINE], es[EDGES_INLINE:]
                lines += dict.fromkeys(f"{e['payload']['kind']} → {e['payload']['to']}" for e in inline)
                if rest:
                    lines.append(f"（另有 {len(rest)} 條往外的邊，在鍵 {key(name, k, 'e1')} 起的段落）")
                emit((name, k), head, "\n".join(lines), recs + inline,
                     {"part": name, "type": "graph", "key": k, "ids": sorted(r["id"] for r in recs + inline)})
                for g in range(0, len(rest), EDGE_GROUP):
                    grp = rest[g:g + EDGE_GROUP]
                    emit((name, k, f"e{g // EDGE_GROUP + 1}"), head[:-1] + "｜往外的邊〕",
                         "\n".join(dict.fromkeys(f"{k} {e['payload']['kind']} → {e['payload']['to']}" for e in grp)),
                         grp, {"part": name, "type": "graph", "key": k, "ids": sorted(e["id"] for e in grp)}, copied=recs)
        elif p["type"] == "rdb":
            tables = {}
            for r in rs:
                tables.setdefault(r["payload"]["table"], []).append(r)
            for tb, rows in tables.items():
                named = {c: r for r in rows for c in r["payload"].get("labels", {})}  # 欄 → 帶顯示名稱的列
                labels = {c: r["payload"]["labels"][c] for c, r in named.items()}
                borrowed = lambda recs, cols: [named[c] for c in cols if c in named and not any(c in r["payload"].get("labels", {}) for r in recs)]
                first = {}
                for r in rows:
                    for c in r["payload"]["values"]:
                        first.setdefault(c, r)
                col = lambda c: f"{labels[c]}（{c}）" if labels.get(c, c) != c else c
                sup = list({r["id"]: r for r in [rows[0], *first.values()]}.values())
                big = len(rows) > conv.get("rows_max", len(rows))
                emit((name, tb), f"〔{clip(name)}｜表 {clip(tb)}〕", "欄：" + "、".join(col(c) for c in sorted(first))
                     + (f"\n共 {len(rows)} 列。這裡沒有列的內容，用 select 查部件 {name} 的表 {tb}" if big else ""), sup,
                     {"part": name, "type": "rdb", "table": tb, "ids": sorted(r["id"] for r in sup)}, copied=borrowed(sup, first))
                if big:
                    skipped |= {r["id"]: f"{name}：表 {tb} 有 {len(rows)} 列，超過 {conv['rows_max']} 列，不逐列切段" for r in rows}
                    continue
                count = {}
                for r in rows:
                    count[r["payload"].get("key")] = count.get(r["payload"].get("key"), 0) + 1
                for r in rows:
                    q, rk = r["payload"], r["payload"].get("key")
                    lines = [f"{col(c)}：{val(v)}" for c, v in sorted(q["values"].items()) if v not in (None, "")]
                    lines += [f"參照 {x['part']}：{x['key']}" for x in q.get("refs", [])]
                    segs = (name, tb, rk) if rk is not None and count[rk] == 1 else (name, tb, rk or "", r["id"])  # 鍵重複或沒有鍵：加上紀錄 id
                    emit(segs, f"〔{clip(name)}｜表 {clip(tb)}｜列 {clip(rk or r['id'])}〕", "\n".join(lines), [r],
                         {"part": name, "type": "rdb", "table": tb} | ({"key": rk} if rk is not None else {}) | {"id": r["id"]},
                         copied=borrowed([r], q["values"]))
        elif p["type"] == "files":
            for r in rs:
                q = r["payload"]
                src = {"part": name, "type": "files", "path": q["path"], "id": r["id"]}
                if "text" not in q:
                    emit((name, q["path"], "s1"), f"〔{clip(name)}｜{clip(q['path'])}〕", f"二進位檔，{q['media_type']}，內容不在索引", [r], src)
                    continue
                secs = sections(q["text"]) if q["path"].endswith(".md") else [(0, len(q["text"]), [])]
                for i, (a, b, hp) in enumerate(secs):
                    emit((name, q["path"], f"s{i + 1}"), f"〔{clip(name)}｜{clip(q['path'])}" + "".join(f"｜{h}" for h in hp) + "〕",
                         q["text"][a:b], [r], src, base=a)
        elif p["type"] == "retrieval":
            count = {}
            for r in rs:
                count[r["payload"].get("key")] = count.get(r["payload"].get("key"), 0) + 1
            for r in rs:
                q, ck = r["payload"], r["payload"].get("key")
                loc = min(r["lineage"].get("locators", []), key=lambda x: (x["source"], x["page"]), default=None)
                at = f"{loc['source']} {place(loc)}" if loc else "段落"
                head = f"〔{clip(name)}｜{clip(ck or at)}〕"
                body = "\n".join([q["text"], *(f"參照 {x['part']}：{x['key']}" for x in q.get("refs", []))])
                segs = (name, ck) if ck is not None and count[ck] == 1 else (name, ck or "", r["id"])  # 沒有鍵或鍵重複：加上紀錄 id
                emit(segs, head, body, [r], {"part": name, "type": "retrieval"} | ({"key": ck} if ck is not None else {}) | {"id": r["id"]})

    chunks.sort(key=lambda c: c["key"])
    used = {r["id"] for c in chunks for r in c["support"]}
    for name, p in parts.items():  # 交代：每一筆選到的紀錄不是在某一段的 support，就是列在 skipped
        for r in select(records, p):
            if r["id"] not in used and r["id"] not in skipped:
                skipped[r["id"]] = f"{name}：沒有放進任何一段（規則的缺漏）"
    return {"chunks": chunks, "skipped": skipped, "notes": notes, "used": used}


def convert(records: list[dict], conv: dict) -> dict:
    """chunk 加上平台上限的檢查。發佈後 meta 或依據數會超過上限的段落不輸出，
    只在那一段的紀錄列為略過並寫明原因，不讓整次發佈失敗 [D209]。回傳 chunk 的結果加 too_big: [(鍵, 說明)]。"""
    res = chunk(records, conv)
    keep, too_big = [], []
    for c in res["chunks"]:
        payload = {"text": c["text"], "key": c["key"], "part": conv["label"], "src": c["src"]}
        if (n := meta_size(payload, c["support"])) > META_MAX:
            too_big.append((c["key"], f"meta 約 {n} 位元組，超過上限 {META_MAX}"))
        elif (n := lineage(c["support"])) > LINEAGE_MAX:
            too_big.append((c["key"], f"依據約 {n} 筆，超過上限 {LINEAGE_MAX}"))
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
