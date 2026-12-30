"""四種部件型別的取用，包成 MCP 工具（stdio）。GraphRAG 端到端示範用：docs/engineering/04-artifacts-and-mcp.md。

**只供本機示範，沒有權限把關**：grant、取用紀錄、review 過濾、撤回過濾都沒有接上，能啟動這個行程的人讀得到所有已 release 的
部件成品。所以只走 stdio（由 MCP 客戶端以子行程啟動），不開網路埠；不要改成 HTTP 對外提供。

只讀 release 過的加工版本：成品名跟隨資料提供者 release 的那一個，@版本 只接受 release 過的 [D236]。回應的 version 是完整的
`<內容版本>-b<N>`，以它鎖定就讀到同一份內容與同一份索引 [D235]。
請求以「成品名（加 @版本 則鎖定）＋部件名」指定，由 artifact.parts 依登記解析成位置，再呼叫 formats 的固定查法
（access-four-formats design 2、10）。與提案的差異：分頁用 limit／offset（提案是不透明的 cursor）；沒有 1 MB 與 10 秒的限制；
錯誤以 isError 回傳文字（`bad_request: …`、`not_found: …`）。

啟動：uv run python -m kmp_platform.mcp_server
"""
import sys
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import formats, gateway
from . import artifact as registry  # 工具的參數叫 artifact，模組換個名字免得被遮住
from .services import ServiceUnavailable

HIDDEN = ()  # ponytail: 撤回過濾沒有接上（define-artifact-formats 2.3、5）；接上時由登記的撤回集合算出
FILES_MAX = 50  # 一次回應最多列幾個檔名 [D284]
server = MCPServer("kmp-knowledge", instructions=(  # 每個 agent 每次都會讀到這段與各工具的說明，所以要短 [D275]
    "知識管理平台已 release 的成品（artifact）。一份成品可以同時有四種型別的部件（part）。"
    "成品名稱不代表型別：名為 graphrag 的成品也可能有段落、表格、檔案與圖。\n"
    "怎麼選工具：用 discover 找成品，用 describe 看各部件的 type 與形狀，再依 type 選。"
    "graph（關係圖）用 match、traverse。rdb（表格）用 select。files（檔案）用 list、read。retrieval（段落）用 search。"
    "follow 用於四種型別，沿一筆的 refs 走到另一個部件。trace 查一筆來自哪個檔案的哪一頁。\n"
    "平台加工時另外產生：okf_bundle（files，知識頁，從 index.md 讀起）、okf_links（graph，頁之間的連結，不是實體的關係）、"
    "okf_catalog（rdb，頁的目錄）、rag_chunks（retrieval，全文檢索用）。其他部件是提供者的內容，名稱由提供者決定。\n"
    "共用參數：artifact 寫名稱，或寫 名稱@版本 來鎖定版本。不給 part 時，用提供者唯一的該型別部件。提供者沒有時，用平台產生的。"
    "limit 最多 100。有 next_offset 時，把它填進 offset 讀下一頁。找不到時 items 是空的，有 hint 時照它修正。"
    "回應的 files 是來源編號對檔名，locators 的 source 就是來源編號。"))

TOOLS = {"graph": "match、traverse", "rdb": "select", "files": "list、read", "retrieval": "search"}


def _find(ref: str) -> dict:
    found = registry.parts(ref)
    if not found:
        text = ref.partition("@")[0]
        near = [e["artifact"] for e in discover(text)["entries"]] if text else []  # 只列 discover 會列的 [D285]
        more = f"，另有 {len(near) - formats.NEAR_MAX} 個" if len(near) > formats.NEAR_MAX else ""
        tip = f"名稱含這段文字的成品：{'、'.join(map(formats._cut, near[:formats.NEAR_MAX]))}{more}" if near else "請用 discover 查名稱"
        raise ToolError(f"not_found: 沒有這個成品，或還沒有 release：{formats._cut(ref)}。{tip}")
    return found


def _names(parts: dict, kind: str | None = None) -> str:
    """錯誤訊息用：該型別的部件，平台產生的分開列。沒有該型別時，列出全部部件與型別。"""
    own, made = ([n if kind else f"{n}（{p['type']}）" for n, p in parts.items() if kind in (None, p["type"]) and (n in registry.DERIVED) == derived]
                 for derived in (False, True))
    if kind and not own and not made:
        return f"這份成品沒有 {kind} 型別的部件。{_names(parts)}"
    return f"{f'{kind} 型別的' if kind else '全部'}部件：{'、'.join(own) or '提供者沒有'}。" + (f"平台產生的：{'、'.join(made)}。" if made else "")


def _open(ref: str, part: str | None, kind: str | None = None) -> tuple[dict, str, dict]:
    """（成品, 部件名, {type, location}）。只有一個該型別的部件時可省略 part（access-four-formats design 1）。
    有第一階段的部件時不算平台部件：平台部件每份成品都有，算進去就不能省略了 [D237]。"""
    found = _find(ref)
    if part is None:
        names = [n for n, p in found["parts"].items() if kind is None or p["type"] == kind]
        names = [n for n in names if n not in registry.DERIVED] or names
        if len(names) != 1:
            raise ToolError(f"bad_request: {'請指定 part。' if names else ''}{_names(found['parts'], kind)}")
        part = names[0]
    p = found["parts"].get(part)
    if not p:
        raise ToolError(f"bad_request: {ref} 沒有部件 {part}。{_names(found['parts'], kind)}")
    if kind and p["type"] != kind:
        raise ToolError(f"bad_request: 部件 {part} 的型別是 {p['type']}，要用 {TOOLS[p['type']]}。這個工具只用於 {kind}。{_names(found['parts'], kind)}")
    return found, part, p


def _result(found: dict, part: str, res: dict) -> dict:
    """每筆補上 artifact（名稱、解析到的版本、部件；access-four-formats design 3）。"""
    tag = {"name": found["name"], "version": found["version"], "part": part}
    return {"status": "ok", **res, "items": [{**i, "artifact": tag} for i in res["items"]]} | _files(found, res["items"])


def _files(found: dict, items: list[dict]) -> dict:
    """items 的 locators 出現的來源的檔名 [D284]。沒有報告部件，或沒有對到檔名時不加欄位。"""
    ids = dict.fromkeys(l["source"] for i in items for l in i.get("locators", []) if l["source"] not in HIDDEN)
    names = ids and registry._filenames(found, HIDDEN) or {}
    have = {s: names[s] for s in ids if s in names}
    return ({"files": dict(list(have.items())[:FILES_MAX])} if have else {}) | ({"files_count": len(have)} if len(have) > FILES_MAX else {})


def _run(fn, *args, **kwargs) -> dict:
    try:
        return fn(*args, **kwargs)
    except LookupError as exc:
        raise ToolError(f"not_found: {exc}") from None
    except ValueError as exc:
        raise ToolError(f"bad_request: {exc}") from None


@server.tool(description=(
    "列出已 release 的成品與各自的部件（名稱、型別）。text：成品名稱要包含的字，分大小寫，不比對內容。"
    "type：graph、rdb、files 或 retrieval，只列有該型別部件的成品。"))
def discover(text: str | None = None, type: str | None = None) -> dict[str, Any]:
    entries = [e for e in registry.catalog() if (not text or text in e["artifact"])
               and (not type or any(p["type"] == type for p in e["parts"]))]
    return {"status": "ok", "entries": entries}


@server.tool(description=(
    "看部件的型別與形狀。不給 part 時列出全部部件。graph 有節點與邊的種類、屬性名，每種節點附一個 key 的例子（example_key）。"
    "rdb 有表與欄，select 用欄的 name，label 是原表頭。有 embed_model 的部件才有建向量。"))
def describe(artifact: str, part: str | None = None) -> dict[str, Any]:
    found = _open(artifact, part)[0] if part else _find(artifact)
    names = [part] if part else list(found["parts"])
    shapes = [{"name": n, "type": found["parts"][n]["type"]}
              | ({"embed_model": m} if (m := found["parts"][n].get("embed_model")) else {})
              | _run(formats.describe, found["parts"][n]["type"], found["parts"][n]["location"], HIDDEN) for n in names]
    return {"status": "ok", "artifact": {"name": found["name"], "version": found["version"]}, "items": [{"content": {"parts": shapes}}]}


MODES = ("keyword", "vector", "hybrid")
EMBED_TIMEOUT = 5  # 秒：問句轉成向量只試一次 [D264]。平時約 55 毫秒，pipeline 同時送大批時一個請求最慢量到 6.5 秒，所以忙碌時少數查詢會改用關鍵字


@server.tool(description=(
    "用文字查檢索索引（retrieval）部件的段落。不給 part 時查 rag_chunks，它有其他部件的內容。列數很多的表在那裡只有欄位說明，列用 select 查。"
    "top_k 最多 50。通常不用給 mode，平台會選。mode：keyword（關鍵字）、vector（向量）、hybrid（兩者合併）。"
    "vector、hybrid 只用於有建向量的部件，不能用時回傳錯誤。回覆的 mode 是實際用的模式。有 mode_reason 時表示平台改用 keyword，結果可能較差。"
    "查代號或數值而前幾筆沒有答案時，用 mode=keyword 再查一次。不同 mode 的分數不能比較。命中後用 content 的 refs 或 src 回到原項目。"))
def search(artifact: str, text: str, part: str | None = None, top_k: int = 5, mode: str | None = None) -> dict[str, Any]:
    if mode is not None and mode not in MODES:
        raise ToolError(f"bad_request: mode 須為 {'、'.join(MODES)}：{mode}")
    found = _find(artifact)
    if part:
        names = [_open(artifact, part, "retrieval")[1]]
    elif registry.EMBEDDED in found["parts"]:  # 內容都在這個部件裡。一起查其他部件會列出重複的內容 [D237]
        names = [registry.EMBEDDED]
    else:  # 階段 3b 之前的加工版本
        names = [n for n, p in found["parts"].items() if p["type"] == "retrieval"]
    vectors, reason = {}, None
    bad = "、".join(n for n in names if not found["parts"][n].get("embed_model"))
    if bad and mode in ("vector", "hybrid"):
        raise ToolError(f"bad_request: 部件 {bad} 沒有建向量，只能用 mode=keyword")
    used = mode or ("keyword" if bad else "vector")  # 沒有給 mode：都有向量時用向量 [D264]
    if bad and mode is None:
        reason = f"部件 {bad} 沒有建向量，改用關鍵字查，結果可能較差"
    if used != "keyword":
        try:  # 用建向量時的同一個 model，同一個 model 的問句向量只算一次。呼叫方不是資料管理 project，不快取
            vectors = {m: gateway.embed("mcp", m, [text], timeout=EMBED_TIMEOUT)[0] for m in {found["parts"][n]["embed_model"] for n in names}}
        except (RuntimeError, OSError, ServiceUnavailable, ValueError, LookupError) as exc:  # 後兩種：網址寫錯、回應的形狀不對。訊息可能含網址，只寫類別
            why = type(exc).__name__ if isinstance(exc, (ValueError, LookupError)) else exc
            if mode:
                raise ToolError(f"unavailable: 無法把問句轉成向量（embedding 服務）：{why}") from None
            print(f"search 改用關鍵字：embedding 服務不能用（{why}）", file=sys.stderr, flush=True)  # stdout 是 MCP 的通道
            used, reason = "keyword", "embedding 服務現在不能用，改用關鍵字查，結果可能較差"
    hits = [{**i, "artifact": {"name": found["name"], "version": found["version"], "part": n}}
            for n in names for i in _run(formats.search, found["parts"][n]["location"], text, HIDDEN, top_k,
                                         vector=vectors.get(found["parts"][n]["embed_model"]), keyword=used != "vector")["items"]]
    hits = sorted(hits, key=lambda i: -i["score"])[:top_k]
    return {"status": "ok", "mode": used, **({"mode_reason": reason} if reason else {}), "items": hits} | _files(found, hits)


@server.tool(description=(
    "查表格（rdb）部件的一個表。先用 describe 看表名與欄的 name。where：[[欄, 運算子, 值]…]，條件要全部成立。"
    "運算子：= != < <= > >= in contains is_null。= 分大小寫，contains 不分。值的型別要與欄相同，is_null 的值是 true 或 false。"
    "aggregate：[{fn: count|sum|avg|min|max, column, as}]，可加 group_by，這時不能給 columns。order_by：[[名, asc|desc]]。不能 join。"))
def select(artifact: str, table: str, part: str | None = None, columns: list[str] | None = None, where: list[list[Any]] | None = None,
           group_by: list[str] | None = None, aggregate: list[dict[str, str]] | None = None, order_by: list[list[str]] | None = None,
           limit: int = formats.LIMIT, offset: int = 0) -> dict[str, Any]:
    found, part, p = _open(artifact, part, "rdb")
    request = {k: v for k, v in {"table": table, "columns": columns, "where": where, "group_by": group_by, "aggregate": aggregate,
                                 "order_by": order_by, "limit": limit, "offset": offset}.items() if v is not None}
    return _result(found, part, _run(formats.select, p["location"], request, HIDDEN))


@server.tool(name="list", description=(
    "列出檔案目錄（files）部件某一層的檔案與子目錄，不往下展開。prefix 是目錄，不給時是根目錄，結尾不加 /。"))
def list_(artifact: str, part: str | None = None, prefix: str = "", limit: int = formats.LIMIT, offset: int = 0) -> dict[str, Any]:
    found, part, p = _open(artifact, part, "files")
    return _result(found, part, _run(formats.list_files, p["location"], HIDDEN, prefix, limit, offset))


@server.tool(description=(
    "讀檔案目錄（files）部件中一個檔案的文字。path 是完整路徑，用 list 找。一次最多 100,000 字元，total 是全文長度，用 offset 讀下一段。"))
def read(artifact: str, path: str, part: str | None = None, offset: int = 0) -> dict[str, Any]:
    found, part, p = _open(artifact, part, "files")
    return _result(found, part, _run(formats.read_file, p["location"], path, HIDDEN, offset))


@server.tool(description=(
    "在關係圖（graph）部件中找節點，取得它的 key。kind 是節點種類，props 是節點要有的屬性。兩者的值都要完全相同，包含大小寫。都不給時列出全部節點。"
    '例：match(artifact="demo-line/upkeep", part="relations", kind="pump", props={"code": "PX-101"})'))
def match(artifact: str, part: str | None = None, kind: str | None = None, props: dict[str, Any] | None = None,
          limit: int = formats.LIMIT, offset: int = 0) -> dict[str, Any]:
    found, part, p = _open(artifact, part, "graph")
    return _result(found, part, _run(formats.match, p["location"], HIDDEN, kind, props, limit, offset))


@server.tool(description=(
    "在關係圖（graph）部件中從一個節點沿邊走，回傳走到的節點與邊。start 是節點的 key，不是代號，要完全相同。先用 match 找 key。"
    "direction 預設 out（順著邊的方向），in 是反方向。不確定方向時用 both。depth 是 1 到 5 步，預設 1。edge_kinds、node_kinds 限制走的種類。"
    '例：traverse(artifact="demo-line/upkeep", part="relations", start="pump:PX-101", direction="both")'))
def traverse(artifact: str, start: str, part: str | None = None, direction: str = "out", edge_kinds: list[str] | None = None,
             node_kinds: list[str] | None = None, depth: int = 1) -> dict[str, Any]:
    found, part, p = _open(artifact, part, "graph")
    return _result(found, part, _run(formats.traverse, p["location"], start, HIDDEN, direction, edge_kinds, node_kinds, depth))


@server.tool(description=(
    "取相關的項目，兩種用法選一種。沿引用走：給 part、item_id 與 to，回傳 part 中那一筆的 refs 指到 to 部件的項目。"
    "依 key 取：給 part 與 key，回傳 part 中 key 完全相同的項目。key 在 graph 是節點的 key，rdb 是列的 key，files 是 path，retrieval 是段落的 key。"))
def follow(artifact: str, part: str, key: str | None = None, item_id: str | None = None, to: str | None = None) -> dict[str, Any]:
    if (key is None) == (item_id is None) or (item_id is not None and not to):
        raise ToolError("bad_request: 給 key，或給 item_id 與 to")
    found, part, p = _open(artifact, part)
    if key is not None:
        return _result(found, part, _run(formats.get, p["type"], p["location"], key, HIDDEN))
    refs = _run(formats.refs_of, p["type"], p["location"], item_id, HIDDEN) or []  # 看不到與不存在相同：沒有項目
    found, to, q = _open(artifact, to)
    items = [i for k in dict.fromkeys(r["key"] for r in refs if r["part"] == to)
             for i in _run(formats.get, q["type"], q["location"], k, HIDDEN)["items"]]
    return _result(found, to, {"items": items})


@server.tool(description=(
    "查一筆結果的出處：來自哪些檔案（sources）的哪個位置，以及依據哪些上游紀錄（upstream，用 limit、offset 分頁）。只用於查出處，要走到另一個部件時用 follow。"
    "artifact 寫結果裡的 名稱@版本。不給 part 時找全部部件。上游也發佈在這份成品時，可以對它的 id 再呼叫一次 trace。"
    '例：trace(artifact="demo-line/upkeep", item_id="<結果的 item_id>")'))
def trace(artifact: str, item_id: str, part: str | None = None, limit: int = formats.LIMIT, offset: int = 0) -> dict[str, Any]:
    found = _open(artifact, part)[0] if part else _find(artifact)
    res = _run(registry.trace, found, [part] if part else list(found["parts"]), item_id, HIDDEN, limit, offset)
    if not res:  # 看不到與不存在，訊息相同
        raise ToolError("not_found: 沒有這個 item_id。請確認 artifact、版本、part 與結果裡的相同。"
                        "目錄與分組統計沒有 item_id，請改用它們的 based_on 裡的 id")
    return _result(found, res["items"][0]["content"]["parts"][0], res)


if __name__ == "__main__":
    server.run("stdio")
