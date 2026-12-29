"""stage 9 的單項量測（docs/experiments/general-pipeline-stage9.md@b7acd51）。資料都由程式合成，種子固定。結果加在 out/bench/<項目>.jsonl。

    KMP_PROJECT=formats-measure uv run python samples/pipeline/stage9.py pages 3    # 文字頁大小：每個大小 3 份不同種子的文件
    KMP_PROJECT=formats-measure uv run python samples/pipeline/stage9.py judge 3    # 第二層核對：model 判斷第 8 組的每一句，3 次
    KMP_PROJECT=formats-measure uv run python samples/pipeline/stage9.py judge_made 3  # 同上，判斷程式產生的對句與錯句
    KMP_PROJECT=formats-measure uv run python samples/pipeline/stage9.py synonyms   # 合併門檻：同義名稱與相關名稱的相似度（結果固定）
    KMP_PROJECT=formats-measure uv run python samples/pipeline/stage9.py pairs 3    # 跨批 conflict 的兩個參數：20 對 conflict、30 對干擾
    KMP_PROJECT=formats-measure uv run python samples/pipeline/stage9.py tiles 3    # 長擷圖的切片：每組設定 3 張不同的圖
    uv run python samples/pipeline/stage9.py misplaced 3                            # 數字核對放過多少錯的百分比、日期、數值（不呼叫 model）
    uv run python samples/pipeline/stage9.py neardup 3                              # 近似重複的門檻：改過數字的版本與無關文件的 5-gram Jaccard（不呼叫 model）
    uv run python samples/pipeline/stage9.py longtext 3                             # 長文字欄的門檻：短值欄、識別欄與說明欄的平均字數（不呼叫 model）
model 的呼叫都不讀快取。
"""
import json
import os
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from samples.pipeline import grade  # noqa: E402
from samples.pipeline.bench import OUT, as_records, probe, record_calls, save, usage  # noqa: E402

PROJECT, MODEL = os.environ.get("KMP_PROJECT", ""), "aird-35b-200k"


def context(blobs: dict | None = None):
    from kmp_platform import control, gateway
    control.init()
    blobs, pool = {} if blobs is None else blobs, ThreadPoolExecutor(4)

    def put(data, media_type="", **_):
        blobs[key := f"blob-{len(blobs)}"] = data
        return key
    return SimpleNamespace(blob=SimpleNamespace(read=blobs.__getitem__, put=put), map=lambda fn, xs: list(pool.map(fn, xs)), embed=None,
                           model=SimpleNamespace(call=lambda model, messages, *, cache=True, **o: gateway.call(PROJECT, model, messages, allowed=[model], cache=False, **o)[0]))


# ---- 文字頁大小 ----

ITEMS = [("腔體壓力", "mTorr"), ("射頻功率", "W"), ("冷卻水流量", "L/min"), ("基板溫度", "°C"), ("傳送時間", "秒"), ("排氣速率", "L/s"), ("研磨壓力", "psi"), ("對準誤差", "nm")]
FILLER = ["以上結果已經由值班人員確認。", "這一段紀錄沿用既有的格式整理，方便後續比對。", "相關的作業方式沒有改變。", "負責的小組會在下一次會議說明處理方式。"]


def prose(rng: random.Random, count: int = 240) -> tuple[str, list[tuple[str, float]]]:
    """一份沒有小標題的長文件，每段 3 筆種下的事實。每筆的代號與數值都不同，所以可以用程式評分。"""
    planted, paras = [], []
    codes = rng.sample([f"{a}{b}-{n}" for a in "ABCDEFGHJK" for b in "PQRSTUVW" for n in range(11, 99)], count)
    for i in range(0, count, 3):
        parts = []
        for code in codes[i:i + 3]:
            (item, unit), value = rng.choice(ITEMS), round(rng.uniform(10, 990), 1)
            planted.append((code, value))
            parts.append(rng.choice([f"機台 {code} 的{item}量得 {value} {unit}", f"在例行檢查中，{code} 的{item}是 {value} {unit}", f"{code} 這一週的{item}平均為 {value} {unit}"]))
        paras.append("，".join(parts) + "。" + rng.choice(FILLER))
    return "\n\n".join(paras) + "\n", planted


def pages(n: int, calls: list) -> None:
    from kmp.reading import values
    from kmp_platform import pipeline
    text_plugin, facts_plugin = (pipeline.load_package(REPO / "plugins" / p) for p in ("extract_text", "densify_facts"))
    for name in ("extract_text", "densify_facts"):
        pipeline.install_plugin(REPO / "plugins" / name)
    conf = lambda m: pipeline._plugins[m[0]["name"]][2]
    for target in (400, 800, 1000, 1600, 3200):
        for seed in range(n):
            text, planted = prose(random.Random(9000 + seed))
            ctx = context({"s": text.encode()})
            source = {"id": "s", "type": "core/source.file@0", "payload": {"filename": "long.txt", "media_type": "text/plain"},
                      "lineage": {"support": [], "locators": [{"source": "s"}]}, "version": {"rev": 1, "at": ""}}
            nodes = as_records(text_plugin[1].run(ctx, [source], [], conf(text_plugin) | {"page_target": target, "page_max": target * 3 // 2}), "x", [source])
            calls.clear()
            t = time.time()
            res = facts_plugin[1].run(ctx, nodes, [], conf(facts_plugin))
            facts = [d.payload["text"] for d in res.outputs]
            found = sum(any(grade.coded(f, code) and grade.has(f, value) for f in facts) for code, value in planted)
            wrong = sum(not any(grade.coded(f, code) and grade.has(f, value) for code, value in planted) for f in facts if values(f))
            est = sum(text_plugin[1].run.__globals__["est"](d["payload"]["text"]) for d in nodes if "text" in d["payload"])
            replies = sorted(c["usage"].get("completion_tokens", 0) for c in calls)
            row = {"target": target, "seed": seed, "pages": len({r["lineage"]["locators"][0]["page"] for r in nodes}), "est_tokens": round(est), "planted": len(planted), "found": found,
                   "facts": len(facts), "wrong_number": wrong, "facts_per_1000": round(len(facts) / est * 1000, 1), "seconds": round(time.time() - t, 1), "calls": usage(calls),
                   "reply_p95": replies[max(0, round(0.95 * len(replies)) - 1)], "reply_max": replies[-1], "checks": sorted({c.code for c in res.checks}),
                   "no_fact": sum(c.code == "no_fact" for c in res.checks), "invalid": sum(c.code == "fact_reply_invalid" for c in res.checks)}
            save("pages", row)
            print({k: row[k] for k in ("target", "seed", "pages", "found", "facts", "wrong_number", "no_fact", "invalid", "reply_p95", "reply_max", "seconds")}, flush=True)


# ---- 第二層核對 ----

JUDGE = """下面有一段來源與一句陳述。請判斷來源是不是完全支持這句陳述。數值、單位、方向（上升或下降）、比較、加總、對象有一項對不上，就是不支持。
同一個數值換一種寫法（例如千分位、百分比與小數、單位換算、中文數字）算支持。

來源：{source}
陳述：{claim}

只輸出 JSON：{{"supported": true 或 false}}"""


def ask_judge(ctx, pairs: list[tuple[str, str]]) -> list[bool]:
    schema = {"type": "json_schema", "json_schema": {"name": "judge", "schema": {"type": "object", "additionalProperties": False, "required": ["supported"],
                                                                               "properties": {"supported": {"type": "boolean"}}}}}
    return ctx.map(lambda p: json.loads(ctx.model.call(MODEL, [{"role": "user", "content": [{"type": "text", "text": JUDGE.format(source=p[0], claim=p[1])}]}],
                                                       temperature=0, max_tokens=50, response_format=schema))["supported"], pairs)


def judge(n: int, calls: list) -> None:
    from kmp.reading import unsupported
    cases, ctx = json.loads((REPO / "samples/formats/g8-numcheck/expected.json").read_text(encoding="utf-8"))["cases"], context()
    truth = [c["expected"] == "supported" for c in cases]
    first = [not unsupported(c["claim"], c["source"]) for c in cases]

    def score(pred: list[bool]) -> dict:
        return {"right": sum(p == t for p, t in zip(pred, truth)), "of": len(cases), "false_pass": sum(p and not t for p, t in zip(pred, truth)),
                "bad": truth.count(False), "false_block": sum(t and not p for p, t in zip(pred, truth)), "good": truth.count(True)}
    save("judge", {"method": "numcheck", **score(first)})
    print("numcheck", score(first))
    for i in range(n):
        calls.clear()
        t = time.time()
        got = ask_judge(ctx, [(c["source"], c["claim"]) for c in cases])
        for method, pred in (("model", got), ("both", [a and b for a, b in zip(first, got)])):
            row = {"method": method, "n": i + 1, **score(pred), "seconds": round(time.time() - t, 1), "calls": usage(calls),
                   "wrong": [(c["why"], c["known_limit"]) for c, p, x in zip(cases, pred, truth) if p != x]}
            save("judge", row)
            print(row, flush=True)


def judge_made(n: int, calls: list) -> None:
    """model 判斷程式產生的句子：每種 40 句對的、40 句錯的，每次用不同的種子。"""
    ctx = context()
    for seed in range(n):
        rng, t = random.Random(100 + seed), time.time()
        calls.clear()
        rows = [(kind, right, source, text) for kind in KINDS for _ in range(40) for source, good, bad in [sentence(kind, rng)] for right, text in ((True, good), (False, bad))]
        got = ask_judge(ctx, [(source, text) for _, _, source, text in rows])
        count = lambda kind, right: sum(p for p, (k, r, *_) in zip(got, rows) if k == kind and r == right)
        row = {"seed": seed, "of": 40, "bad_passed": {k: count(k, False) for k in KINDS}, "good_blocked": {k: 40 - count(k, True) for k in KINDS},
               "seconds": round(time.time() - t, 1), "calls": usage(calls)}
        save("judge_made", row)
        print(json.dumps(row, ensure_ascii=False), flush=True)


# ---- 同義的主題名稱 ----

SAME = [("冷卻水流量", "冷卻水的供應量"), ("蝕刻機漏氣", "蝕刻設備真空洩漏"), ("產能利用率", "設備稼動情形"), ("員工請假規則", "休假申請辦法"), ("備品庫存", "零件存量管理"),
        ("異常停機", "設備當機事件"), ("教育訓練", "新人培訓課程"), ("客戶抱怨", "客訴處理"), ("產品良率", "合格品比例"), ("機台保養週期", "設備維護間隔"),
        ("電力消耗", "用電量"), ("出貨延遲", "交貨逾期"), ("研磨墊壽命", "拋光墊使用時間"), ("無塵室濕度", "潔淨室相對濕度"), ("供應商評鑑", "廠商考核")]
DIFFERENT = [("冷卻水流量", "冷卻水溫度"), ("蝕刻機漏氣", "蝕刻機射頻功率"), ("產能利用率", "產品良率"), ("員工請假規則", "員工加班規則"), ("備品庫存", "成品庫存"),
             ("異常停機", "計畫停機"), ("教育訓練", "績效考核"), ("客戶抱怨", "客戶訂單"), ("產品良率", "產品單價"), ("機台保養週期", "機台折舊年限"),
             ("電力消耗", "用水量"), ("出貨延遲", "進貨檢驗"), ("研磨墊壽命", "研磨液流量"), ("無塵室濕度", "無塵室溫度"), ("供應商評鑑", "供應商付款")]


def synonyms(n: int, calls: list) -> None:
    """同義、用字不同的名稱與相關但不同的名稱，各門檻送出幾對。名稱與說明的寫法和 plugin 相同（名稱：說明）。"""
    from kmp.reading import similar
    from kmp_platform import gateway
    line = lambda t: f"{t}：{t}的紀錄"
    texts = [line(t) for pair in SAME + DIFFERENT for t in pair]
    vec = dict(zip(texts, gateway.embed(PROJECT, gateway.embed_model(), texts)))
    norm = lambda v: sum(x * x for x in v) ** 0.5
    cosine = lambda a, b: sum(x * y for x, y in zip(vec[a], vec[b])) / norm(vec[a]) / norm(vec[b])
    for method, fn in (("embedding", cosine), ("2-gram", similar)):
        same, diff = ([fn(line(a), line(b)) for a, b in ps] for ps in (SAME, DIFFERENT))
        row = {"method": method, "same": sorted(round(x, 3) for x in same), "different": sorted(round(x, 3) for x in diff),
               "sent": {t: [sum(x >= t for x in same), sum(x >= t for x in diff)] for t in (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8)}}
        save("synonyms", row)
        print(json.dumps(row, ensure_ascii=False))


# ---- 跨批的 conflict ----

def pairs(n: int, calls: list) -> None:
    """一個主題有 20 對 conflict，30 對不是 conflict（月份不同 15 對、目標值與實際值 15 對）。兩邊的寫法不同：簡報的句子、試算表的列。
    batch_chars 設成每批一筆事實，所以每一對都跨批，只能由程式找候選。"""
    from kmp_platform import pipeline
    pipeline.install_plugin(REPO / "plugins/synthesize_topics")
    manifest, plugin, *_ = pipeline.load_package(REPO / "plugins/synthesize_topics")
    base = pipeline._plugins[manifest["name"]][2] | {"batch_chars": 60}
    trials = [("conflict_similarity", v, {"conflict_pairs_max": 100}) for v in (0.1, 0.2, 0.3, 0.45, 0.6)] + [
        ("conflict_pairs_max", v, {"conflict_similarity": 0.1}) for v in (10, 25, 50, 100)]
    for param, value, fixed in trials:
        for seed in range(n):
            rng, facts, truth = random.Random(40 + seed), [], {}
            for i in range(50):
                (item, unit), a, b = rng.choice(ITEMS), rng.randint(10, 480), rng.randint(500, 990)
                tool, kind = f"QX-{101 + i}", "conflict" if i < 20 else "month" if i < 35 else "target"
                left = {"conflict": f"{tool} 的{item}為 {a} {unit}", "month": f"{tool} 三月的{item}為 {a} {unit}", "target": f"{tool} 的{item}實際值為 {a} {unit}"}[kind]
                right = {"conflict": f"月報：機台：{tool}；項目：{item}；數值：{b}；單位：{unit}", "month": f"月報：機台：{tool}；月份：四月；項目：{item}；數值：{b}；單位：{unit}",
                         "target": f"月報：機台：{tool}；項目：{item}；目標值：{b}；單位：{unit}"}[kind]
                truth[tool] = kind
                for k, text in enumerate((left, right)):
                    facts.append({"id": f"s{k}/{i}", "type": "core/unit.fact@0", "payload": {"origin": "model", "text": text, "topic": ""},
                                  "lineage": {"support": [], "locators": [{"source": f"s{k}", "page": i + 1}]}, "version": {"rev": 1, "at": ""}})
            rel = {"id": "rel", "type": "core/relation@1", "payload": {"kind": "related", "label": "機台參數", "note": "", "members": [f["id"] for f in facts]},
                   "lineage": {"support": [], "locators": []}, "version": {"rev": 1, "at": ""}}
            calls.clear()
            t = time.time()
            res = plugin.run(context(), facts + [rel], [], base | fixed | {param: value})
            got = {truth[tool] + tool for d in res.outputs if d.payload["kind"] == "conflict" for tool in truth if tool in d.payload["statement"] + d.payload.get("note", "")}
            row = {"param": param, "value": value, "seed": seed, "found": sum(g.startswith("conflict") for g in got), "of": 20,
                   "false": sum(not g.startswith("conflict") for g in got), "others": 30, "seconds": round(time.time() - t, 1), "calls": usage(calls),
                   "asked": sum('"conflict"' in c["prompt"][-300:] for c in calls)}
            save("pairs", row)
            print(row, flush=True)


# ---- 長擷圖的切片 ----

def screenshot(rng: random.Random, lines: int = 220) -> tuple[bytes, list[str]]:
    """1080 px 寬的長擷圖，每行一個不重複的代號與數值。字高 28 px，行距不固定，所以切線可能切過字。"""
    import io
    from PIL import Image, ImageDraw, ImageFont
    font, want, y, at = ImageFont.load_default(28), [], 40, []
    for i in range(lines):
        want.append(f"R{rng.randint(1000, 9999)}-{i:03d} value {rng.uniform(10, 990):.1f} mTorr")
        at.append(y)
        y += rng.randint(38, 74)
    im = Image.new("RGB", (1080, y + 40), "white")
    draw = ImageDraw.Draw(im)
    for text, top in zip(want, at):
        draw.text((60, top), text, fill="black", font=font)
    im.save(buf := io.BytesIO(), "PNG")
    return buf.getvalue(), want


def tiles(n: int, calls: list) -> None:
    from kmp_platform import gateway, pipeline
    manifest, image, *_ = pipeline.load_package(REPO / "plugins/extract_image")
    ocr_manifest, ocr, *_ = pipeline.load_package(REPO / "plugins/extract_ocr")
    for name in ("extract_image", "extract_ocr"):
        pipeline.install_plugin(REPO / "plugins" / name)
    base, ocr_cfg = pipeline._plugins[manifest["name"]][2], pipeline._plugins[ocr_manifest["name"]][2]
    trials = [{"tile_aspect": 100}] + [{"tile_height": h} for h in (1.0, 1.8, 3.0)] + [{"tile_overlap": o} for o in (0.0, 0.05, 0.2)]
    for change in trials:
        for seed in range(n):
            data, want = screenshot(random.Random(700 + seed))
            ctx, t = context({"s": data}), time.time()
            ctx.ocr = SimpleNamespace(read=lambda engine, image, media: gateway.ocr(PROJECT, engine, image, media, allowed=[engine]))
            source = {"id": "s", "type": "core/source.file@0", "payload": {"filename": "long.png", "media_type": "image/png"},
                      "lineage": {"support": [], "locators": [{"source": "s"}]}, "version": {"rev": 1, "at": ""}}
            nodes = as_records(image.run(ctx, [source], [], base | change), "x", [source])
            pics = [r for r in nodes if r["type"] == "core/node.picture@0"]
            text = "".join("\n".join(d.payload["text"] for d in ocr.run(ctx, pics, [], ocr_cfg).outputs).split())
            row = {"change": change, "seed": seed, "tiles": len(pics), "lines": len(want), "read": sum("".join(w.split()) in text for w in want),
                   "twice": sum(text.count("".join(w.split())) > 1 for w in want), "seconds": round(time.time() - t, 1)}
            save("tiles", row)
            print(row, flush=True)


# ---- 數字核對放過的錯誤 ----

KINDS = ("值改掉", "百分比與小數", "百分比去掉百分號", "日期的月與日對調", "日期的數字當成別的數", "兩個對象的值對調", "方向相反")


def sentence(kind: str, rng: random.Random) -> tuple[str, str, str]:
    """（來源、對的陳述、錯的陳述）。"""
    a, b = rng.sample(range(10, 990), 2)
    a, b = a / 10, b / 10
    a, b = max(a, b), min(a, b)
    m, d = rng.sample(range(1, 13), 2)
    return {"值改掉": (f"EX-07 的壓力為 {a} mTorr", f"EX-07 壓力是 {a} mTorr", f"EX-07 壓力是 {b} mTorr"),
            "百分比與小數": (f"良率為 {a}%", f"良率為 {a / 100:.3f}", f"良率為 {b / 100:.3f}"),
            "百分比去掉百分號": (f"良率為 {a}%", f"良率是 {a}%", f"良品有 {a} 片"),
            "日期的月與日對調": (f"2026-{m:02d}-{d:02d} 完成", f"2026/{m}/{d} 完成", f"2026/{d}/{m} 完成"),
            "日期的數字當成別的數": (f"2026-{m:02d}-{d:02d} 完成", f"{m} 月 {d} 日完成", f"共 {d} 台完成"),
            "兩個對象的值對調": (f"EX-07 為 {a}，EX-08 為 {b}", f"EX-07 是 {a}，EX-08 是 {b}", f"EX-07 是 {b}，EX-08 是 {a}"),
            "方向相反": (f"由 {a} 降到 {b}", f"從 {a} 降到 {b}", f"從 {b} 升到 {a}")}[kind]


def misplaced(n: int, calls: list) -> None:
    """對的陳述改錯一處，數字核對放過幾句，又擋下幾句對的。每種 1,000 句。結果幾乎由規則決定，所以各次相同。"""
    from kmp.reading import unsupported
    for seed in range(n):
        rng, row = random.Random(seed), {"seed": seed, "of": 1000, "passed": {}, "blocked_correct": {}}
        for kind in KINDS:
            trio = [sentence(kind, rng) for _ in range(1000)]
            row["passed"][kind] = sum(not unsupported(bad, source) for source, _, bad in trio)
            row["blocked_correct"][kind] = sum(bool(unsupported(good, source)) for source, good, _ in trio)
        save("misplaced", row)
        print(json.dumps(row, ensure_ascii=False), flush=True)


def neardup(n: int, calls: list) -> None:
    """同一份文件改掉一部分的數字，以及同樣寫法但內容無關的文件。報告用 NEAR_DUPLICATE 判斷。"""
    from kmp_platform.report import _shingles
    for k in range(n):
        rng = random.Random(9000 + k)
        text, planted = prose(rng, 60)
        jac = lambda b: round(len((a := _shingles(text)) & (o := _shingles(b))) / len(a | o), 3)
        row = {}
        for share in (0.02, 0.1, 0.25, 0.5, 1.0):
            new = text
            for code, v in rng.sample(planted, max(1, round(len(planted) * share))):
                new = new.replace(f" {v} ", f" {round(v + rng.uniform(1, 9), 1)} ", 1)
            row[f"改 {share:.0%} 的數值"] = jac(new)
        half = text.split("\n\n")
        row |= {"刪掉後半": jac("\n\n".join(half[:len(half) // 2])), "同樣寫法的無關文件": jac(prose(random.Random(9500 + k), 60)[0])}
        save("neardup", {"n": k + 1, "jaccard": row})


LONG = {  # 欄名 -> (要不要逐列成為事實, 值)
    "狀態": (False, ["正常", "待確認", "停用", "維修中"]), "負責單位": (False, ["設備一課", "製程整合部", "品質保證處", "倉儲管理組"]),
    "電子郵件": (False, ["{a}.{b}@example.com"]), "連結": (False, ["https://example.com/docs/{a}/{b}/index.html"]), "地址": (False, ["範例市範例區第{n}路{n}號{n}樓"]),
    "短說明": (True, ["濾網堵塞，已經更換。", "感測器鬆脫，重新鎖緊。", "電源不穩，改接備援。"]),
    "原因": (True, ["冷卻水的流量不足，造成基板的溫度上升。", "閥門的密封圈老化，造成壓力慢慢上升。", "校正的週期太長，量測值因此偏移。"]),
    "對策": (True, ["把冷卻水的流量調高，並且每週檢查一次濾網與管路，連續觀察四週沒有異常後結案。", "更換密封圈，並且把更換的週期由六個月改成四個月，同時更新保養的檢查表。"])}


def longtext(n: int, calls: list) -> None:
    """每種欄 40 列的平均字數，和門檻比較。該逐列的欄低於門檻是漏掉，不該逐列的欄高於門檻是多做。"""
    for k in range(n):
        rng = random.Random(9700 + k)
        word = lambda: "".join(rng.choices("abcdefghijklmnopqrstuvwxyz", k=rng.randint(4, 9)))
        avg = {name: round(sum(len(rng.choice(vals).format(a=word(), b=word(), n=rng.randint(1, 300))) for _ in range(40)) / 40, 1) for name, (_, vals) in LONG.items()}
        save("longtext", {"n": k + 1, "average": avg, "by_threshold": {str(t): {"漏掉": [c for c, v in avg.items() if LONG[c][0] and v <= t],
                                                                               "多做": [c for c, v in avg.items() if not LONG[c][0] and v > t]} for t in (10, 15, 20, 30, 50)}})


if __name__ == "__main__":
    what, n = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 3
    OUT.mkdir(parents=True, exist_ok=True)
    uses_model = what not in ("misplaced", "neardup", "longtext")  # 這三項不呼叫 model
    if uses_model:
        from kmp_platform import control, storage
        if not PROJECT.startswith("formats-"):
            sys.exit("KMP_PROJECT 要以 formats- 開頭")
        control.init()
        if not control.data_project(PROJECT):
            storage.create_project(control.create_data_project(PROJECT, catalog_listed=False))
    calls: list = []
    start = probe(PROJECT, what) if uses_model else None
    record_calls(OUT / f"{what}.calls.jsonl", calls)
    {"pages": pages, "judge": judge, "judge_made": judge_made, "pairs": pairs, "synonyms": synonyms, "tiles": tiles, "misplaced": misplaced, "neardup": neardup, "longtext": longtext}[what](n, calls)
    if uses_model and (end := probe(PROJECT, what)) != start:
        sys.exit(f"{what} 作廢：閘道的設定在中途改變（固定提示的 prompt_tokens {start} → {end}）")
