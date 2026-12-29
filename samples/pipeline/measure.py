"""量測預設 pipeline 的一次 build：事實數、群、知識、被丟棄的陳述、model 呼叫與提示字數、各階段時間、OKF 的檔數與頁數。
結果印出並寫到 out/pipeline-<標籤>.json（out/ 不進版本控制）。實驗紀錄見 docs/experiments/default-pipeline.md@b7acd51。

    set -a; . ~/.config/kmp/gateway.env; set +a
    uv run python samples/pipeline/measure.py first samples/sample-01.pptx samples/sample-02.pptx
    uv run python samples/pipeline/measure.py add samples/sample-03.pptx     # 加入第三份：另算舊單元留在原群的比例

    KMP_PROJECT=pipeline-smoke uv run python samples/pipeline/measure.py --standin smoke samples/sample-01.pptx
        # 沒有模型服務時：以確定性的替身代替 model，只檢查整條路徑（發佈、okf.check）。數字沒有意義，跑完用 run.py clean 刪掉

閘道回報的 token 數取自回覆的 usage；命中快取的呼叫沒有送出，不計 token。
"""
import json
import re
import statistics
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from samples.pipeline import run  # noqa: E402
from samples.pipeline.score import from_relations, propose_share, single_source, stability  # noqa: E402


def standin(prompt: str) -> str:
    """確定性的替身：每個元素一筆事實、全部一個主題、每筆事實一個重點。"""
    if '"facts"' in prompt:
        nodes = re.findall(r"^(n\d+) \[[^\]]*\] (.+)$", prompt, re.M)
        return json.dumps({"facts": [{"text": t, "refs": [c]} for c, t in nodes], "skipped": []}, ensure_ascii=False)
    if '"assign"' in prompt:
        return json.dumps({"assign": [{"unit": u, "topic": "t1"} for u in re.findall(r"^(u\d+) ", prompt, re.M)]})
    if '"topics"' in prompt:
        return json.dumps({"topics": [{"label": "替身主題", "note": "全部的單元"}]}, ensure_ascii=False)
    if '"insights"' in prompt:
        facts = re.findall(r"^(f\d+) 〔[^〕]*〕 (.*)$", prompt, re.M)
        return json.dumps({"insights": [{"kind": "point", "statement": t, "refs": [c]} for c, t in facts], "dropped": []}, ensure_ascii=False)
    return json.dumps({"summary": "替身主題的內容。"}, ensure_ascii=False)


def okf_files(key: str, version: str) -> dict[str, str | None]:
    """<project>/knowledge 這個加工版本的 okf_bundle 部件，給 okf.check 的形狀：路徑 → 文字（附件是 None）[D237]。還沒有 release 也讀得到。"""
    from kmp_platform import artifact as registry, storage
    location = registry.parts(f"{run.PROJECT}/knowledge@{version}", published=True)["parts"]["okf_bundle"]["location"]
    prefix = location.partition("/")[2]  # 位置是 <bucket>/<prefix>，get_blob 自己補 bucket
    index = json.loads(storage.get_blob(key, f"{prefix}/index.json"))["files"]
    return {f["path"]: None if f["binary"] else storage.get_blob(key, f"{prefix}/{f['path']}").decode() for f in index}


def main(label: str, paths: list[str], use_standin: bool) -> dict:
    from kmp import okf
    from kmp_platform import control, gateway, storage
    calls, now = [], threading.local()  # 每次 gateway.call：提示字數、是否送出、token。單位同時執行，所以記在各執行緒自己的那一筆
    real_call, real_post = gateway.call, gateway._post

    def post(url, data, headers):
        body = real_post(url, data, headers)
        if url.endswith("/chat/completions") and getattr(now, "call", None):
            now.call.update(sent=True, usage=body.get("usage"))
        return body

    def call(project, model, messages, *, allowed, cache=True, **options):
        now.call = {"chars": len(messages[0]["content"][0]["text"]), "sent": False, "usage": None}
        calls.append(now.call)
        if use_standin:
            if model not in allowed:
                raise PermissionError(model)
            return standin(messages[0]["content"][0]["text"]), model
        return real_call(project, model, messages, allowed=allowed, cache=cache, **options)
    gateway.call, gateway._post = call, post

    control.init()
    dp = control.data_project(run.PROJECT)
    before = from_relations(storage.records(dp["key"], "cluster")) if dp else {}
    t = time.time()
    built = run.build(paths)
    total = time.time() - t
    key = control.data_project(run.PROJECT)["key"]
    rels, ins = storage.records(key, "cluster"), storage.records(key, "synthesize")
    units = storage.records(key, "densify")
    checks = {s: [c for r in storage.runs(key, s) for c in r["checks"]] for s in ("densify", "cluster", "synthesize", "compose")}
    files = okf_files(key, built["versions"][f"{run.PROJECT}/knowledge"])
    pages = [p for p in files if p.endswith(".md") and not p.endswith("index.md")]
    if not pages:
        raise RuntimeError(f"okf_bundle 沒有內容頁（共 {len(files)} 個檔）：{built['versions']}")
    topic = max((p for p in pages if p.startswith("topics/topic/")), key=lambda p: len(files[p]), default=None)
    chars = sorted(c["chars"] for c in calls)
    tokens = [c["usage"] for c in calls if c["usage"]]
    out = {
        "label": label, "project": run.PROJECT, "standin": use_standin, "sources": paths, "seconds_total": round(total, 1), **built,
        "facts": sum(u["type"] == "core/unit.fact@0" for u in units), "pages": sum(u["type"] == "core/unit.page@0" for u in units),
        "groups": sorted(([r["payload"]["label"], len(r["payload"]["members"])] for r in rels), key=lambda g: -g[1]),
        "grouped_units": sum(len(r["payload"]["members"]) for r in rels),
        "cluster_metrics": {"single_source_ratio": single_source(rels, {u["id"]: u["lineage"]["locators"][0]["source"] for u in units}),
                            "propose_share": propose_share(checks["cluster"])},  # design 11.1
        "insights": {k: sum(i["payload"]["kind"] == k for i in ins) for k in ("summary", "point", "conflict")},
        "rejected": [c["detail"] for c in checks["synthesize"] if c["code"] == "insight_rejected"],
        "warnings": {s: sorted({c["code"] for c in cs if c["level"] == "warning"}) for s, cs in checks.items()},
        "model_calls": {s: [c["detail"] for c in cs if c["code"] == "model_calls"] for s, cs in checks.items()},
        "calls": {"total": len(calls), "sent": sum(c["sent"] for c in calls),
                  "prompt_chars": {"max": chars[-1], "median": statistics.median(chars), "p90": chars[int(len(chars) * 0.9)],
                                   "histogram": {f"<{b}": sum(c < b for c in chars) for b in (2000, 5000, 10000, 20000, 40000)}} if chars else {},
                  "tokens": {"prompt_max": max(t.get("prompt_tokens", 0) for t in tokens), "prompt_sum": sum(t.get("prompt_tokens", 0) for t in tokens),
                             "completion_sum": sum(t.get("completion_tokens", 0) for t in tokens)} if tokens else None},
        "okf": {"files": len(files), "pages": len(pages), "violations": okf.check(files)},
        "topic_page": {"path": topic, "text": files.get(topic)},
    }
    if before:
        after = from_relations(rels)
        out["stability"] = {"old_grouped": len(before), "kept_in_same_group": stability(before, after)}
    Path("out").mkdir(exist_ok=True)
    Path(f"out/pipeline-{label}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    return out


if __name__ == "__main__":
    args = sys.argv[1:]
    stand = "--standin" in args
    args = [a for a in args if a != "--standin"]
    res = main(args[0], args[1:], stand)
    print(json.dumps({k: v for k, v in res.items() if k != "topic_page"}, ensure_ascii=False, indent=1))
    print(f"\n==== {res['topic_page']['path']} ====\n{res['topic_page']['text']}")
