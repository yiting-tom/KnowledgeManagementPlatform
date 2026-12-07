"""驗收測試共用的小工具。"""
import json
import os
import socket
import uuid
from pathlib import Path
from types import SimpleNamespace

from pptx import Presentation
from pptx.util import Inches

REPO = Path(__file__).resolve().parents[2]
SAMPLES = REPO / "samples"
HERE = Path(__file__).parent
QA_AGENT = REPO / "agents" / "qa"  # E4 的 reference agent
PROBE_AGENT, MEMO_AGENT = HERE / "agents" / "probe", HERE / "agents" / "memo"
ALT_EXTRACT = HERE / "plugins" / "alt_extract"
QUESTIONS = json.loads((HERE / "data" / "questions.json").read_text(encoding="utf-8"))
# 以陷阱樣本 sample-03 出的題目：只記錄，不計入測試 1 的命中率。每題可用 accept 登記其他也算正確的頁（同樣只記錄）
TRAP_QUESTIONS = json.loads((HERE / "data" / "questions-sample-03.json").read_text(encoding="utf-8"))


def hit_rate() -> float:
    return float(os.environ.get("KMP_HIT_RATE", "0.8"))


def uniq(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def marker(prefix: str) -> str:
    """不含數字的識別字串（數字會被內容不變量拿去比對，A1 3.3）。"""
    return prefix + uuid.uuid4().hex[:12].translate(str.maketrans("0123456789", "ghijklmnop")).upper()


def dumps(x) -> str:
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


def pptx_with_needle(src: Path, dst: Path, needle: str) -> Path:
    prs = Presentation(src)
    prs.slides[0].shapes.add_textbox(Inches(0.2), Inches(0.2), Inches(4), Inches(0.4)).text_frame.text = needle
    prs.save(dst)
    return dst


def _strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, (dict, list)):
        for v in (x.values() if isinstance(x, dict) else x):
            yield from _strings(v)


def mark_payload(payload, mark: str):
    """在 payload 最長的字串後面加上標記。回傳（新的 payload, 原本的那個字串）。"""
    longest = max(_strings(payload), key=len)
    swap = lambda x: f"{x} {mark}" if x == longest else (
        {k: swap(v) for k, v in x.items()} if isinstance(x, dict) else [swap(v) for v in x] if isinstance(x, list) else x)
    return swap(payload), longest


def strip_state(resp: dict) -> dict:
    return {**resp, "items": [{k: v for k, v in i.items() if k != "state"} for i in resp["items"]]}


def pages(items) -> set[int]:
    """Envelope 或 citation 清單所指的頁。"""
    return {loc["page"] for i in items for loc in i["locators"]}


def on_page(items, page: int) -> str:
    """指到某一頁的項目的內容，串成一個字串。"""
    return dumps([i["content"] for i in items if page in pages([i])])


def pages_of(record: dict, by_id: dict) -> set[int]:
    """沿 lineage.support 追到來源，得到一筆 record 所在的頁。"""
    out = set()
    for s in record["lineage"]["support"]:
        out |= {s["locator"]["page"]} if "locator" in s else pages_of(by_id[s["id"]], by_id)
    return out


def can_connect(addr: str) -> bool:
    host, _, port = addr.rpartition(":")
    try:
        socket.create_connection((host, int(port)), timeout=3).close()
        return True
    except OSError:
        return False


def publish_sample(system, sample: Path = SAMPLES / "sample-02.pptx", *, catalog: bool = True, grant: bool = True):
    """建立名稱不重複的使用者與兩種 project，上傳、跑完、發佈一份文件。"""
    user = system.create_user(uniq("user"))
    dp = system.create_data_project(uniq("dp"), catalog_listed=catalog)
    ap = system.create_access_project(uniq("ap"), [user])
    src = system.upload(dp, sample, classification="B", owner=user)
    run = system.run_pipeline(dp)
    assert not run["failed"], run
    art = f"{dp}/chunks"
    ver = system.publish(dp, art)
    if grant:
        system.grant(ap, art)
    return SimpleNamespace(user=user, dp=dp, ap=ap, src=src, art=art, ver=ver)


def run_agent(system, path: Path, e, **ask) -> tuple[list[dict], dict]:
    """部署測試框架自有的 agent，送出一個 JSON 請求。回傳（全部輸出, 最後一筆回報的 content）。"""
    agent = getattr(e, path.name, None) or system.deploy_agent(path, e.ap)  # 同一個環境只部署一次
    setattr(e, path.name, agent)
    outs = system.ask(agent, json.dumps(ask), on_behalf_of=e.user)
    reports = [o["content"] for o in outs if isinstance(o["content"], dict)]
    assert reports, f"{path.name} agent 沒有回報：{outs}"
    return outs, reports[-1]
