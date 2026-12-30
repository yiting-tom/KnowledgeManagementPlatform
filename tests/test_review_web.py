"""校驗網頁的 API [D292]：每個操作、重送、內容改變時拒絕、背景工作、存取檢查、不可信的內容，與 16 種格式的左邊畫面。

model 與 OCR 用 samples/review_demo 的替身。結束時刪掉自己建的 project。畫面的操作另外用瀏覽器檢查，不在這裡。
"""
import json
import re
import threading
import time
from pathlib import Path
from urllib.parse import quote

import pytest
from starlette.testclient import TestClient

from kmp import office
from kmp_platform import artifact, control, gateway, mcp_server, pipeline, preview, review, review_web, storage
from samples.pipeline import run as runner
from samples.review_demo import demo, evaluate

from .acceptance.helpers import uniq
from .test_gen_all_formats import text_layer

FORMATS = runner.REPO / "samples" / "all-formats"
HOST = "http://127.0.0.1:8788"


@pytest.fixture(scope="module")
def patch():
    with pytest.MonkeyPatch.context() as mp:
        try:
            control.init()
        except Exception as exc:
            pytest.skip(f"儲存未啟動（docker compose -f deploy/compose.yaml up -d）：{type(exc).__name__}")
        mp.setattr(pipeline, "_plugins", {})
        mp.delenv("KMP_EMBED_URL", raising=False)
        for name in ("call", "ocr", "table", "document"):
            mp.setattr(gateway, name, getattr(demo, name))
        mp.setattr(demo, "fake", lambda: None)
        yield mp


@pytest.fixture(scope="module")
def site(patch, tmp_path_factory):
    """示範資料，已經發佈並開放校驗前的版本，政策是 all。"""
    project = uniq("review")
    try:
        demo.build(project)
        web = review_web.app(project, runner.artifacts(project), tmp_path_factory.mktemp("state"))
        yield web
    finally:
        demo.clean(project)


def client(web, **kw):
    return TestClient(web, base_url=HOST, **kw)


@pytest.fixture
def web(site):
    return client(site)


def get(web, path, status=200):
    res = web.get("/api" + path)
    assert res.status_code == status, res.text
    return res.json()


def post(web, path, body, status=None):
    status, res = status or (202 if path == "/jobs" else 200), web.post("/api" + path, json=body)
    assert res.status_code == status, res.text
    return res.json()


def page_of(web, filename, n=1):
    source = next(f["source"] for f in get(web, "/project")["files"] if f["filename"] == filename)
    return source, get(web, f"/pages/{source}/{n}")["records"]


def said(r):
    p = r.get("current") or r["payload"]
    return p.get("text") or p.get("statement") or ""


def decide(r, action="approve", value=None, **more):
    return {"target_id": r["id"], "fingerprint": r["fingerprint"], "action": action, "reason": "測試", "reviewer": "測試員", "seen_at": (r["decision"] or {}).get("at"),
            **({"value": value} if value else {}), **more}


def send(web, decisions=(), additions=(), rid=None, status=200):
    return post(web, "/reviews", {"schema_version": "1", "review_id": rid or uniq("r"), "decisions": list(decisions), "additions": list(additions)}, status)


def finish(web):
    for _ in range(600):
        job = get(web, "/job")["job"]
        if job["state"] != "running":
            return job
        time.sleep(0.1)
    raise AssertionError("工作沒有結束")


# ---- 提交 ----

def test_replay_and_conflicts(web, site):
    source, records = page_of(web, "交接事項.md")
    facts = [r for r in records if r["kind"] == "fact"]
    assert facts and all(r["status"] == "todo" and r["needed"] for r in facts)
    assert {r["status"] for r in records if r["stage"] == "extract"} == {"program"}
    rid, one = uniq("r"), decide(facts[0])
    first = send(web, [one], rid=rid)
    assert first["accepted"] == 1 and not first["errors"]
    count = lambda: len(review.decisions(site.inner.state.site.project))
    n = count()
    again = send(web, [one], rid=rid)
    assert again["repeated"] and {k: again[k] for k in first} == first and count() == n  # 重送只處理一次
    send(web, [decide(facts[1])], rid=rid, status=409)  # 同一個 review_id，不同的內容
    stale = send(web, [one, decide(facts[1]) | {"fingerprint": "sha256:0"}, decide(facts[2])])  # 逐筆回報：前兩筆拒絕，第三筆收下
    assert stale["accepted"] == 1 and [e["code"] for e in stale["errors"]] == ["changed", "changed"]
    page = {r["id"]: r for r in page_of(web, "交接事項.md")[1]}
    assert (page[facts[1]["id"]]["status"], page[facts[2]["id"]]["status"]) == ("todo", "human")
    # 別人先改正之後，拿舊畫面按通過不會把改正收回
    r = facts[1]
    send(web, [decide(r, "correct", r["payload"] | {"text": "改正的句子。"})])
    assert send(web, [decide(r)])["errors"][0]["code"] == "changed"
    now = {x["id"]: x for x in page_of(web, "交接事項.md")[1]}[r["id"]]
    assert now["current"]["text"] == "改正的句子。" and now["decision"]["action"] == "correct"
    send(web, [decide(now)])  # 收回
    assert "current" not in {x["id"]: x for x in page_of(web, "交接事項.md")[1]}[r["id"]]


def test_replay_after_a_crash(web, site, monkeypatch):
    """決定寫進資料庫之後、記下結果之前停止：重送時補完，不重複。"""
    r = next(r for r in page_of(web, "交接事項.md")[1] if r["kind"] == "text" and not r["decision"])
    rid, real, calls = uniq("r"), review_web._write, []

    def write(path, data):
        calls.append(path)
        if len(calls) == 2:
            raise OSError("停電")
        real(path, data)
    monkeypatch.setattr(review_web, "_write", write)
    send(web, [decide(r)], rid=rid, status=500)
    monkeypatch.setattr(review_web, "_write", real)
    n = len(review.decisions(site.inner.state.site.project))
    assert send(web, [decide(r)], rid=rid)["accepted"] == 1
    assert len(review.decisions(site.inner.state.site.project)) == n


def test_bad_submissions(web):
    source, records = page_of(web, "備品庫存.xlsx")
    table = next(r for r in records if r["kind"] == "table")
    for body in ({}, {"review_id": "x"}, {"review_id": 1, "decisions": [{}]}, {"review_id": "x", "decisions": ["a"]}, {"review_id": "x", "decisions": {"a": 1}}, {"review_id": "x", "schema_version": "9", "decisions": [{}]}):
        post(web, "/reviews", body, 400)
    odd = send(web, [{}, {"target_id": 3}, decide(table, "delete"), decide(table) | {"reviewer": ""}, decide(table) | {"reason": " "}])
    assert odd["accepted"] == 0 and len(odd["errors"]) == 5
    cells = table["payload"]["cells"]
    broken = [c | {"col": c["col"] + 1} if (c["row"], c["col"]) == (1, 4) else c for c in cells]
    assert send(web, [decide(table, "correct", table["payload"] | {"cells": broken})])["errors"][0]["code"] in ("cell", "refused")
    assert send(web, [], [{"source": source, "type": "core/node.text@0", "payload": {}, "locator": {"page": 1}, "reason": "漏讀", "reviewer": "測試員"}, {"source": "v_000000000000"}])["accepted"] == 0
    assert web.post("/api/reviews", content=b"{", headers={"content-type": "application/json"}).status_code == 400
    assert web.post("/api/reviews", content=b"{}", headers={"content-type": "text/plain"}).status_code == 415
    get(web, "/pages/v_000000000000/1", 404)
    get(web, f"/pages/{source}/99", 404)
    get(web, f"/records/{source}/n-{'0' * 32}", 404)


def test_cell_errors_name_the_cell():
    assert review_web.Site._explain("第 2 列第 3 欄：不能改") == {"code": "cell", "row": 1, "col": 2}


# ---- 整個流程 ----

def test_from_review_to_agent(web, site, monkeypatch):
    s = site.inner.state.site
    assert get(web, "/gate")["ready"] is False
    post(web, "/jobs", {"kind": "publish", "by": "測試員"})
    job = finish(web)
    assert job["state"] == "failed" and "還不能發佈" in job["message"]  # 平台自己擋下，不靠畫面
    # 改正、刪掉、補上
    _, plate = page_of(web, "空壓機銘牌.png")
    ocr = next(r for r in plate if r["kind"] == "ocr")
    fix = lambda text: text.replace("13.5 A", "18.5 A")
    res = send(web, [decide(ocr, "correct", ocr["payload"] | {"text": fix(ocr["payload"]["text"]), "lines": [l | {"text": fix(l["text"])} for l in ocr["payload"]["lines"]]})])
    assert not res["errors"], res
    after = page_of(web, "空壓機銘牌.png")[1]
    assert all(r["stale"] for r in after if r["kind"] in ("figure", "fact"))  # 由它寫出的內容套用後才重寫，現在不用看
    _, slide = page_of(web, "冷卻水泵週報.pptx", 3)
    made_up = next(r for r in slide if "客戶驗收" in said(r))
    send(web, [decide(made_up, "reject")])
    scan, _ = page_of(web, "空壓機巡檢掃描.pdf", 2)
    added = send(web, [], [{"source": scan, "type": "core/node.text@0", "payload": {"origin": "native", "role": "body", "text": demo.WARNING},
                            "locator": {"page": 2, "region": [0.09, 0.22, 0.8, 0.29]}, "reason": "漏讀", "reviewer": "測試員"}])
    assert added["accepted"] == 1 and any(r["by_human"] and r["id"] == added["additions"][0]["id"] for r in page_of(web, "空壓機巡檢掃描.pdf", 2)[1])
    # 套用。進行中時不能開始另一個
    real, go = pipeline.run_rounds, threading.Event()

    def slow(project):
        go.wait(30)
        yield from real(project)
    monkeypatch.setattr(pipeline, "run_rounds", slow)
    started = post(web, "/jobs", {"kind": "apply", "by": "測試員"})["job"]
    assert started["state"] == "running" and get(web, "/job")["job"]["state"] == "running"
    post(web, "/jobs", {"kind": "publish", "by": "測試員"}, 409)
    assert review_web.Site(s.project, s.artifacts, s.dir.parent).job()["state"] == "running"  # 另一個伺服器也看得到它在跑
    go.set()
    job = finish(web)
    assert job["state"] == "done" and job["new"] and job["steps"], job
    over = get(web, "/project")
    assert sum(p["new"] for f in over["files"] for p in f["pages"]) and over["unconfirmed"] == 0
    # 全部看完才能發佈
    left = get(web, "/gate")
    assert not left["ready"] and left["pages"] and left["waiting"] == 0
    rows = [r for f in over["files"] for p in f["pages"] for r in get(web, f"/pages/{f['source']}/{p['page']}")["records"]]
    topics = get(web, "/topics")["topics"]
    rows += [x for t in topics for x in (t, *t["points"]) if x["id"]]
    send(web, [decide(r) for r in {r["id"]: r for r in rows if r["editable"] and not r["decision"]}.values()])
    assert get(web, "/gate")["ready"]
    post(web, "/jobs", {"kind": "publish", "by": "測試員"})
    job = finish(web)
    assert job["state"] == "done", job
    name, version = next(iter(job["versions"].items()))
    before = artifact.resolve(name)["version"]
    assert before != version  # 發佈不等於開放
    post(web, "/releases", {"artifact": name, "version": "nope-b1", "by": "測試員"}, 409)
    post(web, "/releases", {"artifact": "other/knowledge", "version": version, "by": "測試員"}, 404)
    post(web, "/releases", {"artifact": name, "version": version, "by": "測試員"})
    assert artifact.resolve(name)["version"] == version
    # agent 的查詢函式讀到新的值
    got = post(web, "/compare", {"artifact": name, "left": before, "right": version, "tool": "search", "args": {"part": "evidence", "text": "額定電流", "top_k": 3}})
    left, right = (" ".join(r["text"] for r in got[k]["rows"]) for k in ("left", "right"))
    assert "13.5 A" in left and "18.5 A" not in left and "18.5 A" in right and "13.5 A" not in right
    assert any(r["same"] for r in got["left"]["rows"]) or any(not r["same"] for r in got["left"]["rows"])
    post(web, "/compare", {"artifact": name, "left": before, "right": version, "tool": "read", "args": {}}, 400)
    post(web, "/compare", {"artifact": name, "left": before, "right": version, "tool": "search", "args": {"artifact": "x"}}, 400)
    d = get(web, f"/diff?artifact={quote(name)}&left={before}&right={version}")
    assert not any(c["before"] and c["after"] and review_web.unmarked(c["before"]) == review_web.unmarked(c["after"]) for c in d["changes"])
    # 人看過的不再寫「未經審核」。紀錄不變，校驗前的版本也不變。平台加工的部件（檢索與主題頁）一起改
    marked = lambda v: [json.dumps(i["payload"], ensure_ascii=False) for i in review_web.snapshot(name, v) if i["part"] in ("topics", "insights")]
    assert marked(before) and all("未經審核" in t or '"review": "none"' in t for t in marked(before))
    assert marked(version) and not any("未經審核" in t or '"review": "none"' in t for t in marked(version))
    assert any("已經人工審核" in t for t in marked(version))
    assert all("已經人工審核" not in json.dumps(r["payload"], ensure_ascii=False) for r in storage.records(s.key, "compose"))
    hits = [h for v in (before, version) for h in mcp_server.search(f"{name}@{v}", part="rag_chunks", text="未經審核 人工審核 重點", top_k=20)["items"]]
    old = [h["content"]["text"] for h in hits if h["review"] == "human-reviewed" and "未經審核" in h["content"]["text"]]
    assert not old, old
    gone = next(c for c in d["changes"] if c["before"] and "客戶驗收" in c["before"] and c["part"] == "evidence")
    assert gone["after"] is None and [b["action"] for b in gone["because"]] == ["reject"] and d["same"] > 0
    assert next(c for c in d["changes"] if c["part"] == "evidence" and c["after"] and "E-41" in c["after"])["because"][0]["added"]


def test_people_can_submit_while_a_version_is_built(web, monkeypatch):
    """算向量可能要二十幾分鐘。這段時間仍可以送出決定，也可以看頁面。"""
    inside, go = threading.Event(), threading.Event()

    def build(name):
        inside.set()
        assert go.wait(30)
        return "x"
    monkeypatch.setattr(artifact, "publish_parts", lambda *a: None)
    monkeypatch.setattr(artifact, "build", build)
    post(web, "/jobs", {"kind": "publish", "by": "測試員"})
    try:
        assert inside.wait(30)
        got = {}
        _, records = page_of(web, "交接事項.md")
        t = threading.Thread(target=lambda: got.update(send(web, [decide(next(r for r in records if r["editable"]))])), daemon=True)
        t.start()
        t.join(10)
        assert got.get("accepted") == 1, "發佈擋住了提交"
    finally:
        go.set()
    assert finish(web)["state"] == "done"


def test_job_left_by_a_stopped_server(web, site):
    s = site.inner.state.site
    s._save({"id": "x", "kind": "apply", "state": "running", "at": review_web._now(), "steps": [], "message": ""})
    job = get(web, "/job")["job"]
    assert job["state"] == "interrupted" and job["ended"] and "停止" in job["message"]
    post(web, "/jobs", {"kind": "other", "by": "測試員"}, 400)
    post(web, "/jobs", {"kind": "apply"}, 400)


def test_timing_is_local(web, site):
    source, _ = page_of(web, "交接事項.md")
    for event, seconds in (("open", 0), ("leave", 3.5), ("open", 0), ("pass", 2)):
        post(web, "/timing", {"event": event, "source": source, "page": 1, "reviewer": "甲", "seconds": seconds})
    post(web, "/timing", {"event": "other", "source": source, "page": 1}, 400)
    t = next(t for t in get(web, "/timing")["pages"] if t["reviewer"] == "甲")
    assert (t["seconds"], t["opened"], bool(t["passed_at"])) == (5.5, 2, True)


# ---- 存取檢查 ----

def test_host_and_origin(site, web):
    assert web.get("/").status_code == 200
    for host in ("evil.example", "evil.example:8788", "127.0.0.1.evil.example", "[", "192.0.2.7:8788"):
        assert web.get("/api/project", headers={"host": host}).status_code == 421, host
    body = {"event": "open", "source": "x", "page": 1}
    assert web.post("/api/timing", json=body, headers={"origin": HOST}).status_code == 200
    for bad in ({"origin": "http://evil.example"}, {"origin": "null"}, {"origin": "http://127.0.0.1:9999"}, {"sec-fetch-site": "cross-site"}, {"sec-fetch-site": "same-site"}):
        assert web.post("/api/timing", json=body, headers=bad).status_code == 403, bad
    h = web.get("/").headers
    assert "default-src 'none'" in h["content-security-policy"] and "unsafe" not in h["content-security-policy"] and h["x-content-type-options"] == "nosniff"


def test_token(site):
    s = site.inner.state.site
    with pytest.raises(ValueError):
        review_web.app(s.project, s.artifacts, s.dir.parent, local=False)
    with pytest.raises(ValueError):
        review_web.app(s.project, s.artifacts, s.dir.parent, local=False, token="short")
    token = "t" * 32
    web = client(review_web.app(s.project, s.artifacts, s.dir.parent, local=False, token=token, names=("review.internal",)))
    assert web.get("/").status_code == 200 and web.get("/app.js").status_code == 200  # 畫面本身沒有資料
    for path in ("/api/project", "/api/job", "/api/openapi.json", "/api/files/x"):
        assert web.get(path).status_code == 401, path
    assert web.get("/api/project?token=" + token).status_code == 401  # 權杖不能放在網址的查詢參數
    assert web.get("/api/project", headers={"authorization": "Bearer no"}).status_code == 401
    assert web.get("/api/project", headers={"authorization": f"Bearer {token}", "host": "review.internal"}).status_code == 200
    assert web.get("/api/project", headers={"authorization": f"Bearer {token}", "host": "evil.example"}).status_code == 421
    assert web.post("/api/session", headers={"authorization": "Bearer no"}).status_code == 401
    res = web.post("/api/session", headers={"authorization": f"Bearer {token}"})
    assert res.status_code == 200 and "HttpOnly" in res.headers["set-cookie"] and token not in res.headers["set-cookie"]
    assert web.get("/api/project").status_code == 200  # 帶 cookie


def test_page_uses_no_unsafe_html(web):
    js, html = web.get("/app.js").text, web.get("/").text
    assert not re.search(r"\.(innerHTML|outerHTML)|insertAdjacentHTML|document\.write|\beval\(|new Function", js)
    assert "https://" not in js + html + web.get("/app.css").text and not re.search(r"<script(?! src=\"/)|\son\w+=|\sstyle=", html)


def test_openapi_covers_every_route(web):
    spec = get(web, "/openapi.json")
    paths = {re.sub(r":\w+", "", r.path) for r in review_web.ROUTES if r.include_in_schema}
    assert set(spec["paths"]) == paths and all(op.get("summary") for p in spec["paths"].values() for op in p.values())


# ---- 左邊的畫面 ----

@pytest.fixture(scope="module")
def formats(patch, tmp_path_factory):
    """16 種格式各一份，加上內容惡意的檔。只讀取，不寫事實。"""
    project, folder = uniq("review-fmt"), tmp_path_factory.mktemp("files")
    evil = "<img src=x onerror=alert(1)>"
    (folder / f"{evil[:9]} 'x' 惡意.md").write_text(f"# {evil}\n\n<script>alert(1)</script>\n\n=HYPERLINK(1)\n", encoding="utf-8")
    (folder / "惡意.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="300" height="200" onload="alert(1)"><script>alert(1)</script><rect width="200" height="99" fill="red"/><text x="9" y="50" font-size="30">OK</text></svg>', encoding="utf-8")
    paths = [*(p for p in sorted(FORMATS.iterdir()) if p.suffix not in (".json", "")), *sorted(folder.iterdir())]
    if not office.find():
        paths = [p for p in paths if p.suffix not in (".ppt", ".xls")]
    names = ["extract_pptx", "extract_pdf", "extract_text", "extract_image", "extract_sheet"]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(gateway, "document", lambda project, engine, data, media_type, **_: text_layer(engine, data, media_type) | {"width": 1, "height": 1})
        for n in names:
            pipeline.install_plugin(runner.REPO / "plugins" / n)
        mp.setattr(pipeline, "_plugins", {k: v for k, v in pipeline._plugins.items() if k in {pipeline.load_package(runner.REPO / "plugins" / n)[0]["name"] for n in names}})
        try:
            storage.create_project(control.create_data_project(project, catalog_listed=False))
            assert not runner.upload(project, list(map(str, paths)))
            failed = [r for _, done, _ in pipeline.run_rounds(project) for r in done if r["status"] != "ok"]
            assert not failed, failed
            yield client(review_web.app(project, {}, tmp_path_factory.mktemp("state")))
        finally:
            runner.clean(project)


def original(web, source, page):
    for _ in range(900):
        got = get(web, f"/pages/{source}/{page}/original")
        if got["state"] != "working":
            return got
        time.sleep(0.1)
    raise AssertionError("畫面沒有轉好")


squash = lambda s: re.sub(r"\s+", "", s)


def test_every_format_has_a_picture_that_matches(formats):
    files = get(formats, "/project")["files"]
    exts = {f["filename"].rsplit(".", 1)[1] for f in files}
    assert exts >= {"csv", "jpeg", "jpg", "md", "pdf", "png", "pptx", "svg", "tif", "tiff", "txt", "webp", "xlsm", "xlsx"}
    checked = {}
    for f in files:
        ext = f["filename"].rsplit(".", 1)[1]
        for p in f["pages"]:
            left = original(formats, f["source"], p["page"])
            assert left["state"] == "ready", (f["filename"], left)
            records = get(formats, f"/pages/{f['source']}/{p['page']}")["records"]
            assert left["missed"] == [] or ext in ("pdf", "pptx", "ppt", "md"), (f["filename"], left["missed"])
            if left["kind"] == "image":
                res = formats.get(left["image"])
                assert res.status_code == 200 and res.headers["content-type"] in ("image/png", "image/jpeg", "image/webp")  # 從不給 svg
                site = formats.app.inner.state.site
                shown = site._ready(f["source"], site.book())
                words = next(x for x in shown[0] if x["page"] == p["page"])["words"] if shown else []
                for r in records:
                    for place in r["places"]:
                        if words and r["kind"] == "text" and "region" in place and r["payload"].get("role") != "notes":
                            x0, y0, x1, y1 = place["region"]
                            inside = squash("".join(w[4] for w in words if x0 - .02 <= (w[0] + w[2]) / 2 <= x1 + .02 and y0 - .02 <= (w[1] + w[3]) / 2 <= y1 + .02))
                            want = set(squash(said(r)))
                            assert len(want & set(inside)) >= 0.8 * len(want), (f["filename"], said(r), inside)
                            checked[ext] = checked.get(ext, 0) + 1
            elif left["kind"] == "grid":
                rows = {n: v for n, v in left["rows"]}
                for r in records:
                    m = r["kind"] == "table" and re.match(r"([A-Z]+)(\d+)", r["places"][0].get("range", ""))
                    if m:
                        head = next(c["text"] for c in r["payload"]["cells"] if (c["row"], c["col"]) == (0, 0))
                        assert squash(rows[int(m[2])][ord(m[1]) - 65]) == squash(head), f["filename"]
                        checked[ext] = checked.get(ext, 0) + 1
            else:
                for r in records:
                    if r["payload"].get("origin") != "program" and r["kind"] == "text":
                        a, b = r["places"][0]["lines"]
                        block = squash("".join(left["lines"][a - left["first"]:b - left["first"] + 1]))
                        assert squash(said(r))[:20] in re.sub(r"[#*\-`]", "", block) or squash(said(r))[:20] in block, (f["filename"], said(r), block)
                        checked[ext] = checked.get(ext, 0) + 1
    want = {"csv", "md", "pdf", "pptx", "txt", "xlsm", "xlsx"} | ({"ppt", "xls"} if office.find() else set())
    assert set(checked) == want, checked  # 影像的 7 種直接用讀取時的影像，位置一定相同


def test_hostile_content_is_only_data(formats):
    files = get(formats, "/project")["files"]
    bad = next(f for f in files if "惡意.md" in f["filename"])
    n = bad["pages"][0]["page"]
    left = original(formats, bad["source"], n)
    assert left["lines"][2] == "<script>alert(1)</script>"  # 原樣當成文字給畫面
    assert [m["line"] for m in left["missed"]] == [1, 3]  # 讀取時略過了 HTML，所以標成右邊找不到
    assert any("=HYPERLINK" in said(r) for r in get(formats, f"/pages/{bad['source']}/{n}")["records"])
    res = formats.get(f"/api/files/{bad['source']}")
    assert res.headers["content-type"] == "application/octet-stream" and res.headers["content-disposition"].startswith("attachment") and "<" not in res.headers["content-disposition"]
    svg = next(f for f in files if f["filename"] == "惡意.svg")
    left = original(formats, svg["source"], 1)
    assert left["state"] == "ready" and formats.get(left["image"]).content.startswith(b"\x89PNG")
    assert formats.get("/api/assets/" + "0" * 64).status_code == 404 and formats.get("/api/assets/../../x").status_code == 404


def test_without_libreoffice_says_why(formats, monkeypatch, tmp_path):
    site = formats.app.inner.state.site
    monkeypatch.setenv("KMP_NO_TOOLS", "1")
    monkeypatch.setattr(site, "pages_dir", tmp_path)
    source = next(f["source"] for f in get(formats, "/project")["files"] if f["filename"].endswith(".pptx"))
    left = original(formats, source, 1)
    assert left["state"] == "failed" and len(left["message"]) > 10 and "Traceback" not in left["message"]
    assert formats.get(f"/api/files/{source}").status_code == 200  # 還是可以下載原檔
    assert not list(tmp_path.glob("*/pages.json"))  # 失敗不快取
    monkeypatch.delenv("KMP_NO_TOOLS")
    if office.find():
        assert get(formats, f"/pages/{source}/1/original?retry=1")["state"] == "working" and original(formats, source, 1)["state"] == "ready"


def test_broken_file_is_refused(tmp_path):
    for ext in ("pdf", "pptx", "xlsx"):
        with pytest.raises(preview.safety.Rejected):
            preview.pages(b"not a real file", ext, tmp_path)


# ---- 評測程式 ----

def test_aas_json_says_how_to_compare(tmp_path):
    with pytest.raises(preview.safety.Rejected, match="AAS 工具"):
        preview.pages((runner.REPO / "samples" / "aas" / "pump-line.json").read_bytes(), "json", tmp_path)


def test_evaluate_marks_answers():
    q = {q["error"]: q for q in evaluate.QUESTIONS if q["error"]}
    assert evaluate.right(q["E1"], "18.5 A") and not evaluate.right(q["E1"], "13.5 A") and not evaluate.right(q["E1"], "18.5 或 13.5")
    assert evaluate.right(q["E7"], "文件沒有寫") and not evaluate.right(q["E7"], "已經通過客戶驗收")
    seen = {"a": {("空壓機銘牌.png", 1)}, "b": {("交接事項.md", 1)}}
    assert evaluate.cited(q["E1"], ["a"], seen) and not evaluate.cited(q["E1"], ["b"], seen) and not evaluate.cited(q["E1"], ["a", "made-up"], seen) and not evaluate.cited(q["E1"], [], seen)
    assert evaluate.parse('```json\n{"answer": "x"}\n```') and evaluate.parse('{"tool": "discover"}') is None and evaluate.parse("[]") is None


def test_review_mark_only_changes_its_own_place():
    from kmp_platform.artifact import _marked
    rec = lambda payload, plugin="core.compose.knowledge": {"payload": payload, "version": {"producer": {"plugin": plugin}}}
    quote_ = "原文寫著（模型綜合，未經審核）"
    p = {"part": "insights", "text": f"# 重點（程式彙整，未經審核）（含 OCR 讀取的文字）\n\n{quote_}"}
    assert _marked(rec(p), False) is p and _marked(rec(p, "acme.compose"), True) is p
    assert _marked(rec(p), True)["text"] == f"# 重點（程式彙整，已經人工審核）（含 OCR 讀取的文字）\n\n{quote_}"
    e = {"part": "evidence", "text": quote_}
    assert _marked(rec(e), True) == e
    n = {"key": "a", "props": {"title": "a", "review": "none", "description": f"{quote_}。（模型綜合，未經審核）（含圖片判讀的數字）"}}
    assert _marked(rec(n), True)["props"] == {"title": "a", "review": "human-reviewed", "description": f"{quote_}。（模型綜合，已經人工審核）（含圖片判讀的數字）"}
    assert n["props"]["review"] == "none"
