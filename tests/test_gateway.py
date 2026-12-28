"""gateway 的成批 embedding（D246）、服務中斷時的等待與重試（D247）、OCR 引擎不符（D263）。

需要 deploy/compose.yaml 的儲存，未啟動時略過。模型、OCR、embedding 都是測試行程內的假服務。不呼叫 model。
"""
import hashlib
import json
import urllib.error
from http.server import BaseHTTPRequestHandler

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from kmp_platform import access, agent_runtime, artifact, control, gateway, mcp_server, pipeline, report, services, storage
from kmp_platform.config import pg
from samples.pipeline import run as runner

from .acceptance.helpers import REPO, SAMPLES, uniq
from .test_platform import _mini, stores  # noqa: F401（stores 是 fixture）
from .test_release import PARTS, _records, art  # noqa: F401（art 是 fixture）
from .test_services import _output, _runrow, _serve, age, core  # noqa: F401（core 是 fixture）

OK = object()
DROP = object()  # 收到請求後直接斷線：閘道重啟時的樣子


def vector(text):
    return [float(len(text)), float(sum(map(ord, text)) % 997)]


@pytest.fixture
def remote(monkeypatch):
    """假的 LLM 與 embedding 服務。plan 是接下來每個請求的結果（OK、DROP、狀態碼），用完後照 default。sent 是每次收到的 embedding 文字。"""
    class Remote:
        plan, default, sent, chats, model, short = [], OK, [], 0, "bge-m3", 0

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            result = Remote.plan.pop(0) if Remote.plan else Remote.default
            if self.path == "/embed":
                Remote.sent.append(body["texts"])
                reply = {"model": Remote.model, "vectors": [vector(t) for t in body["texts"]][Remote.short:]}
            else:
                Remote.chats += 1
                reply = {"model": "m", "choices": [{"message": {"content": "回答"}}]}
            if result is DROP:
                self.close_connection = True
                return
            data = json.dumps(reply if result is OK else {"error": "synthetic"}).encode()
            self.send_response(200 if result is OK else result)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass
    server, url = _serve(Handler)
    for name in ("KMP_EMBED_URL", "KMP_GATEWAY_URL"):
        monkeypatch.setenv(name, url)
    monkeypatch.setenv("KMP_GATEWAY_KEY", "synthetic")
    monkeypatch.delenv("KMP_EMBED_MODEL", raising=False)
    monkeypatch.setattr(gateway, "RETRY_WAITS", (0, 0))
    monkeypatch.setattr(gateway, "OUTAGE_WAITS", ())
    monkeypatch.setattr(gateway, "_down", {})
    yield Remote
    server.shutdown()
    server.server_close()


def _log(project):
    return [r["cached"] for r in pg().execute("select cached from control.gateway_log where project = %s order by seq", (project,))]


def embed(project, texts):
    return gateway.embed(project, "bge-m3", texts)


def call(project):
    return gateway.call(project, "m", [{"role": "user", "content": "x"}], allowed=["m"])


# ---- 成批送 embedding（D246）----

def test_embed_sends_batches_in_order_and_each_text_once(core, remote):  # noqa: F811
    project, _ = core
    texts = [f"第 {i} 段" for i in range(70)]
    asked = [texts[5], *texts, texts[69]]
    assert embed(project, asked) == [vector(t) for t in asked]
    assert [len(b) for b in remote.sent] == [32, 32, 6] and sorted(t for b in remote.sent for t in b) == sorted(texts)
    assert sorted(_log(project)) == [False] * 70 + [True] * 2  # 一段文字一筆：送出的是 False，沒有送出的是 True
    assert embed(project, []) == [] and len(remote.sent) == 3
    who = uniq("ap")  # 呼叫方不是資料管理 project：不快取，重複的仍只送一次
    assert embed(who, ["甲", "乙", "甲"]) == [vector("甲"), vector("乙"), vector("甲")] and remote.sent[3:] == [["甲", "乙"]]


def test_embed_limits_the_characters_of_a_batch(core, remote):  # noqa: F811
    """一批的字數有上限，長文字的批才不會接近逾時。單獨一段超過上限時自己一批。"""
    project, _ = core
    texts = [c * 6000 for c in "甲乙丙丁"] + ["長" * 20000, "短"]
    assert embed(project, texts) == [vector(t) for t in texts]
    assert [[len(t) for t in b] for b in remote.sent] == [[6000, 6000], [6000, 6000], [20000], [1]]


def test_embed_reads_the_old_cache_and_sends_only_the_rest(core, remote):  # noqa: F811
    """快取的鍵與格式不變：一段文字一筆，鍵是 sha256(model, 文字)。"""
    project, _ = core
    key, k = control.data_project(project)["key"], lambda t: hashlib.sha256(f"bge-m3\x1f{t}".encode()).hexdigest()
    storage.cache_put(key, k("乙"), [9.0, 9.0])  # 這次修改之前寫的快取
    assert embed(project, ["甲", "乙", "丙"]) == [vector("甲"), [9.0, 9.0], vector("丙")]
    assert remote.sent == [["甲", "丙"]] and storage.cache_get(key, k("丙")) == vector("丙")


def test_embed_rejects_a_wrong_reply(core, remote):  # noqa: F811
    """向量數或 model 不符：報錯，不寫快取，不會錯位。"""
    project, _ = core
    remote.short = 1
    with pytest.raises(RuntimeError, match="2 段文字.*1 個向量"):
        embed(project, ["甲", "乙"])
    remote.short, remote.model = 0, "other"
    with pytest.raises(RuntimeError, match="other"):
        embed(project, ["甲", "乙"])
    remote.model = "bge-m3"
    assert embed(project, ["甲", "乙"]) == [vector("甲"), vector("乙")] and len(remote.sent) == 3  # 前兩次都沒有進快取


def test_embed_keeps_finished_batches_when_a_later_one_fails(core, remote):  # noqa: F811
    project, _ = core
    texts = [f"第 {i} 段" for i in range(70)]
    remote.plan = [OK, 503, 503, 503]
    with pytest.raises(services.ServiceUnavailable):
        embed(project, texts)
    remote.sent.clear()
    assert embed(project, texts) == [vector(t) for t in texts]
    assert [len(b) for b in remote.sent] == [32, 6] and not set(texts[:32]) & {t for b in remote.sent for t in b}


# ---- 服務中斷（D247）----

@pytest.mark.parametrize("send, name", [(call, "LLM"), (lambda p: embed(p, ["甲"]), "embedding")])
def test_only_outages_become_service_unavailable(core, remote, monkeypatch, send, name):  # noqa: F811
    project, _ = core
    for outcome in (429, 500, 502, 503, DROP):
        remote.plan = [outcome] * 3
        with pytest.raises(services.ServiceUnavailable) as exc:
            send(project)
        assert exc.value.name == name and not remote.plan
    for status in (400, 401, 404, 413):  # 其他 4xx：不重試，照原樣丟出
        remote.plan = [status, OK]
        with pytest.raises(urllib.error.HTTPError) as exc:
            send(project)
        assert exc.value.code == status and remote.plan == [OK]
    with monkeypatch.context() as m:
        m.setattr(gateway.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(TimeoutError()))
        with pytest.raises(services.ServiceUnavailable, match="TimeoutError"):
            send(project)
    remote.plan = []
    monkeypatch.setenv("KMP_EMBED_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("KMP_GATEWAY_URL", "http://127.0.0.1:9")
    with pytest.raises(services.ServiceUnavailable, match="URLError"):
        send(project)


def test_short_outage_is_waited_out_and_a_long_one_stops(core, remote, monkeypatch, capsys):  # noqa: F811
    project, _ = core
    monkeypatch.setattr(gateway, "OUTAGE_WAITS", (0.01, 0.02))
    remote.plan = [DROP] * 7  # 兩輪各 3 次，加第三輪的第 1 次
    assert call(project)[0] == "回答" and not remote.plan and not gateway._down
    err = capsys.readouterr().err
    assert err.count("LLM 暫時無法使用") == 2 and "0.01 秒後再試" in err

    remote.default, remote.chats = 503, 0
    with pytest.raises(services.ServiceUnavailable):
        gateway.call(project, "m", [], allowed=["m"])
    assert remote.chats == 9  # 等待的次數有上限
    monkeypatch.setattr(gateway, "OUTAGE_MAX", 0)  # 中斷已經超過總時間：後面的單位不再各等一輪
    with pytest.raises(services.ServiceUnavailable):
        gateway.call(project, "m", [], allowed=["m"])
    assert remote.chats == 12
    remote.default = OK
    gateway.call(project, "m", [], allowed=["m"])
    assert not gateway._down  # 恢復後重新計時


def test_queries_do_not_wait_and_say_which_service_is_down(core, remote, monkeypatch):  # noqa: F811
    monkeypatch.setattr(gateway, "OUTAGE_WAITS", (3600,))  # 查詢路徑等了就會卡住
    remote.default = 503
    with pytest.raises(services.ServiceUnavailable, match="embedding"):
        access._search(uniq("ap"), {"embed_model": "bge-m3", "collection": "none"}, "問句", 5)
    monkeypatch.setattr(mcp_server.registry, "parts", lambda ref: {"name": "n", "version": "v", "parts": {
        "rag_chunks": {"type": "retrieval", "location": "none", "embed_model": "bge-m3"}}})
    with pytest.raises(ToolError, match="unavailable: .*embedding"):
        mcp_server.search("n", "問句", mode="vector")
    user = control.create_user(uniq("user"))
    agent = agent_runtime.deploy(REPO / "agents" / "qa", control.create_access_project(uniq("ap"), [user]))
    with pytest.raises(services.ServiceUnavailable, match="LLM"):
        agent_runtime.ask(agent, "問句", on_behalf_of=user)
    assert not gateway._down


def test_only_a_query_limits_the_embedding_wait(core, monkeypatch):  # noqa: F811
    """給 timeout 時只試一次，也不等服務恢復（D264）。沒有給時（pipeline、發佈）照舊：3 次、每次 600 秒，再等服務恢復。"""
    project, _ = core
    tried, slept = [], []
    monkeypatch.setenv("KMP_EMBED_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(gateway, "RETRY_WAITS", (2, 10))
    monkeypatch.setattr(gateway, "OUTAGE_WAITS", (20,))
    monkeypatch.setattr(gateway, "_down", {})
    monkeypatch.setattr(gateway.time, "sleep", slept.append)
    monkeypatch.setattr(gateway.urllib.request, "urlopen", lambda req, timeout: tried.append(timeout) or (_ for _ in ()).throw(TimeoutError()))
    with pytest.raises(services.ServiceUnavailable):
        gateway.embed(project, "bge-m3", ["甲"], timeout=5)
    assert (tried, slept) == ([5], []) and not gateway._down
    tried.clear()
    with pytest.raises(services.ServiceUnavailable):
        embed(project, ["甲"])
    assert (tried, slept) == ([600] * 6, [2, 10, 20, 2, 10])


ASK = "cfg = dict(cfg, word=ctx.model.call('m', [{'role': 'user', 'content': cfg.get('word', 'x')}])); ctx.embed and ctx.embed(['甲'])"


def test_unit_stays_pending_when_llm_or_embedding_is_down(core, remote, tmp_path):  # noqa: F811
    project, sid = core
    pipeline.install_plugin(_mini(tmp_path, "t.m", "extract", ["core/source@1"], ["x/m@0"], ASK, models=["m"]))
    for n, plan in enumerate(([503] * 3, [OK] + [DROP] * 3), 1):  # 第一次 LLM 斷線，第二次 embedding 斷線
        remote.plan = plan
        with pytest.raises(services.ServiceUnavailable):
            pipeline.run_unit(project, "t.m", sid)
        run = _runrow(project, "t.m", sid)
        assert (run["status"], run["checks"][0]["count"]) == ("unavailable", n) and pipeline.plan(project)["t.m", sid] == "pending"
    assert pipeline.run_unit(project, "t.m", sid)["status"] == "ok" and remote.chats == 4  # LLM 的回答來自快取，只補 embedding
    assert _output(project, "t.m", sid)["payload"]["text"] == "回答"


def test_trial_outage_does_not_touch_the_unit(core, remote, tmp_path):  # noqa: F811
    """試跑不提交：中斷時也不改單位的執行紀錄，正式的輸出仍是 ok。"""
    project, sid = core
    pipeline.install_plugin(_mini(tmp_path, "t.m", "extract", ["core/source@1"], ["x/m@0"], ASK, models=["m"]))
    pipeline.run_unit(project, "t.m", sid)
    before, remote.default = _runrow(project, "t.m", sid), 503
    with pytest.raises(services.ServiceUnavailable):
        pipeline.trial(project, {"t.m": {"word": "另一個設定"}}, [sid])
    assert _runrow(project, "t.m", sid) == before and pipeline.plan(project)["t.m", sid] == "ok"


def test_dagster_run_waits_out_a_short_outage(core, remote, tmp_path, monkeypatch):  # noqa: F811
    """短暫中斷在同一次執行裡等完。超過上限時，sensor 隔 RETRY_AFTER 再觸發，同一個輸入最多 AUTO_RETRIES 次，之後由人重跑 [D256]。"""
    import dagster as dg
    import kmp_dagster
    project, sid = core
    pipeline.install_plugin(_mini(tmp_path, "t.m", "extract", ["core/source@1"], ["x/m@0"], ASK, models=["m"]))
    keys = lambda: [r.run_key for r in kmp_dagster.run_requests([project])[0]]
    first, asset, pk = keys(), kmp_dagster._asset("t.m"), f"{project}/{sid}"
    with dg.DagsterInstance.ephemeral() as instance:
        instance.add_dynamic_partitions(kmp_dagster.PARTITIONS.name, [pk])
        run = lambda: dg.materialize([asset], partition_key=pk, instance=instance, raise_on_error=False)
        remote.default, seen = 503, list(first)
        for n, wait in enumerate([*services.RETRY_AFTER, None], 1):
            assert not run().success and keys() == []  # 超過上限：待處理，還沒到時間，不觸發
            assert _runrow(project, "t.m", sid)["checks"][0]["count"] == n
            if wait:
                age(project, "t.m", wait - 30)
                assert keys() == []
                age(project, "t.m", 60)
                assert len(new := keys()) == 1 and new[0] not in seen and keys() == new  # 只有這一次斷線的 run key
                seen += new
        age(project, "t.m", 10**6)
        assert keys() == [] and len(seen) == services.AUTO_RETRIES and pipeline.plan(project)["t.m", sid] == "pending"
        monkeypatch.setattr(gateway, "OUTAGE_WAITS", (0.01, 0.01))
        remote.default, remote.plan = OK, [DROP] * 5
        assert run().success and keys() == []


def test_artifact_build_recovers_from_an_embedding_outage(art, remote, monkeypatch):  # noqa: F811
    dp, name = art
    _records(control.data_project(dp)["key"])
    v = artifact.publish_parts(dp, name, PARTS)
    remote.default = 503
    with pytest.raises(services.ServiceUnavailable, match="embedding"):
        artifact.build(name)
    assert artifact.parts(name, published=True) is None  # 沒有完成的版本讀不到，也不能 release
    with pytest.raises(ValueError, match="沒有完成的加工版本"):
        artifact.release(name, v, by=dp)
    monkeypatch.setattr(gateway, "OUTAGE_WAITS", (0.01, 0.01))
    remote.default, remote.plan = OK, [DROP] * 5  # 短暫中斷：同一次 build 等到恢復
    b = artifact.release(name, artifact.build(name), by=dp)
    assert b == f"{v}-b2" and mcp_server.search(name, "第一段", mode="vector")["items"]


def test_run_py_finishes_after_a_short_outage_and_stops_in_a_long_one(stores, remote, tmp_path, monkeypatch, capsys):  # noqa: F811
    (tmp_path / "p").mkdir()
    fast = _mini(tmp_path / "p", "t.fast", "extract", ["core/source@1"], ["x/f@0"])
    slow = _mini(tmp_path / "p", "t.m", "densify", ["x/f@0"], ["x/m@0"], ASK, models=["m"])
    monkeypatch.setattr(pipeline, "_plugins", {})
    monkeypatch.setattr(runner, "PLUGINS", [str(fast), str(slow)])
    report = [{"name": "report", "type": "files", "composer": "core.platform.report"}]
    monkeypatch.setattr(runner, "artifacts", lambda project: {f"{project}/r": report})
    monkeypatch.setattr(runner, "upload", lambda project, paths: [pipeline.upload(project, p, classification="C", owner=project) for p in paths] and [])
    files = []
    for i in range(3):
        files.append(tmp_path / f"{i}.txt")
        files[-1].write_text(f"合成的文字 {i}", encoding="utf-8")
    project = uniq("run")
    key = lambda: control.data_project(project)["key"]
    try:
        remote.default = 503
        assert runner.cli_build(files, project=project, profile={}) == 1  # 持續中斷：停下，不發佈
        assert "服務 LLM 斷線：3 個單位沒有完成" in (said := capsys.readouterr().out) and "0.txt、1.txt、2.txt" in said
        assert artifact.resolve(f"{project}/r", published=True) is None
        done = {r["unit"]: r["at"] for r in storage.runs(key(), "extract")}
        assert len(done) == 3 and {r["status"] for r in storage.runs(key(), "densify")} == {"unavailable"}
        monkeypatch.setattr(gateway, "OUTAGE_WAITS", (0.01,) * 6)
        remote.default, remote.plan = OK, [DROP] * 14
        assert runner.cli_build([], project=project, profile={}) == 0  # 短暫中斷：不用動手
        assert "秒後再試" in capsys.readouterr().err
        assert {r["unit"]: r["at"] for r in storage.runs(key(), "extract")} == done  # 已完成的單位不重做
        assert {r["status"] for r in storage.runs(key(), "densify")} == {"ok"} and artifact.resolve(f"{project}/r", published=True)
    finally:
        artifact.drop(f"{project}/r")
        runner.clean(project)


# ---- OCR 引擎不符（D263）----

ENGINES = {"/ocr": ("engine", "rapidocr-3.10.0"), "/table": ("table_engine", "docling-tableformer-2.155.0-trim1"), "/document": ("document_engine", "docling-2.155.0")}
CALLS = {"/ocr": gateway.ocr, "/table": gateway.table, "/document": gateway.document}


@pytest.fixture
def recognizer(monkeypatch):
    """假的 OCR 服務。每個 POST 都回 status。GET / 依序用 plan 的結果（DROP、狀態碼），用完後回 info。seen 是收到的請求。"""
    class Fake:
        status, plan, seen = 400, [], []
        info = {field: engine for field, engine in ENGINES.values()}

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, code, body):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            Fake.seen.append(("GET", self.path))
            result = Fake.plan.pop(0) if Fake.plan else OK
            if result is DROP:
                self.close_connection = True
                return
            self._reply(200 if result is OK else result, Fake.info)

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            Fake.seen.append(("POST", self.path))
            self._reply(Fake.status, {"error": "synthetic"})

        def log_message(self, *args):
            pass
    server, url = _serve(Handler)
    monkeypatch.setenv("KMP_OCR_URL", url)
    monkeypatch.setattr(gateway, "RETRY_WAITS", (0, 0))
    monkeypatch.setattr(gateway, "OUTAGE_WAITS", ())
    monkeypatch.setattr(gateway, "_down", {})
    yield Fake
    server.shutdown()
    server.server_close()


def recognize(project, path):
    engine = ENGINES[path][1]
    return CALLS[path](project, engine, b"synthetic", "image/png", allowed=[engine])


@pytest.mark.parametrize("path", ENGINES)
def test_wrong_engine_is_not_a_bad_image(core, recognizer, path):  # noqa: F811
    project, _ = core
    field, engine = ENGINES[path]
    with pytest.raises(urllib.error.HTTPError) as exc:  # 引擎相符：是這張圖的問題
        recognize(project, path)
    assert exc.value.code == 400 and recognizer.seen == [("POST", path), ("GET", "/")]
    recognizer.info = recognizer.info | {field: "other-1.0"}  # 只有這個端點的引擎不同
    with pytest.raises(RuntimeError) as exc:
        recognize(project, path)
    assert not isinstance(exc.value, OSError) and all(w in str(exc.value) for w in (path, "other-1.0", engine))
    for other in ENGINES.keys() - {path}:
        with pytest.raises(urllib.error.HTTPError):
            recognize(project, other)


def test_engine_check_failures(core, recognizer):  # noqa: F811
    project, _ = core
    recognizer.plan = [DROP, 503, DROP]  # GET / 連不上：單位之後重試
    with pytest.raises(services.ServiceUnavailable):
        recognize(project, "/ocr")
    recognizer.plan = [DROP]  # 重試後連上
    with pytest.raises(urllib.error.HTTPError):
        recognize(project, "/ocr")
    recognizer.plan = [404]  # 無法核對：照原樣丟出 POST 的 400，不是 GET 的 404
    with pytest.raises(urllib.error.HTTPError) as exc:
        recognize(project, "/ocr")
    assert exc.value.code == 400
    for info in (b"<html>", b"\xff\xfe\xfa", ["engine"], {"ok": 1}, {"engine": None}):
        recognizer.info = info
        with pytest.raises(urllib.error.HTTPError) as exc:
            recognize(project, "/ocr")
        assert exc.value.code == 400, info
    recognizer.info, recognizer.seen[:] = {"engine": "other-1.0"}, []
    for status in (413, 415):  # 其他 4xx 不核對
        recognizer.status = status
        with pytest.raises(urllib.error.HTTPError) as exc:
            recognize(project, "/ocr")
        assert exc.value.code == status
    assert recognizer.seen == [("POST", "/ocr")] * 2


PICTURE = ("import io\n    from PIL import Image\n    buf = io.BytesIO(); Image.new('RGB', (60, 40), 'red').save(buf, 'PNG')\n"
           "    return StageResult(outputs=[Draft('core/node.picture@0', {'origin': 'native', 'visibility': 'visible', 'media_type': 'image/png', "
           "'asset': ctx.blob.put(buf.getvalue(), 'image/png')}, [{'id': r['id'], 'rev': r['version']['rev'], "
           "'locator': {'page': 1, 'kind': 'page', 'region': [0, 0, 1, 1]}}]) for r in inputs])")
TYPED = ("return StageResult(outputs=[Draft('core/node.figure_type@0', {'origin': 'program', 'visibility': 'visible', 'target': r['id'], "
         "'figure_type': 'table'}, [{'id': r['id'], 'rev': r['version']['rev']}]) for r in inputs])")


@pytest.mark.parametrize("path, plugin, code", [("/ocr", "ocr", "ocr_failed"), ("/table", "table_image", "table_failed"),
                                                ("/document", "pdf", "pdf_page_not_parsed")])
def test_wrong_engine_fails_the_unit(core, recognizer, tmp_path, path, plugin, code):  # noqa: F811
    """真的 plugin 與 pipeline：引擎相符的 400 仍是一張圖的 warning。引擎不符時單位失敗，報告不是 complete。"""
    project, sid = core
    name, field = f"core.extract.{plugin}", ENGINES[path][0]
    pipeline.remove(project, sid)  # 報告只有下面上傳的檔
    file = SAMPLES / "sample-pdf-01.pdf"
    if plugin != "pdf":
        (file := tmp_path / "b.txt").write_text("合成的文字", encoding="utf-8")
        pipeline.install_plugin(_mini(tmp_path, "t.picture", "extract", ["core/source@1"], ["core/node.picture@0"], PICTURE))
        pipeline.install_plugin(_mini(tmp_path, "t.type", "extract", ["core/node.picture@0"], ["core/node.figure_type@0"], TYPED))
    pipeline.install_plugin(REPO / "plugins" / f"extract_{plugin}")
    unit = pipeline.upload(project, file, classification="C", owner="t")
    while todo := pipeline.pending(project):
        pipeline.run_unit(project, *todo[0])

    def result():
        run, (row,) = _runrow(project, name, unit), report.build(project)
        return run["status"], row["status"], {c["code"] for c in run["checks"]}
    status, shown, codes = result()
    assert (status, shown) == ("ok", "complete") and code in codes
    recognizer.info = recognizer.info | {field: "other-1.0"}
    pipeline.run_unit(project, name, unit)
    status, shown, codes = result()
    assert (status, codes) == ("failed", {"RuntimeError"}) and shown == ("partial" if plugin == "table_image" else "failed")  # table_image 是選用的
    detail = _runrow(project, name, unit)["checks"][0]["detail"]
    assert all(w in detail for w in (path, "other-1.0", ENGINES[path][1]))
