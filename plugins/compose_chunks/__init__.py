"""Chunk set composer（C2）：一個單元即一個 chunk。`support` 就是輸出項目到上游的對照表 [D46]。

原子事實與頁單元都成為 chunk，`unit` 標明是哪一種（fact、page）[D139]：事實供檢索與引用，頁供上下文。"""
from kmp.contract import Record
from kmp.plugin import Draft, StageContext, StageResult


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    return StageResult(outputs=[Draft("core/chunk@0", {"text": r["payload"]["text"], "unit": r["type"].split("@")[0].split(".")[-1]}, [{"id": r["id"], "rev": r["version"]["rev"]}])
                                for r in inputs])
