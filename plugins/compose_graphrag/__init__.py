"""GraphRAG composer：把頁單元排成一份 GraphRAG 成品的部件紀錄。全部用規則，不呼叫 model。

| 部件 | 型別 | 這裡產生的紀錄 |
|---|---|---|
| entities | graph | 實體的點（代號、設定裡的詞）與文件的點；邊 co_occurs（兩個實體出現在同一行）、mentioned_in（實體 → 文件） |
| attributes | rdb | 頁裡的表格列（Densify 頁單元的 tables）。表頭相同的表併成一張表 tbl_<表頭的雜湊>，每個表頭一欄（安全欄名＋原表頭為顯示名稱），另有 source、page |
| communities | retrieval（`part: communities`） | 每頁一群：該頁提到兩個以上實體時，拼一段摘要，refs 指到那些點 |
| sources | files | 每份來源文件一個 Markdown 檔：各頁文字依頁序串起來 |

`passages`（原文段落）不在這裡，由內建的 core.compose.chunks 產生（一頁一段）。
鍵：實體 `<種類>:<代號>`、文件 `doc:<來源 id>`；列 `<來源 id>/p<頁>/r<序>`；檔案 `<來源 id>.md`；群 `community:<來源 id>/p<頁>`。
refs 只指到這次輸出裡真的有的鍵，發佈時的引用檢查才會過。
"""
import hashlib
from itertools import combinations

from kmp.compose import column_names, documents, entities, tables, where
from kmp.contract import Record
from kmp.plugin import Draft, StageContext, StageResult

FIXED = ("source", "page")  # 每張表都有的欄：出處


def table_name(headers: list[str]) -> str:
    """表頭相同（含順序）的表是同一張表。"""
    return "tbl_" + hashlib.sha1("\x1f".join(headers).encode()).hexdigest()[:8]


def compose(inputs: list[Record], cfg: dict) -> list[Draft]:
    kinds, terms = cfg.get("kinds", {}), cfg.get("terms", {})
    sup = lambda r: {"id": r["id"], "rev": r["version"]["rev"]}
    pages, docs, title = documents(inputs)

    nodes, co, mention, rows, groups = {}, {}, {}, [], []
    for r in pages:
        src, page = where(r)
        seen, together, nrow = {}, [], 0
        for line in (l.strip() for l in r["payload"]["text"].splitlines()):
            ents = entities(line, kinds, terms)
            for key, kind, code in ents:
                n = nodes.setdefault(key, {"kind": kind, "code": code, "support": {}, "docs": set(), "rows": set()})
                n["support"][r["id"]] = sup(r)
                n["docs"].add(src)
                mention.setdefault((key, src), {})[r["id"]] = sup(r)
                seen[key] = (kind, code)
            for a, b in combinations([k for k, _, _ in ents], 2):
                co.setdefault((a, b), {})[r["id"]] = sup(r)
            if len(ents) > 1:
                together.append(line)
        for t in tables(r):
            cols = column_names(t["headers"], FIXED)
            for values in t["rows"]:
                nrow += 1
                row_key = f"{src}/p{page}/r{nrow}"
                rows.append((row_key, table_name(t["headers"]), dict(zip(FIXED, (src, page))) | dict(zip(cols, values)),
                             dict(zip(cols, t["headers"])), r))
                for key, _, _ in entities(" | ".join(values), kinds, terms):
                    if key in nodes:  # 表格的文字也在頁文字裡，實體都已找到
                        nodes[key]["rows"].add(row_key)
        if len(seen) > 1:
            groups.append((src, page, r, seen, together))

    out = []
    for src, rs in docs.items():
        out.append(Draft("core/graph.node@0", {"key": f"doc:{src}", "kind": "document", "props": {"title": title[src]},
                                               "refs": [{"part": "sources", "key": f"{src}.md"}]}, [sup(r) for r in rs]))
        text = f"# {title[src]}\n\n" + "\n\n".join(f"## 第 {where(r)[1]} 頁\n\n{r['payload']['text']}" for r in rs)
        out.append(Draft("core/file@0", {"path": f"{src}.md", "media_type": "text/markdown", "text": text + "\n"}, [sup(r) for r in rs]))
    for key, n in sorted(nodes.items()):
        refs = [{"part": "attributes", "key": k} for k in sorted(n["rows"])] + [{"part": "sources", "key": f"{d}.md"} for d in sorted(n["docs"])]
        out.append(Draft("core/graph.node@0", {"key": key, "kind": n["kind"], "props": {"code": n["code"]}, "refs": refs},
                         list(n["support"].values())))
    for (a, b), s in sorted(co.items()):
        out.append(Draft("core/graph.edge@0", {"from": a, "to": b, "kind": "co_occurs", "props": {}}, list(s.values())))
    for (key, src), s in sorted(mention.items()):
        out.append(Draft("core/graph.edge@0", {"from": key, "to": f"doc:{src}", "kind": "mentioned_in", "props": {}}, list(s.values())))
    for key, table, values, labels, r in rows:
        out.append(Draft("core/row@0", {"table": table, "key": key, "values": values, "labels": labels}, [sup(r)]))
    for src, page, r, seen, together in groups:
        head = next((l for l in r["payload"]["text"].splitlines() if l.strip()), "")
        text = (title[src] + (f"／「{head}」" if head != title[src] else "") + "，涉及："
                + f"{'、'.join(f'{k} {c}' for k, c in seen.values())}。"
                + ("同一行出現：" + "；".join(f"「{l}」" for l in together[:3]) + "。" if together else ""))
        out.append(Draft("core/chunk@0", {"part": "communities", "key": f"community:{src}/p{page}", "text": text,
                                          "refs": [{"part": "entities", "key": k} for k in sorted(seen)] + [{"part": "entities", "key": f"doc:{src}"}]},
                         [sup(r)]))
    return out


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    return StageResult(outputs=compose(inputs, cfg))  # 每頁都進了 sources 的檔案，所以沒有要列進 dropped 的輸入
