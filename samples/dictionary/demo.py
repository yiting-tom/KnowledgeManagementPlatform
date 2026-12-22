"""ontology 字典的示範：第 1 期（字典是一份 artifact）與第 2 期（query 時展開）。說明見 docs/interfaces/ontology-dictionary.md。

    uv run python samples/dictionary/demo.py build               # 建兩個 project，跑 pipeline，發佈字典與保養紀錄
    uv run python samples/dictionary/demo.py query               # 經 MCP 比較「沒用字典」與「用了字典」
    uv run python samples/dictionary/demo.py build --retrieval   # 另發佈保養紀錄的檢索部件（要 Milvus）
    uv run python samples/dictionary/demo.py query --retrieval   # 改用 keyword search 查檢索部件（要 Milvus）
    uv run python samples/dictionary/demo.py clean

兩個 project：
- dictionary-demo：中央團隊的字典 project。詞條表 pptx → core.compose.dictionary → 成品 dictionary-demo/dictionary。
- dictionary-notes-demo：一般的 project。保養紀錄 pptx → core.compose.graphrag 的表格部件 → 成品 dictionary-notes-demo/notes。
不加 --retrieval 時只用 PostgreSQL 與 MinIO：查詢用 select 的 contains（不分大小寫的子字串）。資料全部是合成的。
"""
import asyncio
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from kmp.dictionary import expand, is_dictionary  # noqa: E402
from samples.dictionary import terms  # noqa: E402
from samples.graphrag.e2e import _column, _mcp  # noqa: E402

DICT_PROJECT, NOTES_PROJECT = "dictionary-demo", "dictionary-notes-demo"
DICT, NOTES, NOTES_SEARCH = f"{DICT_PROJECT}/dictionary", f"{NOTES_PROJECT}/notes", f"{NOTES_PROJECT}/notes-search"
PLUGINS = ["extract_pptx", "densify_basic", "compose_dictionary", "compose_graphrag", "compose_chunks"]
DICT_PARTS = [{"name": "concepts", "type": "graph", "composer": "core.compose.dictionary"},
              {"name": "aliases", "type": "rdb", "composer": "core.compose.dictionary"}]
NOTES_PARTS = [{"name": "attributes", "type": "rdb", "composer": "core.compose.graphrag"}]
SEARCH_PARTS = [{"name": "chunks", "type": "retrieval", "composer": "core.compose.chunks"}]  # 一筆紀錄一頁一段
QUERIES = [("預防保養", True), ("專案經理", True), ("PM", True), ("設備維護", False), ("設備維護", True)]  # （查詢, 展開下位）


def clean() -> None:
    from kmp_platform import artifact as registry, control, storage
    from kmp_platform.config import pg
    control.init()
    for name in (DICT, NOTES, NOTES_SEARCH):
        registry.drop(name)
    for project in (DICT_PROJECT, NOTES_PROJECT):
        if dp := control.data_project(project):
            storage.drop_project(dp["key"])
            pg().execute("delete from control.data_projects where name = %s", (project,))


def build(retrieval: bool) -> None:
    from kmp_platform import artifact as registry, control, pipeline, storage
    clean()
    for name in PLUGINS:
        pipeline.install_plugin(REPO / "plugins" / name)
    with tempfile.TemporaryDirectory() as tmp:
        for project, deck, per_slide in ((DICT_PROJECT, terms.DICTIONARY, 20), (NOTES_PROJECT, terms.NOTES, 1)):
            storage.create_project(control.create_data_project(project, catalog_listed=False))
            terms.deck(path := Path(tmp) / f"{project}.pptx", deck, per_slide)
            pipeline.upload(project, path, classification="C", owner=project)
            while todo := pipeline.pending(project):
                if (r := pipeline.run_unit(project, *todo[0]))["status"] != "ok":
                    raise RuntimeError(r)
    for name, parts in ((DICT, DICT_PARTS), (NOTES, NOTES_PARTS), *([(NOTES_SEARCH, SEARCH_PARTS)] if retrieval else [])):
        print(f"已發佈 {name}@{registry.publish_parts(name.split('/')[0], name, parts)}")


async def query(retrieval: bool) -> None:
    async with _mcp([], lambda s: None) as call:
        shape = await call("describe", artifact=DICT)
        print(f"{DICT} 是字典：{is_dictionary(shape['items'][0]['content']['parts'])}")
        if retrieval:  # 要 Milvus
            async def find(word):
                res = await call("search", artifact=NOTES_SEARCH, part="chunks", text=word, top_k=10, mode="keyword")
                return [(i["item_id"], " ".join(i["content"]["text"].split())) for i in res["items"]]
        else:
            table, col = _column(await call("describe", artifact=NOTES), "attributes", "內容")

            async def find(word):
                res = await call("select", artifact=NOTES, part="attributes", table=table, where=[[col, "contains", word]], limit=100)
                return [(i["item_id"], i["content"]["values"][col]) for i in res["items"]]

        for text, narrower in QUERIES:
            plain = await find(text)
            e = await expand(call, DICT, text, narrower)
            merged = {}
            for word in e["aliases"]:  # 每個 alias 查一次，依 item_id 合併
                merged |= {k: v for k, v in await find(word) if k not in merged}
            print(f"\n== 查「{text}」，展開下位：{'是' if narrower else '否'}")
            print(f"  concept：{'、'.join(e['concepts']) or '（字典裡沒有）'}")
            print(f"  alias：{'、'.join(e['aliases'])}")
            print(f"  沒用字典：{len(plain)} 筆")
            for _, v in plain:
                print(f"    - {v}")
            print(f"  用了字典：{len(merged)} 筆")
            for v in merged.values():
                print(f"    - {v}")


if __name__ == "__main__":
    cmd, retrieval = (sys.argv[1:2] or ["query"])[0], "--retrieval" in sys.argv
    {"build": lambda: build(retrieval), "query": lambda: asyncio.run(query(retrieval)), "clean": clean}[cmd]()
