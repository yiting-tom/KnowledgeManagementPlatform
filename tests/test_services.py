"""服務型 plugin：範本（kmp_service）、註冊與呼叫（kmp_platform.services）、服務 + Dagster + 三個儲存 + MCP 的端到端。

範本的測試不需要外部服務。其餘需要 deploy/compose.yaml 的儲存，未啟動時略過。不呼叫 model。
服務都在測試行程內的執行緒上以範本（或故意壞掉的假服務）啟動在隨機埠，測完移除註冊。
"""
import asyncio
import base64
import hashlib
import http.client
import json
import threading
import time
import urllib.error
import urllib.request
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import yaml

import kmp_service
from kmp_platform import artifact, control, gateway, pipeline, services, storage
from kmp_platform.config import pg

from .acceptance.helpers import REPO, uniq
from .test_platform import _mini

EXAMPLE = REPO / "packages" / "kmp-service" / "example"


def _serve(handler) -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


def _get(url):
    with urllib.request.urlopen(url) as resp:
        return json.load(resp)


def _post(url, body: bytes) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=body)) as resp:
            return resp.status, json.load(resp)
    except urllib.error.HTTPError as exc:
        return exc.code, json.load(exc)


def _req(inputs, cfg=None, blobs=None) -> bytes:
    return json.dumps({"inputs": inputs, "prev": [], "cfg": cfg or {}, "blobs": blobs or {}}).encode()


PAGE = {"id": "v_a/u-1", "type": "core/unit.page@0", "payload": {"text": "EX-07 腔體 壓力 a"}, "version": {"rev": 1}}


# ---- 範本（不需外部服務）----

def test_template_manifest_and_build(tmp_path, monkeypatch):
    server, url = _serve(kmp_service.app(EXAMPLE))
    try:
        got = _get(url + "/manifest")
    finally:
        server.shutdown()
    assert got["manifest"] == yaml.safe_load((EXAMPLE / "manifest.yaml").read_text(encoding="utf-8"))
    assert got["defaults"] == {"min_length": 1} and len(got["build"]) == 12
    copy = tmp_path / "p"
    copy.mkdir()
    for f in EXAMPLE.iterdir():
        if f.is_file():
            (copy / f.name).write_bytes(f.read_bytes())
    assert kmp_service.build_id(copy) == got["build"]  # 目錄內容相同，建置相同
    (copy / "__init__.py").write_text((copy / "__init__.py").read_text() + "\n# 改一個字\n")
    assert kmp_service.build_id(copy) != got["build"]
    monkeypatch.setenv("KMP_SVC_BUILD", "sha256-abc.1")
    assert kmp_service.build_id(copy) == "sha256-abc.1"
    monkeypatch.setenv("KMP_SVC_BUILD", "bad/id")
    with pytest.raises(ValueError):
        kmp_service.build_id(copy)


def test_template_run_returns_records_and_rejects_bad_input(tmp_path):
    blob_plugin = tmp_path / "b"
    blob_plugin.mkdir()
    (blob_plugin / "manifest.yaml").write_text((EXAMPLE / "manifest.yaml").read_text(encoding="utf-8"))
    (blob_plugin / "__init__.py").write_text(
        "from kmp.plugin import Draft, StageResult\n"
        "def run(ctx, inputs, prev, cfg):\n"
        "    data = ctx.blob.read(cfg['name'])\n"
        "    name = ctx.blob.put(data[::-1], 'image/png')\n"
        "    return StageResult(outputs=[Draft('example/word_count@0', {'asset': name}, [{'id': inputs[0]['id']}])])\n")
    ok, url = _serve(kmp_service.app(EXAMPLE))
    blob, burl = _serve(kmp_service.app(blob_plugin))
    try:
        code, body = _post(url + "/run", _req([PAGE], {"min_length": 2}))
        assert code == 200 and body["outputs"] == [{"type": "example/word_count@0", "payload": {"words": 3},
                                                    "support": [{"id": "v_a/u-1", "rev": 1}]}]
        assert body["version"] == "0.1.0" and body["models"] == [] and body["blobs"] == {} and body["checks"] == []
        # 壞輸入：缺欄位、不是 JSON、輸入的形狀不對
        assert _post(url + "/run", b'{"inputs": []}')[1]["error"] == "ValueError"
        assert _post(url + "/run", b"not json")[0] == 500
        assert _post(url + "/run", _req([{"id": "x"}], {"min_length": 1}))[1]["error"] == "KeyError"
        # blob：只讀得到請求帶來的；新存的以 assets/<sha256> 放進回應
        code, body = _post(burl + "/run", _req([PAGE], {"name": "v_src"}, {"v_src": base64.b64encode(b"abc").decode()}))
        name = f"assets/{hashlib.sha256(b'cba').hexdigest()}"
        assert code == 200 and body["outputs"][0]["payload"] == {"asset": name} and base64.b64decode(body["blobs"][name]) == b"cba"
        code, body = _post(burl + "/run", _req([PAGE], {"name": "assets/other"}))
        assert code == 500 and body["error"] == "PermissionError"
    finally:
        ok.shutdown()
        blob.shutdown()


# ---- 註冊與呼叫（需要儲存）----

@pytest.fixture
def svc(monkeypatch, tmp_path):
    """內建的 t.a（來源 → x/a），加上註冊服務用的工具；測完移除這次註冊的服務。"""
    try:
        control.init()
    except Exception as exc:
        pytest.skip(f"儲存未啟動（docker compose -f deploy/compose.yaml up -d）：{type(exc).__name__}")
    monkeypatch.setattr(pipeline, "_plugins", {})
    pipeline.install_plugin(_mini(tmp_path, "t.a", "extract", ["core/source@1"], ["x/a@0"]))
    project = uniq("svc")
    storage.create_project(control.create_data_project(project, catalog_listed=False))
    pipeline.upload(project, REPO / "samples" / "sample-01.pptx", classification="C", owner="t")
    servers, prefix = [], uniq("s").replace("-", "")

    def start(body="", outs=("x/b@0",), **extra):
        """以範本啟動一個服務（x/a → outs[0]），回傳網址。name 每次測試不同，免得與其他測試的註冊撞名。"""
        d = _mini(tmp_path, f"{prefix}.extract.b", "extract", ["x/a@0"], list(outs), body, **extra)
        server, url = _serve(kmp_service.app(d))
        servers.append(server)
        return url

    yield project, start, prefix
    for s in servers:
        s.shutdown()
        s.server_close()
    for r in pg().execute("select name from control.services where name like %s", (f"{prefix}.%",)).fetchall():
        services.remove_service(r["name"], by="t")


def _other_project():
    name = uniq("svc")
    storage.create_project(control.create_data_project(name, catalog_listed=False))
    return name


def _unit(project):
    return next(u for (p, u), st in pipeline.plan(project).items() if p.endswith(".extract.b"))


def _runrow(project, plugin, unit):
    key = control.data_project(project)["key"]
    return next(r for r in storage.runs(key, "extract") if (r["plugin"], r["unit"]) == (plugin, unit))


def test_register_and_run_through_service(svc):
    project, start, prefix = svc
    name = services.register_service(start(), project=project, by="t")
    manifest = pipeline._plugins[name][0]
    assert name == f"{prefix}.extract.b" and manifest["version"].startswith("1+") and services.status(name)["status"] == "up"
    while todo := pipeline.pending(project):
        assert pipeline.run_unit(project, *todo[0])["status"] == "ok"
    out = storage.records(control.data_project(project)["key"], "extract", plugin=name)
    assert out and all(r["version"]["producer"]["plugin_version"] == manifest["version"] for r in out)
    with pytest.raises(ValueError, match="name_taken"):  # 同名但不同 project
        services.register_service(start(), project=_other_project(), by="t")
    # 其他 project 預設不送
    other = uniq("svc")
    storage.create_project(control.create_data_project(other, catalog_listed=False))
    pipeline.upload(other, REPO / "samples" / "sample-01.pptx", classification="C", owner="t")
    assert not [k for k in pipeline.plan(other) if k[0] == name]
    pipeline.set_profile(other, {name: {"enabled": True}}, by="t")  # 明確啟用後才送
    pipeline.run_unit(other, "t.a", next(u for (p, u) in pipeline.plan(other) if p == "t.a"))
    assert [st for (p, _), st in pipeline.plan(other).items() if p == name] == ["pending"]
    with pytest.raises(ValueError, match="consent_required"):  # 已有其他 project 啟用：不能換位址
        services.register_service(start(), project=project, by="t")
    services.remove_service(name, by="t")  # 移除時一併從其他 project 的設定刪掉
    assert name not in pipeline.profile.current(other)["overrides"] and name not in pipeline._plugins


def test_check_notes_are_short_fixed_texts():
    """check_notes 會發佈在處理報告：只收短的文字 [D258]。"""
    manifest = {"name": "a", "version": "1", "stage": "cluster", "input_types": [], "output_types": [], "deterministic": True, "models": [], "unit_of_work": "project"}
    ok = lambda notes: services.MANIFEST.is_valid({"build": "b", "defaults": {}, "manifest": manifest | {"check_notes": notes}})
    assert ok({}) and ok({"lost": "還沒有分類"}) and not ok({"lost": "長" * 201}) and not ok({"lost": 1}) and not ok("x")


def test_registration_is_checked(svc, tmp_path):
    project, start, prefix = svc
    url = start()
    pipeline._plugins[f"{prefix}.extract.b"] = pipeline._plugins["t.a"]  # 假裝有同名的內建 plugin
    with pytest.raises(ValueError, match="內建"):
        services.register_service(url, project=project, by="t")
    pipeline._plugins.pop(f"{prefix}.extract.b")
    (tmp_path / "o").mkdir()
    pipeline.install_plugin(_mini(tmp_path / "o", f"{prefix}_extract.b", "extract", ["x/q@0"], ["x/r@0"]))
    with pytest.raises(ValueError, match="換成 _"):  # Dagster 的 asset 名稱撞名
        services.register_service(url, project=project, by="t")
    pipeline._plugins.pop(f"{prefix}_extract.b")

    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", url + "/manifest")
            self.end_headers()
    server, rurl = _serve(Redirect)
    try:
        with pytest.raises(ValueError, match="302"):
            services.register_service(rurl, project=project, by="t")
    finally:
        server.shutdown()
    with pytest.raises(ValueError, match="平台自己的端點"):
        services.register_service("http://127.0.0.1:55432", project=project, by="t")
    with pytest.raises(ValueError, match="連不上"):
        services.register_service("http://127.0.0.1:9", project=project, by="t")
    assert not pg().execute("select 1 from control.services where name like %s", (f"{prefix}.%",)).fetchone()


def age(project, plugin, seconds):
    """把上一次斷線的時間往前移，代替等待。"""
    pg().execute(f"""update dp_{control.data_project(project)["key"]}.runs set checks = jsonb_set(checks, '{{0,at}}',
                     to_jsonb(((checks->0->>'at')::timestamptz - make_interval(secs => %s))::text)) where plugin = %s""", (seconds, plugin))


def test_unreachable_service_keeps_unit_pending(svc):
    """連不上幾次都是待處理。Dagster 在服務每次恢復在線後再觸發，滿 AUTO_RETRIES 次後停止，由人重跑 [D253]。"""
    project, start, prefix = svc
    url = start()
    name = services.register_service(url, project=project, by="t")
    pipeline.run_unit(project, "t.a", next(u for (p, u) in pipeline.plan(project) if p == "t.a"))
    unit = _unit(project)
    from kmp_dagster import run_requests
    pipeline._plugins.pop(name)  # 換成指向已關閉的埠：服務停止
    row = dict(services._row(name)) | {"url": "http://127.0.0.1:9"}
    services._install(row)
    triggered = lambda: [r for r in run_requests([project])[0] if r.partition_key.endswith(unit) and "extract_b" in str(r.asset_selection)]
    up = lambda: pg().execute("update control.services set status = 'up', up_since = now() where name = %s", (name,))
    assert triggered()
    services._set_status(name, "down")  # 健康檢查先看到不在線：還沒有斷線紀錄，也算沒有補完
    assert not triggered() and [(x["unit"], x["service"]) for x in pipeline.unfinished(project)] == [(unit, name)]
    keys = []
    for n in range(1, 6):
        with pytest.raises(services.ServiceUnavailable):
            pipeline.run_unit(project, name, unit)
        assert pipeline.plan(project)[name, unit] == "pending" and services.status(name)["status"] == "down"
        assert not triggered()  # 不在線時不觸發
        run = _runrow(project, name, unit)
        assert run["status"] == "unavailable" and (run["checks"][0]["count"], run["checks"][0]["service"]) == (n, name)
        assert "連不上" in run["checks"][0]["detail"] and "太慢" not in str(_refusal(project))
        up()
        keys += [r.run_key for r in triggered()]
        assert len(keys) == min(n, services.AUTO_RETRIES - 1)
    assert len(set(keys)) == len(keys)  # 每次恢復在線的 run key 都不同，Dagster 才會再觸發
    services._install(services._row(name))  # 服務恢復，人在介面重跑
    assert pipeline.run_unit(project, name, unit)["status"] == "ok" and pipeline.plan(project)[name, unit] == "ok" and not pipeline.unfinished(project)


def _refusal(project):
    with pytest.raises(services.OutagePending) as exc:
        pipeline.require_finished(project)
    return exc.value


def test_slow_service_waits_and_is_triggered_a_limited_number_of_times(svc):
    """讀取逾時：維持待處理、擋發佈。服務仍算在線，其他單位照常送。Dagster 隔一段時間再觸發，次數有上限 [D255, D256]。"""
    from kmp_dagster import run_requests
    project, start, prefix = svc
    url = start("import time; time.sleep(1.5)")
    name = services.register_service(url, project=project, timeout=1, by="t")
    pipeline.run_unit(project, "t.a", next(u for (p, u) in pipeline.plan(project) if p == "t.a"))
    unit, seen = _unit(project), []
    triggered = lambda: [r.run_key for r in run_requests([project])[0] if "extract_b" in str(r.asset_selection)]
    seen += triggered()
    since = services.status(name)["up_since"]
    for n, wait in enumerate([*services.RETRY_AFTER, None], 1):
        with pytest.raises(services.ServiceUnavailable, match="太慢，超過註冊的逾時") as exc:
            pipeline.run_unit(project, name, unit)
        assert exc.value.slow and services.status(name) == {"status": "up", "up_since": since}
        assert (_runrow(project, name, unit)["status"], pipeline.plan(project)[name, unit]) == ("unavailable", "pending")
        said = str(_refusal(project))
        assert f"服務 {name} 太慢：1 個單位超過註冊的逾時" in said and "較大的 timeout 重新註冊" in said and "斷線" not in said
        assert triggered() == []  # 服務一直在線，仍要等
        if wait:
            age(project, name, wait + 1)
            assert len(new := triggered()) == 1 and new[0] not in seen
            seen += new
    age(project, name, 10**6)
    assert triggered() == [] and len(seen) == services.AUTO_RETRIES
    services.register_service(url, project=project, timeout=30, by="t")  # 調高逾時，人重跑
    assert pipeline.run_unit(project, name, unit)["status"] == "ok" and not pipeline.unfinished(project)


ASK = "ctx.model.call('m', [])"
READ = "ctx.ocr.table('e', b'x', 'image/png')"


@pytest.mark.parametrize("call, var", [(ASK, "KMP_SVC_MODEL_URL"), (READ, "KMP_SVC_OCR_URL")])
@pytest.mark.parametrize("status, code, error", [(None, 503, "ServiceUnavailable"), (429, 503, "ServiceUnavailable"), (500, 503, "ServiceUnavailable"),
                                                 (400, 500, "HTTPError"), ("unset", 500, "RuntimeError")])
def test_template_says_when_its_own_model_or_ocr_is_down(tmp_path, monkeypatch, call, var, status, code, error):
    """連不上（None）、429、5xx 回 503。其他 4xx、沒有設定回 500。訊息沒有網址。"""
    fake, furl = _fake(status, {"error": "synthetic"}, []) if isinstance(status, int) else (None, "http://127.0.0.1:9")
    monkeypatch.delenv(var, raising=False) if status == "unset" else monkeypatch.setenv(var, furl)
    server, url = _serve(kmp_service.app(_mini(tmp_path, "t.b", "extract", ["x/a@0"], ["x/b@0"], call)))
    try:
        got, body = _post(url + "/run", _req([PAGE]))
        assert (got, body["error"]) == (code, error) and "127.0.0.1" not in body["detail"]
        assert code == 500 or var in body["detail"]
    finally:
        [s.shutdown() or s.server_close() for s in (server, fake) if s]


@pytest.mark.parametrize("raised, out", [(TimeoutError(), kmp_service.ServiceUnavailable), (ConnectionResetError(), kmp_service.ServiceUnavailable),
                                         (http.client.RemoteDisconnected(), kmp_service.ServiceUnavailable), (ValueError(), ValueError)])
def test_template_counts_timeouts_and_dropped_connections_as_outages(monkeypatch, raised, out):
    monkeypatch.setenv("KMP_SVC_MODEL_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(kmp_service.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(raised))
    with pytest.raises(out):
        kmp_service._post("KMP_SVC_MODEL_URL", "/x", b"", {})


def test_template_plugin_errors_stay_500(tmp_path):
    """plugin 自己的逾時、連線錯誤與同名的例外：範本不知道原因，仍回 500。"""
    for i, body in enumerate(["raise TimeoutError()", "raise ConnectionError()", "class ServiceUnavailable(Exception): pass\n    raise ServiceUnavailable()"]):
        (tmp_path / str(i)).mkdir()
        server, url = _serve(kmp_service.app(_mini(tmp_path / str(i), "t.b", "extract", ["x/a@0"], ["x/b@0"], body)))
        try:
            assert _post(url + "/run", _req([PAGE]))[0] == 500
        finally:
            server.shutdown()
            server.server_close()


def test_outage_behind_a_service_keeps_the_unit_and_the_service(svc, monkeypatch):
    """服務使用的 model 斷線：單位保留等待，服務仍在線，不擋其他單位，也不會很快用完次數。恢復後補跑成功。"""
    from kmp_dagster import run_requests
    project, start, prefix = svc
    monkeypatch.setenv("KMP_SVC_MODEL_URL", "http://127.0.0.1:9")
    name = services.register_service(start(ASK), project=project, by="t")
    pipeline.run_unit(project, "t.a", next(u for (p, u) in pipeline.plan(project) if p == "t.a"))
    unit = _unit(project)
    with pytest.raises(services.ServiceUnavailable, match="它使用的 model 或 OCR 斷線") as exc:
        pipeline.run_unit(project, name, unit)
    assert not exc.value.slow and services.status(name)["status"] == "up" and pipeline.plan(project)[name, unit] == "pending"
    triggered = lambda: [r for r in run_requests([project])[0] if "extract_b" in str(r.asset_selection)]
    assert services.check_service(name) == "up" and triggered() == []  # 健康檢查一直看到在線：要等 RETRY_AFTER
    fake, url = _fake(200, {"choices": [{"message": {"content": "ok"}}]}, [])
    try:
        monkeypatch.setenv("KMP_SVC_MODEL_URL", url)
        age(project, name, services.RETRY_AFTER[0] + 1)
        assert len(triggered()) == 1 and pipeline.run_unit(project, name, unit)["status"] == "ok" and not pipeline.unfinished(project)
    finally:
        fake.shutdown()
        fake.server_close()


@pytest.mark.parametrize("ahead", [-3600, 3600])
def test_recovery_is_judged_by_the_database_clock(svc, monkeypatch, ahead):
    """資料庫的時鐘比本機慢（-）或快（+）一小時：一直在線時要等間隔，斷線後才恢復時立刻觸發 [D256]。"""
    from kmp_dagster import run_requests
    project, start, prefix = svc
    real = storage.clock
    monkeypatch.setattr(storage, "clock", lambda: real() + timedelta(seconds=ahead))
    monkeypatch.setenv("KMP_SVC_MODEL_URL", "http://127.0.0.1:9")
    name = services.register_service(start(ASK), project=project, by="t")
    pipeline.run_unit(project, "t.a", next(u for (p, u) in pipeline.plan(project) if p == "t.a"))
    with pytest.raises(services.ServiceUnavailable):
        pipeline.run_unit(project, name, _unit(project))
    triggered = lambda: [r for r in run_requests([project])[0] if "extract_b" in str(r.asset_selection)]
    assert services.check_service(name) == "up" and triggered() == []  # 斷線之前就在線
    services._set_status(name, "down")
    assert services.check_service(name) == "up" and len(triggered()) == 1  # 斷線之後才恢復


@pytest.mark.parametrize("status, body, state", [(503, {"error": "ServiceUnavailable", "detail": "機密"}, "up"), (503, {"error": "busy"}, "down"), (503, [], "down"),
                                                 (502, {"error": "ServiceUnavailable"}, "down"), (504, {}, "down")])
def test_only_the_template_reply_keeps_the_service_up(svc, status, body, state):
    project, start, prefix = svc
    name = services.register_service(start(), project=project, by="t")
    pipeline.run_unit(project, "t.a", next(u for (p, u) in pipeline.plan(project) if p == "t.a"))
    fake, url = _fake(status, body, [])
    services._install(dict(services._row(name)) | {"url": url})
    try:
        with pytest.raises(services.ServiceUnavailable) as exc:
            pipeline.run_unit(project, name, _unit(project))
    finally:
        fake.shutdown()
        fake.server_close()
    assert services.status(name)["status"] == state and "機密" not in str(exc.value)


def test_removed_service_no_longer_blocks(svc):
    """服務移除後，它的斷線紀錄不再擋住發佈。"""
    project, start, prefix = svc
    name = services.register_service(start(), project=project, by="t")
    pipeline.run_unit(project, "t.a", next(u for (p, u) in pipeline.plan(project) if p == "t.a"))
    services._install(dict(services._row(name)) | {"url": "http://127.0.0.1:9"})
    with pytest.raises(services.ServiceUnavailable):
        pipeline.run_unit(project, name, _unit(project))
    with pytest.raises(services.OutagePending, match=f"服務 {name} 斷線：1 個單位"):
        pipeline.require_finished(project)
    services.remove_service(name, by="t")
    assert pipeline.unfinished(project) == []


def test_template_stops_on_sigterm_even_if_the_parent_ignores_it(tmp_path):
    """bash 以 & 啟動的程式可能忽略 SIGTERM，子行程會繼承。服務仍要能以 terminate() 關閉。"""
    import signal
    import subprocess
    import sys
    old = signal.signal(signal.SIGTERM, signal.SIG_IGN)
    try:
        with (tmp_path / "out").open("w+") as out:
            proc = subprocess.Popen([sys.executable, "-m", "kmp_service", str(EXAMPLE), "--port", "0"], stdout=out, stderr=subprocess.STDOUT)
            try:
                signal.signal(signal.SIGTERM, old)
                until = time.monotonic() + 30
                while "serving" not in (tmp_path / "out").read_text() and proc.poll() is None and time.monotonic() < until:
                    time.sleep(0.05)
                assert "serving" in (tmp_path / "out").read_text() and proc.poll() is None
                proc.terminate()
                assert proc.wait(timeout=5) == -signal.SIGTERM
            finally:
                proc.kill()
                proc.wait(timeout=5)
    finally:
        signal.signal(signal.SIGTERM, old)


def _codes(project, name, unit):
    return {c["code"] for c in _runrow(project, name, unit)["checks"]}


def test_plugin_exception_is_a_failure(svc):
    project, start, prefix = svc
    pipeline.run_unit(project, "t.a", next(u for (p, u) in pipeline.plan(project) if p == "t.a"))
    key = control.data_project(project)["key"]

    name = services.register_service(start("raise ValueError('boom')"), project=project, by="t")
    unit = _unit(project)
    assert pipeline.run_unit(project, name, unit)["status"] == "failed" and _codes(project, name, unit) == {"ValueError"}
    assert not storage.records(key, "extract", plugin=name) and pipeline.plan(project)[name, unit] == "failed"  # 同樣的輸入不再自動執行


@pytest.mark.parametrize("reply, code", [
    ((200, b"not json"), "bad_response"),
    ((200, json.dumps({"outputs": "x"}).encode()), "bad_response"),
    ((418, b"{}"), "unexpected_status"),
    ((307, b""), "unexpected_status"),
    ("undeclared", "undeclared_output_type"),
    ("within", "within_out_of_range"),
    ("wrong_build", "build_mismatch"),
    ("blob", "blob_name_mismatch"),
    ("big", "response_too_large"),
])
def test_service_replies_are_validated(svc, monkeypatch, reply, code):
    """服務的回應是信任邊界：形狀、狀態碼、宣告的 type、within、建置、blob 的雜湊不對時都不提交。"""
    project, start, prefix = svc
    real = start()
    manifest = _get(real + "/manifest")
    pipeline.run_unit(project, "t.a", next(u for (p, u) in pipeline.plan(project) if p == "t.a"))

    class Fake(BaseHTTPRequestHandler):
        def _send(self, status, body, headers=()):
            self.send_response(status)
            for h in headers:
                self.send_header(*h)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._send(200, json.dumps(manifest).encode())

        def do_POST(self):
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if isinstance(reply, tuple):
                return self._send(*reply, [("Location", real + "/run")] if reply[0] == 307 else [])
            sup = {"id": req["inputs"][0]["id"]}
            good = {"type": "x/b@0", "payload": {"text": "w"}, "support": [sup]}
            body = {"version": manifest["manifest"]["version"], "build": manifest["build"], "outputs": [good], "dropped": [],
                    "proposals": [], "checks": [], "metrics": {}, "models": [], "blobs": {}}
            if reply == "undeclared":
                body["outputs"].append({"type": "x/other@0", "payload": {}, "support": [sup]})
            if reply == "within":
                body["outputs"] = [{"type": "x/b@0", "payload": {"text": "w"}, "support": [sup | {"within": {"region": [0, 0, 2, 2]}}]}]
            if reply == "wrong_build":
                body["build"] = "other"
            if reply == "blob":
                body["outputs"][0]["payload"]["asset"] = "assets/" + "0" * 64
                body["blobs"] = {"assets/" + "0" * 64: base64.b64encode(b"x").decode()}
            if reply == "big":
                monkeypatch.setattr(services, "MAX_RESPONSE", 1000)
                body["metrics"] = {"pad": "x" * 5000}
            self._send(200, json.dumps(body).encode())
    server, url = _serve(Fake)
    try:
        name = services.register_service(url, project=project, by="t")
        unit = _unit(project)
        # within 要能比對：讓上游的 locator 帶 region
        if reply == "within":
            key = control.data_project(project)["key"]
            pg().execute(f"""update dp_{key}.records set doc = jsonb_set(doc, '{{lineage,locators}}', '[{{"source": "s", "page": 1,
                             "region": [0.1, 0.1, 0.5, 0.5]}}]') where plugin = 't.a'""")
        res = pipeline.run_unit(project, name, unit)
        out = storage.records(control.data_project(project)["key"], "extract", plugin=name)
        assert code in _codes(project, name, unit)
        if code == "undeclared_output_type":
            assert res["status"] == "ok" and [r["type"] for r in out] == ["x/b@0"]
        else:
            assert not out
    finally:
        server.shutdown()


def test_health_check(svc):
    project, start, prefix = svc
    url = start()
    name = services.register_service(url, project=project, by="t")
    t0, build = services.status(name)["up_since"], pipeline._plugins[name][0]["version"]
    point = lambda u: pg().execute("update control.services set url = %s where name = %s", (u, name))
    point("http://127.0.0.1:9")
    assert services.check_service(name) == "down"
    point(url)
    assert services.check_service(name) == "up" and services.status(name)["up_since"] > t0
    point(start("pass  # 只改程式"))  # 同一個 manifest、不同建置：更新註冊，版本跟著變
    assert services.check_service(name) == "up" and pipeline._plugins[name][0]["version"] not in (build,)
    point(start(outs=("x/c@0",)))  # output_types 變了：要重新註冊
    assert services.check_service(name) == "changed" and pipeline._plugins[name][0]["output_types"] == ["x/b@0"]


# ---- 平台核心：ctx.embed 與 OCR 斷線（general-pipeline-formats design 9.1、9.3）----

@pytest.fixture
def core(monkeypatch, tmp_path):
    """一個暫時的 project，上傳一份合成的 txt。回傳（project, 來源 id）。測完刪掉這個 project。"""
    try:
        control.init()
    except Exception as exc:
        pytest.skip(f"儲存未啟動（docker compose -f deploy/compose.yaml up -d）：{type(exc).__name__}")
    monkeypatch.setattr(pipeline, "_plugins", {})
    monkeypatch.setattr(gateway, "RETRY_WAITS", (0, 0))  # 重試之間不等待
    monkeypatch.setattr(gateway, "OUTAGE_WAITS", ())  # 不等服務恢復
    project = uniq("core")
    storage.create_project(control.create_data_project(project, catalog_listed=False))
    (tmp_path / "a.txt").write_text("合成的測試文字。", encoding="utf-8")
    yield project, pipeline.upload(project, tmp_path / "a.txt", classification="C", owner="t")
    storage.drop_project(control.data_project(project)["key"])
    pg().execute("delete from control.data_projects where name = %s", (project,))


def _fake(status, reply, hits):
    """假的 HTTP 服務：每個 POST 回 status 與 reply（可以是「請求內容 → 回覆」的函式），請求內容記在 hits。"""
    class Fake(BaseHTTPRequestHandler):
        def do_POST(self):
            hits.append(self.rfile.read(int(self.headers["Content-Length"])))
            body = json.dumps(reply(hits[-1]) if callable(reply) else reply).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # gateway 收到 400 時核對引擎：這個假服務不回報引擎名稱 [D263]
            self.send_error(404)

        def log_message(self, *args):
            pass
    return _serve(Fake)


def _output(project, plugin, unit):
    (rec,) = storage.records(control.data_project(project)["key"], "extract", unit, plugin)
    return rec


class _Calls:
    """代替 pipeline._calls：記下進入的次數。"""
    n = 0

    def __enter__(self):
        self.n += 1

    def __exit__(self, *exc):
        return False


def test_ctx_embed_uses_the_platform_model(core, tmp_path, monkeypatch):
    """有設定 embedding 服務時 ctx.embed 經 gateway 回傳向量，model 和平台相同，快取也共用。沒有設定時 ctx.embed 是 None。"""
    project, sid = core
    pipeline.install_plugin(_mini(tmp_path, "t.e", "extract", ["core/source@1"], ["x/e@0"],
                                  "cfg = dict(cfg, word=repr(ctx.embed(['甲乙', '丙']) if ctx.embed else None))"))
    monkeypatch.delenv("KMP_EMBED_URL", raising=False)
    monkeypatch.delenv("KMP_EMBED_MODEL", raising=False)
    assert pipeline.run_unit(project, "t.e", sid)["status"] == "ok"
    rec = _output(project, "t.e", sid)
    assert rec["payload"]["text"] == "None" and "model" not in rec["version"]["producer"]

    hits, calls = [], _Calls()
    server, url = _fake(200, lambda raw: {"model": "bge-m3", "vectors": [[float(len(t)), 1.0] for t in json.loads(raw)["texts"]]}, hits)
    monkeypatch.setattr(pipeline, "_calls", calls)
    try:
        monkeypatch.setenv("KMP_EMBED_URL", url)
        assert pipeline.run_unit(project, "t.e", sid)["status"] == "ok"
        rec = _output(project, "t.e", sid)
        assert rec["payload"]["text"] == "[[2.0, 1.0], [1.0, 1.0]]" and rec["version"]["producer"]["model"] == "bge-m3"
        assert len(hits) == 1 and calls.n == 1  # 兩段文字一次送出。經 gateway，受同一個並行上限限制
        assert gateway.embed(project, gateway.embed_model(), ["甲乙", "丙"]) == [[2.0, 1.0], [1.0, 1.0]] and len(hits) == 1  # 和平台共用快取
    finally:
        server.shutdown()
        server.server_close()


OCR_PLUGIN = "cfg = dict(cfg, word=ctx.ocr.read('m', b'synthetic-image', 'image/png')[0]['text'])"


def test_ocr_outage_keeps_unit_pending_until_the_service_returns(core, tmp_path, monkeypatch):
    """OCR 服務連不上時處理單位是 unavailable，不提交。服務恢復後同一個單位執行成功。斷線的結果沒有進快取。"""
    project, sid = core
    pipeline.install_plugin(_mini(tmp_path, "t.o", "extract", ["core/source@1"], ["x/o@0"], OCR_PLUGIN))
    monkeypatch.setenv("KMP_OCR_URL", "http://127.0.0.1:9")
    with pytest.raises(services.ServiceUnavailable) as exc:
        pipeline.run_unit(project, "t.o", sid)
    assert (exc.value.name, exc.value.reason) == ("ocr 引擎", "URLError")
    run = _runrow(project, "t.o", sid)
    assert run["status"] == "unavailable" and run["checks"][0]["code"] == "ServiceUnavailable"
    assert pipeline.plan(project)["t.o", sid] == "pending"
    assert not storage.records(control.data_project(project)["key"], "extract", sid, "t.o")

    hits = []
    server, url = _fake(200, {"lines": [{"text": "第一行", "bbox": [0, 0, 1, 1], "confidence": 0.9}]}, hits)
    try:
        monkeypatch.setenv("KMP_OCR_URL", url)
        assert pipeline.run_unit(project, "t.o", sid)["status"] == "ok" and len(hits) == 1
        assert _output(project, "t.o", sid)["payload"]["text"] == "第一行"
        assert pipeline.plan(project)["t.o", sid] == "ok"
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("status, raised, tries", [(503, services.ServiceUnavailable, 3), (429, services.ServiceUnavailable, 3),
                                                   (400, urllib.error.HTTPError, 1)])
def test_ocr_errors_after_retries(core, monkeypatch, status, raised, tries):
    """ocr、table、document 共用：重試後仍是 429 或 5xx 時丟出 ServiceUnavailable。4xx 不重試，照原樣丟出 HTTPError。"""
    project, _ = core
    hits = []
    server, url = _fake(status, {"error": "synthetic"}, hits)
    try:
        monkeypatch.setenv("KMP_OCR_URL", url)
        for fn in (gateway.ocr, gateway.table, gateway.document):
            with pytest.raises(raised) as exc:
                fn(project, "e", b"synthetic-image", "image/png", allowed=["e"])
            assert type(exc.value) is raised and (status == 400 or exc.value.reason == "HTTPError")
        assert len(hits) == 3 * tries
    finally:
        server.shutdown()
        server.server_close()


def test_ocr_bad_request_fails_the_unit(core, tmp_path, monkeypatch):
    """OCR 回 400 時處理單位仍是 failed，同樣的輸入不再自動執行。"""
    project, sid = core
    pipeline.install_plugin(_mini(tmp_path, "t.o", "extract", ["core/source@1"], ["x/o@0"], OCR_PLUGIN))
    server, url = _fake(400, {"error": "synthetic"}, [])
    try:
        monkeypatch.setenv("KMP_OCR_URL", url)
        assert pipeline.run_unit(project, "t.o", sid)["status"] == "failed"
        assert _codes(project, "t.o", sid) == {"HTTPError"} and pipeline.plan(project)["t.o", sid] == "failed"
    finally:
        server.shutdown()
        server.server_close()


# ---- 服務 + Dagster + 三個儲存 + MCP ----

def test_service_dagster_publish_mcp(monkeypatch):
    from kmp_platform.config import milvus, s3
    try:
        control.init()
        s3().list_buckets()
        milvus().list_collections()
    except Exception as exc:
        pytest.skip(f"儲存未啟動（docker compose -f deploy/compose.yaml up -d）：{type(exc).__name__}")
    import dagster as dg
    from samples.graphrag.e2e import tour
    from samples.graphrag.e2e_service import SERVICE, clean, run
    monkeypatch.setattr(pipeline, "_plugins", {})
    project = uniq("graphrag-svc-test")
    art, lines = f"{project}/graphrag", []
    try:
        with dg.DagsterInstance.ephemeral() as instance:
            version = run(project, art, show=lines.append, instance=instance)
            assert instance.get_materialized_partitions(dg.AssetKey(["compose", SERVICE.replace(".", "_")])) == {
                f"{project}/p_{control.data_project(project)['key']}"}
        assert any("graphrag_compose_graphrag" in l and " ok " in l for l in lines)
        found = artifact.parts(art)
        assert found["version"] == version and {n: p["type"] for n, p in found["parts"].items()} == {
            "entities": "graph", "attributes": "rdb", "passages": "retrieval", "communities": "retrieval", "sources": "files"} | artifact.DERIVED
        key = control.data_project(project)["key"]  # 示範結束時移除了註冊，輸出已不是現行輸出，所以直接查
        recs = [r["doc"] for r in pg().execute(f"select doc from dp_{key}.records where plugin = %s", (SERVICE,))]
        assert recs and all("+" in r["version"]["producer"]["plugin_version"] for r in recs)  # 版本帶建置後綴
        assert not services.status(SERVICE)  # 註冊已移除
        steps = asyncio.run(tour(art, show=lambda _: None))
        res = {(t, a.get("part")): o for t, a, o in steps}
        assert res[("search", "communities")]["items"] and res[("traverse", "entities")]["items"]
        assert res[("select", "attributes")]  # 最後一個是故意不合規的請求
    finally:
        clean(project, art)
