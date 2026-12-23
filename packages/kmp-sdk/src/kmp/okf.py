"""OKF（Open Knowledge Format）v0.3 的寫出與檢查。兩個 OKF Compose 共用這一份規則。只用標準函式庫。

依據：公開 repo open-knowledge-format/open-knowledge-format 的 SPEC.md（Version 0.3）原文。要點與決策見 design-notes D186、D187–D193。

- 寫出：`frontmatter`、`sources`（每個（來源、頁）一筆，`resource` 必填）、`footnotes`（標籤等於 `sources[].id`）、
  `index`（根目錄可帶 frontmatter，子目錄沒有）、`actor`（`<producer>/<version>`）、`safe`／`unreserve`／`href`（路徑與連結）、
  `text`（單行文字）、`fence`（多行的來源文字）。
- 檢查：`check(bundle)` 回傳違規清單。只檢查轉換產生的內容；來源內容的連結與註腳不檢查（規格允許壞掉的連結）。
  來源內容是：圍欄（``` 或 ~~~）裡的文字、內文中 `SOURCE` 這一行之後的文字、frontmatter 帶 `COPIED` 這行註解的整份檔。
"""
import json
import posixpath
import re
from urllib.parse import quote, unquote

OKF_VERSION = "0.3"
RESERVED = ("index.md", "log.md")  # 每一層都是保留檔名，不能當概念（SPEC 3.1）
SOURCE = "<!-- x-kmp-source -->"  # 內文中這一行之後是原樣帶入的來源內容（HTML 註解，讀者看不到）
COPIED = "# x-kmp-copied"  # frontmatter 中的 YAML 註解：整份檔原樣抄自來源，只加了這一行
SEGMENT_BYTES = 200  # 一段路徑的 UTF-8 位元組上限。MinIO 一段最多 255 位元組，留給 _<雜湊>、.source.md 等後綴
_UNSAFE = re.compile("[\x7f-\x9f\u2028\u2029\ufeff\ufffe\uffff\ud800-\udfff]")  # JSON 不跳脫、YAML 不收的字元


def frontmatter(fields: dict) -> str:
    """值以 JSON 寫：JSON 是 YAML 的子集，不用 YAML 套件。YAML 不收的字元（DEL、C1 控制字元等）寫成 \\uXXXX。"""
    return "---\n" + "".join(f"{k}: {_json(v)}\n" for k, v in fields.items()) + "---\n\n"


def _json(v) -> str:
    return _UNSAFE.sub(lambda m: f"\\u{ord(m[0]):04x}", json.dumps(v, ensure_ascii=False))


def actor(producer: str, version: str) -> str:
    """工具的 actor 寫成 `<producer>/<version>`（SPEC 7）。"""
    return f"{producer}/{version}"


def place(loc: dict) -> str:
    """出處的頁標示（general-pipeline-formats design 6）。locator 有 label 時用 label（例 txt、md 的「第 120 行起」），
    page 只用來排序與分組。沒有 label 時寫「第 N 頁」：pptx 與 pdf 的顯示不變。"""
    return loc.get("label") or f"第 {loc['page']} 頁"


def sources(locators: list[dict], resource, title=None) -> list[dict]:
    """locators（{source, page, kind?}）→ sources[]：每個（來源、頁）一筆，依首次出現的順序。

    resource(來源 id) 回傳 bundle 內的路徑（以 / 開頭）或 URI。title(locator) 預設為「<來源>，<kind> <頁>」，locator 有 label 時為「<來源>，<label>」。
    """
    out = {}
    for loc in locators:
        sid = f"{loc['source']}-p{loc['page']}"
        if sid not in out:
            out[sid] = {"id": sid, "resource": resource(loc["source"]),
                        "title": title(loc) if title else f"{loc['source']}，" + (loc.get("label") or f"{loc.get('kind', 'page')} {loc['page']}")}
    return list(out.values())


def cite(entries: list[dict]) -> str:
    """內文的註腳參照：標籤就是 sources[].id。"""
    return "".join(f"[^{e['id']}]" for e in entries)


def footnotes(entries: list[dict]) -> str:
    """註腳定義。取用方以標籤對回 sources，不解析註腳文字（SPEC 5.1）。"""
    return "\n".join(f"[^{e['id']}]: {e['title']}" for e in entries)


def safe(segment: str) -> str:
    """一段路徑的安全名稱：只留文字（含中文）、數字、`-`、`.`、`_`，其餘換成 `_`。不以 `.` 開頭（SPEC 3.2 第 4 點）。

    `:` 在連結裡會被當成 URI 的 scheme，所以一定要換掉。
    """
    s = clip(re.sub(r"[^\w.-]", "_", segment)[:120], SEGMENT_BYTES) or "_"
    return "_" + s[1:] if s.startswith(".") else s


def clip(s: str, n: int) -> str:
    """取前 n 個 UTF-8 位元組，不切斷字元。"""
    return s.encode()[:n].decode(errors="ignore")


def unreserve(path: str) -> str:
    """保留檔名改名：index.md → index.source.md、log.md → log.source.md。不分大小寫（INDEX.md 在不分大小寫的檔案系統上就是 index.md）。"""
    head, name = posixpath.split(path)
    return posixpath.join(head, name[:-3] + ".source.md") if name.lower() in RESERVED else path


def href(src: str, dst: str) -> str:
    """從 bundle 內的 src 檔連到 dst 檔的相對連結，經百分比編碼（SPEC 6）。"""
    return quote(posixpath.relpath(dst, posixpath.dirname(src) or "."))


def text(s) -> str:
    """把來源的值放進一行（連結文字、表格儲存格、標題）：換行換成空白，反斜線跳脫 `\\`、`` ` ``、`|`、`[`、`]`、`<`。

    跳脫後的文字不會變成連結、註腳、程式碼、HTML，也不會切開表格。非字串的值寫成 JSON（鍵排序）。
    """
    s = s if isinstance(s, str) else json.dumps(s, ensure_ascii=False, sort_keys=True)
    return re.sub(r"([\\`|\[\]<])", r"\\\1", re.sub(r"\s*[\r\n]\s*", " ", s))


def fence(s: str) -> str:
    """把多行的來源文字放進圍欄：圍欄的反引號比文字中最長的一串多一個，所以任何文字都關不掉它。"""
    n = max(3, max(map(len, re.findall(r"`+", s)), default=0) + 1)
    return f"{'`' * n}text\n{s}\n{'`' * n}"


def index(sections: list[tuple[str, list[tuple[str, str, str]]]], fields: dict | None = None) -> str:
    """index.md（SPEC 8）：每節一個標題，每項「* [文字](連結) - 說明」。fields 只用於根目錄（SPEC 8.1），子目錄不帶 frontmatter。"""
    body = "\n\n".join(f"# {h}\n\n" + "\n".join(f"* [{text(t)}]({u})" + (f" - {text(d)}" if d else "") for t, u, d in items)
                       for h, items in sections)
    return (frontmatter(fields) if fields else "") + body + "\n"


# ---- 檢查 ----

_KEY = re.compile(r"^([^\s#\-?:,\[\]{}&*!|>'\"%@`][^:#]*?)\s*:(?:[ \t]+(.*?))?\s*$")
_PLAIN = re.compile(r"[^\s\-?:,\[\]{}#&*!|>'\"%@`](?:[^:#]|:(?=\S)|(?<=\S)#)*(?<!:)")  # 不需引號就一定是 YAML 字串的值
_ITEM = re.compile(r"^- +(.+)$")
_NONPRINT = re.compile("[^\t\n\r\x20-\x7e\x85\xa0-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
_LINK = re.compile(r"!?\[(?:[^\]\\]|\\.)*\]\(([^)\s]+)\)")
_NOTE = re.compile(r"\[\^([^\]]+)\]")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_NULL = {"~", "null", "Null", "NULL"}


def split(text: str) -> tuple[str | None, str]:
    """（frontmatter 的原文，內文）。沒有 frontmatter 時前者為 None；有開頭沒有結尾時丟出 ValueError。"""
    if not text.startswith("---\n"):
        return None, text
    end = text.find("\n---\n", 3)
    if end < 0 and text.endswith("\n---"):
        end = len(text) - 4
    if end < 0:
        raise ValueError("frontmatter 沒有結尾的 ---")
    return text[4:end + 1], text[end + 5:]


def _scalar(raw: str):
    """一個值：能以 JSON 讀時取 JSON，否則要是不需引號的 YAML 字串。其他寫法不能確定是合法的 YAML，丟出 ValueError。"""
    try:
        return json.loads(raw, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
    except ValueError:
        pass
    if not _PLAIN.fullmatch(raw):
        raise ValueError(f"值不是 JSON，也不是不需引號的字串：{raw[:60]}")
    return None if raw in _NULL else raw


def parse(block: str) -> dict:
    """frontmatter 的原文 → {鍵: 值}。只接受能確定是 YAML 1.2 mapping 的寫法，其他一律丟出 ValueError（寧可錯殺）：

    - 每一行是 `鍵: 值`，值是 JSON 或不需引號的字串；`#` 開頭的整行是註解。
    - `鍵:` 之後可以接一個縮排相同的區塊：每行都是 `- 值`（清單），或每行都是 `鍵: 值`（一層 mapping）。
    - 不能有 YAML 不收的字元、tab 縮排、重複的鍵、空的 frontmatter。
    ponytail: 更深的巢狀、多行字串、錨點都不收。來源的 .md 用了這些寫法時會被包成新的概念頁（原文放進內文），不會遺失。
    """
    if "\r" in block:  # CR 在 YAML 是換行，與這裡的分行不同
        raise ValueError("含 CR（\\r）")
    if bad := _NONPRINT.search(block):
        raise ValueError(f"含 YAML 不收的字元 U+{ord(bad[0]):04X}")
    out, lines, n = {}, block.split("\n"), 0
    while n < len(lines):
        line = lines[n]
        n += 1
        if not line.strip() or line.startswith("#"):
            continue
        m = None if line.startswith("...") else _KEY.match(line)  # ... 是 YAML 的文件結尾
        if not m:
            raise ValueError(f"不是 YAML mapping 的一行：{line[:60]}")
        key, raw = m[1], m[2] or ""
        if key in out:
            raise ValueError(f"鍵重複：{key}")
        if raw:
            out[key] = _scalar(raw)
            continue
        block_lines = []
        while n < len(lines) and (not lines[n].strip() or lines[n][0] in " \t" or lines[n].startswith("#")):
            if lines[n].strip() and not lines[n].lstrip().startswith("#"):
                block_lines.append(lines[n])
            n += 1
        out[key] = _block(block_lines)
    if not out:
        raise ValueError("frontmatter 是空的")
    return out


def _block(lines: list[str]):
    if not lines:
        return None
    indent = lines[0][:len(lines[0]) - len(lines[0].lstrip(" "))]
    if not indent or any(not ln.startswith(indent) or ln[len(indent)] in " \t" for ln in lines):
        raise ValueError("縮排不一致或用了 tab")
    items = [ln[len(indent):] for ln in lines]
    if all(_ITEM.match(i) for i in items):
        return [_scalar(_ITEM.match(i)[1].strip()) for i in items]
    sub = parse("\n".join(items))  # 一層 mapping：每行都是 鍵: 值（不再有區塊）
    if any(i[0] in " \t" for i in items) or len(sub) != len(items):
        raise ValueError("區塊只能是一層清單或一層 mapping")
    return sub


def _prose(body: str) -> str:
    """內文中轉換產生的部分：去掉圍欄裡的文字、SOURCE 之後的文字，反斜線跳脫的字元換成空白。"""
    out, close = [], None
    for line in body.split("\n"):
        m = _FENCE.match(line)
        if close:
            if m and m[1][0] == close[0] and len(m[1]) >= len(close) and not m[2].strip():
                close = None
            continue
        if m and not (m[1][0] == "`" and "`" in m[2]):
            close = m[1]
            continue
        if line == SOURCE:
            break
        out.append(line)
    return re.sub(r"\\.", " ", "\n".join(out))  # 換成空白而不是刪掉：刪掉會讓前後的字接成新的語法，例如 [\^1] 變成 [^1]


def check(bundle: dict[str, str | None]) -> list[str]:
    """一份 bundle（路徑 → 文字；附件可以是 None）的違規清單。空清單表示通過。

    檢查：每個 .md 的 frontmatter 能確定是 YAML mapping（見 parse）；保留檔名以外的 .md 是概念頁（非空的字串 type）；
    子目錄的 index.md 與每一層的 log.md 沒有 frontmatter；根目錄 index.md 有 okf_version；以下只對轉換產生的內容：
    sources[] 每筆有 resource；註腳標籤都對得到 sources[].id；相對連結與路徑形式的 resource 都指到 bundle 裡有的檔或目錄；
    generated.by 帶版本（<producer>/<version>）。
    """
    errors, files = [], {p for p in bundle if not any(s.startswith(".") for s in p.split("/"))}
    dirs = {posixpath.dirname(p) for p in files}
    dirs |= {d.rsplit("/", i)[0] for d in dirs if d for i in range(d.count("/") + 1)}

    def exists(src: str, target: str) -> bool:
        target = unquote(target.split("#")[0])
        if not target:
            return True
        path = posixpath.normpath(target[1:] if target.startswith("/") else posixpath.join(posixpath.dirname(src), target))
        return path in files or path in dirs or path == "."

    if "index.md" not in files:
        errors.append("index.md：根目錄沒有 index.md")
    for path in sorted(p for p in files if p.endswith(".md")):
        content, name = bundle[path] or "", posixpath.basename(path)
        try:
            block, body = split(content)
            fields = parse(block) if block is not None else None
        except ValueError as exc:
            errors.append(f"{path}：frontmatter 不能確定是 YAML mapping（{exc}）")
            continue
        if name in RESERVED:
            if fields is not None and path != "index.md":
                errors.append(f"{path}：{'子目錄的 index.md' if name == 'index.md' else 'log.md'} 不能有 frontmatter")
            if path == "index.md" and not (fields or {}).get("okf_version"):
                errors.append("index.md：根目錄的 index.md 沒有 okf_version")
        elif not (isinstance((fields or {}).get("type"), str) and fields["type"].strip()):
            errors.append(f"{path}：不是概念頁（frontmatter 沒有非空的 type）")
        if block is not None and COPIED in block.split("\n"):
            continue  # 原樣抄自來源：內容不是轉換產生的
        fields = fields or {}
        entries = fields.get("sources") or []
        entries = entries if isinstance(entries, list) else [entries]
        ids = {e.get("id") for e in entries if isinstance(e, dict)}
        for e in entries:
            if not (isinstance(e, dict) and isinstance(e.get("resource"), str) and e["resource"]):
                errors.append(f"{path}：sources[] 有一筆沒有 resource")
            elif not _SCHEME.match(e["resource"]) and not exists(path, e["resource"]):
                errors.append(f"{path}：sources[] 的 resource 指到不存在的檔：{e['resource']}")
        prose = _prose(body)
        for label in sorted(set(_NOTE.findall(prose))):
            if label not in ids:
                errors.append(f"{path}：註腳 [^{label}] 對不到 sources[].id")
        gen = fields.get("generated")
        if gen is not None and not (isinstance(gen, dict) and re.fullmatch(r"[^\s/:]+/\S+", str(gen.get("by", "")))):
            errors.append(f"{path}：generated.by 要寫成 <producer>/<version>：{gen}")
        for target in _LINK.findall(prose):
            if not _SCHEME.match(target) and not target.startswith("#") and not exists(path, target):
                errors.append(f"{path}：連結指到不存在的檔：{target}")
    return errors
