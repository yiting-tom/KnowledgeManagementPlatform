"""Chunk set composer（C2）：一個單元即一個 chunk。`support` 就是輸出項目到上游的對照表 [D46]。"""
from kmp.contract import Record
from kmp.plugin import Draft, StageContext, StageResult


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    return StageResult(outputs=[Draft("core/chunk@0", {"text": r["payload"]["text"]}, [{"id": r["id"], "rev": r["version"]["rev"]}])
                                for r in inputs])
