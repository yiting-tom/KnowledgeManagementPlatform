"""以實際系統只跑 Extract，逐項比對答案集，輸出每一類的「正確數／應有數、多出數」與逐筆不符 [D148]。

  source ~/.config/kmp/gateway.env && export KMP_OCR_URL=… && uv run python -m tests.conformance.extract_score <label> [樣本檔名…]
  uv run python -m tests.conformance.extract_score <label> --rescore            # 不重跑，重新比對 out/extract-records-<label>.json
  uv run python -m tests.conformance.extract_score <label> --rescore --against baseline   # 另外列出與 baseline 的差異

答案有三個來源，都不重打：samples/<樣本>.extract.json（逐項答案）、samples/<樣本>.expected.json（陷阱、標記、表格摘要、
kind 為 image-only 的事實）、tests/conformance/table_images.py 的 TRUTH（貼圖表格）。
程式產生的內容精確比對；model 產生的圖片描述與整頁關係用可判定的檢查（必須含的數字與代號、必須存在的關係），不用 model 當裁判。
結果存到 out/extract-score-<label>.json；Extract 的原始輸出存到 out/extract-records-<label>.json，可以不重跑而重新比對。
不經 Densify、Compose、檢索與問答。直接讀資料管理端的儲存，僅供開發時驗證。
"""
import json
import sys
import time
import uuid
from collections import Counter

from kmp import tables
from kmp.reading import flat, kind, unsupported

from ..acceptance.helpers import REPO, SAMPLES
from .table_images import TRUTH as TABLE_IMAGES, score as table_image_score

SAMPLE_NAMES = ["sample-01.pptx", "sample-02.pptx", "sample-03.pptx"]
EMU = 914400  # 每吋
NEAR = 0.25   # 圖片的左上角與答案的位置相差在這個距離（吋）內就算同一張


DASHES = str.maketrans({"–": "-", "—": "-", "‐": "-", "∅": "ø"})  # OCR 把長短破折號讀成連字號、Ø 讀成 ∅，不算讀錯


def fold(text: str) -> str:
    return flat(text).translate(DASHES)


def page(r) -> int:
    return r["lineage"]["locators"][0]["page"]


def pair(answers: list, records: list, ok) -> tuple[list, list, list]:
    """一對一配對：每筆答案依序取第一筆相符、尚未被取走的 record。回傳（[(答案, record)], 沒對到的答案, 沒被取走的 record）。"""
    left, hits, misses = list(records), [], []
    for a in answers:
        r = next((r for r in left if ok(a, r)), None)
        if r is None:
            misses.append(a)
        else:
            left.remove(r)
            hits.append((a, r))
    return hits, misses, left


def tally(correct: int, expected: int, misses: list, extras: list | None = None) -> dict:
    """extras 為 None：答案不完整，不計多出。"""
    return {"correct": correct, "expected": expected, "extra": None if extras is None else len(extras), "misses": misses, "extras": extras or []}


def score(sample: str, records: list[dict], checks: list[dict], answers: dict, expected: dict) -> dict[str, dict]:
    """一份樣本的 Extract 輸出對答案。回傳 {類別: {correct, expected, extra, misses, extras}}；沒有答案的類別不出現。"""
    by_id, out = {r["id"]: r for r in records}, {}
    of = lambda *kinds: [r for r in records if kind(r) in kinds]
    text_of = lambda r: r["payload"].get("text") or r["payload"].get("name") or ""
    show = lambda r: f"第 {page(r)} 頁 {kind(r)} {json.dumps(text_of(r), ensure_ascii=False)[:80]}"
    ocr_of = {r["payload"]["target"]: r["payload"]["text"] for r in of("ocr")}
    described = {}
    for r in of("figure"):
        described[r["payload"]["target"]] = described.get(r["payload"]["target"], "") + "\n" + r["payload"]["text"]

    # ---- 原生文字與作者保留的內容（備忘稿、隱藏的投影片）：全文精確比對 ----
    if "text" in answers:
        same = lambda a, r: (page(r) == a["slide"] and text_of(r).strip() == a["text"].strip()
                             and r["payload"].get("retained_as") == a.get("retained_as"))
        # 範本（母片、版面配置）上的文字是一筆 record、每頁一個 locator：逐頁展開
        per_page = [r | {"lineage": r["lineage"] | {"locators": [loc]}} for r in of("text") for loc in r["lineage"]["locators"]]
        hits, misses, left = pair(answers["text"], per_page, same)
        for cat, has in (("text", False), ("retained", True)):
            want = [a for a in answers["text"] if ("retained_as" in a) == has]
            if want:
                out[cat] = tally(sum(("retained_as" in a) == has for a, _ in hits), len(want),
                                 [f"第 {a['slide']} 頁{'（' + a['retained_as'] + '）' if has else ''}：沒有 {json.dumps(a['text'], ensure_ascii=False)}"
                                  for a in misses if ("retained_as" in a) == has],
                                 [show(r) + (f"（{r['payload']['retained_as']}）" if "retained_as" in r["payload"] else "") for r in left]
                                 if answers.get("text_complete") and not has else None)
    for slide in expected.get("retained", {}).get("hidden_container", []):  # 隱藏的投影片：該頁每一筆都要標記
        here = [r for r in records if page(r) == slide and kind(r) not in ("container", "page_image")]
        bad = [show(r) for r in here if r["payload"].get("retained_as") != "hidden_container"]
        c = out.setdefault("retained", tally(0, 0, []))
        c["correct"], c["expected"], c["misses"] = c["correct"] + len(here) - len(bad), c["expected"] + len(here), c["misses"] + [f"沒標 hidden_container：{b}" for b in bad]

    # ---- 陷阱樣本的逐項清單（expected.json 的 traps）：同 run_sample03 ----
    if traps := expected.get("traps"):
        dump = lambda ns: "\n".join(json.dumps(n["payload"], ensure_ascii=False).replace("\\n", "\n") for n in ns)
        everything, ocr = dump(records) + json.dumps(checks, ensure_ascii=False), dump(of("ocr"))
        items = []
        for t in traps:
            here = dump(r for r in records if page(r) == t["slide"])
            items += [(f"第 {t['slide']} 頁 {t['trap']}：應出現 {x}", x in here) for x in t["text"]]
            items += [(f"第 {t['slide']} 頁 {t['trap']}：OCR 應讀到 {x}", x in ocr) for x in t["ocr"]]
            items += [(f"第 {t['slide']} 頁 {t['trap']}：不得出現 {x}", x not in everything) for x in t["no_text"] + t["no_ocr"]]
            items += [(f"第 {t['slide']} 頁 {t['trap']}：應有檢查結果 {level} {code}",
                       any(c["level"] == level and c["code"] == code and f"第 {t['slide']} 張" in c.get("detail", "") for c in checks))
                      for level, code in t["checks"]]
        out["traps"] = tally(sum(ok for _, ok in items), len(items), [m for m, ok in items if not ok])

    # ---- 原生表格：逐格文字、表頭列數、合併儲存格；底色另成一類 ----
    if "tables" in answers:
        def compare(a, p):
            grid, skip = tables.layout(p["cells"]), set()
            for r, c, rs, cs in a.get("merged", []):
                skip |= {(r + i, c + j) for i in range(rs) for j in range(cs)} - {(r, c)}
            own = lambda r, c: grid[r, c]["text"].strip() if (r, c) in grid and (grid[r, c]["row"], grid[r, c]["col"]) == (r, c) else None
            wrong = [f"({r},{c}) 應為 {v!r}，實際 {own(r, c)!r}" for r, row in enumerate(a["cells"]) for c, v in enumerate(row)
                     if (r, c) not in skip and own(r, c) != v]
            spans = {(d["row"], d["col"], d.get("rowspan", 1), d.get("colspan", 1)) for d in p["cells"] if d.get("rowspan", 1) * d.get("colspan", 1) > 1}
            wrong += [f"合併 {list(m)} 沒有還原" for m in map(tuple, a.get("merged", [])) if m not in spans]
            wrong += [f"表頭 {a['header_rows']} 列，實際 {p['header_rows']} 列"] * (a.get("header_rows", p["header_rows"]) != p["header_rows"])
            total = sum(len(row) for row in a["cells"]) - len(skip) + len(a.get("merged", [])) + ("header_rows" in a)
            return total, wrong

        natives = [r for r in of("table") if r["payload"]["origin"] == "native"]
        best = lambda a, r: page(r) == a["slide"] and len(compare(a, r["payload"])[1]) == min(
            len(compare(a, x["payload"])[1]) for x in natives if page(x) == a["slide"])
        hits, misses, left = pair(answers["tables"], natives, best)
        cells, fills = tally(0, 0, [], []), tally(0, 0, [], [])
        for a, r in hits:
            total, wrong = compare(a, r["payload"])
            cells["correct"], cells["expected"], cells["misses"] = cells["correct"] + total - len(wrong), cells["expected"] + total, cells["misses"] + [
                f"第 {a['slide']} 頁 {r['payload']['rows']}x{r['payload']['cols']}：{w}" for w in wrong]
            got = {f"{d['row']},{d['col']}": d["fill"]["name"] for d in r["payload"]["cells"] if "fill" in d}
            fills["correct"] += sum(got.get(k) == v for k, v in a["fills"].items())
            fills["expected"] += len(a["fills"])
            fills["misses"] += [f"第 {a['slide']} 頁 ({k}) 應為{v}底，實際 {got.get(k) or '無'}" for k, v in a["fills"].items() if got.get(k) != v]
            fills["extras"] += [f"第 {a['slide']} 頁 ({k}) 多出{v}底" for k, v in got.items() if k not in a["fills"]]
        for a in misses:
            total = sum(map(len, a["cells"]))
            cells["expected"] += total
            cells["misses"].append(f"第 {a['slide']} 頁：沒有原生表格（{len(a['cells'])} 列）")
            fills["expected"] += len(a["fills"])
        cells["extras"] = [f"第 {page(r)} 頁多一張原生表格 {r['payload']['rows']}x{r['payload']['cols']}" for r in left]
        cells["extra"], fills["extra"] = len(cells["extras"]), len(fills["extras"])
        out["table"], out["table_fill"] = cells, fills

    # ---- 貼圖的表格：沿用 table_images 的答案與逐格比對 ----
    shots = [r for r in of("table") if r["payload"]["origin"] != "native"]
    if truth := [t for t in TABLE_IMAGES if t[0] == sample]:
        c = tally(0, 0, [], [])
        for _, slide, title, cells_, fills_ in truth:
            here = [table_image_score(cells_, fills_, r["payload"]) for r in shots if page(r) == slide]
            s = max(here, key=lambda s: s["correct"], default=None)
            total = sum(map(len, cells_))
            c["expected"] += total
            c["correct"] += s["correct"] if s else 0
            c["misses"] += [f"第 {slide} 頁 {title}：{w}" for w in s["wrong"]] if s else [f"第 {slide} 頁 {title}：沒有表格"]
        c["extras"] = [f"第 {page(r)} 頁多一張貼圖表格 {r['payload']['rows']}x{r['payload']['cols']}" for r in shots
                       if page(r) not in {t[1] for t in truth}]
        c["extra"] = len(c["extras"])
        out["table_image"] = c

    # ---- 原生圖表：逐點 ----
    if "charts" in answers:
        def points(p):
            return {(s.get("name"), str(pt.get("category", pt.get("x"))), float(pt["y"])) for s in p.get("series", []) for pt in s["points"]}
        want = [(a["slide"], s["name"], str(k), float(v)) for a in answers["charts"] for s in a["series"] for k, v in s["points"]]
        got = {(page(r), *pt) for r in of("chart") for pt in points(r["payload"])}
        norm = lambda k: str(float(k)) if k.replace(".", "", 1).isdigit() else k  # 散佈圖的 x 以數字比
        got_n = {(s, n, norm(k), v) for s, n, k, v in got}
        hit = [w for w in want if (w[0], w[1], norm(w[2]), w[3]) in got_n]
        out["chart"] = tally(len(hit), len(want), [f"第 {s} 頁 {n}：{k} = {v} 沒有讀到" for s, n, k, v in want if (s, n, k, v) not in hit],
                             [f"第 {s} 頁 {n}：多出 {k} = {v}" for s, n, k, v in sorted(got_n - {(w[0], w[1], norm(w[2]), w[3]) for w in want}, key=str)])

    # ---- 圖片：位置、類型、圖上的字 ----
    if "pictures" in answers:
        size = {page(r): (r["payload"]["width"] / EMU, r["payload"]["height"] / EMU) for r in of("container") if r["payload"].get("width")}
        corner = lambda r: (r["lineage"]["locators"][0]["region"][0] * size[page(r)][0], r["lineage"]["locators"][0]["region"][1] * size[page(r)][1])
        near = lambda a, r: (page(r) == a["slide"] and "region" in r["lineage"]["locators"][0] and page(r) in size
                             and abs(corner(r)[0] - a["at"][0]) <= NEAR and abs(corner(r)[1] - a["at"][1]) <= NEAR)
        hits, misses, left = pair(answers["pictures"], of("picture"), near)
        name = lambda a: f"第 {a['slide']} 頁 {a.get('what') or a['at']}"
        out["picture"] = tally(len(hits), len(answers["pictures"]), [f"{name(a)}：沒有圖片" for a in misses], [show(r) for r in left])
        types = {r["payload"]["target"]: r["payload"]["figure_type"] for r in of("figure_type")}
        typed = [(a, r) for a, r in hits if "type" in a] + [(a, None) for a in misses if "type" in a]
        out["figure_type"] = tally(sum(r is not None and types.get(r["id"]) in a["type"] for a, r in typed), len(typed),
                                   [f"{name(a)}：應為 {'／'.join(a['type'])}，實際 {types.get(r['id']) if r else '（沒有圖片）'}"
                                    for a, r in typed if r is None or types.get(r["id"]) not in a["type"]])
        read = [(a, r, x, True) for a, r in hits for x in a.get("ocr", [])] + [(a, r, x, False) for a, r in hits for x in a.get("no_ocr", [])]
        read += [(a, None, x, True) for a in misses for x in a.get("ocr", [])]
        found = lambda r, x: r is not None and fold(x) in fold(ocr_of.get(r["id"], ""))
        out["ocr"] = tally(sum(found(r, x) == want for _, r, x, want in read), len(read),
                           [f"{name(a)}：{'應讀到' if want else '不得讀到'} {x!r}" for a, r, x, want in read if found(r, x) != want])

    # ---- 標記：答案檔與 expected.json 的 marks ----
    marks_ = answers.get("marks", []) + expected.get("marks", [])
    if marks_:
        def hit(a, r):
            p = r["payload"]
            if page(r) != a["slide"] or p.get("kind") != "mark":
                return False
            got = {k: [p["cell"]["row"], p["cell"]["col"]] if k == "cell" and "cell" in p else p.get(k) for k in a if k not in ("slide", "target", "what")}
            members = [by_id[m] for m in p["members"] if m in by_id]
            return got == {k: v for k, v in a.items() if k not in ("slide", "target", "what")} and (
                "target" not in a or any(kind(m) == a["target"] for m in members[1:] or members))
        hits, misses, left = pair(marks_, of("structure"), hit)
        out["marks"] = tally(len(hits), len(marks_), [f"第 {a['slide']} 頁：沒有 {a.get('what') or {k: v for k, v in a.items() if k != 'slide'}}" for a in misses],
                             [f"第 {page(r)} 頁多出 {r['payload'].get('mark') or '勾選'} {r['payload'].get('target_text') or r['payload'].get('checked') or ''}"
                              for r in left if r["payload"]["kind"] == "mark"])

    # ---- 版面關係（程式）：流程的每一條邊、群組的每個成員 ----
    if "blocks" in answers:
        program = [r for r in of("structure") if r["payload"]["origin"] == "program"]
        items, used = [], set()
        for a in answers["blocks"]:
            here = [r for r in program if page(r) == a["slide"] and r["payload"]["kind"] == a["kind"]]
            used |= {r["id"] for r in here}
            if a["kind"] == "flow":
                edges = {(flat(e.get("from_text") or ""), flat(e.get("to_text") or "")) for r in here for e in r["payload"].get("edges", [])}
                items += [(f"第 {a['slide']} 頁流程 {f!r} → {t!r}", (flat(f), flat(t)) in edges) for f, t in a["edges"]]
            else:
                names = max(([flat(text_of(by_id[m])) for m in r["payload"]["members"] if m in by_id] for r in here),
                            key=lambda ns: sum(flat(x) in ns for x in a["members"]), default=[])
                items += [(f"第 {a['slide']} 頁{a['kind']}成員 {x!r}", flat(x) in names) for x in a["members"]]
        kinds_ = {a["kind"] for a in answers["blocks"]}
        out["blocks"] = tally(sum(ok for _, ok in items), len(items), [m for m, ok in items if not ok],
                              [f"第 {page(r)} 頁多出 {r['payload']['kind']}（{len(r['payload']['members'])} 個成員）"
                               for r in program if r["payload"]["kind"] in kinds_ and r["id"] not in used])

    # ---- 整頁關係（model）：必須存在的關係；答案不完整，不計多出 ----
    if "page" in answers:
        def fits(spec, m):
            if spec.startswith("@"):
                want_kind, _, key = spec[1:].partition(":")
                return kind(m) == want_kind and flat(key) in flat(ocr_of.get(m["id"], "") + described.get(m["id"], "") + text_of(m))
            return flat(spec) in flat(text_of(m))

        def found(a, r):
            p = r["payload"]
            if page(r) != a["slide"] or p["origin"] != "model" or p["kind"] != a["kind"]:
                return False
            members = [by_id[m] for m in p["members"] if m in by_id]
            return not pair(a["members"], members, fits)[1]
        hits, misses, _ = pair(answers["page"], of("structure"), found)
        out["page"] = tally(len(hits), len(answers["page"]), [f"第 {a['slide']} 頁：沒有 {a['kind']} {a['members']}" for a in misses])

    # ---- 圖片描述（model）：expected.json 裡 image-only 事實的數字與代號，必須出現在同頁圖片的描述 ----
    facts = [f for f in expected.get("facts", []) if f["kind"] == "image-only"]
    if facts:
        pages_ = {}
        for r in of("figure"):
            if r["payload"].get("figure_type") != "page":
                pages_[page(r)] = pages_.get(page(r), "") + "\n" + r["payload"]["text"]
        skip = answers.get("figure_skip", {})  # 事實裡有、但圖上看不到的代號（換句話說、或寫在投影片上而不在圖上）
        rows = []
        for f in facts:
            tokens = [t for t in unsupported(f["fact"], "") if t not in skip.get(str(f["slide"]), [])]
            rows.append((f, tokens, [t for t in tokens if flat(t.rstrip("%")) not in flat(pages_.get(f["slide"], ""))]))  # 96.1% 與圖上的 96.1 相同
        out["figure"] = tally(sum(len(t) - len(m) for _, t, m in rows), sum(len(t) for _, t, _ in rows),
                              [f"第 {f['slide']} 頁 {f.get('carrier', '')}「{f['fact']}」：缺 {'、'.join(m)}" for f, _, m in rows if m])
    return out


def extract(sample: str, label: str) -> dict:
    """上傳一份樣本、只跑 Extract 的 plugin，回傳 {project, records, checks, failed, seconds}。"""
    from kmp_platform import control, driver, pipeline, storage
    system, name, t = driver.make(), f"dp-xscore-{label}-{uuid.uuid4().hex[:6]}", time.time()
    system.create_data_project(name, catalog_listed=False)
    system.upload(name, SAMPLES / sample, classification="C", owner="conformance")
    failed = []
    while todo := [k for k, st in pipeline.plan(name).items() if st == "pending" and pipeline._plugins[k[0]][0]["stage"] == "extract"]:
        for plugin, unit in todo:
            if pipeline.run_unit(name, plugin, unit)["status"] != "ok":
                failed.append(plugin)
    key = control.data_project(name)["key"]
    checks = [c | {"plugin": r.get("plugin")} for r in storage.runs(key, "extract") for c in r["checks"]]
    return {"project": name, "records": storage.records(key, "extract"), "checks": checks, "failed": failed, "seconds": round(time.time() - t)}


def load(sample: str, suffix: str) -> dict:
    path = SAMPLES / sample.replace(".pptx", suffix)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def main(label: str, *args: str) -> int:
    out = REPO / "out"
    out.mkdir(exist_ok=True)
    raw_path, flags = out / f"extract-records-{label}.json", [a for a in args if a.startswith("--")]
    names = [a for a in args if a.endswith(".pptx")] or SAMPLE_NAMES
    if "--rescore" in flags:
        raw = json.loads(raw_path.read_text(encoding="utf-8"))
    else:
        raw = {s: extract(s, label) for s in names}
        raw_path.write_text(json.dumps(raw, ensure_ascii=False, default=str), encoding="utf-8")

    report, totals = {"label": label, "samples": {}}, {}
    for s, r in raw.items():
        failed = [c for c in r["checks"] if c["level"] == "error"]
        scores = score(s, r["records"], r["checks"], load(s, ".extract.json"), load(s, ".expected.json"))
        report["samples"][s] = {"project": r["project"], "seconds": r["seconds"], "failed": r["failed"],
                                "errors": [f"{c.get('plugin')} {c['code']}：{c.get('detail', '')[:200]}" for c in failed],
                                "checks": dict(Counter(f"{c['level']} {c['code']}" for c in r["checks"]).most_common()), "scores": scores}
        print(f"== {s}（{r['project']}，{len(r['records'])} 筆，{r['seconds']}s）" + (f"失敗的 plugin：{r['failed']}" if r["failed"] else ""))
        for e in report["samples"][s]["errors"]:
            print(f"   error {e}")
        for cat, c in scores.items():
            t = totals.setdefault(cat, {"correct": 0, "expected": 0, "extra": None})
            t["correct"], t["expected"] = t["correct"] + c["correct"], t["expected"] + c["expected"]
            t["extra"] = t["extra"] if c["extra"] is None else (t["extra"] or 0) + c["extra"]
            print(f"   {cat:12} {c['correct']:4}/{c['expected']:<4} 多出 {'—' if c['extra'] is None else c['extra']}")
            print("".join(f"      ✗ {m}\n" for m in c["misses"]) + "".join(f"      + {m}\n" for m in c["extras"]), end="")
    report["totals"] = totals
    print("== 合計")
    old = json.loads((out / f"extract-score-{args[args.index('--against') + 1]}.json").read_text(encoding="utf-8"))["totals"] if "--against" in args else {}
    for cat, t in totals.items():
        delta = f"（{old[cat]['correct']}/{old[cat]['expected']}，多出 {old[cat]['extra']}）" if cat in old else ""
        print(f"   {cat:12} {t['correct']:4}/{t['expected']:<4} 多出 {'—' if t['extra'] is None else t['extra']}{delta}")
    (out / f"extract-score-{label}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
