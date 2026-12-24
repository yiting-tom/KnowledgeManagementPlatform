"""Extract 純文字（design 4.2、4.3、6）：txt 與 md 轉成共用層的 node，不呼叫 model。

- 開檔前以 kmp.safety 檢查大小、其他格式的簽章、編碼。判斷不出時以固定代碼拒收，訊息不帶檔案內容。
- 行號：先把 \\r\\n、\\r 轉成 \\n，再以 \\n 切行。不用 splitlines()，它還會在 \\x85、\\u2028 等字切行。
- md 以 markdown-it-py（commonmark 加 table、strikethrough）解析。解析前取出 front matter 與註腳定義，並保護數學式的原文。
  圖片與連結都不連線、不讀檔。data: URI 的 PNG、JPEG、WebP 在 10 MB 以內時輸出成 picture。
- 頁的大小以估計 token 計算（中日韓字數加上其他字元數除以 2）。md 只在層級小於等於 split_level 的標題切頁，
  同一個父標題下相鄰的小段合併到 page_target，超過 page_max 的段平均切開。txt 只在 \\f 強制切頁。頁不重疊。
- 頁的 page 是頁首在正規化後文字中的字元位移，locator 的 kind 是 document，anchor 是「line:起-迄 §標題路徑」。
  改 page_target 時，起點不變的頁保留同一個 page。
"""
import base64
import bisect
import itertools
import math
import re
import unicodedata
from html.parser import HTMLParser

from markdown_it import MarkdownIt

from kmp import safety, tables
from kmp.plugin import Check, Draft, StageResult

CJK = re.compile(r"[\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff\uff00-\uffef]")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0e-\x1f]")  # C0 控制字元，保留 Tab、換行、\f
# 切點依序：空行、換行、句末、逗號類標點或空白。小數點不是句末，「1,234」的逗號與「7 mTorr」的空白不是切點
CUTS = [re.compile(r"\n[ \t]*\n"), re.compile(r"\n"), re.compile(r"[。！？]|[.!?](?=\s)"),
        re.compile(r"[，、；：]|(?<!\d)[,;:](?!\d)|(?<![\d\s])\s+(?=\S)")]
UNIT = re.compile(r"\d[\d.,]*(?:\s?(?:%|‰|°[CF]?|[A-Za-zµΩ]+(?:/[A-Za-z]+)?))?")  # 數字與它的單位：硬切時不切在中間
JOINERS = "\u200d\ufe0e\ufe0f"  # 零寬連接字與異體字選擇符：不切在它們之前
LOG = re.compile(r"^\s*\[?(\d{4}[-/.]\d{1,2}[-/.]\d{1,2}[ T]\d{1,2}:\d{2}|[A-Z][a-z]{2} [ \d]\d \d{2}:\d{2}:\d{2})")
MATH = re.compile(r"\$\$.+?\$\$|\\\[.+?\\\]|\\\(.+?\\\)|(?<![\\$])\$(?=\S)[^$\n]+?(?<=\S)\$(?!\d)", re.S)
HOLD = re.compile("\ue000(\\d+)\ue001")  # 數學式的佔位字
FOOTNOTE = re.compile(r"^\[\^[^\]]+\]:")
DATA_MAX = 10 * safety.MB  # data: 圖片的上限（design 10.4）
MEDIA = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp"}


def est(s: str) -> float:
    """估計 token：中日韓字數加上其他字元數除以 2。"""
    n = len(CJK.findall(s))
    return n + (len(s) - n) / 2


def pieces(s: str, limit: float) -> tuple[list[str], bool]:
    """把 s 切成估計 token 不超過 limit 的段：依序在空行、換行、句末切，都沒有時硬切。回傳（段, 是否硬切）。段相接就是 s。"""
    acc = list(itertools.accumulate((1 if CJK.match(c) else 0.5 for c in s), initial=0))
    if acc[-1] <= limit:
        return [s], False
    cuts = [[m.end() for m in p.finditer(s)] for p in CUTS]
    bounds, i, hard = [0], 0, False
    while acc[-1] - acc[i] > limit:
        end = bisect.bisect_right(acc, acc[i] + limit) - 1  # 從 i 起不超過 limit 的最遠位置
        for cs in cuts:  # 這一種切點中在 (i, end] 的最後一個
            j = bisect.bisect_right(cs, end) - 1
            if j >= 0 and cs[j] > i:
                cut = cs[j]
                break
        else:
            cut, hard = _hard(s, i, max(end, i + 1)), True
        bounds.append(cut)
        i = cut
    return [s[a:b] for a, b in zip(bounds, bounds[1:] + [len(s)])], hard


def _hard(s: str, i: int, end: int) -> int:
    """硬切的位置：往前移到不在數字與單位中間、也不在組合字元之前的地方。都不行時照原位置切。"""
    for m in UNIT.finditer(s, max(i, end - 64), min(len(s), end + 64)):
        if m.start() < end < m.end() and m.start() > i:
            end = m.start()
    while end - 1 > i and end < len(s) and (unicodedata.combining(s[end]) or s[end] in JOINERS):
        end -= 1
    return end


class Notes:
    """同一個代碼的 check 只留一筆：數量與前幾個行號。"""

    def __init__(self):
        self.seen = {}

    def add(self, code: str, line: int, level: str = "info", n: int = 1):
        level0, count, lines = self.seen.get(code, (level, 0, []))
        self.seen[code] = (level0, count + n, lines + [line] if len(lines) < 5 else lines)

    def checks(self, target: str) -> list[Check]:
        return [Check(level, code, target, f"{n} 處，第 {'、'.join(map(str, lines))} 行起" + ("等" if n > len(lines) else ""))
                for code, (level, n, lines) in self.seen.items()]


def node(type_: str, payload: dict, a: int, b: int, **extra) -> dict:
    """一筆待輸出的 node：payload、行的範圍、估計 token。"""
    text = payload.get("text", "")
    return {"type": type_, "payload": {"origin": "native", "visibility": "visible"} | payload, "a": a, "b": b, "size": est(text)} | extra


def texts(text: str, a: int, limit: float, notes: Notes, exact: bool = False, **payload) -> list[dict]:
    """一段文字 → 數筆 text node，每筆不超過 limit。行首空白保留。

    每筆記下起點的行（a）與行內的欄（col，從 0 起算）。exact：text 的每一行就是原檔的一整行（txt），欄是精確的。
    md 的文字經過 render，欄只是近似值，只用來排出不重複的 page。"""
    out, parts = [], pieces(text, limit)
    if parts[1]:
        notes.add("paragraph_split", a)
    pos = 0
    for part in parts[0]:
        start = pos + len(part) - len(part.lstrip("\n"))
        line, pos = a + text.count("\n", 0, start), pos + len(part)
        if part.strip():
            body = part.strip("\n")
            out.append(node("core/node.text@0", payload | {"text": body}, line, line + body.count("\n"),
                            col=start - text.rfind("\n", 0, start) - 1, exact=exact))
    return out


def block(nodes: list[dict], path=(), *, head=False, cut=False, hard=False) -> dict:
    """一起裝頁的一組 node（段落、表、程式碼區塊）。超過一頁時才拆開。"""
    return {"nodes": nodes, "path": tuple(path), "head": head, "cut": cut, "hard": hard, "size": sum(n["size"] for n in nodes)}


def anchor(n: dict, path: str) -> str:
    """「line:起-迄 col:起-迄 §標題路徑」。col 只在 txt 的一筆從行中間開始時寫（行內的字元位置，從 1 起算）。"""
    col = n.get("col", 0)
    cols = f" col:{col + 1}-{col + len(n['payload']['text'].split(chr(10))[0])}" if n.get("exact") and col else ""
    return f"line:{n['a']}-{n['b']}{cols}" + (f" §{path}" if path else "")


def title(path) -> str:
    return " > ".join(t for _, t in path)


def comment(raw: str, a: int, b: int) -> dict:
    """HTML 註解：作者保留、不在畫面上的內容。"""
    return node("core/node.text@0", {"text": raw, "role": "comment", "visibility": "retained", "retained_as": "comment"}, a, b)


# ---- txt ----

def txt_blocks(text: str, cfg: dict, notes: Notes) -> list[dict]:
    """依空行切成區塊。\\f 是強制的頁界：在行首時新頁從這一行開始，否則從下一行開始。"""
    # ponytail: \f 的位置對齊到行界，行中的 \f 不把一行拆成兩頁（兩頁的 page 會是同一個行號）。
    out, cur, hard = [], [], False

    def flush():
        nonlocal cur, hard
        if cur:
            out.append(block(texts("\n".join(l for _, l in cur), cur[0][0], cfg["node_max"], notes, exact=True, role="body"), hard=hard))
            cur, hard = [], False
    for i, line in enumerate(text.split("\n"), 1):
        after = "\f" in line and line.split("\f", 1)[0].strip() != ""
        if "\f" in line and not after:
            flush()
            hard = True
        line = line.replace("\f", "")
        if line.strip():
            cur.append((i, line))
        else:
            flush()
        if after:
            flush()
            hard = True
    flush()
    filled = [l for l in text.split("\n") if l.strip()]
    if sum(bool(LOG.match(l)) for l in filled) * 2 > len(filled):
        notes.add("looks_like_log", 1)
    return out


# ---- md ----

class _Html(HTMLParser):
    """HTML 區塊的文字。<script>、<style> 丟掉。<img> 只留 alt，不讀取。"""

    def __init__(self, notes: Notes, line: int):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.notes, self.line = [], 0, notes, line

    def handle_starttag(self, tag, attrs):
        self.skip += tag in ("script", "style")
        if tag == "img":
            self.out.append(f"〔圖片：{dict(attrs).get('alt') or ''}〕")
            self.notes.add("image_reference_not_loaded", self.line)

    def handle_endtag(self, tag):
        self.skip -= tag in ("script", "style") and self.skip > 0

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def _data_image(src: str) -> tuple[bytes, str] | None:
    """data: URI 的影像：base64、10 MB 以內、檔頭是 PNG、JPEG、WebP。其他回傳 None。只用標準函式庫，不交給影像函式庫解析。"""
    head, _, data = src.partition(",")
    if ";base64" not in head.lower() or len(data) * 3 // 4 > DATA_MAX:
        return None
    try:
        raw = base64.b64decode(data)
    except ValueError:
        return None
    found = safety.sniff(raw)
    return (raw, MEDIA[found]) if found in MEDIA else None


def md_blocks(src: str, cfg: dict, notes: Notes, put) -> list[dict]:
    md = MarkdownIt("commonmark").enable(["table", "strikethrough"])
    safe_link, md.validateLink = md.validateLink, lambda url: True  # 全部解析成 token 再決定：圖片不讀取，連結只記安全的網址
    lines, extra, held = src.split("\n"), [], []
    # 1. front matter：原文輸出，不以 YAML 解析
    if lines[0].rstrip() == "---" and (end := next((j for j in range(1, len(lines)) if lines[j].rstrip() in ("---", "...")), 0)):
        if "\n".join(lines[1:end]).strip():
            extra.append(block([n | {"anchor": "front_matter"} for n in texts("\n".join(lines[1:end]), 2, cfg["node_max"], notes, role="body")]))
        lines[:end + 1] = [""] * (end + 1)

    # 2. 數學式的原文先換成佔位字，行數不變
    def hold(m):
        held.append(m[0])
        return f"\ue000{len(held) - 1}\ue001" + "\n" * m[0].count("\n")
    src = MATH.sub(hold, "\n".join(lines))
    keep = lambda s: HOLD.sub(lambda m: held[int(m[1])], s)
    # 3. 註腳定義先取出：markdown-it-py 把它當成連結參照，文字會消失。程式碼區塊內的不算
    lines = src.split("\n")
    code = {i for t in md.parse(src) if t.type in ("fence", "code_block") and t.map for i in range(*t.map)}
    for i, line in enumerate(lines):
        if i not in code and (m := FOOTNOTE.match(line)) and line[m.end():].strip():
            extra.append(block(texts(keep(line[m.end():].strip()), i + 1, cfg["node_max"], notes, role="footnote")))
            lines[i] = ""
    # ponytail: 註腳只取定義的那一行，縮排的續行當成一般段落。

    def inline(tok, line) -> tuple[str, list, list]:
        """inline token →（文字, spans, 另外的 node）。刪除線加「〔已刪除〕」，連結的網址寫進 spans。
        另外的 node 是 data: 圖片的 picture 與行內 HTML 註解。"""
        out, spans, pics, opened = "", [], [], []
        for c in tok.children or []:
            if c.type in ("text", "code_inline"):
                out += keep(c.content)
            elif c.type in ("softbreak", "hardbreak"):
                out += "\n"
            elif c.type in ("s_open", "s_close"):
                out += "〔已刪除〕"
            elif c.type == "link_open":
                opened.append((len(out), c.attrs.get("href", "")))
            elif c.type == "link_close" and opened:
                start, href = opened.pop()
                if safe_link(href) and len(out) > start:
                    spans.append({"start": start, "end": len(out), "marks": ["link"], "link": href})
                    if re.match(r"(?i)https?:", href):
                        notes.add("external_link", line)
            elif c.type == "image":
                alt = keep("".join(x.content for x in c.children or [] if x.type in ("text", "code_inline")))
                src_ = c.attrs.get("src", "")
                found = _data_image(src_) if src_.lower().startswith("data:") else None
                if found:
                    pics.append(node("core/node.picture@0", {"asset": put(*found), "media_type": found[1]} | ({"alt": alt} if alt else {}), line, line))
                else:
                    out += f"〔圖片：{alt}〕"
                    notes.add("image_reference_not_loaded", line)
            elif c.type == "html_inline" and c.content.startswith("<!--"):
                pics.append(comment(keep(c.content), line, line))
        return out, spans, pics

    blocks, path, depth, mark, toks, i = [], [], 0, "", md.parse("\n".join(lines)), 0
    while i < len(toks):
        t = toks[i]
        a, b = (t.map[0] + 1, t.map[1]) if t.map else (0, 0)
        if t.type in ("bullet_list_open", "ordered_list_open"):
            depth += 1
        elif t.type in ("bullet_list_close", "ordered_list_close"):
            depth -= 1
        elif t.type == "list_item_open":
            mark = f"{t.info}{t.markup} " if t.info else ""  # 有序清單的編號
        elif t.type == "heading_open":
            level, (text, _, _) = int(t.tag[1]), inline(toks[i + 1], a)
            if text.strip():
                path = [p for p in path if p[0] < level] + [(level, text.strip())]
                blocks.append(block([node("core/node.text@0", {"text": text.strip(), "role": "heading", "level": level}, a, b)], path,
                                    head=True, cut=level <= cfg["split_level"]))
        elif t.type == "paragraph_open":
            text, spans, pics = inline(toks[i + 1], a)
            role = {"role": "list_item", "level": depth} if depth else {"role": "body"}
            if depth and mark:
                text, spans, mark = mark + text, [s | {"start": s["start"] + len(mark), "end": s["end"] + len(mark)} for s in spans], ""
            got = texts(text, a, cfg["node_max"], notes, **role) if text.strip() else []
            # ponytail: 段落切成數筆時不帶 spans（連結的網址不在輸出）。要保留時把 spans 依每筆的起點平移後分配。
            if spans and len(got) == 1 and got[0]["payload"]["text"] == text:
                got[0]["payload"]["spans"] = spans
            if got or pics:
                blocks.append(block(got + pics, path))
        elif t.type in ("fence", "code_block"):
            body = keep(t.content).rstrip("\n")
            first = a + (t.type == "fence")
            if body.strip():
                blocks.append(block([node("core/node.text@0", {"text": body, "role": "body"}, first, first + body.count("\n"))], path))
        elif t.type == "html_block":
            raw = keep(t.content).strip()
            if raw.startswith("<!--"):
                blocks.append(block([comment(raw, a, b)], path))
            else:
                parser = _Html(notes, a)
                parser.feed(raw)
                parser.close()
                text = re.sub(r"\n\s*\n+", "\n", "".join(parser.out)).strip()
                if text:
                    blocks.append(block(texts(text, a, cfg["node_max"], notes, role="body"), path))
        elif t.type == "table_open":
            rows, head, first, more = [], 0, [], []
            while toks[i].type != "table_close":
                x = toks[i]
                if x.type == "tr_open":
                    rows.append([])
                    first.append(x.map[0] + 1)
                elif x.type == "inline":
                    text, _, got = inline(x, first[-1])
                    rows[-1].append(text.strip())
                    more += got
                elif x.type == "thead_close":
                    head = len(rows)
                i += 1
            blocks.append(block([node("core/node.table@0", tables.finish(len(rows), max(map(len, rows)), [
                {"row": r, "col": c, "text": v} for r, row in enumerate(rows) for c, v in enumerate(row)], head), a, b, rows=rows, lines=first),
                *more], path))
        i += 1
    # front matter 與註腳插回它們的行，標題路徑沿用前一個區塊
    out, ids = sorted(blocks + extra, key=lambda blk: blk["nodes"][0]["a"]), {id(blk) for blk in extra}
    for j, blk in enumerate(out):
        if id(blk) in ids:
            blk["path"] = out[j - 1]["path"] if j else ()
    return out


# ---- 切頁 ----

def fit(blk: dict, room: float, notes: Notes) -> list[dict]:
    """超過 room 的區塊拆成數個：表依列切並重複表頭，程式碼依空行、換行切，其他依 node 裝。單一表列超過時保留並記 info。"""
    if blk["size"] <= room:
        return [blk]
    nodes = []
    for n in blk["nodes"]:
        if n["size"] <= room:
            nodes.append(n)
        elif "rows" in n:
            rows, head, p = n["rows"], n["payload"]["header_rows"], n["payload"]
            cost = [est(line) + 0.5 for line in p["text"].split("\n")] if p["text"] else []
            group, used = [], 0.0
            for r, c in zip(range(head, len(rows)), cost):  # 可讀文字一列一行，每列都帶表頭的名稱
                if group and used + c > room:
                    nodes.append(_rows(n, group))
                    group, used = [], 0.0
                group.append(r)
                used += c
            nodes.append(_rows(n, group))
        else:
            nodes += texts(n["payload"]["text"], n["a"], room, notes, **{k: v for k, v in n["payload"].items() if k != "text"})
    out, cur, used = [], [], 0.0
    goal = sum(n["size"] for n in nodes) / math.ceil(sum(n["size"] for n in nodes) / room)
    for n in nodes:  # 平均分配，不留很小的尾段
        if cur and (used + n["size"] > room or used + n["size"] / 2 > goal):
            out.append(block(cur, blk["path"]))
            cur, used = [], 0.0
        cur.append(n)
        used += n["size"]
    out.append(block(cur, blk["path"]))
    out[0] |= {k: blk[k] for k in ("head", "cut", "hard")}
    return out


def _rows(n: dict, group: list[int]) -> dict:
    """表的一段：表頭加上 group 的列。"""
    rows, head = n["rows"], n["payload"]["header_rows"]
    keep = list(range(head)) + group
    cells = [{"row": r, "col": c, "text": v} for r, src in enumerate(keep) for c, v in enumerate(rows[src])]
    p = tables.finish(len(keep), n["payload"]["cols"], cells, head)
    return node("core/node.table@0", p, n["lines"][group[0]], n["lines"][group[-1]])


def paginate(blocks: list[dict], cfg: dict, notes: Notes) -> list[dict]:
    """區塊 → 頁：[{nodes, path, title}]。切段、大段平均切開、相鄰小段合併。"""
    cap, target = cfg["page_max"], cfg["page_target"]
    room = lambda path: max(cap - est(title(path)) - 3, cap / 2)  # 留給頁首的標題路徑與續頁的字樣
    sections = []
    for blk in blocks:
        joins = sections and not blk["hard"] and (not blk["cut"] or all(b["head"] for b in sections[-1]["blocks"]))
        if joins:
            sections[-1]["blocks"].append(blk)
            if blk["cut"]:  # 只有標題的段併入下一段，段的路徑改成下一段的
                sections[-1]["path"] = blk["path"]
        else:
            sections.append({"blocks": [blk], "path": blk["path"], "hard": blk["hard"]})
    chunks = []  # （區塊, 路徑, 第幾段, 是否硬切頁）
    for sec in sections:
        r = room(sec["path"])
        blks = [x for blk in sec["blocks"] for x in fit(blk, r, notes)]
        total = sum(x["size"] for x in blks)
        if total <= r:
            chunks.append((blks, sec["path"], 0, sec["hard"]))
            continue
        goal, parts, part, used = total / math.ceil(total / r), [], [], 0.0
        for x in blks:  # 平均切開：接近 goal 就換頁，不留很小的尾段，不在標題之後換頁
            if part and (used + x["size"] > r or (not part[-1]["head"] and used + x["size"] / 2 > goal)):
                k = len(part)
                while k and part[k - 1]["head"]:  # 結尾的標題帶到下一頁
                    k -= 1
                if k:
                    parts.append(part[:k])
                    part, used = part[k:], sum(y["size"] for y in part[k:])
            part.append(x)
            used += x["size"]
        chunks += [(p, sec["path"], k, sec["hard"] and k == 1) for k, p in enumerate(parts + [part], 1)]
    pages = []
    for blks, path, part, hard in chunks:
        size, last = sum(x["size"] for x in blks), pages[-1] if pages else None
        if last and not part and not last["part"] and not hard and last["paths"][-1][:-1] == path[:-1]:
            if last["size"] + size + est(heading(last["paths"] + [path], 0)) <= min(target, cap):
                last["blocks"] += blks
                last["size"] += size
                last["paths"].append(path)
                continue
        pages.append({"blocks": blks, "size": size, "paths": [path], "part": part})
    return [_page(p) for p in pages]


def _common(paths: list) -> tuple:
    return tuple(x[0] for x in itertools.takewhile(lambda xs: all(x == xs[0] for x in xs), zip(*paths)))


def heading(paths: list, part: int) -> str:
    """頁首的標題路徑：合併的頁是共同的父標題路徑，括號寫合併的範圍。續頁加「（續）」。
    範圍與續頁的字樣讓每頁的這一筆內容不同：內容相同的 node 依出現順序加序號，換頁時序號會變（下游的 id 跟著變）。"""
    common = _common(paths)
    head = title(common)
    if len(paths) > 1:
        first, last = paths[0][len(common):], paths[-1][len(common):]
        span = f"{first[0][1]} 至 {last[0][1]}" if first and last else ""
        return f"{head}（{span}）" if head and span else head or span
    return head + "（續）" if head and part > 1 else head


def _page(p: dict) -> dict:
    common = _common(p["paths"])
    return {"nodes": [n for blk in p["blocks"] for n in blk["nodes"]], "path": title(common), "title": heading(p["paths"], p["part"]),
            "where": {id(n): title(blk["path"]) for blk in p["blocks"] for n in blk["nodes"]}}


# ---- 執行 ----

def run(ctx, inputs, prev, cfg) -> StageResult:
    out, checks = [], []
    for src in (n for n in inputs if n["type"].startswith("core/source")):  # 框架只交給這裡 txt 與 md（manifest 的 formats）
        data, notes = ctx.blob.read(src["id"]), Notes()
        safety.check_size(data)
        text, _ = safety.decode_text(data, tuple(cfg["encodings"]))
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if (removed := len(CONTROL.findall(text))):
            text = CONTROL.sub("", text)
            notes.add("control_chars_removed", 1, n=removed)
        if not text.replace("\f", "").strip():
            safety.reject("empty_file", "檔案沒有可讀的文字。請確認檔案內容後重新上傳。")
        advice = "請分割檔案，或把 max_pages 調高。"
        md = src["payload"]["filename"].lower().endswith(".md")
        if not md and cfg["on_limit"] == "reject":  # 一定超過時先拒收，不切頁。空白不在任何頁上，所以不計入
            safety.over("too_many_pages", math.floor(est(re.sub(r"\s", "", text)) / cfg["page_max"]), cfg["max_pages"], "頁", advice, what="本檔至少")
        # ponytail: md 與 on_limit: truncate 先整份解析再數頁。100 MB 的檔可能用掉數 GB 記憶體，升級：依 max_pages × page_max 先截斷文字。
        blocks = md_blocks(text, cfg, notes, ctx.blob.put) if md else txt_blocks(text, cfg, notes)
        pages = paginate(blocks, cfg, notes)
        if message := safety.over("too_many_pages", len(pages), cfg["max_pages"], "頁", advice, cfg["on_limit"]):
            checks.append(Check("warning", "text_truncated", src["id"], message))
            pages = pages[:cfg["max_pages"]]
        # page 是頁首在正規化後文字（解碼、換行統一成 \n、移除 C0 控制字元與 \f）中的字元位移，從 1 起算。
        # 只用來排序與分組。給人看的位置寫在 label：同一頁的每筆 locator 都帶相同的 label
        lines = text.replace("\f", "").split("\n")
        starts = list(itertools.accumulate((len(l) + 1 for l in lines), initial=0))
        last, line_of_last, again = 0, 0, 0
        for p in pages:
            nodes, first = p["nodes"], p["nodes"][0]
            start, end, col = first["a"], max(n["b"] for n in p["nodes"]), first.get("col", 0)
            if col and not first.get("exact"):  # md 的欄是 render 之後的近似值：只用來排出不重複的 page，限制在這一行之內
                col = max(min(col, len(lines[start - 1]) - 1), 1)
            page = max(starts[start - 1] + col + 1, last + 1)
            again = (again + 1 if start == line_of_last else 1) if col else 0
            label = (f"第 {start} 行起" if not col else f"第 {start} 行第 {col + 1} 字起" if first.get("exact")
                     else f"第 {start} 行（續 {again}）")  # md 的欄不精確：不寫可能錯的數字
            last, line_of_last = page, start
            if p["title"] and not (nodes[0]["payload"].get("role") == "heading" and nodes[0]["payload"]["text"] == p["title"]):
                nodes = [node("core/node.text@0", {"origin": "program", "text": p["title"], "role": "heading"}, start, start)] + nodes
            if sum(n["size"] for n in nodes) > cfg["page_max"]:  # 不能切的單一表列
                notes.add("block_over_page_max", start)
            at = lambda **x: [{"id": src["id"], "rev": src["version"]["rev"], "locator": {"page": page, "kind": "document", "label": label} | x}]
            out.append(Draft("core/node.container@0", {"origin": "native", "visibility": "visible", "kind": "document"}
                             | ({"title": p["title"]} if p["title"] else {}), at(order=0, anchor=anchor({"a": start, "b": end}, p["path"]))))
            for order, n in enumerate(nodes, 1):
                where = anchor(n, p["where"].get(id(n), p["path"])) + (" front_matter" if n.get("anchor") else "")
                out.append(Draft(n["type"], n["payload"], at(order=order, anchor=where)))
        checks += notes.checks(src["id"])
    return StageResult(outputs=out, checks=checks)
