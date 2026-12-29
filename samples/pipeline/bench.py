"""重複量測 samples/formats 的一組合成資料，並量測參數（docs/experiments/general-pipeline-stage9.md@b7acd51）。

    KMP_PROJECT=formats-g3 uv run python samples/pipeline/bench.py runs samples/formats/g3-topics 標籤 3
        # 同一組跑 3 次完整的 build。--plugins 目錄：改用別的版本的 plugin（修正前後的對照）
    KMP_PROJECT=formats-g3 uv run python samples/pipeline/bench.py sweep samples/formats/g3-topics 標籤 3 cluster merge_similarity 0.3 0.5 0.7
        # 沿用 project 裡的事實，只重跑 cluster 或 synthesize，每個值 3 次。--fresh-topics：synthesize 每次用重新分群的結果

避開快取的做法：
- runs：每次先刪掉整個 project（call_cache 在 project 的 schema 裡，一起刪除），再重新上傳。來源的 id 是隨機的，所以事實的順序每次不同。
- sweep：model 的呼叫帶 cache=False。每次以固定的種子更換來源的 id，讓事實的順序不同，和重新上傳一樣。embedding 用快取（同一段文字的向量不變）。
每次的結果加在 out/bench/<標籤>.jsonl（一行一次）。每次呼叫的提示與回覆寫在 out/bench/<標籤>.calls.jsonl。out/ 不進版本控制。
"""
import argparse
import contextlib
import hashlib
import io
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from samples.pipeline import grade, run  # noqa: E402
from samples.pipeline.score import ari, from_relations  # noqa: E402

OUT = Path("out/bench")
LOCK = threading.Lock()


def record_calls(path: Path, calls: list) -> None:
    """記下每次送往 model 的提示、回覆與 token 數。只包 gateway._post，不改變行為。標頭（金鑰）不記。"""
    from kmp_platform import gateway
    real = gateway._post

    def post(url, data, headers):
        t, body = time.time(), real(url, data, headers)
        if url.endswith("/chat/completions"):
            content = json.loads(data)["messages"][0]["content"]
            row = {"at": round(t, 1), "seconds": round(time.time() - t, 2), "prompt": next((c["text"] for c in content if c["type"] == "text"), ""),
                   "images": sum(c["type"] != "text" for c in content), "reply": body["choices"][0]["message"]["content"],
                   "finish": body["choices"][0].get("finish_reason"), "usage": body.get("usage") or {}}
            with LOCK:
                calls.append(row)
                with path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return body
    post.real = real
    gateway._post = post


def probe(project: str, label: str) -> int:
    """送一次固定的短提示，回傳 prompt_tokens，寫進 out/bench/probe.jsonl。開始與結束的值不同，就代表閘道在中途改了設定（stage 9 實測過兩次），那一組作廢。"""
    from kmp_platform import gateway
    now, seen = gateway._post, []
    real = getattr(now, "real", now)  # 不經過 record_calls：探測不寫進這一組的呼叫紀錄
    gateway._post = lambda *a: seen.append(real(*a)) or seen[-1]
    try:
        gateway.call(project, "aird-35b-200k", [{"role": "user", "content": [{"type": "text", "text": "只回答：好"}]}], allowed=["aird-35b-200k"],
                     cache=False, temperature=0, max_tokens=5)
    finally:
        gateway._post = now
    tokens = seen[-1]["usage"]["prompt_tokens"]
    with (OUT / "probe.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": round(time.time(), 1), "label": label, "prompt_tokens": tokens}) + "\n")
    return tokens


def usage(calls: list) -> dict:
    return {"sent": len(calls), "prompt_tokens": sum(c["usage"].get("prompt_tokens", 0) for c in calls),
            "completion_tokens": sum(c["usage"].get("completion_tokens", 0) for c in calls), "truncated": sum(c["finish"] == "length" for c in calls)}


def save(label: str, row: dict) -> None:
    with (OUT / f"{label}.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def runs(group: Path, label: str, n: int, project: str, calls: list, publish: bool = True) -> None:
    from kmp_platform import control, pipeline, storage
    paths = sorted(str(p) for p in group.iterdir() if p.is_file() and p.name != "expected.json" and not p.name.startswith("."))
    for i in range(n):
        run.clean(project)
        calls.clear()
        t = time.time()
        skip = contextlib.nullcontext() if publish else mock.patch.object(run, "artifacts", lambda project: {})  # 只包住 build：clean 要用成品的名稱來刪
        with contextlib.redirect_stdout(io.StringIO()), skip:
            built = run.build(paths, project=project)
        key = control.data_project(project)["key"]
        cached = control.pg().execute("select count(*) as n from control.gateway_log where project = %s and cached and model like 'aird%%' and at > to_timestamp(%s)",
                                      (project, t)).fetchone()["n"]
        checks = [c | {"stage": s} for s in ("extract", "densify", "cluster", "synthesize", "compose") for r in storage.runs(key, s) for c in r["checks"]]
        graded = grade.grade(str(group), project, built["report"])
        save(label, {"kind": "run", "n": i + 1, "seconds_total": round(time.time() - t, 1), "seconds": built["seconds"], "failed": built["failed"],
                     "versions": {k: m[0]["version"] for k, m in pipeline._plugins.items()}, "calls": usage(calls), "cache_hits": cached,
                     "checks": [c for c in checks if c["code"] != "input_unaccounted"],
                     "input_unaccounted": sum(c["code"] == "input_unaccounted" for c in checks),
                     "groups": sorted(([r["payload"]["label"], len(r["payload"]["members"])] for r in storage.records(key, "cluster")), key=lambda g: -g[1]),
                     "clusters": {u["payload"]["text"]: from_relations(storage.records(key, "cluster")).get(u["id"])
                                  for u in storage.records(key, "densify") if u["type"] == "core/unit.fact@0"} if graded["facts"] <= 500 else None,
                     "grade": graded | {"files_detail": graded.get("files_detail")}})
        print(f"{label} 第 {i + 1} 次：{time.time() - t:.0f} 秒", flush=True)


def shuffled(records: list[dict], sources: list[str], seed: int) -> list[dict]:
    """以種子更換來源的 id：事實依來源 id 排序，所以順序改變，內容不變。"""
    text = json.dumps(records, ensure_ascii=False)
    for s in sources:
        text = text.replace(s, "v_" + hashlib.sha256(f"{seed}{s}".encode()).hexdigest()[:12])
    return json.loads(text)


def as_records(result, name: str, inputs: list[dict]) -> list[dict]:
    from kmp_platform.pipeline import _locators
    by_id = {r["id"]: r for r in inputs}
    return [{"id": f"{name}#{i}", "type": d.type, "payload": d.payload, "lineage": {"support": d.support, "locators": _locators(d.support, by_id)},
             "version": {"rev": 1, "at": ""}} for i, d in enumerate(result.outputs)]


def sweep(group: Path, label: str, n: int, project: str, calls: list, stage: str, param: str, values: list, fresh: bool, fixed: dict, incremental: bool = False) -> None:
    from kmp_platform import gateway
    exp = json.loads((group / "expected.json").read_text(encoding="utf-8"))
    d = grade.load(project)
    base = d["facts"]
    names = {u["lineage"]["locators"][0]["source"]: d["file_of"](u) for u in base}
    from kmp_platform import pipeline
    loaded = {s: pipeline.load_package(run.REPO / "plugins" / p) for s, p in (("cluster", "cluster_topics"), ("synthesize", "synthesize_topics"))}
    from kmp_platform.pipeline import _plugins
    default = {s: _plugins[loaded[s][0]["name"]][2] for s in loaded}
    pool = ThreadPoolExecutor(4)
    ctx = SimpleNamespace(
        model=SimpleNamespace(call=lambda model, messages, *, cache=True, **o: gateway.call(project, model, messages, allowed=[model], cache=False, **o)[0]),
        embed=None if param == "merge_similarity_ngram" else (lambda texts: gateway.embed(project, gateway.embed_model(), list(texts))),
        map=lambda fn, items: list(pool.map(fn, items)))
    grader = next((fn for key, fn in (("topics", grade.g3), ("items", grade.g7), ("conflicts", grade.g4), ("changed", grade.g5)) if isinstance(exp.get(key), list)), lambda now, exp: {})
    seen = {}
    for value in values:
        for i in range(n):
            facts = shuffled(base, list(names), i)
            file_of = {"v_" + hashlib.sha256(f"{i}{s}".encode()).hexdigest()[:12]: f for s, f in names.items()}
            calls.clear()
            t = time.time()
            cfg = {s: default[s] | fixed.get(s, {}) | ({param: value} if s == stage else {}) for s in default}
            key = (i, repr(value) if stage == "cluster" else "")
            if fresh or key not in seen:
                sources = sorted({f["lineage"]["locators"][0]["source"] for f in facts}) if incremental else [None]
                rels, trace = [], []
                for k in range(len(sources)):  # 來源一份一份加入，每次把上一次的群當成 prev，和使用者分次上傳相同
                    now = [f for f in facts if not incremental or f["lineage"]["locators"][0]["source"] in sources[:k + 1]]
                    before = {m: r["payload"]["label"] for r in rels for m in r["payload"]["members"]}
                    res = loaded["cluster"][1].run(ctx, now, rels, cfg["cluster"])
                    rels = as_records(res, "cluster", now)
                    after = from_relations(rels)
                    trace.append({"sources": k + 1, "topics": len(rels), "single": grade.single_source(rels, {f["id"]: f["lineage"]["locators"][0]["source"] for f in now}) if rels else None,
                                  "reorganized": any(c.code == "topics_reorganized" for c in res.checks),
                                  "kept": round(sum(after.get(m) == t for m, t in before.items()) / len(before), 3) if before else None})
                seen[key] = rels, res.checks
                if incremental:
                    save(label + "-trace", {"param": param, "value": value, "n": i + 1, "trace": trace})
            rels, checks = seen[key]
            insights = []
            if stage == "synthesize":
                calls.clear()
                res = loaded["synthesize"][1].run(ctx, facts + rels, [], cfg["synthesize"])
                insights, checks = as_records(res, "synthesize", facts + rels), res.checks
            now = d | {"facts": facts, "relations": rels, "insights": insights,
                       "file_of": lambda r: file_of.get((r["lineage"].get("locators") or [{}])[0].get("source"), "")}
            pred, common = from_relations(rels), grade.common(now)
            save(label, {"kind": "sweep", "stage": stage, "param": param, "value": value, "n": i + 1, "seconds": round(time.time() - t, 1), "calls": usage(calls),
                         "topics": len(rels), "grouped": len(pred), "facts": len(facts), "sizes": sorted((len(r["payload"]["members"]) for r in rels), reverse=True)[:20],
                         **{k: common[k] for k in ("single_source_ratio", "insights", "points_per_fact", "single_fact_points")}, "grade": grader(now, exp),
                         "pred": {b["id"]: pred.get(f["id"]) for b, f in zip(base, facts)} if len(facts) <= 5000 else None,
                         "checks": [f"{c.level} {c.code} {c.detail}"[:300] for c in checks if c.code != "insight_rejected"],
                         "rejected": sum(c.code == "insight_rejected" for c in checks)})
            print(f"{label} {param}={value} 第 {i + 1} 次：{time.time() - t:.0f} 秒", flush=True)


def summary(label: str) -> list[dict]:
    """sweep 的結果：每個值的平均、最小、最大。ARI 是同一個值的各次之間兩兩比較。"""
    rows = [json.loads(line) for line in (OUT / f"{label}.jsonl").read_text(encoding="utf-8").splitlines()]
    out = []
    for value in dict.fromkeys(json.dumps(r["value"]) for r in rows):
        mine = [r for r in rows if json.dumps(r["value"]) == value]
        stat = lambda xs: [round(sum(xs) / len(xs), 3), min(xs), max(xs)] if xs else None
        row = {"param": mine[0]["param"], "value": json.loads(value), "n": len(mine), "topics": stat([r["topics"] for r in mine]),
               "sent": stat([r["calls"]["sent"] for r in mine]), "seconds": stat([r["seconds"] for r in mine])}
        if "bcubed" in mine[0]["grade"]:
            row |= {k: stat([r["grade"]["bcubed"][k] for r in mine]) for k in ("precision", "recall", "f1")}
            row["single"] = stat([r["single_source_ratio"] or 0 for r in mine])
        if "conflict_recall" in mine[0]["grade"]:
            row |= {k: [r["grade"]["conflict_recall"][k] for r in mine] for k in ("same", "cross")}
            row["conflicts"] = stat([r["grade"]["conflicts_found"] for r in mine])
            row["other"] = stat([len(r["grade"]["other_conflicts"]) for r in mine])
        if mine[0].get("stage") == "synthesize":
            row |= {k: stat([r["insights"][k] for r in mine]) for k in ("point", "conflict")}
            row["single_fact_points"] = stat([r["single_fact_points"] or 0 for r in mine])
        if "versions" in mine[0]["grade"]:
            row["versions"] = [sum(v["conflict"] > 0 for v in r["grade"]["versions"]) for r in mine]
        if mine[0].get("pred"):
            row["ari"] = stat([ari(a["pred"], b["pred"]) for i, a in enumerate(mine) for b in mine[i + 1:]])
        out.append(row)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["runs", "sweep", "summary"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--plugins", type=Path, help="含 plugins/ 的目錄，預設是這個 repo")
    ap.add_argument("--no-publish", action="store_true", help="不發佈成品：發佈的時間大多是逐段算 embedding，評分不需要成品")
    ap.add_argument("--fresh-topics", action="store_true")
    ap.add_argument("--incremental", action="store_true", help="sweep：來源一份一份加入，每一步的結果寫在 <標籤>-trace.jsonl")
    ap.add_argument("--set", action="append", default=[], help="固定的設定，例 cluster.prompt_chars=8000")
    a = ap.parse_args()
    project = os.environ.get("KMP_PROJECT", "")
    if a.cmd == "summary":
        for row in summary(a.args[0]):
            print(json.dumps(row, ensure_ascii=False))
        sys.exit()
    if not project.startswith("formats-"):
        sys.exit("KMP_PROJECT 要以 formats- 開頭：這個程式會刪掉整個 project")
    if a.plugins:
        run.REPO = a.plugins.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    group, label, n, *rest = a.args
    calls: list = []
    start = probe(project, label)  # 在 record_calls 之前：不混進這一組的呼叫紀錄
    record_calls(OUT / f"{label}.calls.jsonl", calls)
    if a.cmd == "runs":
        runs(Path(group), label, int(n), project, calls, publish=not a.no_publish)
    else:
        fixed: dict = {}
        for item in a.set:
            name, _, value = item.partition("=")
            s, _, k = name.partition(".")
            fixed.setdefault(s, {})[k] = json.loads(value)
        sweep(Path(group), label, int(n), project, calls, rest[0], rest[1], [json.loads(v) for v in rest[2:]], a.fresh_topics, fixed, a.incremental)
    if (end := probe(project, label)) != start:
        sys.exit(f"{label} 作廢：閘道的設定在中途改變（固定提示的 prompt_tokens {start} → {end}）")
