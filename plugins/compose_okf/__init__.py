"""OKF composer：把頁單元排成一份 OKF（Open Knowledge Format）成品的部件紀錄。全部用規則，不呼叫 model。

概念的規則：每份文件一個概念（type document），每個實體一個概念（type 為實體種類；實體的規則與 GraphRAG 相同，見 kmp.compose）。

| 部件 | 型別 | 這裡產生的紀錄 |
|---|---|---|
| bundle | files | 概念檔 `<type>/<代號>.md`、`documents/<來源 id>.md`（frontmatter：type、title、sources、generated、x-kmp-id），各層的 index.md |
| links | graph | 一個概念一個點（refs 指到 bundle 的檔）；概念檔裡每個指到其他概念的連結是一條邊 links_to |
| search | retrieval（`part: search`） | 每個概念一段，refs 指到 bundle 的檔 |
| catalog | rdb | 表 concepts：每個概念一列（id、type、title、path、來源數、頁數、連結數），refs 指到 bundle 的檔 |

鍵：概念 `<type>:<代號>`、`doc:<來源 id>`，四個部件都用它（bundle 的鍵是路徑）。
寫出 OKF 的規則（frontmatter、sources[]、註腳、index.md）與通用 OKF Compose 共用 kmp.okf，依 v0.3 SPEC 原文 [D183, D186]：
sources[] 每個（來源、頁）一筆，resource 是文件概念頁的路徑；註腳標籤等於 sources[].id；generated.by 是 <producer>/<version>。
"""
from kmp import okf
from kmp.compose import documents, entities, mentions, tables, where
from kmp.contract import Record
from kmp.plugin import Draft, StageContext, StageResult

NAME, VERSION = "core.compose.okf", "0.2.0"  # VERSION 與 manifest.yaml 相同（測試檢查）
BY = okf.actor(NAME, VERSION)


def _cell(v: str) -> str:
    return v.replace("|", "\\|") or " "


def _table_line(line: str, page_tables: list[dict]) -> bool:
    """頁文字裡由表格寫成的行（「表頭: 值 | 表頭: 值」）：表格另以 Markdown 表格列出，原文不再重複。"""
    parts = line.split(" | ")
    return any(len(parts) == len(t["headers"]) > 1 and all(p.startswith(f"{h}:") for p, h in zip(parts, t["headers"]) if h)
               for t in page_tables)


def compose(inputs: list[Record], cfg: dict) -> list[Draft]:
    kinds, terms = cfg.get("kinds", {}), cfg.get("terms", {})
    sup = lambda rs: [{"id": r["id"], "rev": r["version"]["rev"]} for r in {r["id"]: r for r in rs}.values()]  # 去掉重複的頁
    pages, docs, title = documents(inputs)
    ents = mentions(pages, kinds, terms)
    # 每個主張的出處：哪份文件第幾頁。sources[] 每頁一筆，註腳標籤就是它的 id
    cited = lambda rs: okf.sources([{"source": where(r)[0], "page": where(r)[1]} for r in rs], lambda s: f"/documents/{s}.md",
                                   lambda loc: f"〈{title[loc['source']]}〉第 {loc['page']} 頁（{loc['source']}）")
    note = lambda r: okf.cite(cited([r]))

    concepts = {}  # id -> {type, title, path, pages, links, body}
    for src, rs in docs.items():
        concepts[f"doc:{src}"] = {"type": "document", "title": title[src], "path": f"documents/{src}.md", "pages": rs,
                                  "links": sorted({k for k, e in ents.items() if any(where(r)[0] == src for r, _ in e["lines"])})}
    for key, e in ents.items():
        rs = list({r["id"]: r for r, _ in e["lines"]}.values())
        concepts[key] = {"type": e["kind"], "title": e["code"], "path": f"{e['kind']}/{e['code'].replace('/', '_')}.md", "pages": rs,
                         "links": sorted(e["related"]) + sorted({f"doc:{where(r)[0]}" for r in rs})}
    link = lambda k: f"[{concepts[k]['title']}](../{concepts[k]['path']})"

    for key, c in concepts.items():
        srcs = list(dict.fromkeys(where(r)[0] for r in c["pages"]))
        pages_of = lambda s: list(dict.fromkeys(where(r)[1] for r in c["pages"] if where(r)[0] == s))
        head = okf.frontmatter({"type": c["type"], "title": c["title"], "sources": cited(c["pages"]),
                                "generated": {"by": BY}, "x-kmp-id": key}) + f"# {c['title']}\n\n"
        if c["type"] == "document":
            body = "\n\n".join(f"## 第 {where(r)[1]} 頁 {note(r)}\n\n{r['payload']['text']}" for r in c["pages"])
            body += "\n\n## 提到的概念\n\n" + "\n".join(f"- {link(k)}（{concepts[k]['type']}）" for k in c["links"])
        else:
            quoted = dict.fromkeys((r["id"], line) for r, line in ents[key]["lines"] if not _table_line(line, tables(r)))
            by_id = {r["id"]: r for r in c["pages"]}
            body = (f"{c['type']}。出現在 {len(srcs)} 份文件、{len(c['pages'])} 頁。\n\n## 原文\n\n"
                    + "\n".join(f"- 「{line}」{note(by_id[i])}" for i, line in quoted))
            rows = [(r, t, [row for row in t["rows"] if key in {k for k, _, _ in entities(" | ".join(row), kinds, terms)}])
                    for r in c["pages"] for t in tables(r)]
            for r, t, hit in (x for x in rows if x[2]):
                body += (f"\n\n## 表格（〈{title[where(r)[0]]}〉第 {where(r)[1]} 頁）{note(r)}\n\n"
                         + "| " + " | ".join(_cell(h) for h in t["headers"]) + " |\n|" + "---|" * len(t["headers"]) + "\n"
                         + "\n".join("| " + " | ".join(_cell(v) for v in row) + " |" for row in hit))
            related = [k for k in c["links"] if not k.startswith("doc:")]
            body += ("\n\n## 相關概念（同一行出現）\n\n" + "\n".join(f"- {link(k)}（{concepts[k]['type']}）" for k in related) if related else "")
            body += "\n\n## 出處\n\n" + "\n".join(f"- {link(f'doc:{s}')}：第 {'、'.join(map(str, pages_of(s)))} 頁" for s in srcs)
        c["text"] = head + body + "\n\n" + okf.footnotes(cited(c["pages"])) + "\n"

    out = []
    for key, c in concepts.items():
        file = [{"part": "bundle", "key": c["path"]}]
        s = sup(c["pages"])
        out.append(Draft("core/file@0", {"path": c["path"], "media_type": "text/markdown", "text": c["text"]}, s))
        out.append(Draft("core/graph.node@0", {"key": key, "kind": c["type"], "props": {"title": c["title"], "path": c["path"]},
                                               "refs": file}, s))
        for to in c["links"]:
            out.append(Draft("core/graph.edge@0", {"from": key, "to": to, "kind": "links_to", "props": {}}, s))
        lines = [l for r in c["pages"][:3] for l in r["payload"]["text"].splitlines()[:2]] if c["type"] == "document" else \
            [line for _, line in ents[key]["lines"][:5]]
        text = (f"{c['title']}（{c['type']}）。出現在：{'、'.join(dict.fromkeys(title[where(r)[0]] for r in c['pages']))}。"
                + (f"相關：{'、'.join(concepts[k]['title'] for k in c['links'] if not k.startswith('doc:'))}。" if c["type"] != "document" else "")
                + "\n" + "\n".join(dict.fromkeys(lines)))
        out.append(Draft("core/chunk@0", {"part": "search", "key": key, "text": text, "refs": file}, s))
        out.append(Draft("core/row@0", {"table": "concepts", "key": key, "refs": file, "values": {
            "id": key, "type": c["type"], "title": c["title"], "path": c["path"], "sources": len({where(r)[0] for r in c["pages"]}),
            "pages": len(c["pages"]), "links": len(c["links"])},
            "labels": {"sources": "來源文件數", "pages": "頁數", "links": "連到的概念數"}}, s))

    # 各層的 index.md：根目錄列出各類型的目錄，每個目錄列出它的概念
    groups: dict[str, list[str]] = {}
    for key, c in concepts.items():
        groups.setdefault(c["path"].split("/")[0], []).append(key)
    for d, keys in sorted(groups.items()):
        text = okf.index([(d, [(concepts[k]["title"], concepts[k]["path"].split("/", 1)[1], concepts[k]["type"]) for k in keys])])
        out.append(Draft("core/file@0", {"path": f"{d}/index.md", "media_type": "text/markdown", "text": text,
                                         "refs": [{"part": "bundle", "key": concepts[k]["path"]} for k in keys]},
                         sup([r for k in keys for r in concepts[k]["pages"]])))
    root = okf.index([("知識目錄", [(f"{d}/", f"{d}/index.md", f"{len(keys)} 個概念") for d, keys in sorted(groups.items())])],
                     {"okf_version": okf.OKF_VERSION, "description": f"由 {len(docs)} 份文件以規則導出：每份文件一個概念、每個實體一個概念。",
                      "generated": {"by": BY}})
    out.append(Draft("core/file@0", {"path": "index.md", "media_type": "text/markdown", "text": root,
                                     "refs": [{"part": "bundle", "key": f"{d}/index.md"} for d in sorted(groups)]}, sup(pages)))
    return out


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    return StageResult(outputs=compose(inputs, cfg))  # 每頁都進了文件概念的檔案，所以沒有要列進 dropped 的輸入
