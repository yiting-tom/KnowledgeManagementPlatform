"""通用 OKF Compose：讀同一個 project 中其他 Compose 的紀錄，只看部件型別、不看內容，排成一份 OKF 成品的部件紀錄。
說明見 docs/interfaces/generic-okf-compose.md。決策見 design-notes D181–D193。

設定 `conversions` 每一筆：一份來源成品的部件（與 publish_parts 的 parts 同形）→ 一份 OKF 成品。輸出紀錄的 payload.part 是該筆的 label。

| 來源部件 | 轉換 |
|---|---|
| graph | 一個鍵一頁 `<部件>/<kind>/<鍵>.md`。結構上的葉子併進唯一的上層頁 [D182]。邊是起點頁的「## <邊的種類>」一節 |
| rdb | 一張表一頁 `<部件>/<表>.md`，Markdown 表格，每列帶出處註腳 |
| files | 已有 type 的 .md 原樣帶入；其他 .md 包成 type: document（原文放在 SOURCE 之後）；非 .md 是附件 |
| retrieval | 只指到一個有自己一頁的目標 → 併進目標頁；有鍵 → `<部件>/<鍵>.md`；沒有鍵 → 依來源分組 `<部件>/_sources/<來源>.md` [D192] |

一頁的一個清單（同鍵的紀錄、邊、參照、段落、表的列）最多列 BODY_MAX 筆。超過時完整清單寫進附件 `<頁>.<清單>.<n>.csv`，
每檔最多 CSV_MAX 列 [D191]。頁的路徑只由結構決定，不隨資料量變 [D189]。

| 輸出部件 | 型別 | 紀錄 |
|---|---|---|
| bundle | files | 概念頁、附件、各層 index.md |
| links | graph | 一頁一點（鍵是概念 id），頁之間的連結是邊（graph 的邊沿用種類，其他是 links_to） |
| search | retrieval | 一頁一段 |
| catalog | rdb | 表 concepts：一頁一列 |

依據規則 [D185]：一頁只抄寫它的 support 裡的紀錄。連結文字用目標的鍵，鍵本來就在這一頁的來源紀錄裡。
來源文字隔離 [D188]：單行的值經 okf.text 跳脫；段落的文字放進 okf.fence；文件的原文放在 okf.SOURCE 之後，頁上不用註腳。
"""
import csv
import hashlib
import io
import json
import posixpath
import re
from urllib.parse import quote

from kmp import okf
from kmp.contract import Record
from kmp.plugin import Check, Draft, Dropped, StageContext, StageResult

NAME, VERSION = "core.compose.okf_any", "0.2.0"
BY = okf.actor(NAME, VERSION)
TYPES = {"retrieval": ("core/chunk@0",), "rdb": ("core/row@0",), "files": ("core/file@0",),
         "graph": ("core/graph.node@0", "core/graph.edge@0")}  # 與平台的 formats.TYPES 相同；plugin 不能 import 平台
TITLE = ["title", "name", "code"]
BODY_MAX = 50       # 頁的內文中一個清單最多列幾筆 [D191]
CSV_MAX = 200       # 一個 CSV 附件最多幾列；超過時分檔 [D191]
INDEX_MAX = 200     # 一個 index.md 最多列幾個條目；超過時只列子目錄 [D190]
PATH_MAX = 440      # 候選路徑的 UTF-8 位元組上限：平台上限 512 字元，留給 _<雜湊> 與附件的後綴
TEXT_LIMIT, LINEAGE_MAX = 60000, 4096  # 與平台 formats 相同
SEARCH_MAX = 16000  # search 段落文字的上限（JSON 編碼後的位元組）。檢索索引的 meta 最多 65536 位元組，裝整個 payload 與來源位置（D194 後不含上游清單）


def select(records: list[Record], part: dict) -> list[Record]:
    """與 publish_parts 的選法相同：composer 的現行紀錄、屬於該型別、payload.part 等於 label（沒有 label 時不帶 part）。"""
    return [r for r in records if r.get("state", "active") == "active" and r["version"]["producer"]["plugin"] == part["composer"]
            and r["type"] in TYPES.get(part["type"], ()) and r["payload"].get("part") == part.get("label")]


def _cell(v) -> str:
    return okf.text(v) if v not in (None, "") else " "


def _table(head: list[str], rows: list[list[str]]) -> str:
    """rows 的儲存格已經是 Markdown（資料值先經 _cell 跳脫，註腳不跳脫）。"""
    return ("| " + " | ".join(map(_cell, head)) + " |\n|" + "---|" * len(head) + "\n" + "\n".join("| " + " | ".join(row) + " |" for row in rows))


def _cj(v) -> str:
    """CSV 的儲存格：字串原樣，其他寫成 JSON（鍵排序）。"""
    return "" if v is None else v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, sort_keys=True)


def _hash(ident) -> str:
    return hashlib.sha1(json.dumps(ident, ensure_ascii=False).encode()).hexdigest()


def keyorder(keys) -> list[str]:
    """欄與 props 的順序：先比 UTF-8 長度再比位元組，與 PostgreSQL jsonb 存放鍵的順序相同 [D193]。"""
    return sorted(keys, key=lambda k: (len(k.encode()), k.encode()))


def lineage(support: list[Record]) -> int:
    """一筆輸出的依據數的估計：自己、support、support 各自的 support、來源。平台實際沿 support 一路追到來源，可能更多。"""
    ids = {r["id"] for r in support} | {s["id"] for r in support for s in r.get("lineage", {}).get("support", [])}
    return 1 + len(ids | {loc["source"] for r in support for loc in r.get("lineage", {}).get("locators", [])})


def _candidate(part: str, dirs: list[str], stem: str, ext: str) -> str:
    """一頁的候選路徑：每段經 okf.safe。總長超過 PATH_MAX 時改放 `<部件>/_long/<雜湊>_<檔名前段><副檔名>`。"""
    name = okf.safe(stem) + okf.clip(re.sub(r"[^\w.-]", "_", ext), 16)
    path = "/".join([part, *map(okf.safe, dirs), name])
    if len(path.encode()) <= PATH_MAX:
        return path
    return f"{part}/_long/{_hash([part, *dirs, stem, ext])[:12]}_{okf.clip(okf.safe(stem), 60)}{okf.clip(ext, 16)}"


def allocate(cands: dict[tuple, str]) -> dict[tuple, str]:
    """{身分: 候選路徑} → {身分: 路徑}。結果只由這組身分決定，與輸入順序無關 [D193]：

    1. 只差大小寫的目錄併成一個，用排序最前的寫法。
    2. 保留檔名改名（okf.unreserve）。
    3. 路徑不分大小寫相同、或與目錄同名時，身分排序最前的保留原名，其他在檔名後加 `_<身分的雜湊前 8 碼>`。
    """
    spell = {}

    def fix(path):
        out = []
        for s in path.split("/")[:-1]:
            d = "/".join(out + [s])
            out.append(spell.setdefault(d.casefold(), d).rsplit("/", 1)[-1])
        return "/".join(out + [path.rsplit("/", 1)[-1]])

    fixed = {ident: okf.unreserve(fix(p)) for ident, p in sorted(cands.items(), key=lambda kv: (kv[1], kv[0]))}
    dirs = {p[:i].casefold() for p in fixed.values() for i, c in enumerate(p) if c == "/"}
    taken, out = set(), {}
    for ident, path in sorted(fixed.items(), key=lambda kv: (kv[1].casefold(), kv[1], kv[0])):
        p, n = path, 8
        while p.casefold() in taken or p.casefold() in dirs:
            stem, ext = posixpath.splitext(path)
            p, n = f"{stem}_{_hash(ident)[:n]}{'' if n <= 40 else n}{ext}", n + 8
        taken.add(p.casefold())
        out[ident] = p
    return out


def _md_kind(r: Record) -> tuple[str, dict | None]:
    """files 部件的一筆：("copy", 欄位) 已是概念頁、("page", None) 要包成概念頁、("asset", None) 附件。"""
    p = r["payload"]
    if not (p["path"].endswith(".md") and "text" in p):
        return "asset", None
    try:
        block, _ = okf.split(p["text"])
        head = okf.parse(block) if block is not None else None
    except ValueError:
        return "page", None  # frontmatter 壞掉：包起來，原文當內文
    return ("copy", head) if head and isinstance(head.get("type"), str) and head["type"].strip() else ("page", None)


def _heading(text: str) -> str | None:
    return next((ln[2:].strip() for ln in text.splitlines() if ln.startswith("# ")), None)


def convert(records: list[Record], conv: dict) -> dict:
    """一筆 conversions → {files: [{path, media_type, text|asset, support, primary}], pages: {路徑: 概念頁},
    edges: [(從, 到, 種類, support)], skipped: {紀錄 id: 原因}, notes: [說明], used, merged, passages}。

    純函式：不讀儲存服務。support 是來源紀錄的清單。輸出只由輸入紀錄的集合決定，與順序無關 [D193]。
    """
    parts = {p["name"]: p for p in conv["sources"]}
    chosen = {n: sorted(select(records, p), key=lambda r: r["id"]) for n, p in parts.items()}
    order = conv.get("title") or TITLE
    skipped, notes = {}, [f"{n}：不認得的部件型別 {p['type']}" for n, p in parts.items() if p["type"] not in TYPES]
    refd = {(x["part"], x["key"]) for rs in chosen.values() for r in rs for x in r["payload"].get("refs", [])}
    cands, graphs, tables, kinds = {}, {}, {}, {}

    # 1. 依結構決定每一頁的候選路徑
    for name, p in parts.items():
        rs = chosen[name]
        if p["type"] == "graph":
            nodes, out, into = {}, {}, {}
            for r in rs:
                if r["type"] == "core/graph.node@0":
                    nodes.setdefault(r["payload"]["key"], []).append(r)
            for r in rs:
                if r["type"] == "core/graph.edge@0":
                    a, b = r["payload"]["from"], r["payload"]["to"]
                    if a not in nodes:  # 平台的寫入規則不允許，但不丟例外
                        skipped[r["id"]] = f"{name}：邊的起點 {a} 不是這個部件的點"
                        continue
                    out.setdefault(a, []).append(r)
                    into.setdefault(b, []).append(r)
            # 葉子 [D182]：只有一筆紀錄、沒有往外的邊、只有一條邊指向它、沒有任何來源部件的參照指向它
            leaf = {k: into[k][0]["payload"]["from"] for k, recs in nodes.items()
                    if len(recs) == 1 and not out.get(k) and len(into.get(k, [])) == 1 and (name, k) not in refd}
            for k, recs in nodes.items():
                if k not in leaf:
                    cands["graph", name, k] = _candidate(name, [recs[0]["payload"]["kind"]], k, ".md")
            graphs[name] = (nodes, out, leaf)
        elif p["type"] == "rdb":
            for r in rs:
                tables.setdefault((name, r["payload"]["table"]), []).append(r)
            for (n, t) in tables:
                if n == name:
                    cands["rdb", name, t] = _candidate(name, [], t, ".md")
        elif p["type"] == "files":
            for r in rs:
                path = r["payload"]["path"]
                kinds[name, path] = (*_md_kind(r), r)
                *dirs, base = path.split("/")
                stem, ext = posixpath.splitext(base)
                if kinds[name, path][0] == "asset" and ext == ".md":
                    ext = ".md.bin"  # 二進位的 .md 不能當概念頁
                cands["files", name, path] = _candidate(name, dirs, stem, ext)

    # 2. 段落的去處 [D192]：只看結構
    def mergeable(t):
        tp = parts.get(t[0], {}).get("type")
        if tp == "graph":
            nodes, _, leaf = graphs[t[0]]
            return t[1] in nodes and t[1] not in leaf
        return tp == "files" and kinds.get(t, ("",))[0] == "page"

    merged_into, keyed, grouped = {}, {}, {}
    for name, p in parts.items():
        if p["type"] != "retrieval":
            continue
        for r in chosen[name]:
            targets = sorted({(x["part"], x["key"]) for x in r["payload"].get("refs", [])})
            if len(targets) == 1 and mergeable(targets[0]):
                merged_into.setdefault(targets[0], []).append((name, r))
            elif "key" in r["payload"]:
                keyed.setdefault((name, r["payload"]["key"]), []).append(r)
                cands["passage", name, r["payload"]["key"]] = _candidate(name, [], r["payload"]["key"], ".md")
            else:
                locs = sorted((loc["source"], loc["page"]) for loc in r["lineage"].get("locators", []))
                src = locs[0][0] if locs else ""
                grouped.setdefault((name, src), []).append(r)
                cands["source", name, src] = _candidate(name, ["_sources"], src or "_none", ".md")

    paths = allocate(cands)
    where = {}
    for name, (nodes, _, leaf) in graphs.items():
        where.update({(name, k): paths["graph", name, k] for k in nodes if k not in leaf})
        where.update({(name, k): paths["graph", name, parent] for k, parent in leaf.items()})
    for (name, t), rows in sorted(tables.items()):
        for r in rows:
            if "key" in r["payload"]:
                where.setdefault((name, r["payload"]["key"]), paths["rdb", name, t])
    where.update({(n, path): paths["files", n, path] for (n, path) in kinds})
    where.update({k: paths["passage", *k] for k in keyed})
    target_path = {t: where[t] for t in merged_into}
    for t, ps in merged_into.items():
        for name, r in ps:
            if "key" in r["payload"]:
                where.setdefault((name, r["payload"]["key"]), target_path[t])

    # 來源文件頁：files 部件中檔名（去掉副檔名）等於來源 id 的 .md。sources[].resource 指到它，沒有時用 kmp:source/<id> [D186]
    docs = {}
    for (n, path), (k, *_) in sorted(kinds.items()):
        if k != "asset":
            docs.setdefault(posixpath.splitext(posixpath.basename(path))[0], where[n, path])
    resource = lambda src: "/" + quote(docs[src]) if src in docs else f"kmp:source/{src}"
    locs = lambda recs: [loc for r in recs for loc in r["lineage"].get("locators", [])]
    files, pages, links = [], {}, []
    stats = {"merged": 0, "own": 0, "grouped": 0, "leaves": 0}

    def cites(on: bool):
        """頁上的出處註腳。含原文的文件頁不用註腳（on=False），免得與原文的註腳標籤相撞 [D188]。"""
        cite = (lambda recs: okf.cite(okf.sources(locs(recs), resource))) if on else (lambda recs: "")
        return cite, lambda recs: f"\n\n出處：{c}" if (c := cite(recs)) else ""

    def listing(path: str, what: str, head: list[str], entries: list[tuple]) -> tuple[list, list, str]:
        """entries：[(Markdown, CSV 的一列, 紀錄)]，已排序。回傳（內文列出的 Markdown、它們的紀錄、附件連結的一行）。
        超過 BODY_MAX 筆時，完整清單寫進附件 <頁>.<what>.<n>.csv，每檔 CSV_MAX 列；附件的 support 是它裝的紀錄 [D191]。"""
        shown = entries[:BODY_MAX]
        if len(entries) <= BODY_MAX:
            return [e[0] for e in shown], [r for e in shown for r in e[2]], ""
        names = []
        for i in range(0, len(entries), CSV_MAX):
            chunk, name = entries[i:i + CSV_MAX], f"{path[:-3]}.{what}.{i // CSV_MAX + 1}.csv"
            buf = io.StringIO()
            w = csv.writer(buf, lineterminator="\n")
            w.writerow(head)
            w.writerows([_cj(c) for c in e[1]] for e in chunk)
            recs = [r for e in chunk for r in e[2]]
            files.append({"path": name, "media_type": "text/csv", "text": buf.getvalue(), "support": recs, "primary": recs[0]})
            names.append(f"[{okf.text(posixpath.basename(name))}]({okf.href(path, name)})")
        return [e[0] for e in shown], [r for e in shown for r in e[2]], \
            f"\n\n這個清單共 {len(entries)} 筆，這裡列出前 {BODY_MAX} 筆。完整清單：" + "、".join(names)

    def refs(path: str, recs: list[Record]) -> str:
        """recs 的 refs → 每個目標部件一節，連結文字是目標的鍵 [D185]。"""
        targets = {}
        for r in recs:
            for x in r["payload"].get("refs", []):
                targets.setdefault((x["part"], x["key"]), {})[r["id"]] = r
        entries = []
        for (part, key), rs in sorted(targets.items()):
            t = where.get((part, key))
            if t == path:
                continue
            if t:
                md = f"- [{okf.text(key)}]({okf.href(path, t)})"
                links.extend((path, t, "links_to", r) for r in rs.values())
            else:
                md = f"- {okf.text(key)}（{'這個部件沒有這個鍵' if part in parts else '不在這份 OKF 的來源部件'}）"
            entries.append(((part, md), [part, key, t or ""], list(rs.values())))
        shown, _, more = listing(path, "refs", ["部件", "鍵", "路徑"], entries)
        sections = {}
        for part, md in shown:
            sections.setdefault(part, []).append(md)
        return "".join(f"\n\n## {okf.text(part)}\n\n" + "\n".join(ls) for part, ls in sections.items()) + more

    def passage_title(r: Record, fallback: str) -> str:
        return _heading(r["payload"]["text"]) or r["payload"].get("key") or fallback

    def passages(path: str, items: list[tuple[str, Record]], level: str, origin) -> tuple[str, list]:
        """段落 → 每段一節：標題、圍欄裡的原文、出處。"""
        entries = []
        for name, r in items:
            loc = min(r["lineage"].get("locators", []), key=lambda x: (x["source"], x["page"]), default=None)
            t = passage_title(r, f"{loc['source']}，{okf.place(loc)}" if loc else "段落")
            md = f"{level} {okf.text(t)}\n\n{okf.fence(r['payload']['text'])}" + origin([r])
            entries.append((md, [name, r["payload"].get("key"), t, r["payload"]["text"], r["payload"].get("refs", [])], [r]))
        shown, recs, more = listing(path, "passages", ["部件", "鍵", "標題", "文字", "參照"], entries)
        return "".join(f"\n\n{md}" for md in shown) + more, recs

    def page(path: str, fields: dict, body: str, support: list[Record], part: str, *, source: str | None = None):
        """寫出一頁。source 是原樣帶入的原文：放在 SOURCE 之後、頁的最後，頁上不用註腳 [D188]。"""
        support = sorted({r["id"]: r for r in support}.values(), key=lambda r: r["id"])
        entries = okf.sources(locs(support), resource)
        fields = {"type": fields.pop("type"), "title": fields.pop("title")} | ({"sources": entries} if entries else {}) \
            | {"generated": {"by": BY}} | fields | {"x-kmp-part": part}
        if source is None:
            text = okf.frontmatter(fields) + body.strip() + ("\n\n" + okf.footnotes(entries) if entries else "") + "\n"
        else:
            text = okf.frontmatter(fields) + (body.strip() + "\n\n" if body.strip() else "") + okf.SOURCE + "\n" + source
        files.append({"path": path, "media_type": "text/markdown", "text": text, "support": support, "primary": support[0]})
        pages[path] = {"type": fields["type"], "title": fields["title"], "part": part, "sources": len(entries), "support": support,
                       "body": (body.strip() + ("\n\n" + source if source is not None else "")).strip()}

    def props(p: dict) -> str:
        p = p or {}
        return _table(["欄位", "值"], [[_cell(k), _cell(p[k])] for k in keyorder(p)]) if p else ""

    def title(q: dict) -> str:
        return next((str(q["props"][f]) for f in order if isinstance(q.get("props"), dict) and q["props"].get(f) not in (None, "")), q["key"])

    # 3. 逐頁寫出（依路徑排序）
    for ident in sorted(paths, key=lambda i: paths[i]):
        kind, name, item = ident
        path = paths[ident]
        cite, origin = cites(not (kind == "files"))
        extra_passages = merged_into.get((name, item), []) if kind in ("graph", "files") else []
        if kind == "graph":
            nodes, out, leaf = graphs[name]
            recs = nodes[item]
            p = recs[0]["payload"]
            if len(recs) == 1:
                head, inner = props(p.get("props")) + origin(recs), list(recs)
            else:  # 同一個鍵有多筆紀錄：每筆一節
                entries = [(f"## 紀錄 {i + 1}（{okf.text(r['payload']['kind'])}）\n\n{props(r['payload'].get('props'))}{origin([r])}",
                            [r["payload"]["kind"], r["payload"].get("props", {}), r["payload"].get("refs", [])], [r])
                           for i, r in enumerate(recs)]
                shown, inner, more = listing(path, "records", ["kind", "props", "refs"], entries)
                head = "\n\n".join(shown) + more
            support, rel, merged, entries = list(inner), [], [], []
            for e in sorted(out.get(item, []), key=lambda e: (e["payload"]["kind"], e["payload"]["to"], e["id"])):
                to, ek = e["payload"]["to"], e["payload"]["kind"]
                if leaf.get(to) == item:  # 葉子併進這一頁：抄寫它的內容，所以它列進 support [D185]
                    q = nodes[to][0]
                    md = f"### {okf.text(title(q['payload']))}（{okf.text(q['payload']['kind'])}）\n\n" + props(q["payload"].get("props")) \
                        + origin([q, e])
                    entries.append(((ek, md, to, True), [ek, to, "", q["payload"]], [e, q]))
                elif (name, to) in where:
                    md = f"- [{okf.text(to)}]({okf.href(path, where[name, to])}){cite([e])}"
                    entries.append(((ek, md, to, False), [ek, to, where[name, to], ""], [e]))
                else:
                    entries.append(((ek, f"- {okf.text(to)}（沒有這個點）{cite([e])}", to, False), [ek, to, "", ""], [e]))
            shown, shown_recs, more = listing(path, "links", ["種類", "到", "路徑", "併入的點"], entries)
            sections = {}
            for ek, md, to, is_leaf in shown:
                sections.setdefault(ek, {})[md] = None  # 重複的邊只列一行
                rel.append({"kind": ek, "to": to})
                if is_leaf and to not in merged:
                    merged.append(to)
            for e in shown_recs:
                if e["type"] == "core/graph.edge@0" and (name, e["payload"]["to"]) in where and leaf.get(e["payload"]["to"]) != item:
                    links.append((path, where[name, e["payload"]["to"]], e["payload"]["kind"], e))
            support += shown_recs
            inner += [q for q in shown_recs if q["type"] == "core/graph.node@0"]
            stats["leaves"] += len(merged)
            text_p, recs_p = passages(path, extra_passages, "###", origin)
            body = (f"# {okf.text(title(p))}\n\n{head}" + "".join(f"\n\n## {okf.text(ek)}\n\n" + "\n".join(f"\n{m}\n" if m[0] == "#" else m for m in ls).strip()
                                for ek, ls in sections.items())
                    + more + refs(path, inner) + (f"\n\n## 段落{text_p}" if recs_p else ""))
            stats["merged"] += len(recs_p)
            extra = {"x-kmp-key": item} | ({"x-kmp-relations": rel} if rel else {}) | ({"x-kmp-merged": merged} if merged else {})
            page(path, {"type": p["kind"], "title": title(p)} | extra, body, support + recs_p, name)
        elif kind == "rdb":
            rows = sorted(tables[name, item], key=lambda r: (r["payload"].get("key", ""), r["id"]))
            cols = keyorder({c for r in rows for c in r["payload"]["values"]})
            labels = {c: lb for r in rows for c, lb in r["payload"].get("labels", {}).items()}
            entries = [([_cell(r["payload"].get("key")), *(_cell(r["payload"]["values"].get(c)) for c in cols), cite([r]) or " "],
                        [r["payload"].get("key"), *(r["payload"]["values"].get(c) for c in cols), r["payload"].get("refs", [])], [r])
                       for r in rows]
            shown, shown_recs, more = listing(path, "rows", ["鍵", *cols, "參照"], entries)
            cols_line = ("欄位：" + "、".join(okf.text(c) + (f"（{okf.text(labels[c])}）" if c in labels else "") for c in cols) + "\n\n") if more else ""
            body = f"# {okf.text(item)}\n\n{cols_line}" + _table(["鍵", *(labels.get(c, c) for c in cols), "出處"], shown) + more \
                + refs(path, shown_recs)
            page(path, {"type": "table", "title": item, "x-kmp-key": item}, body, shown_recs, name)
        elif kind == "files":
            how, _, r = kinds[name, item]
            p = r["payload"]
            if how == "asset":  # 附件：原樣帶入
                files.append({"path": path, "media_type": p["media_type"], "support": [r], "primary": r}
                             | {k: p[k] for k in ("text", "asset") if k in p})
                continue
            if how == "copy":  # 已經是 OKF 概念頁：原樣帶入，frontmatter 加一行註解 COPIED，okf.check 才知道內容來自來源
                block, rest = okf.split(p["text"])
                head = okf.parse(block)
                links.extend((path, where[x["part"], x["key"]], "links_to", r) for x in p.get("refs", []) if (x["part"], x["key"]) in where)
                files.append({"path": path, "media_type": p["media_type"], "text": f"---\n{block}{okf.COPIED}\n---\n{rest}",
                              "support": [r], "primary": r})
                pages[path] = {"type": head["type"], "title": str(head.get("title") or posixpath.basename(path)[:-3]), "part": name,
                               "sources": 0, "support": [r], "body": p["text"]}
                continue
            # ponytail: 有 frontmatter 但沒有 type 的 .md，舊的 frontmatter 留在原文裡；遇到時再決定要不要拆掉
            text_p, recs_p = passages(path, extra_passages, "###", origin)
            stats["merged"] += len(recs_p)
            t = _heading(p["text"]) or posixpath.basename(item).rsplit(".", 1)[0]
            page(path, {"type": "document", "title": t, "x-kmp-key": item},
                 refs(path, [r]) + (f"\n\n## 段落{text_p}" if recs_p else ""), [r, *recs_p], name, source=p["text"])
        elif kind == "passage":
            recs = keyed[name, item]
            items = [(name, r) for r in recs]
            text_p, recs_p = passages(path, items, "##", origin)
            stats["own"] += len(recs)
            page(path, {"type": "passage", "title": passage_title(recs[0], item), "x-kmp-key": item},
                 f"# {okf.text(passage_title(recs[0], item))}" + text_p + refs(path, recs_p), recs_p, name)
        else:  # source：沒有鍵的段落，依來源分組，依頁碼排序
            recs = sorted(grouped[name, item], key=lambda r: (min((x["page"] for x in r["lineage"].get("locators", [])
                                                                   if x["source"] == item), default=0), r["id"]))
            t = f"{item} 的段落" if item else "沒有來源位置的段落"
            src = f"\n\n來源文件：[{okf.text(item)}]({okf.href(path, docs[item])})" if item in docs else ""
            text_p, recs_p = passages(path, [(name, r) for r in recs], "##", origin)
            stats["grouped"] += 1
            page(path, {"type": "passage", "title": t, "x-kmp-key": item}, f"# {okf.text(t)}{src}" + text_p + refs(path, recs_p), recs_p, name)

    # 4. 各層 index.md [D190]：列出的標題抄自頁的紀錄，所以 support 是列出的每一頁的主要紀錄
    files.sort(key=lambda f: f["path"])
    here, subs, count, first = {}, {}, {}, {}
    for f in files:
        d = posixpath.dirname(f["path"])
        here.setdefault(d, []).append(f)
        a = d
        while True:
            count[a] = count.get(a, 0) + (f["path"] in pages)
            first.setdefault(a, f)
            if a:
                subs.setdefault(posixpath.dirname(a), set()).add(posixpath.basename(a))
            if not a:
                break
            a = posixpath.dirname(a)
    for d in sorted(k for k in first if k):
        fs, ss = here.get(d, []), sorted(subs.get(d, ()))
        items = [((pages[f["path"]]["title"] if f["path"] in pages else posixpath.basename(f["path"])), posixpath.basename(f["path"]),
                  pages[f["path"]]["type"] if f["path"] in pages else f["media_type"], f["primary"]) for f in fs]
        items += [(f"{s}/", f"{s}/index.md", f"{count[f'{d}/{s}']} 頁", first[f"{d}/{s}"]["primary"]) for s in ss]
        if len(items) > INDEX_MAX:  # 條目太多：只列子目錄；取用方用 MCP 的 list 取得完整目錄
            listed = items[len(fs):] if len(ss) <= INDEX_MAX else []
            items = listed + [(f"本目錄的 {len(fs)} 個檔與 {len(ss)} 個子目錄", "./",
                               f"條目超過 {INDEX_MAX} 個，這裡不逐一列出。用 MCP 的 list 取得完整目錄", first[d]["primary"])]
        support = list({i[3]["id"]: i[3] for i in items}.values())
        files.append({"path": f"{d}/index.md", "media_type": "text/markdown", "support": support, "primary": support[0],
                      "text": okf.index([(posixpath.basename(d), [i[:3] for i in items])])})
    if files:
        top = sorted(subs.get("", ()))
        fields = {"okf_version": okf.OKF_VERSION, "title": conv["label"], "generated": {"by": BY}} | ({"x-kmp-skipped": notes} if notes else {})
        items = [(f"{d}/", f"{d}/index.md", f"{parts[d]['type']}，{count[d]} 頁") for d in top]
        support = list({first[d]["primary"]["id"]: first[d]["primary"] for d in top}.values())
        files.append({"path": "index.md", "media_type": "text/markdown", "text": okf.index([("部件", items)], fields),
                      "support": support, "primary": support[0]})
    files.sort(key=lambda f: f["path"])

    # 5. 頁之間的連結 → links 部件的邊（同一對頁、同一種類只留一條）
    edges = {}
    for src, dst, kind, r in links:
        if src in pages and dst in pages and src != dst:
            edges.setdefault((src, dst, kind), {})[r["id"]] = r
    used = {r["id"] for f in files for r in f["support"]}
    for name, rs in chosen.items():  # 交代：每一筆選到的紀錄不是放進某一檔，就是列在 skipped
        for r in rs:
            if r["id"] not in used and r["id"] not in skipped:
                skipped[r["id"]] = f"{name}：沒有放進任何一檔（轉換規則的缺漏）"
    return {"files": files, "pages": dict(sorted(pages.items())),
            "edges": [(a, b, k, sorted(rs.values(), key=lambda r: r["id"])) for (a, b, k), rs in sorted(edges.items())],
            "skipped": skipped, "notes": notes, "used": used, "merged": stats["leaves"], "passages": stats}


def bundle(res: dict) -> dict[str, str | None]:
    """給 okf.check 的形狀：路徑 → 文字（附件是 None）。"""
    return {f["path"]: f.get("text") for f in res["files"]}


def _clip_text(s: str) -> str:
    """search 部件的段落文字：JSON 編碼後最多 SEARCH_MAX 位元組。平台把整個 payload 與來源位置存進檢索索引的 meta（上限 65536 位元組）。"""
    # ponytail: 一頁一段，長頁只索引前段。其餘約 49,000 位元組留給來源位置（每個約 50 位元組，約 900 個不同的頁）；
    # 超過時平台在發佈前回報哪一筆 meta 太大 [D194]。2c 改成帶入來源的段落（一頁多段）
    n = SEARCH_MAX
    while len(json.dumps(s := okf.clip(s, n), ensure_ascii=False).encode()) > SEARCH_MAX:
        n //= 2  # 控制字元編碼後最多 6 倍，幾次就收斂
    return s


def drafts(res: dict, label: str) -> list[Draft]:
    """一份轉換結果 → 四個部件的紀錄。每筆的 part 是 label，發佈時四個部件都以它為 label。順序固定：依路徑。"""
    sup = lambda recs: [{"id": r["id"], "rev": r["version"]["rev"]} for r in sorted({r["id"]: r for r in recs}.values(), key=lambda r: r["id"])]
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
        body = p["body"].replace(okf.SOURCE + "\n", "")
        out.append(Draft("core/chunk@0", {"part": label, "key": cid(path), "text": _clip_text(f"{p['title']}（{p['type']}）\n{body}"),
                                          "refs": file}, s))
        out.append(Draft("core/row@0", {"table": "concepts", "key": cid(path), "refs": file, "part": label, "values": {
            "id": cid(path), "path": path, "type": p["type"], "title": p["title"], "source_part": p["part"], "sources": p["sources"],
            "links": nlinks.get(path, 0)}, "labels": {"source_part": "來源部件", "sources": "出處數", "links": "連到的頁數"}}, s))
    return out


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
