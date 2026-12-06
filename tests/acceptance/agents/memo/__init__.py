"""記憶用 agent（測試 3、4）。屬於測試框架，只依賴 kmp-sdk。請求的 text 是 JSON：

  {"op": "put", "key": k, "artifacts": [...], "query": {...}}  查詢後存入 memory；回報 {"stored": 筆數}
  {"op": "get", "key": k}                                       取回；回報 {"memory": 內容或 null}
"""
import json

from kmp.agent import AgentContext, Request


async def handle(ctx: AgentContext, request: Request) -> None:
    ask = json.loads(request["text"])
    if ask["op"] == "put":
        items = await ctx.knowledge.query(ask["artifacts"], ask["query"])
        ids = [i["item_id"] for i in items]
        await ctx.memory.put(ask["key"], [i["content"] for i in items], sources=ids)
        await ctx.emit("chat", {"stored": len(items)}, citations=ids)
    else:
        await ctx.emit("chat", {"memory": await ctx.memory.get(ask["key"])}, citations=[])
