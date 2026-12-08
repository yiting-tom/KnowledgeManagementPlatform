"""以實際系統只跑 Extract，逐頁記錄整頁解讀（core.extract.page）的輸出，並對照「一律解讀」與「需要時才解讀」[D152]。

  source ~/.config/kmp/gateway.env && export KMP_OCR_URL=… && uv run python -m tests.conformance.page_on_demand [樣本檔名 …]

同一個 project 跑兩次整頁解讀：先 always: true（每頁都看，等同改動前），再用預設（需要時才看）。
第二次沒跳過的頁提示詞相同，從 gateway 的快取取回，所以兩次的輸出可以逐筆比對；第一次的耗時就是每頁的呼叫成本。
呼叫次數與耗時只算真正送出的（快取沒命中的）。
逐頁列出：元素、程式劃出的區塊、整頁解讀的關係（新的，或可推得的及其原因）與 unmatched、是否跳過與原因。
可推得的關係：重複 blocks、order（下游不呈現）、一欄文字的 group（整頁大的背景圖形不算成員）、頁首標題對下方內容的 caption_of（理由見 openspec 的 design.md）。
「有新資訊的頁」：至少一筆關係不是可推得的，或有 unmatched。這些頁在第二次必須都沒被跳過；沒跳過的頁輸出必須完全相同。
寫到 out/page-on-demand.json（plugin 還沒有 always 開關時只量現況，寫到 page-on-demand-before.json）。不經 Densify、Compose、檢索與問答。直接讀資料管理端的儲存，僅供開發時驗證。
"""
import base64
import hashlib
import json
import sys
import time
import uuid

from kmp_platform import control, driver, gateway, pipeline, storage

from ..acceptance.helpers import REPO, SAMPLES

PAGE = "core.extract.page"
page_of = lambda n: n["lineage"]["locators"][0]["page"]
kind = lambda n: n["type"].split("@")[0].split("/")[-1].split(".")[-1]


def extract(name: str) -> float:
    t = time.time()
    while todo := [k for k, st in pipeline.plan(name).items() if st == "pending" and pipeline._plugins[k[0]][0]["stage"] == "extract"]:
        for plugin, unit in todo:
            pipeline.run_unit(name, plugin, unit)
    return time.time() - t


def derivable(p: dict, ns: list[dict], by_id: dict) -> str | None:
    """整頁解讀的一筆關係是否可推得（讀者照順序讀就知道、或下游不呈現）；是則回傳原因。理由見 design.md。ns 是該頁的 record。"""
    ms = p["members"]
    region = lambda i: by_id[i]["lineage"]["locators"][0].get("region")
    program = [set(n["payload"]["members"]) for n in ns if kind(n) == "structure" and n["payload"]["origin"] == "program"]
    placed = [n for n in ns if kind(n) == "text" and region(n["id"])]
    titles = [n for n in placed if n["payload"].get("role") in ("title", "heading")] or [n for n in placed if n["payload"].get("role") not in ("header", "footer")]
    heading = min(titles, key=lambda n: (region(n["id"])[1], region(n["id"])[0]))["id"] if titles else None  # 頁首標題
    background = lambda m: kind(by_id[m]) == "shape" and region(m) and (region(m)[2] - region(m)[0]) * (region(m)[3] - region(m)[1]) >= 0.9
    column = [m for m in ms if not background(m)]  # 整頁大的背景圖形包住一切，不算成員
    stacked = bool(column) and all(kind(by_id[m]) == "text" and region(m) for m in column) and not any(
        region(a)[2] <= region(b)[0] and min(region(a)[3], region(b)[3]) > max(region(a)[1], region(b)[1]) for a in column for b in column)
    if p["kind"] in ("group", "order") and any(set(ms) <= g for g in program):
        return "重複 blocks"
    if p["kind"] == "order":
        return "order 下游不呈現"
    if p["kind"] == "group" and stacked:
        return "一欄文字的同一組"
    if p["kind"] == "caption_of" and ms[0] == heading and all(region(m) and region(m)[1] >= region(heading)[3] - 0.01 for m in ms[1:]):
        return "頁首標題說明下方內容"
    return None


def snapshot(key: str, seconds: dict) -> dict:
    """每頁：元素、blocks、整頁解讀的輸出、跳過的原因、呼叫次數與耗時。"""
    nodes = storage.records(key, "extract")
    by_id = {n["id"]: n for n in nodes}
    label = lambda i: f"{kind(by_id[i])}:{' '.join(str(by_id[i]['payload'].get('text') or by_id[i]['payload'].get('name') or '').split())[:24]}"
    run = next(r for r in storage.runs(key, "extract") if r["plugin"] == PAGE)
    skips = {c["target"]: c["detail"] for c in run["checks"] if c["code"] == "page_not_read"}
    pages = {}
    for n in nodes:  # 範本內容每頁一個 locator：歸到每一頁，用該頁的位置 [D154]
        for loc in n["lineage"]["locators"]:
            pages.setdefault(loc["page"], []).append({**n, "lineage": {**n["lineage"], "locators": [loc]}})
    out = {}
    for page, ns in sorted(pages.items()):
        by_id = by_id | {n["id"]: n for n in ns}
        image = next((n for n in ns if kind(n) == "page_image"), None)
        if image is None:
            continue
        mine = [n for n in ns if n["version"]["producer"]["plugin"] == PAGE]
        rels = []
        for n in mine:
            if kind(n) != "structure":
                continue
            p, ms = n["payload"], n["payload"]["members"]
            dup = derivable(p, ns, by_id)
            rels.append({"kind": p["kind"], "members": [label(m) for m in ms], "note": p.get("note"), "dup": dup,
                         "key": [p["kind"], sorted(ms), p.get("note")], "ids": ms})
        unmatched = [n["payload"]["text"] for n in mine if kind(n) == "figure"]
        sec = seconds.get(image["payload"]["asset"].removeprefix("assets/"))
        out[page] = {"elements": sorted(kind(n) for n in ns if "region" in n["lineage"]["locators"][0] and kind(n) not in ("page_image",)),
                     "blocks": sorted(n["payload"]["kind"] for n in ns if kind(n) == "structure" and n["payload"]["origin"] == "program"),
                     "relations": rels, "unmatched": unmatched, "new": any(not r["dup"] for r in rels) or bool(unmatched), "any": bool(rels or unmatched),
                     "skipped": skips.get(image["id"]), "calls": sec[1] if sec else 0, "seconds": round(sec[0], 1) if sec else 0}
    return out


def main(*samples: str) -> int:
    system, seconds, report, problems = driver.make(), {}, {}, 0
    real = gateway._post

    def post(url, data, headers):  # 只在快取沒命中時才會送出：每頁真正的呼叫次數與耗時，以頁面影像的雜湊對到 page_image 的 asset
        t = time.time()
        result = real(url, data, headers)
        body = json.loads(data) if url.endswith("/chat/completions") else {}
        if body.get("response_format", {}).get("json_schema", {}).get("name") == "layout":
            k = hashlib.sha256(base64.b64decode(body["messages"][0]["content"][1]["image_url"]["url"].split(",", 1)[1])).hexdigest()
            s, c = seconds.get(k, (0, 0))
            seconds[k] = (s + time.time() - t, c + 1)
        return result
    gateway._post = post

    for sample in samples or ("sample-01.pptx", "sample-02.pptx", "sample-03.pptx"):
        name = f"dp-pod-{uuid.uuid4().hex[:8]}"
        system.create_data_project(name, catalog_listed=False)
        system.upload(name, SAMPLES / sample, classification="C", owner="conformance")
        switch = "always" in pipeline._plugins[PAGE][2]  # 改動前的 plugin 沒有這個開關：只量現況
        if switch:
            pipeline.set_profile(name, {PAGE: {"always": True}}, by="conformance")
        seconds.clear()
        t = extract(name)
        print(f"== {sample}（{name}）：Extract {t:.0f}s")
        key = control.data_project(name)["key"]
        failed = [(r["plugin"], [c["code"] for c in r["checks"] if c["level"] == "error"]) for r in storage.runs(key, "extract") if r["status"] != "ok"]
        if failed or not any(r["plugin"] == PAGE for r in storage.runs(key, "extract")):
            print(f"  Extract 有部件失敗或整頁解讀沒有執行：{failed}")
            problems += 1
            continue
        always = snapshot(key, seconds)  # 第一次的紀錄要先取：第二次會取代現行輸出
        demand = always
        if switch:
            seconds.clear()
            pipeline.set_profile(name, {}, by="conformance")
            extract(name)
            demand = snapshot(key, seconds)
        for page, a in always.items():
            d = demand[page]
            lost = [r for r in a["relations"] if r["key"] not in [x["key"] for x in d["relations"]]] + [u for u in a["unmatched"] if u not in d["unmatched"]]
            extra = [r for r in d["relations"] if r["key"] not in [x["key"] for x in a["relations"]]] + [u for u in d["unmatched"] if u not in a["unmatched"]]
            miss = a["new"] and d["skipped"]
            if d["skipped"]:  # 跳過的頁少掉的輸出是預期的（都屬於可推得的），另外列出；沒跳過的頁必須完全相同
                lost, extra = [], []
            problems += bool(miss or lost or extra)
            rels = "；".join(f"{r['kind']}{'（' + r['dup'] + '）' if r['dup'] else ''} {'、'.join(r['members'])}{'（' + r['note'] + '）' if r['note'] else ''}" for r in a["relations"])
            print(f"  第 {page:>2} 頁 {'新資訊' if a['new'] else '無新資訊'} {'跳過：' + d['skipped'] if d['skipped'] else '解讀'}"
                  f"｜元素 {','.join(a['elements'])}｜blocks {','.join(a['blocks']) or '—'}｜{a['calls']} 次 {a['seconds']}s"
                  f"\n      關係：{rels or '—'}\n      unmatched：{' / '.join(a['unmatched']) or '—'}"
                  + (f"\n      !! 消失：{lost}" if lost else "") + (f"\n      !! 多出：{extra}" if extra else "") + ("\n      !! 有新資訊卻被跳過" if miss else ""))
        n, skipped = len(always), sum(bool(d["skipped"]) for d in demand.values())
        saved = sum(always[p]["seconds"] for p, d in demand.items() if d["skipped"])
        calls = sum(always[p]["calls"] for p, d in demand.items() if d["skipped"])
        print(f"  小計：{n} 頁，有任何輸出 {sum(a['any'] for a in always.values())} 頁，有新資訊 {sum(a['new'] for a in always.values())} 頁；跳過 {skipped} 頁，省下 {calls} 次呼叫、{saved:.1f}s"
              f"（一律解讀共 {sum(a['calls'] for a in always.values())} 次、{sum(a['seconds'] for a in always.values()):.1f}s）")
        report[sample] = {"project": name, "always": always, "on_demand": demand}
    (REPO / "out").mkdir(exist_ok=True)
    (REPO / "out" / f"page-on-demand{'' if switch else '-before'}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
