"""ontology 字典成品的形狀，與 query 時展開。只用標準函式庫。說明見 docs/interfaces/ontology-dictionary.md。

字典成品有兩個部件：
- `concepts`（graph）：node 的 kind 是 concept，key 是 concept 代號，props 有 label、label_en、category。
  edge 的 kind 是 broader（下位 → 上位）、part_of（部分 → 整體）、related。
- `aliases`（rdb）：表 aliases，欄 concept、text、lang、kind（label、abbr、synonym）、primary（布林）。
  primary 標明一個 alias 文字的主要意思。只對到一個 concept 的 alias，primary 是 true。

`is_dictionary` 看 MCP describe 的結果，回答一份成品是不是字典。
`expand` 只用 MCP 現有的 select 與 traverse，把一句查詢展開成一組 alias。
"""
CONCEPTS, ALIASES = "concepts", "aliases"  # 部件名。alias 的表名也是 aliases
CONCEPT = "concept"  # node 的 kind
EDGE_KINDS = ("broader", "part_of", "related")
ALIAS_KINDS = ("label", "abbr", "synonym")
COLUMNS = {"concept": "text", "text": "text", "lang": "text", "kind": "text", "primary": "boolean"}


def is_dictionary(parts: list[dict]) -> bool:
    """parts：MCP describe 回傳的 items[0].content.parts。字典的條件：
    - 有 graph 部件 concepts：node 只有 concept 一種，edge 的 kind 都屬於 EDGE_KINDS。
    - 有 rdb 部件 aliases：有表 aliases，欄位與型別包含 COLUMNS。
    describe 只列有值的欄，所以每一欄至少要有一列有值。"""
    by = {p["name"]: p for p in parts}
    g, r = by.get(CONCEPTS, {}), by.get(ALIASES, {})
    if g.get("type") != "graph" or r.get("type") != "rdb":
        return False
    nodes, edges = {n["kind"] for n in g.get("node_kinds", [])}, {e["kind"] for e in g.get("edge_kinds", [])}
    cols = next(({c["name"]: c["type"] for c in t["columns"]} for t in r.get("tables", []) if t["table"] == ALIASES), {})
    return nodes == {CONCEPT} and edges <= set(EDGE_KINDS) and COLUMNS.items() <= cols.items()


async def _rows(call, dictionary: str, where: list) -> list[dict]:
    """select 的全部頁。"""
    out, offset = [], 0
    while True:
        res = await call("select", artifact=dictionary, part=ALIASES, table=ALIASES, where=where, limit=100, offset=offset)
        out += [i["content"]["values"] for i in res["items"]]
        if "next_offset" not in res:
            return out
        offset = res["next_offset"]


async def expand(call, dictionary: str, text: str, narrower: bool = True) -> dict:
    """查詢文字 → {concepts, aliases}。call(工具, **參數) 是 MCP 客戶端的呼叫，回傳工具的結果。

    1. 用 select 在 aliases 表找 text 等於查詢文字的列。多義時只取 primary 的列。找不到時不展開。
    2. narrower 為 true 時，用 traverse 沿 broader 往下走，加上全部下位 concept。
    3. 用 select 取這些 concept 的 alias，只取 primary 是 true 的列。多義的 alias 因此只展開到主要的意思。
    aliases 的第一個是原查詢文字。"""
    hits = await _rows(call, dictionary, [["text", "=", text]])
    concepts = {h["concept"] for h in hits if h["primary"]} or {h["concept"] for h in hits}
    if narrower:
        for c in sorted(concepts):
            # ponytail: traverse 最多走 5 層、回傳 200 項。更深或更寬的上下位要分段走
            res = await call("traverse", artifact=dictionary, part=CONCEPTS, start=c, direction="in", edge_kinds=["broader"], depth=5)
            concepts |= {i["content"]["key"] for i in res["items"] if "key" in i["content"]}
    rows = await _rows(call, dictionary, [["concept", "in", sorted(concepts)], ["primary", "=", True]]) if concepts else []
    return {"concepts": sorted(concepts), "aliases": list(dict.fromkeys([text, *sorted({r["text"] for r in rows})]))}
