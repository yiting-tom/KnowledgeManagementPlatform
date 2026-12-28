"""四種部件型別的取用，包成 MCP 工具（stdio）。GraphRAG 端到端示範用：docs/interfaces/graphrag-end-to-end.md。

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
server = MCPServer("kmp-knowledge", instructions=(
    "知識管理平台已 release 的成品（artifact）。一份成品由若干部件組成，每個部件是四種型別之一：檢索索引 retrieval、表格 rdb、"
    "檔案目錄 files、關係圖 graph。先用 discover 列出成品與部件，describe 看形狀，再用該型別的查法；"
    "follow 沿某筆的 refs 走到另一個部件。平台為每份成品另外產生四個部件：okf_bundle（知識頁，從 index.md 讀起）、okf_links（頁之間的連結）、"
    "okf_catalog（頁的目錄）、rag_chunks（檢索段落，全文檢索用它；列數很多的表只有欄位說明，列用 select 查）。其他部件是提供者的原始內容。本機示範用，沒有權限把關。"))


def _open(ref: str, part: str | None, kind: str | None = None) -> tuple[dict, str, dict]:
    """（成品, 部件名, {type, location}）。只有一個該型別的部件時可省略 part（access-four-formats design 1）。
    有第一階段的部件時不算平台部件：平台部件每份成品都有，算進去就不能省略了 [D237]。"""
    found = registry.parts(ref)
    if not found:
        raise ToolError(f"not_found: 沒有這個成品，或還沒有 release：{ref}")
    if part is None:
        names = [n for n, p in found["parts"].items() if kind is None or p["type"] == kind]
        names = [n for n in names if n not in registry.DERIVED] or names
        if len(names) != 1:
            raise ToolError(f"bad_request: 要指定 part（{kind or '全部'}型別的部件：{names}）")
        part = names[0]
    p = found["parts"].get(part)
    if not p:
        raise ToolError(f"bad_request: {ref} 沒有部件 {part}（有：{list(found['parts'])}）")
    if kind and p["type"] != kind:
        raise ToolError(f"bad_request: 部件 {part} 是 {p['type']}，這個查法只用於 {kind}")
    return found, part, p


def _result(found: dict, part: str, res: dict) -> dict:
    """每筆補上 artifact（名稱、解析到的版本、部件；access-four-formats design 3）。"""
    tag = {"name": found["name"], "version": found["version"], "part": part}
    return {"status": "ok", **res, "items": [{**i, "artifact": tag} for i in res["items"]]}


def _run(fn, *args, **kwargs) -> dict:
    try:
        return fn(*args, **kwargs)
    except LookupError as exc:
        raise ToolError(f"not_found: {exc}") from None
    except ValueError as exc:
        raise ToolError(f"bad_request: {exc}") from None


@server.tool(description="列出已 release、由部件組成的成品與各自的部件（名稱、型別）。text：名稱包含；type：只列含該型別部件的。")
def discover(text: str | None = None, type: str | None = None) -> dict[str, Any]:
    entries = [e for e in registry.catalog() if (not text or text in e["artifact"])
               and (not type or any(p["type"] == type for p in e["parts"]))]
    return {"status": "ok", "entries": entries}


@server.tool(description="成品的部件與各部件的形狀（筆數、表與欄、節點與邊的種類）。不給 part 時列出全部部件。"
                         "欄有顯示名稱（例如原表頭）時帶 label；select 用欄的 name。")
def describe(artifact: str, part: str | None = None) -> dict[str, Any]:
    found = _open(artifact, part)[0] if part else registry.parts(artifact)
    if not found:
        raise ToolError(f"not_found: 沒有這個成品，或還沒有 release：{artifact}")
    names = [part] if part else list(found["parts"])
    shapes = [{"name": n, "type": found["parts"][n]["type"]}
              | ({"embed_model": m} if (m := found["parts"][n].get("embed_model")) else {})
              | _run(formats.describe, found["parts"][n]["type"], found["parts"][n]["location"], HIDDEN) for n in names]
    return {"status": "ok", "artifact": {"name": found["name"], "version": found["version"]}, "items": [{"content": {"parts": shapes}}]}


MODES = ("keyword", "vector", "hybrid")
EMBED_TIMEOUT = 5  # 秒：問句轉成向量只試一次 [D264]。平時約 55 毫秒，pipeline 同時送大批時一個請求最慢量到 6.5 秒，所以忙碌時少數查詢會改用關鍵字


@server.tool(description="在檢索索引（retrieval）部件中以文字查。mode：keyword（BM25 關鍵字）、vector（向量）、"
                         "hybrid（關鍵字與向量以 RRF 合併）。通常不用給 mode：要查的部件都有向量時用 vector。有部件沒有向量，或 embedding 服務不能用時，改用 keyword 回答。"
                         "回覆的 mode 是實際用的模式。平台改用 keyword 時多一個 mode_reason 寫原因，這時結果可能較差。"
                         "明確指定 vector 或 hybrid 而不能用時回傳錯誤。查代號或表格裡的數值，而前幾筆沒有答案時，可以用 mode=keyword 再查一次。不給 part 時查 rag_chunks，它有其他部件的內容；列數很多的表只有欄位說明，列用 select 查。vector、hybrid 只用於有建向量的部件（describe 會列出"
                         "embed_model），通常只有 rag_chunks。命中後用 content 的 refs 或 src 回到原項目。不同 mode 的分數不能互相比較。")
def search(artifact: str, text: str, part: str | None = None, top_k: int = 5, mode: str | None = None) -> dict[str, Any]:
    if mode is not None and mode not in MODES:
        raise ToolError(f"bad_request: mode 須為 {'、'.join(MODES)}：{mode}")
    found = registry.parts(artifact)
    if not found:
        raise ToolError(f"not_found: 沒有這個成品，或還沒有 release：{artifact}")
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
    return {"status": "ok", "mode": used, **({"mode_reason": reason} if reason else {}), "items": sorted(hits, key=lambda i: -i["score"])[:top_k]}


@server.tool(description="查表格（rdb）部件的一個表：where [[欄, 運算子, 值]…]（= != < <= > >= in contains is_null）、group_by、"
                         "aggregate [{fn: count|sum|avg|min|max, column, as}]、order_by [[名, asc|desc]]。不能 join。先用 describe 看表與欄。")
def select(artifact: str, table: str, part: str | None = None, columns: list[str] | None = None, where: list[list[Any]] | None = None,
           group_by: list[str] | None = None, aggregate: list[dict[str, str]] | None = None, order_by: list[list[str]] | None = None,
           limit: int = formats.LIMIT, offset: int = 0) -> dict[str, Any]:
    found, part, p = _open(artifact, part, "rdb")
    request = {k: v for k, v in {"table": table, "columns": columns, "where": where, "group_by": group_by, "aggregate": aggregate,
                                 "order_by": order_by, "limit": limit, "offset": offset}.items() if v is not None}
    return _result(found, part, _run(formats.select, p["location"], request, HIDDEN))


@server.tool(name="list", description="列出檔案目錄（files）部件某一層的檔案與子目錄。prefix 為目錄（預設根目錄）。")
def list_(artifact: str, part: str | None = None, prefix: str = "", limit: int = formats.LIMIT, offset: int = 0) -> dict[str, Any]:
    found, part, p = _open(artifact, part, "files")
    return _result(found, part, _run(formats.list_files, p["location"], HIDDEN, prefix, limit, offset))


@server.tool(description="讀檔案目錄（files）部件中一個檔案的文字，一次最多 100,000 字元，offset 讀下一段。")
def read(artifact: str, path: str, part: str | None = None, offset: int = 0) -> dict[str, Any]:
    found, part, p = _open(artifact, part, "files")
    return _result(found, part, _run(formats.read_file, p["location"], path, HIDDEN, offset))


@server.tool(description="在關係圖（graph）部件中依 kind 與 props（包含比對）找節點。")
def match(artifact: str, part: str | None = None, kind: str | None = None, props: dict[str, Any] | None = None,
          limit: int = formats.LIMIT, offset: int = 0) -> dict[str, Any]:
    found, part, p = _open(artifact, part, "graph")
    return _result(found, part, _run(formats.match, p["location"], HIDDEN, kind, props, limit, offset))


@server.tool(description="在關係圖（graph）部件中由節點 key 出發沿邊走 1–5 步；direction 為 out、in、both。回傳走到的節點與邊。")
def traverse(artifact: str, start: str, part: str | None = None, direction: str = "out", edge_kinds: list[str] | None = None,
             node_kinds: list[str] | None = None, depth: int = 1) -> dict[str, Any]:
    found, part, p = _open(artifact, part, "graph")
    return _result(found, part, _run(formats.traverse, p["location"], start, HIDDEN, direction, edge_kinds, node_kinds, depth))


@server.tool(description="沿引用走：給 item_id 與 to，取 part 中那一筆的 refs、回傳 to 部件中那些鍵的項目；"
                         "或只給 key，回傳 part 中鍵相符的項目（關係圖的節點 key、表格列的 key、檔案的 path、段落的 key）。")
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


if __name__ == "__main__":
    server.run("stdio")
