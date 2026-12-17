"""通用 OKF Compose：讀同一個 project 中其他 Compose 的紀錄，只看部件型別、不看內容，排成一份 OKF 成品的部件紀錄。
說明見 docs/interfaces/generic-okf-compose.md。決策見 design-notes D181–D186。

設定 `conversions` 每一筆：一份來源成品的部件（與 publish_parts 的 parts 同形）→ 一份 OKF 成品。輸出紀錄的 payload.part 是該筆的 label。

| 來源部件 | 轉換 |
|---|---|
| graph | 一個點一頁 `<部件>/<kind>/<鍵>.md`。結構上的葉子併進唯一的上層頁 [D182]。邊是起點頁的「## <邊的種類>」一節 |
| rdb | 一張表一頁 `<部件>/<表>.md`，Markdown 表格，每列帶出處註腳 |
| files | 已有 type 的 .md 原樣帶入；其他 .md 包成 type: document；非 .md 是附件 |
| retrieval | 第一階段不轉換：寫進根目錄 index.md 的 x-kmp-skipped，並回報 info 檢查 |

| 輸出部件 | 型別 | 紀錄 |
|---|---|---|
| bundle | files | 概念頁、附件、各層 index.md |
| links | graph | 一頁一點（鍵是概念 id），頁之間的連結是邊（graph 的邊沿用種類，其他是 links_to） |
| search | retrieval | 一頁一段 |
| catalog | rdb | 表 concepts：一頁一列 |

依據規則 [D185]：一頁只抄寫它的 support 裡的紀錄。連結文字用目標的鍵，鍵本來就在這一頁的來源紀錄裡。
"""
import posixpath
from urllib.parse import quote

from kmp import okf
from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult

NAME, VERSION = "core.compose.okf_any", "0.1.0"
BY = okf.actor(NAME, VERSION)
TYPES = {"retrieval": ("core/chunk@0",), "rdb": ("core/row@0",), "files": ("core/file@0",),
         "graph": ("core/graph.node@0", "core/graph.edge@0")}  # 與平台的 formats.TYPES 相同；plugin 不能 import 平台
TITLE = ["title", "name", "code"]


def select(records: list[Record], part: dict) -> list[Record]:
    """與 publish_parts 的選法相同：composer 的現行紀錄、屬於該型別、payload.part 等於 label（沒有 label 時不帶 part）。"""
    return [r for r in records if r.get("state", "active") == "active" and r["version"]["producer"]["plugin"] == part["composer"]
            and r["type"] in TYPES[part["type"]] and r["payload"].get("part") == part.get("label")]


def _cell(v) -> str:
    return okf.text(v) if v not in (None, "") else " "


def _table(head: list[str], rows: list[list[str]]) -> str:
    """rows 的儲存格已經是 Markdown（資料值先經 _cell 跳脫，註腳不跳脫）。"""
    return ("| " + " | ".join(map(_cell, head)) + " |\n|" + "---|" * len(head) + "\n" + "\n".join("| " + " | ".join(row) + " |" for row in rows))


def convert(records: list[Record], conv: dict) -> dict:
    """一筆 conversions → {files: [{path, media_type, text|asset, support}], pages: {路徑: 概念頁}, edges: [(從, 到, 種類, support)],
    skipped: [說明], skipped_ids, used, merged}。純函式：不讀儲存服務。support 是來源紀錄的清單。"""
    parts = {p["name"]: p for p in conv["sources"]}
    chosen = {n: select(records, p) for n, p in parts.items()}
    order = conv.get("title") or TITLE
    taken, where, todo, skipped, skipped_ids = set(), {}, [], [], set()

    def alloc(path: str) -> str:  # 保留檔名改名；同名時加 _2、_3…
        path, n = okf.unreserve(path), 2
        stem, ext = posixpath.splitext(path)
        while path in taken:
            path, n = f"{stem}_{n}{ext}", n + 1
        taken.add(path)
        return path

    # 1. 先決定每一頁的路徑，連結才有目標。依設定的部件順序、鍵的順序，結果是決定性的。
    graphs = {}
    for name, p in parts.items():
        rs = chosen[name]
        if p["type"] == "retrieval":
            skipped.append(f"{name}（retrieval，{len(rs)} 段）第一階段不轉換")
            skipped_ids |= {r["id"] for r in rs}
        elif p["type"] == "graph":
            nodes = {r["payload"]["key"]: r for r in sorted(rs, key=lambda r: r["payload"].get("key", "")) if r["type"] == "core/graph.node@0"}
            edges = [r for r in rs if r["type"] == "core/graph.edge@0"]
            out, into = {k: [] for k in nodes}, {k: [] for k in nodes}
            for e in edges:
                for end, side in (("from", out), ("to", into)):
                    if e["payload"][end] in side:
                        side[e["payload"][end]].append(e)
            referenced = {ref["key"] for rs2 in chosen.values() for r in rs2 for ref in r["payload"].get("refs", []) if ref["part"] == name}
            # 葉子 [D182]：沒有往外的邊、只有一條邊指向它、沒有任何來源部件的參照指向它
            leaf = {k: into[k][0]["payload"]["from"] for k in nodes
                    if not out[k] and len(into[k]) == 1 and k not in referenced and into[k][0]["payload"]["from"] in nodes}
            for k, r in nodes.items():
                if k not in leaf:
                    where[name, k] = alloc(f"{name}/{okf.safe(r['payload']['kind'])}/{okf.safe(k)}.md")
                    todo.append(("graph", name, k))
            for k, parent in leaf.items():
                where[name, k] = where[name, parent]
            graphs[name] = (nodes, edges, out, leaf)
        elif p["type"] == "rdb":
            tables = {}
            for r in rs:
                tables.setdefault(r["payload"]["table"], []).append(r)
            for t, rows in sorted(tables.items()):
                path = alloc(f"{name}/{okf.safe(t)}.md")
                where.update({(name, r["payload"]["key"]): path for r in rows if "key" in r["payload"]})
                todo.append(("rdb", name, (t, rows, path)))
        else:  # files
            for r in sorted(rs, key=lambda r: r["payload"]["path"]):
                where[name, r["payload"]["path"]] = alloc(f"{name}/" + "/".join(okf.safe(s) for s in r["payload"]["path"].split("/")))
                todo.append(("files", name, r))

    # 來源文件頁：files 部件中檔名（去掉副檔名）等於來源 id 的 .md。sources[].resource 指到它，沒有時用 kmp:source/<id> [D186]
    docs = {posixpath.splitext(posixpath.basename(r["payload"]["path"]))[0]: "/" + quote(where[n, r["payload"]["path"]])
            for k, n, r in todo if k == "files" and r["payload"]["path"].endswith(".md") and "text" in r["payload"]}
    resource = lambda src: docs.get(src, f"kmp:source/{src}")
    locs = lambda recs: [loc for r in recs for loc in r["lineage"].get("locators", [])]
    cite = lambda recs: okf.cite(okf.sources(locs(recs), resource))
    origin = lambda recs: f"\n\n出處：{c}" if (c := cite(recs)) else ""
    files, pages, links = [], {}, []

    def refs(path: str, recs: list[Record]) -> str:
        """recs 的 refs → 每個目標部件一節，連結文字是目標的鍵 [D185]。"""
        out = {}
        for r in recs:
            for ref in r["payload"].get("refs", []):
                target = where.get((ref["part"], ref["key"]))
                if target:
                    line = f"- [{okf.text(ref['key'])}]({okf.href(path, target)})"
                    links.append((path, target, "links_to", r))
                else:
                    why = "retrieval 部件第一階段不轉換" if parts.get(ref["part"], {}).get("type") == "retrieval" else "不在這份 OKF 的來源部件"
                    line = f"- `{ref['key']}`（{why}）"
                out.setdefault(ref["part"], {})[line] = None
        return "".join(f"\n\n## {part}\n\n" + "\n".join(lines) for part, lines in out.items())

    def page(path: str, fields: dict, body: str, support: list[Record], part: str):
        entries = okf.sources(locs(support), resource)
        fields = {"type": fields.pop("type"), "title": fields.pop("title")} | ({"sources": entries} if entries else {}) \
            | {"generated": {"by": BY}} | fields | {"x-kmp-part": part}
        text = okf.frontmatter(fields) + body.strip() + ("\n\n" + okf.footnotes(entries) if entries else "") + "\n"
        files.append({"path": path, "media_type": "text/markdown", "text": text, "support": support})
        pages[path] = {"type": fields["type"], "title": fields["title"], "part": part, "sources": len(entries), "support": support,
                       "body": body.strip()}

    def props(p: dict) -> str:
        return _table(["欄位", "值"], [[_cell(k), _cell(v)] for k, v in p.items()]) if p else ""

    # 2. 逐頁寫出
    merged = 0
    for kind, name, item in todo:
        if kind == "graph":
            nodes, edges, out, leaf = graphs[name]
            r, path = nodes[item], where[name, item]
            p = r["payload"]
            title = lambda q: next((str(q["props"][f]) for f in order if q.get("props", {}).get(f) not in (None, "")), q["key"])
            support, inner, rel, sections = [r], [r], [], {}
            for e in out[item]:
                to, ek = e["payload"]["to"], e["payload"]["kind"]
                support.append(e)
                rel.append({"kind": ek, "to": to})
                if leaf.get(to) == item:  # 葉子併進這一頁：抄寫它的內容，所以它列進 support [D185]
                    q = nodes[to]["payload"]
                    support.append(nodes[to])
                    inner.append(nodes[to])
                    merged += 1
                    line = f"### {okf.text(title(q))}（{q['kind']}）\n\n" + props(q.get("props", {})) + origin([nodes[to], e])
                elif (name, to) in where:
                    line = f"- [{okf.text(to)}]({okf.href(path, where[name, to])}){cite([e])}"
                    links.append((path, where[name, to], ek, e))
                else:
                    line = f"- `{to}`（沒有這個點）{cite([e])}"
                sections.setdefault(ek, []).append(line)
            body = (f"# {okf.text(title(p))}\n\n{props(p.get('props', {}))}" + origin([r])
                    + "".join(f"\n\n## {ek}\n\n" + "\n".join(ls) for ek, ls in sections.items()) + refs(path, inner))
            extra = {"x-kmp-key": item} | ({"x-kmp-relations": rel} if rel else {}) \
                | ({"x-kmp-merged": [k for k, v in leaf.items() if v == item]} if any(v == item for v in leaf.values()) else {})
            page(path, {"type": p["kind"], "title": title(p)} | extra, body, support, name)
        elif kind == "rdb":
            table, rows, path = item
            cols = list(dict.fromkeys(c for r in rows for c in r["payload"]["values"]))
            labels = {c: lb for r in rows for c, lb in r["payload"].get("labels", {}).items()}
            grid = _table(["鍵", *(labels.get(c, c) for c in cols), "出處"],
                          [[_cell(r["payload"].get("key")), *(_cell(r["payload"]["values"].get(c)) for c in cols), cite([r]) or " "] for r in rows])
            page(path, {"type": "table", "title": table, "x-kmp-key": table}, f"# {okf.text(table)}\n\n{grid}" + refs(path, rows), rows, name)
        else:
            r, p = item, item["payload"]
            path = where[name, p["path"]]
            if not (p["path"].endswith(".md") and "text" in p):  # 附件：原樣帶入
                files.append({"path": path, "media_type": p["media_type"], "support": [r]} | {k: p[k] for k in ("text", "asset") if k in p})
                continue
            try:
                block, _ = okf.split(p["text"])
                head = okf.parse(block) if block is not None else {}
            except ValueError:
                head = {}
            if head.get("type"):  # 已經是 OKF 概念頁：原樣帶入
                files.append({"path": path, "media_type": p["media_type"], "text": p["text"], "support": [r]})
                pages[path] = {"type": str(head["type"]), "title": str(head.get("title") or posixpath.basename(path)[:-3]), "part": name,
                               "sources": 0, "support": [r], "body": p["text"]}
                continue
            # ponytail: 有 frontmatter 但沒有 type 的 .md，舊的 frontmatter 留在內文裡；遇到時再決定要不要拆掉
            title = next((ln[2:].strip() for ln in p["text"].splitlines() if ln.startswith("# ")), posixpath.basename(p["path"])[:-3])
            page(path, {"type": "document", "title": title, "x-kmp-key": p["path"]},
                 p["text"].rstrip() + origin([r]) + refs(path, [r]), [r], name)

    # 3. 各層 index.md：子目錄沒有 frontmatter。列出的標題抄自頁的紀錄，所以 support 是底下全部的紀錄 [D185]
    dirs = {}
    for f in files:
        d = posixpath.dirname(f["path"])
        while d:
            dirs.setdefault(d, []).append(f)
            d = posixpath.dirname(d)
    for d, fs in sorted(dirs.items()):
        here = [f for f in fs if posixpath.dirname(f["path"]) == d]
        subs = sorted({f["path"][len(d) + 1:].split("/")[0] for f in fs if posixpath.dirname(f["path"]) != d})
        items = [(pages[f["path"]]["title"] if f["path"] in pages else posixpath.basename(f["path"]), posixpath.basename(f["path"]),
                  pages[f["path"]]["type"] if f["path"] in pages else f["media_type"]) for f in here]
        items += [(f"{s}/", f"{s}/index.md", f"{sum(1 for f in fs if f['path'].startswith(f'{d}/{s}/') and f['path'] in pages)} 頁")
                  for s in subs]
        files.append({"path": f"{d}/index.md", "media_type": "text/markdown", "text": okf.index([(posixpath.basename(d), items)]),
                      "support": list({r["id"]: r for f in fs for r in f["support"]}.values())})
    if files:
        top = [d for d in sorted(dirs) if "/" not in d]
        fields = {"okf_version": okf.OKF_VERSION, "title": conv["label"], "generated": {"by": BY}} \
            | ({"x-kmp-skipped": skipped} if skipped else {})
        items = [(f"{d}/", f"{d}/index.md", f"{parts[d]['type']}，{sum(1 for p in pages.values() if p['part'] == d)} 頁") for d in top]
        files.append({"path": "index.md", "media_type": "text/markdown", "text": okf.index([("部件", items)], fields),
                      "support": list({r["id"]: r for f in files for r in f["support"]}.values())})

    # 4. 頁之間的連結 → links 部件的邊（同一對頁、同一種類只留一條）
    edges = {}
    for src, dst, kind, r in links:
        if src in pages and dst in pages and src != dst:
            edges.setdefault((src, dst, kind), {})[r["id"]] = r
    used = {r["id"] for f in files for r in f["support"]}
    return {"files": files, "pages": pages, "edges": [(a, b, k, list(rs.values())) for (a, b, k), rs in edges.items()],
            "skipped": skipped, "skipped_ids": skipped_ids, "used": used, "merged": merged}


def bundle(res: dict) -> dict[str, str | None]:
    """給 okf.check 的形狀：路徑 → 文字（附件是 None）。"""
    return {f["path"]: f.get("text") for f in res["files"]}


def drafts(res: dict, label: str) -> list[Draft]:
    """一份轉換結果 → 四個部件的紀錄。每筆的 part 是 label，發佈時四個部件都以它為 label。"""
    sup = lambda recs: [{"id": r["id"], "rev": r["version"]["rev"]} for r in {r["id"]: r for r in recs}.values()]
    cid = lambda path: path[:-3]  # 概念 id：路徑去掉 .md（SPEC 2）
    out = [Draft("core/file@0", {"path": f["path"], "media_type": f["media_type"], "part": label}
                 | {k: f[k] for k in ("text", "asset") if k in f}, sup(f["support"])) for f in res["files"]]
    nlinks = {}
    for a, b, kind, rs in res["edges"]:
        nlinks[a] = nlinks.get(a, 0) + 1
        out.append(Draft("core/graph.edge@0", {"from": cid(a), "to": cid(b), "kind": kind, "props": {}, "part": label}, sup(rs)))
    for path, p in res["pages"].items():
        file, s = [{"part": "bundle", "key": path}], sup(p["support"])
        out.append(Draft("core/graph.node@0", {"key": cid(path), "kind": p["type"], "props": {"title": p["title"], "path": path},
                                               "refs": file, "part": label}, s))
        out.append(Draft("core/chunk@0", {"part": label, "key": cid(path), "text": f"{p['title']}（{p['type']}）\n{p['body']}", "refs": file}, s))
        out.append(Draft("core/row@0", {"table": "concepts", "key": cid(path), "refs": file, "part": label, "values": {
            "id": cid(path), "path": path, "type": p["type"], "title": p["title"], "source_part": p["part"], "sources": p["sources"],
            "links": nlinks.get(path, 0)}, "labels": {"source_part": "來源部件", "sources": "出處數", "links": "連到的頁數"}}, s))
    return out


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    out, checks, used, skipped = [], [], set(), set()
    for conv in cfg.get("conversions", []):
        res = convert(inputs, conv)
        out += drafts(res, conv["label"])
        used |= res["used"]
        skipped |= res["skipped_ids"]
        checks += [Check("info", "retrieval_skipped", conv["label"], s) for s in res["skipped"]]
        checks += [Check("warning", "okf_violation", conv["label"], v[:300]) for v in okf.check(bundle(res))]
        if not res["files"]:
            checks.append(Check("warning", "okf_empty", conv["label"], "來源部件沒有任何紀錄"))
    dropped = [Dropped(r["id"], "retrieval 部件第一階段不轉換" if r["id"] in skipped else "不在任何一筆 conversions 的來源部件")
               for r in inputs if r["id"] not in used]
    return StageResult(outputs=out, checks=checks, dropped=dropped)
