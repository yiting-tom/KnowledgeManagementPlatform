"""OKF（Open Knowledge Format）v0.3 的寫出與檢查。兩個 OKF Compose 共用這一份規則。只用標準函式庫。

依據：公開 repo open-knowledge-format/open-knowledge-format 的 SPEC.md（Version 0.3）原文。要點與決策見 design-notes D186。

- 寫出：`frontmatter`、`sources`（每個（來源、頁）一筆，`resource` 必填）、`footnotes`（標籤等於 `sources[].id`）、
  `index`（根目錄可帶 frontmatter，子目錄沒有）、`actor`（`<producer>/<version>`）、`safe`／`unreserve`／`href`（路徑與連結）。
- 檢查：`check(bundle)` 回傳違規清單。
"""
import json
import posixpath
import re
from urllib.parse import quote, unquote

OKF_VERSION = "0.3"
RESERVED = ("index.md", "log.md")  # 每一層都是保留檔名，不能當概念（SPEC 3.1）


def frontmatter(fields: dict) -> str:
    """值以 JSON 寫：JSON 是 YAML 的子集，不必另外處理跳脫，也不用 YAML 套件。"""
    return "---\n" + "".join(f"{k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in fields.items()) + "---\n\n"


def actor(producer: str, version: str) -> str:
    """工具的 actor 寫成 `<producer>/<version>`（SPEC 7）。"""
    return f"{producer}/{version}"


def sources(locators: list[dict], resource, title=None) -> list[dict]:
    """locators（{source, page, kind?}）→ sources[]：每個（來源、頁）一筆，依首次出現的順序。

    resource(來源 id) 回傳 bundle 內的路徑（以 / 開頭）或 URI。title(locator) 預設為「<來源>，<kind> <頁>」。
    """
    out = {}
    for loc in locators:
        sid = f"{loc['source']}-p{loc['page']}"
        if sid not in out:
            out[sid] = {"id": sid, "resource": resource(loc["source"]),
                        "title": title(loc) if title else f"{loc['source']}，{loc.get('kind', 'page')} {loc['page']}"}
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
    s = re.sub(r"[^\w.-]", "_", segment)[:120] or "_"
    return "_" + s[1:] if s.startswith(".") else s


def unreserve(path: str) -> str:
    """保留檔名改名：index.md → index.source.md、log.md → log.source.md。"""
    head, name = posixpath.split(path)
    return posixpath.join(head, name[:-3] + ".source.md") if name in RESERVED else path


def href(src: str, dst: str) -> str:
    """從 bundle 內的 src 檔連到 dst 檔的相對連結，經百分比編碼（SPEC 6）。"""
    return quote(posixpath.relpath(dst, posixpath.dirname(src) or "."))


def text(s) -> str:
    """連結文字與表格儲存格：單行，跳脫 `[`、`]`、`|`。"""
    s = s if isinstance(s, str) else json.dumps(s, ensure_ascii=False)
    return re.sub(r"\s*\n\s*", " ", s).replace("|", "\\|").replace("[", "\\[").replace("]", "\\]")


def index(sections: list[tuple[str, list[tuple[str, str, str]]]], fields: dict | None = None) -> str:
    """index.md（SPEC 8）：每節一個標題，每項「* [文字](連結) - 說明」。fields 只用於根目錄（SPEC 8.1），子目錄不帶 frontmatter。"""
    body = "\n\n".join(f"# {h}\n\n" + "\n".join(f"* [{text(t)}]({u})" + (f" - {text(d)}" if d else "") for t, u, d in items)
                       for h, items in sections)
    return (frontmatter(fields) if fields else "") + body + "\n"


# ---- 檢查 ----

_KEY = re.compile(r"^([^\s#\-?:,\[\]{}&*!|>'\"%@`][^:]*):(?:\s+(.*))?$")
_LINK = re.compile(r"!?\[(?:[^\]\\]|\\.)*\]\(([^)\s]+)\)")
_NOTE = re.compile(r"\[\^([^\]]+)\]")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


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


def parse(block: str) -> dict:
    """frontmatter 的原文 → {鍵: 值}。不是 mapping 或鍵重複時丟出 ValueError。

    ponytail: 不是完整的 YAML 解析器。值能以 JSON 讀時取 JSON（本平台寫出的形式），否則當純量字串；
    縮排的行是上一個鍵的值（區塊集合），內容不解析。要完整驗證時改用 YAML 1.2 的解析器（例如測試裡的 yaml.safe_load）。
    """
    out = {}
    for line in block.splitlines():
        if not line.strip() or line.lstrip().startswith("#") or line[0] in " \t":
            continue
        m = _KEY.match(line)
        if not m:
            raise ValueError(f"不是 YAML mapping 的一行：{line[:60]}")
        key, raw = m[1].strip(), (m[2] or "").strip()
        if key in out:
            raise ValueError(f"鍵重複：{key}")
        try:
            out[key] = json.loads(raw) if raw else None
        except ValueError:
            out[key] = raw.strip("'\"")
    return out


def check(bundle: dict[str, str | None]) -> list[str]:
    """一份 bundle（路徑 → 文字；附件可以是 None）的違規清單。空清單表示通過。

    檢查：每個 .md 的 frontmatter 能解析成 mapping；保留檔名以外的 .md 是概念頁（非空 type）；sources[] 每筆有 resource；
    註腳標籤都對得到 sources[].id；子目錄的 index.md 與每一層的 log.md 沒有 frontmatter；根目錄 index.md 有 okf_version；
    相對連結與路徑形式的 resource 都指到 bundle 裡有的檔；generated.by 帶版本（<producer>/<version>）。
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
            errors.append(f"{path}：frontmatter 不是 YAML mapping（{exc}）")
            continue
        if name in RESERVED:
            if fields is not None and path != "index.md":
                errors.append(f"{path}：{'子目錄的 index.md' if name == 'index.md' else 'log.md'} 不能有 frontmatter")
            if path == "index.md" and not (fields or {}).get("okf_version"):
                errors.append("index.md：根目錄的 index.md 沒有 okf_version")
        elif not (fields or {}).get("type"):
            errors.append(f"{path}：不是概念頁（frontmatter 沒有非空的 type）")
        fields = fields or {}
        entries = fields.get("sources") or []
        entries = entries if isinstance(entries, list) else [entries]
        ids = {e.get("id") for e in entries if isinstance(e, dict)}
        for e in entries:
            if not (isinstance(e, dict) and e.get("resource")):
                errors.append(f"{path}：sources[] 有一筆沒有 resource")
            elif not _SCHEME.match(e["resource"]) and not exists(path, e["resource"]):
                errors.append(f"{path}：sources[] 的 resource 指到不存在的檔：{e['resource']}")
        if isinstance(fields.get("sources"), str):
            ids = None  # ponytail: 非 JSON 寫法的 sources 不解析，註腳無從對照
        for label in sorted(set(_NOTE.findall(body))):
            if ids is not None and label not in ids:
                errors.append(f"{path}：註腳 [^{label}] 對不到 sources[].id")
        gen = fields.get("generated")
        if gen is not None and not (isinstance(gen, dict) and re.fullmatch(r"[^\s/:]+/\S+", str(gen.get("by", "")))):
            errors.append(f"{path}：generated.by 要寫成 <producer>/<version>：{gen}")
        for target in _LINK.findall(body):
            if not _SCHEME.match(target) and not target.startswith("#") and not exists(path, target):
                errors.append(f"{path}：連結指到不存在的檔：{target}")
    return errors
