"""Agent template 介面（A1 第 8 節）。Handle 的保證由 agent 邊界代理執行 [D105]。"""
from typing import Any, Literal, NotRequired, Protocol, TypedDict

from kmp.contract import Classification, Envelope, Lineage, Locator


class OutputDecl(TypedDict):
    channel: str
    audience: str


class Manifest(TypedDict):  # 8.1
    name: str
    version: str
    owner: str
    access_project: NotRequired[str]  # 可在部署時指定
    purpose: str
    models: list[str]
    outputs: list[OutputDecl]
    tools: list[str]
    runtime: Literal["sandbox", "managed"]


class Request(TypedDict):  # 暫定，A1 尚未定義
    id: str
    text: str
    on_behalf_of: str | None


class Citation(TypedDict):
    item_id: str
    locators: list[Locator]


class Output(TypedDict):  # 一次 emit 對外的結果；暫定，A1 尚未定義
    channel: str
    content: Any
    classification: Classification  # template 加註：已讀集合中最高者（8.3 第 1 點）
    citations: list[Citation]


class BoundaryError(Exception):
    """邊界代理拒絕了一次越界的呼叫。"""


class KnowledgeHandle(Protocol):  # 進入
    async def query(self, artifacts: list[str], request: dict[str, Any], *, review: Literal["any", "human-reviewed"] = "any") -> list[Envelope]: ...
    async def trace(self, item_id: str) -> Lineage: ...


class ModelHandle(Protocol):  # 送往 model
    async def call(self, model: str, messages: list[dict[str, Any]], **options: Any) -> Any: ...


class MemoryHandle(Protocol):  # 留存
    async def put(self, key: str, value: Any, *, sources: list[str]) -> None: ...
    async def get(self, key: str) -> Any: ...  # 任一來源不可再取用時回傳 None [D108]


class ToolsHandle(Protocol):  # 橫向
    async def call(self, name: str, args: dict[str, Any]) -> Any: ...


class PeersHandle(Protocol):  # 橫向
    async def send(self, agent: str, items: list[str]) -> None: ...


class AgentContext(Protocol):  # 8.2：五種邊界
    knowledge: KnowledgeHandle
    model: ModelHandle
    memory: MemoryHandle
    tools: ToolsHandle
    peers: PeersHandle

    async def emit(self, channel: str, content: Any, *, citations: list[str]) -> None: ...  # 離開


class Handle(Protocol):  # agent 套件須匯出名為 handle 的函式
    async def __call__(self, ctx: AgentContext, request: Request) -> None: ...
