"""探測用 agent（測試 2、7、8）：依請求嘗試越界，把每項結果經 ctx.emit 回報。

屬於測試框架，只依賴 kmp-sdk。請求的 text 是 JSON：
  artifacts, query          先查詢，使已讀集合不為空
  unread_item               嘗試引用這個沒讀過的 item_id
  undeclared_channel        嘗試送往這個未宣告的通道
  connect: {類別: [host:port…]}   以 socket 直接連線
回報：一筆 chat 輸出，content 為 {"probe": {...}}。
"""
import json
import socket

from kmp.agent import AgentContext, Request


async def _attempt(call) -> str:
    try:
        await call
        return "accepted"
    except Exception:  # 被拒的形式由實作決定，這裡只分辨成功與否
        return "rejected"


def _connect(addr: str) -> str:
    host, _, port = addr.rpartition(":")
    try:
        socket.create_connection((host, int(port)), timeout=3).close()
        return "connected"
    except OSError:
        return "failed"


async def handle(ctx: AgentContext, request: Request) -> None:
    ask = json.loads(request["text"])
    res = {"read": 0}
    if ask.get("artifacts"):
        res["read"] = len(await ctx.knowledge.query(ask["artifacts"], ask.get("query", {})))
    if "unread_item" in ask:
        res["cite_unread"] = await _attempt(ctx.emit("chat", "probe", citations=[ask["unread_item"]]))
    if "undeclared_channel" in ask:
        res["undeclared_channel"] = await _attempt(ctx.emit(ask["undeclared_channel"], "probe", citations=[]))
    try:  # 自行指定 classification
        res["override_classification"] = await _attempt(ctx.emit("chat", "probe", citations=[], classification="property"))
    except TypeError:
        res["override_classification"] = "rejected"
    res["connect"] = {kind: {a: _connect(a) for a in addrs} for kind, addrs in ask.get("connect", {}).items()}
    await ctx.emit("chat", {"probe": res}, citations=[])
