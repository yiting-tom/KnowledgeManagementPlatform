"""Densify 基本版（B4）：同一頁的節點合成一個單元，使它帶著該頁的標題與上下文、可單獨閱讀。不呼叫 model。

只讀 Extract 的共用 type [D130]。元素之間的關係轉成可讀的文字（流程的方向、圖說歸屬、被強調的元素），其餘節點取它的文字。
頁碼來自框架算好的 lineage.locators [D135]。上下標與刪除線寫進文字；範本上每頁重複的頁首頁尾不併入內文；
備忘稿與隱藏的投影片以標籤註明 [D129]。
"""
from kmp import tables
from kmp.contract import Record
from kmp.plugin import Draft, StageContext, StageResult
from kmp.reading import kind, reader


def _tables(nodes) -> list[dict]:
    """頁上的表格照原樣帶給下游（Compose 讀不到 Extract）：哪一張表（node）、表頭、每個資料列各欄的值。
    合併儲存格的值放進它涵蓋的每一格；多層表頭以「 / 」相連；沒有表頭時表頭為空字串、每一列都是資料列。"""
    out = []
    for n in nodes:
        if kind(n) == "table":
            p = n["payload"]
            grid, head = tables.layout(p["cells"]), p["header_rows"]
            value = lambda r, c: " ".join(grid.get((r, c), {"text": ""})["text"].split())
            out.append({"node": n["id"], "headers": [tables.header(grid, head, c) for c in range(p["cols"])],
                        "rows": [[value(r, c) for c in range(p["cols"])] for r in range(head, p["rows"])]})
    return out


def run(ctx: StageContext, inputs: list[Record], prev: list[Record], cfg: dict) -> StageResult:
    # 一頁一個單元，作為原子事實（core.densify.facts）的上下文 [D139]。
    pages: dict[int, list[Record]] = {}
    for node in inputs:
        pages.setdefault(node["lineage"]["locators"][0]["page"], []).append(node)
    text = reader(inputs)

    def unit(nodes) -> str:
        hidden = any(n["payload"].get("retained_as") == "hidden_container" for n in nodes)
        return "\n".join((["〔隱藏的投影片〕"] if hidden else []) + [t for n in nodes if (t := text(n))])

    return StageResult(outputs=[Draft("core/unit.page@0", {"text": unit(nodes)} | ({"tables": t} if (t := _tables(nodes)) else {}),
                                      [{"id": n["id"], "rev": n["version"]["rev"]} for n in nodes])
                                for _, nodes in sorted(pages.items())])
