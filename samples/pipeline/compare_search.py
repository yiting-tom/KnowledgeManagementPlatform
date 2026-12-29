"""檢索比較 [D237]：同一批知識，「之前」（OKF 的 search 與 rag-knowledge 的 chunks）與「之後」（平台部件 rag_chunks）的命中名次。
只量關鍵字模式。結果記在 docs/experiments/rag-conversion.md@b7acd51 R6、R7。

    uv run python samples/pipeline/compare_search.py             # 需要三個儲存服務。不呼叫 model，約一分鐘
    uv run python samples/pipeline/compare_search.py --no-list   # 不放資料清單：只看規則，不看清單的干擾

資料：sample-01、sample-02、sample-03 三份合成投影片，加上一份 3,000 列的合成資料清單。問題：tests/acceptance/data 的 questions.json
（sample-02）與 questions-sample-03.json，不含圖片承載的題目（這裡不跑 OCR 與 VLM）。
知識由確定性的替身產生：每個元素一筆事實、一頁一個主題、每筆事實一個重點。
主題名稱是頁標題。sample-01 與 sample-02 的頁沒有標題的標記，用那一頁第一筆事實的文字。兩邊用同一批知識，所以可以比較名次。
數字不代表真實 model 產生的知識。
命中：名次最前的一筆，出處含答案的那一頁，而且出處不超過 3 頁（與驗收測試的規則相同）。
另外記答案的代號與數字（取自題目的 fact）有多少出現在前 5 筆的文字裡，以及那些文字的字數。
建一個暫時的 project，結束時刪掉。
"""
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from samples.graphrag.e2e import okf_any_parts  # noqa: E402
from samples.pipeline import run  # noqa: E402

TOP = 50
SKIP_PLUGINS = {"extract_ocr", "extract_figure_type", "extract_figure", "extract_table_image"}


def standin(prompt: str, topic_of) -> str:
    """取代 model 的回覆。topic_of：單元的文字 → 主題名稱。"""
    dump = lambda x: json.dumps(x, ensure_ascii=False)
    units = re.findall(r"^(u\d+) (.+)$", prompt, re.M)
    if '"facts"' in prompt:
        title = re.search(r"這一頁的主題：(.*)", prompt)[1]
        lead = "" if title == "（無）" else f"{title}："
        return dump({"facts": [{"text": lead + t, "refs": [c]} for c, t in re.findall(r"^(n\d+) \[[^\]]*\] (.+)$", prompt, re.M)], "skipped": []})
    if '"pairs"' in prompt:
        return dump({"pairs": [{"pair": p, "same": False} for p in re.findall(r"^(p\d+) ", prompt, re.M)]})
    if '"assign"' in prompt:
        code = {label: c for c, label in re.findall(r"^(t\d+) (.+)：一頁的內容$", prompt, re.M)}
        return dump({"assign": [{"unit": u, "topic": code[topic_of(t)]} for u, t in units]})
    if '"topics"' in prompt:
        return dump({"topics": [{"label": t, "note": "一頁的內容"} for t in sorted({topic_of(t) for _, t in units})]})
    if '"insights"' in prompt:
        return dump({"insights": [{"kind": "point", "statement": t, "refs": [c]} for c, t in re.findall(r"^(f\d+) 〔[^〕]*〕 (.*)$", prompt, re.M)], "dropped": []})
    return dump({"summary": "這個主題的重點。"})


def topics(facts: list[dict]) -> dict[str, str]:
    """{單元的文字: 那一頁的主題}。文字相同的單元歸到第一頁。"""
    out, names = {}, {}
    place = lambda r: (r["lineage"]["locators"][0]["source"], r["lineage"]["locators"][0]["page"])
    for r in sorted(facts, key=lambda r: (*place(r), r["payload"].get("topic", "") == "", r["payload"]["text"])):
        text = " ".join(r["payload"]["text"].split())
        out.setdefault(text, names.setdefault(place(r), " ".join((r["payload"].get("topic") or text).split())[:20].strip()))
    return out


def before(project: str) -> dict[str, list[dict]]:
    """階段 3b 之前 run.py 發佈的兩份成品（naive-rag 不比）。"""
    return {f"{project}/okf-knowledge": [*okf_any_parts("knowledge"), *run.SHEETS],
            f"{project}/rag-knowledge": [{"name": "chunks", "type": "retrieval", "composer": "core.compose.rag_any", "label": "knowledge"}, *run.KNOWLEDGE]}


def main() -> None:
    from kmp_platform import artifact, control, gateway, mcp_server, pipeline, storage
    os.environ.pop("KMP_EMBED_URL", None)  # 只量關鍵字

    def topic_of(text):  # 分群時事實都已經提交
        if not known:
            known.update(topics([r for r in storage.records(control.data_project(project)["key"], "densify") if r["type"] == "core/unit.fact@0"]))
        return known[text]
    known = {}
    gateway.call = lambda _, model, messages, *, allowed, cache=True, **options: (standin(messages[0]["content"][0]["text"], topic_of), model)
    run.PLUGINS = [p for p in run.PLUGINS if p not in SKIP_PLUGINS] + ["compose_okf_any", "compose_rag_any"]
    profile = {"core.compose.okf_any": {"conversions": [{"label": "knowledge", "sources": [*run.KNOWLEDGE, run.SHEETS[1]]}]},
               "core.compose.rag_any": {"conversions": [{"label": "knowledge", "sources": run.KNOWLEDGE}]}}
    project = f"compare-{os.getpid()}"
    one = f"{project}/knowledge"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            lots = Path(tmp) / "量測清單.csv"
            lots.write_text("批號,機台,厚度,良率,備註\n" + "".join(
                f"L{i:05d},EX-{i % 9:02d},{10 + i / 4},{0.9 + (i % 97) / 1000:.3f},腔體 {i % 13} 量測正常\n" for i in range(3000)), encoding="utf-8")
            res = run.build([REPO / "samples" / f"sample-0{n}.pptx" for n in (1, 2, 3)] + ([] if "--no-list" in sys.argv else [lots]), project=project, profile=profile)
        if res["failed"]:
            raise RuntimeError(res["failed"])
        key = control.data_project(project)["key"]
        sources = {r["payload"]["filename"]: r["id"] for r in storage.records(key, "acquire")}
        for name, parts in before(project).items():
            t = time.time()
            artifact.publish_parts(project, name, parts)
            artifact.release(name, artifact.build(name), by=project)
            print(f"{name}：發佈與加工 {time.time() - t:.1f} 秒")
        found = artifact.release(one, artifact.build(one), by=project)
        print(f"{one}@{found} 的說明：{artifact.notes(one)}")
        where = {"OKF search": (f"{project}/okf-knowledge", "search"), "chunks": (f"{project}/rag-knowledge", "chunks"), "rag_chunks": (one, "rag_chunks")}
        artifact.ROWS_MAX = 10 ** 9  # 對照：3,000 列也逐列切段
        t = time.time()
        every = artifact.release(one, artifact.build(one), by=project)
        print(f"{one}@{every}：3,000 列逐列切段，加工 {time.time() - t:.1f} 秒")
        where = {k: (f"{n}@{found}" if n == one else n, p) for k, (n, p) in where.items()} | {"rag_chunks（逐列）": (f"{one}@{every}", "rag_chunks")}
        for k, (name, part) in where.items():
            print(f"  {k}：{mcp_server.describe(name, part=part)['items'][0]['content']['parts'][0]['items']} 段")

        data = REPO / "tests" / "acceptance" / "data"
        asks = [(n, q) for n, file in ((2, "questions.json"), (3, "questions-sample-03.json")) for q in json.loads((data / file).read_text("utf-8"))
                if q["kind"] not in ("image-only", "chart")]
        table = {k: [] for k in where}
        for n, q in asks:
            codes = set(re.findall(r"[A-Za-z]+-[\w-]+|\d+(?:[.:/]\d+)*", q["fact"]))
            row = []
            for k, (name, part) in where.items():
                items = mcp_server.search(name, q["question"], part=part, top_k=TOP, mode="keyword")["items"]
                pages = [{(l["source"], l["page"]) for l in i["locators"]} for i in items]
                rank = next((r for r, p in enumerate(pages, 1) if (sources[f"sample-0{n}.pptx"], q["slide"]) in p and len(p) <= 3), None)
                text = "\n".join(i["content"]["text"] for i in items[:5])
                table[k].append((rank, sum(c in text for c in codes) / len(codes) if codes else None, len(text)))
                row.append(rank or "-")
            print(f"  sample-0{n} 第 {q['slide']} 頁 {q['kind']:9} {row}  {q['question'][:30]}")
        table["之前（兩者取最佳）"] = [min(a, b, key=lambda x: x[0] or TOP + 1) for a, b in zip(table["OKF search"], table["chunks"])]
        print(f"\n{len(asks)} 題\n| 查法 | 第 1 名 | 前 3 名 | 前 5 名 | 前 10 名 | 前 50 名 | MRR | 答案代號在前 5 筆的比例 | 前 5 筆的平均字數 |\n|---|---|---|---|---|---|---|---|---|")
        for k, rows in table.items():
            at = lambda n: sum(r is not None and r <= n for r, *_ in rows)
            seen = [c for _, c, _ in rows if c is not None]
            print(f"| {k} | {at(1)} | {at(3)} | {at(5)} | {at(10)} | {at(TOP)} | {sum(1 / r for r, *_ in rows if r and r <= 10) / len(rows):.3f} | "
                  f"{sum(seen) / len(seen):.3f} | {sum(n for *_, n in rows) / len(rows):.0f} |")
        for k, (name, part) in where.items():  # 清單的一列：值只在 sheets 部件
            items = mcp_server.search(name, "批號 L01234 的厚度", part=part, top_k=TOP, mode="keyword")["items"]
            print(f"查清單的一列，{k}：前 3 筆 {[i['content'].get('key') for i in items[:3]]}，值在第 "
                  f"{next((n for n, i in enumerate(items, 1) if 'L01234' in i['content']['text']), '-')} 名")
    finally:
        for name in before(project):
            artifact.drop(name)
        run.clean(project)


if __name__ == "__main__":
    main()
