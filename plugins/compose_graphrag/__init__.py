"""GraphRAG composer：把頁單元排成一份 GraphRAG 成品的部件紀錄。全部用規則，不呼叫 model。

| 部件 | 型別 | 這裡產生的紀錄 |
|---|---|---|
| entities | graph | 實體的點（代號、設定裡的詞）與文件的點；邊 co_occurs（兩個實體出現在同一行或表格的同一列）、mentioned_in（實體 → 文件） |
| attributes | rdb | 頁裡的表格列（Densify 頁單元的 tables）。表頭相同的表併成一張表 tbl_<表頭的雜湊>，每個表頭一欄（安全欄名＋原表頭為顯示名稱），另有 source、page |
| communities | retrieval（`part: communities`） | 每頁一群：該頁提到兩個以上實體時，拼一段摘要，refs 指到那些點 |
| sources | files | 每份來源文件一個 Markdown 檔：各頁文字依頁序串起來 |

`passages`（原文段落）不在這裡，由內建的 core.compose.chunks 產生（一頁一段）。
鍵：實體 `<種類>:<代號>`、文件 `doc:<來源 id>`；列 `<來源 id>/p<頁>/r<序>`；檔案 `<來源 id>.md`；群 `community:<來源 id>/p<頁>`。
refs 只指到這次輸出裡真的有的鍵，發佈時的引用檢查才會過。

實體從頁文字與表格的列（tables）兩處找。試算表的清單在頁文字只留前段，其餘的列只在 tables [D276]。
一列寫成「表頭: 值 | 表頭: 值」，和頁文字裡的列相同，所以同一列在兩處得到同樣的邊。儲存格裡有換行時，整列仍算一行。
下面四個上限讓輸出不會過大。超過時固定取前面的，並記 warning 級的 check。摘要的文字與點的 props（rows_truncated）也寫明，
但不寫筆數，因為 payload 的數字要出現在依據裡（A1 3.3）。
"""
import hashlib
from itertools import combinations, zip_longest

from kmp.compose import column_names, documents, entities, tables, where
from kmp.contract import Record
from kmp.plugin import Check, Draft, StageContext, StageResult

FIXED = ("source", "page")  # 每張表都有的欄：出處
PAIR_MAX = 50        # 一行（或一列）最多取幾個實體建 co_occurs 邊，依鍵排序取前面的。50 個有 1,225 條邊
ROW_REFS_MAX = 200   # 一個點最多指到幾個表格列，依文件、頁、列的順序取前面的。全部的列用 select 查 attributes
GROUP_BYTES = 30000  # 一段摘要的實體（文字加 refs）最多幾個位元組。檢索索引一筆的 meta 上限是 65,536，超過時整次發佈失敗
LINE_MAX = 1000      # 摘要引用的標題與每一行最多幾個字，理由同上


def table_name(headers: list[str]) -> str:
    """表頭相同（含順序）的表是同一張表。"""
    return "tbl_" + hashlib.sha1("\x1f".join(headers).encode()).hexdigest()[:8]


def _clip(line: str) -> str:
    return line if len(line) <= LINE_MAX else line[:LINE_MAX - 1] + "…"


def compose(inputs: list[Record], cfg: dict, checks: list[Check] | None = None) -> list[Draft]:
    """checks：有給時，把超過上限而截斷的說明加進去。"""
    kinds, terms = cfg.get("kinds", {}), cfg.get("terms", {})
    sup = lambda r: {"id": r["id"], "rev": r["version"]["rev"]}
    pages, docs, title = documents(inputs)

    nodes, co, mention, rows, groups, wide = {}, {}, {}, [], [], {}

    def note(r, src, line, seen):
        """記下一行的實體：點、mentioned_in、co_occurs。entities 依鍵排序，所以一對實體只有一個方向、一條邊。"""
        ents = entities(line, kinds, terms)
        for key, kind, code in ents:
            n = nodes.setdefault(key, {"kind": kind, "code": code, "support": {}, "docs": set(), "rows": {}})
            n["support"][r["id"]] = sup(r)
            n["docs"].add(src)
            mention.setdefault((key, src), {})[r["id"]] = sup(r)
            seen[key] = (kind, code)
        for a, b in combinations([k for k, _, _ in ents[:PAIR_MAX]], 2):
            co.setdefault((a, b), {})[r["id"]] = sup(r)
        if len(ents) > PAIR_MAX:
            wide[r["id"], line.strip()] = None  # 清單的前段在頁文字與 tables 各出現一次，只算一次
        return ents

    for r in pages:
        src, page = where(r)
        seen, together, nrow = {}, [], 0
        for line in (l.strip() for l in r["payload"]["text"].splitlines()):
            if len(note(r, src, line, seen)) > 1:
                together.append(line)
        for t in tables(r):
            cols = column_names(t["headers"], FIXED)
            for values in t["rows"]:
                nrow += 1
                row_key = f"{src}/p{page}/r{nrow}"
                values = [v if v is None or isinstance(v, str) else str(v) for v in values]
                rows.append((row_key, table_name(t["headers"]), dict(zip(FIXED, (src, page))) | dict(zip(cols, values)),
                             dict(zip(cols, t["headers"])), r))
                note(r, src, " | ".join(f"{h}: {v or ''}" if h else v or "" for h, v in zip_longest(t["headers"], values)), seen)
                for v in filter(None, values):  # 只有值裡的實體指到這一列，表頭裡的不指
                    for key, _, _ in entities(v, kinds, terms):
                        nodes[key]["rows"][row_key] = None
        if len(seen) > 1:
            groups.append((src, page, r, seen, together))

    out = []
    for src, rs in docs.items():
        out.append(Draft("core/graph.node@0", {"key": f"doc:{src}", "kind": "document", "props": {"title": title[src]},
                                               "refs": [{"part": "sources", "key": f"{src}.md"}]}, [sup(r) for r in rs]))
        text = f"# {title[src]}\n\n" + "\n\n".join(f"## 第 {where(r)[1]} 頁\n\n{r['payload']['text']}" for r in rs)
        out.append(Draft("core/file@0", {"path": f"{src}.md", "media_type": "text/markdown", "text": text + "\n"}, [sup(r) for r in rs]))
    for key, n in sorted(nodes.items()):
        props = {"code": n["code"]} | ({"rows_truncated": True} if len(n["rows"]) > ROW_REFS_MAX else {})
        refs = [{"part": "attributes", "key": k} for k in sorted(list(n["rows"])[:ROW_REFS_MAX])] + [{"part": "sources", "key": f"{d}.md"} for d in sorted(n["docs"])]
        out.append(Draft("core/graph.node@0", {"key": key, "kind": n["kind"], "props": props, "refs": refs},
                         list(n["support"].values())))
    for (a, b), s in sorted(co.items()):
        out.append(Draft("core/graph.edge@0", {"from": a, "to": b, "kind": "co_occurs", "props": {}}, list(s.values())))
    for (key, src), s in sorted(mention.items()):
        out.append(Draft("core/graph.edge@0", {"from": key, "to": f"doc:{src}", "kind": "mentioned_in", "props": {}}, list(s.values())))
    for key, table, values, labels, r in rows:
        out.append(Draft("core/row@0", {"table": table, "key": key, "values": values, "labels": labels}, [sup(r)]))
    short = []
    for src, page, r, seen, together in groups:
        size, shown = 0, []
        for k in seen:
            size += 2 * len(k.encode()) + 40  # 文字裡一次、refs 裡一次，加上 JSON 的欄名與標點
            if size > GROUP_BYTES:
                short.append(r["id"])
                break
            shown.append(k)
        head = next((l for l in r["payload"]["text"].splitlines() if l.strip()), "")
        text = (_clip(title[src]) + (f"／「{_clip(head)}」" if head != title[src] else "") + "，涉及："
                + "、".join(f"{k} {c}" for k, c in map(seen.get, shown))
                + ("（實體太多，這裡只列前面的。全部的實體在部件 entities）" if len(shown) < len(seen) else "") + "。"
                + ("同一行出現：" + "；".join(f"「{_clip(l)}」" for l in together[:3]) + "。" if together else ""))
        out.append(Draft("core/chunk@0", {"part": "communities", "key": f"community:{src}/p{page}", "text": text,
                                          "refs": [{"part": "entities", "key": k} for k in sorted(shown)] + [{"part": "entities", "key": f"doc:{src}"}]},
                         [sup(r)]))
    if checks is not None:
        many = [k for k, n in sorted(nodes.items()) if len(n["rows"]) > ROW_REFS_MAX]
        for code, hit, why in (
                ("graph_pairs_truncated", [rid for rid, _ in wide], f"行或列的實體超過 {PAIR_MAX} 個，只用前 {PAIR_MAX} 個建 co_occurs 邊"),
                ("graph_row_refs_truncated", many, f"個實體出現在超過 {ROW_REFS_MAX} 列，refs 只列前 {ROW_REFS_MAX} 列。全部的列用 select 查 attributes"),
                ("graph_community_truncated", short, "頁的實體太多，摘要只列前面的。全部的實體在 entities")):
            if hit:
                checks.append(Check("warning", code, "compose", f"{len(hit)} {why}。第一個是 {hit[0][:100]}"))
    return out


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    checks = []
    return StageResult(outputs=compose(inputs, cfg, checks), checks=checks)  # 每頁都進了 sources 的檔案，所以沒有要列進 dropped 的輸入
