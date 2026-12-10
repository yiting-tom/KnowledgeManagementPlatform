"""同一套步驟換到另外兩個組合（都是虛構的示範）。共用 check_parts.py。"""
from compose_graphrag import sup

# 一般問答：只有一個檢索索引部件，用內建的切塊就好，不必自己寫 Compose。
QA_PARTS = [{"name": "passages", "type": "retrieval", "composer": "core.compose.chunks"}]

# SOP 文件庫：檔案目錄＋檢索索引，兩個部件都由資料負責人自己的 Compose（虛構的 demo.compose.sop）產生。
SOP_PARTS = [{"name": "docs", "type": "files", "composer": "demo.compose.sop"},
             {"name": "passages", "type": "retrieval", "composer": "demo.compose.sop"}]


def run_sop(inputs, cfg=None):
    """每個主題一份 Markdown（檔案目錄）；每句一段（檢索索引），段落指回它所在的檔案。"""
    by_topic = {}
    for r in inputs:
        by_topic.setdefault(r["payload"]["topic"], []).append(r)
    out = []
    for topic, rs in sorted(by_topic.items()):
        path = f"sop/{topic}.md"
        out.append({"type": "core/file@0",
                    "payload": {"path": path, "media_type": "text/markdown",
                                "text": f"# {topic}\n\n" + "\n".join(f"- {r['payload']['text']}" for r in rs)},
                    "support": [sup(r) for r in rs]})
        out += [{"type": "core/chunk@0", "payload": {"text": r["payload"]["text"], "refs": [{"part": "docs", "key": path}]},
                 "support": [sup(r)]} for r in rs]
    return out
