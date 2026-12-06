"""Agent template 的執行（E1 的最小版本）：已讀集合、classification 加註、引用與通道的檢查。

M1 與 agent 的程式碼在同一個行程，這些檢查擋不住刻意繞過的程式碼；邊界代理 [D105] 屬於 M2。
"""
import asyncio
import uuid
from types import SimpleNamespace

from kmp.agent import BoundaryError
from kmp.contract import CLASSIFICATION_ORDER

from . import access, control, gateway
from .pipeline import load_package

_agents: dict[str, SimpleNamespace] = {}  # 單一行程內的 registry


def deploy(path, access_project: str) -> str:
    manifest, module = load_package(path)
    agent = f"agent_{manifest['name']}_{uuid.uuid4().hex[:8]}"
    _agents[agent] = SimpleNamespace(access_project=access_project, manifest=manifest, handle=module.handle)
    control.add_member(access_project, agent)  # 註冊後成為其調取 project 的成員（A1 8.1）
    return agent


def ask(agent: str, text: str, *, on_behalf_of: str) -> list[dict]:
    """執行一次 handle，回傳該次執行的全部輸出。"""
    a = _agents[agent]
    if not control.is_member(a.access_project, on_behalf_of):
        raise PermissionError("on_behalf_of 必須是同一個調取 project 的成員")
    read, outputs = {}, []  # 已讀集合：item_id -> envelope

    async def query(artifacts, request, *, review="any"):
        items = access.query(agent, a.access_project, artifacts, request, on_behalf_of=on_behalf_of)["items"]
        read.update({i["item_id"]: i for i in items})
        return items

    async def trace(item_id):
        return access.trace(agent, a.access_project, item_id)

    async def call(model, messages, **options):
        try:
            return gateway.call(a.access_project, model, messages, allowed=a.manifest["models"], **options)[0]
        except PermissionError as exc:
            raise BoundaryError(str(exc)) from None

    async def later(*args, **kwargs):
        raise NotImplementedError("memory、tools、peers 屬於 M2、M3")

    async def emit(channel, content, *, citations):
        if channel not in {o["channel"] for o in a.manifest["outputs"]}:
            raise BoundaryError(f"未宣告的通道：{channel}")
        if set(citations) - set(read):
            raise BoundaryError("引用的項目不在已讀集合內")
        outputs.append({
            "channel": channel, "content": content,
            "classification": min((i["classification"] for i in read.values()), key=CLASSIFICATION_ORDER.index,
                                  default=CLASSIFICATION_ORDER[-1]),  # 已讀集合中最高者；為空時取最低（A1 8.3）
            "citations": [{"item_id": c, "locators": read[c]["locators"]} for c in citations]})

    ctx = SimpleNamespace(knowledge=SimpleNamespace(query=query, trace=trace), model=SimpleNamespace(call=call),
                          memory=SimpleNamespace(put=later, get=later), tools=SimpleNamespace(call=later),
                          peers=SimpleNamespace(send=later), emit=emit)
    asyncio.run(a.handle(ctx, {"id": uuid.uuid4().hex, "text": text, "on_behalf_of": on_behalf_of}))
    return outputs
