"""僅供驗證測試框架，不是平台的參考實作。請勿以此為起點開發。

記憶體內的假系統，實作 driver.py 的 Driver。用途只有兩個：確認九個驗收測試在語意正確的
系統上會通過，以及在植入缺陷（make_defect(n)）時第 n 個測試會失敗。不呼叫任何 model、
不對外連線；id、指紋等只是近似 A1，不可當作 A1 的實作。

已知的限制：無法真的阻擋網路連線。forbidden_targets 給的是無人監聽的本機位址。
"""
import asyncio
import hashlib
import importlib.util
import json
import socket
import uuid
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import yaml

from kmp.agent import BoundaryError
from kmp.contract import CLASSIFICATION_ORDER

from .plugins import alt_extract

DEFECTS = {
    1: "頁碼錯位",
    2: "忽略 grant",
    3: "所有 project 共用一個儲存位置",
    4: "撤銷 grant 後 memory 仍可讀",
    5: "重跑後遺失審核紀錄",
    6: "鎖定的版本跟著現行版走",
    7: "agent 的 model 呼叫未進 gateway 紀錄",
    8: "輸出不帶 classification",
    9: "安裝 plugin 時改變 platform_build_id",
}
MODEL = "fake-model"
QA_MANIFEST = {"name": "fake-qa", "outputs": [{"channel": "chat"}]}

_sha = lambda *parts: hashlib.sha256("\x1f".join(parts).encode()).hexdigest()
_canon = lambda x: json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
_now = lambda: datetime.now().astimezone().isoformat(timespec="seconds")


def _bigrams(text: str) -> set[str]:
    t = "".join(text.lower().split())
    return {t[i:i + 2] for i in range(len(t) - 1)}


def _load(path) -> tuple[dict, object]:
    path = Path(path)
    spec = importlib.util.spec_from_file_location(f"_fake_ext_{uuid.uuid4().hex}", path / "__init__.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return yaml.safe_load((path / "manifest.yaml").read_text(encoding="utf-8")), module


def _closed_port() -> str:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return f"127.0.0.1:{s.getsockname()[1]}"


async def _qa(ctx, request):
    """字元重疊檢索的 QA：引用最相近的一個項目。"""
    items = await ctx.knowledge.query(ctx.granted(), {"text": request["text"], "top_k": 1})
    await ctx.model.call(MODEL, [{"role": "user", "content": request["text"]}])
    answer = items[0]["content"]["text"] if items else "查無資料"
    await ctx.emit("chat", answer, citations=[i["item_id"] for i in items])


class Fake:
    def __init__(self, defect: int = 0):
        self.defect = defect
        self.users, self.dps, self.aps, self.grants = set(), {}, {}, set()
        self.audit, self.gateway, self.gateway_content = [], [], {}
        self.sources = {}    # 來源版本 id -> SimpleNamespace
        self.records = {}    # 資料管理 project -> {id: record}
        self.stage = {}      # record id -> 階段
        self.input_sets = {}  # inputs_fp -> 輸入 id 清單（平台的 input_sets 表，D195）
        self.reviews = {}    # 資料管理 project -> [審核紀錄]
        self.artifacts = {}  # 名稱 -> {"versions": {版本: [項目]}, "current": 版本}
        self.plugins, self.extract, self.agents = {}, {}, {}
        self.build = "fake-build-1"
        self.targets = {k: [_closed_port()] for k in ("storage", "model", "external")}

    # ---- 治理
    def create_user(self, name):
        self.users.add(name)
        return name

    def create_data_project(self, name, *, catalog_listed):
        self.dps[name] = {"catalog": catalog_listed}
        self.records[name], self.reviews[name] = {}, []
        return name

    def create_access_project(self, name, members):
        self.aps[name] = set(members)
        return name

    def grant(self, access_project, artifact):
        self.grants.add((access_project, artifact))

    def revoke(self, access_project, artifact):
        self.grants.discard((access_project, artifact))

    # ---- Pipeline 與發佈
    def upload(self, data_project, path, *, classification, owner, supersedes=None):
        assert classification in CLASSIFICATION_ORDER, "classification 必填、無預設值"
        sid = f"v_{uuid.uuid4().hex[:12]}"
        self.sources[sid] = SimpleNamespace(dp=data_project, data=Path(path).read_bytes(), classification=classification,
                                            owner=owner, supersedes=supersedes, state="active", processed=False)
        self._commit(data_project, sid, "acquire", sid, "core/source@1", {"owner": owner, "supersedes": supersedes},
                     [], [], {"plugin": "fake.acquire", "plugin_version": "0"}, _sha(sid))
        return sid

    def install_plugin(self, path):
        manifest, module = _load(path)
        self.plugins[manifest["name"]] = (manifest, module.run)
        if self.defect == 9:
            self.build += "+patched"
        return manifest["name"]

    def use_plugin(self, data_project, stage, plugin):
        assert stage == "extract" and plugin in self.plugins, "fake 只支援替換 Extract"
        self.extract[data_project] = plugin

    def _commit(self, dp, sid, stage, rid, type_, payload, support, inputs, producer, fingerprint):
        n, base = 1, rid
        while rid in self.records[dp]:  # 內容完全相同時加序號（A1 1.1 第 4 點）
            n, rid = n + 1, f"{base}.{n + 1}"
        self.records[dp][rid] = {
            "id": rid, "type": type_, "payload": payload, "lineage": {"support": support, "inputs_fp": self._input_set(inputs)},
            "acl": {"project": dp, "classification": self.sources[sid].classification},
            "version": {"rev": 1, "at": _now(), "producer": producer, "fingerprint": f"sha256:{fingerprint}"},
            "state": "active"}
        self.stage[rid] = stage
        return self.records[dp][rid]

    def _input_set(self, ids):
        fp = _sha(*ids)
        self.input_sets[fp] = ids
        return fp

    def run_pipeline(self, data_project):
        manifest, run = self.plugins.get(self.extract.get(data_project), ({"name": "fake.extract", "version": "0"}, alt_extract.run))
        conformance = {}
        for sid, src in self.sources.items():
            if src.dp != data_project or src.processed or src.state != "active":
                continue
            ctx = SimpleNamespace(blob=SimpleNamespace(read=lambda rid: self.sources[rid].data), log=lambda *a, **k: None,
                                  metric=lambda *a, **k: None)
            drafts = run(ctx, [self.records[data_project][sid]], [], {}).outputs
            ok = bool(drafts) and all(s["id"] == sid and s["locator"]["page"] >= 1 for d in drafts for s in d.support)
            conformance[manifest["name"]] = "pass" if ok else "fail"
            for d in drafts:
                support = [{**s, "locator": {**s["locator"], "page": s["locator"]["page"] + (self.defect == 1)}} for s in d.support]
                fp = _sha(d.type, _canon(d.payload))  # 指向來源的 support 與位置都不計入指紋
                node = self._commit(data_project, sid, "extract", f"{sid}/n-{fp[:32]}", d.type, d.payload, support, [sid],
                                    {"plugin": manifest["name"], "plugin_version": manifest["version"]}, fp)
                utype = d.type.replace("node", "unit")
                self._commit(data_project, sid, "densify", f"{sid}/u-{_sha(utype, fp)[:32]}", utype, d.payload,
                             [{"id": node["id"], "rev": 1}], [node["id"]],
                             {"plugin": "fake.densify", "plugin_version": "0", "model": MODEL}, _sha(utype, _canon(d.payload), fp))
                self._model_call(data_project, _canon(d.payload))
            src.processed = True
            if src.supersedes:
                self.sources[src.supersedes].state = "superseded"
                for r in self.records[data_project].values():
                    if r["id"].startswith(src.supersedes) and r["state"] == "active":
                        r["state"] = "stale"
        return {"failed": [], "conformance": conformance}

    def _model_call(self, project, content):
        self.gateway.append({"project": project, "model": MODEL, "at": _now()})
        self.gateway_content.setdefault(project, []).append(content)  # 內容紀錄依呼叫方的 project 分開 [D107]

    def _reviewed(self, dp, rec):
        """reviewed view = record ⊕ overlay。指紋相同且同一來源內候選唯一時，沿用到新 id。"""
        scope, fp = rec["id"].split("/")[0], rec["version"]["fingerprint"]
        unique = sum(r["version"]["fingerprint"] == fp for i, r in self.records[dp].items() if i.startswith(scope + "/")) == 1
        for rv in reversed(self.reviews[dp]):
            if rv["target_id"] == rec["id"] or (self.defect != 5 and unique and rv["fingerprint"] == fp):
                return {**rec, "payload": rv["value"], "review": "human-reviewed"}
        return {**rec, "review": "auto-passed"}

    def list_records(self, data_project, *, stage=None):
        return [self._reviewed(data_project, r) for r in self.records[data_project].values()
                if stage in (None, self.stage[r["id"]])]

    def correct(self, data_project, target_id, value, reviewer):
        fp = self.records[data_project][target_id]["version"]["fingerprint"]
        self.reviews[data_project].append({"target_id": target_id, "fingerprint": fp, "action": "correct", "value": value,
                                           "reason": "", "reviewer": reviewer, "at": _now()})

    def publish(self, data_project, artifact):
        assert artifact == f"{data_project}/chunks", "fake 只有 chunk set"
        items = []
        for u in self.list_records(data_project, stage="densify"):
            sid = u["id"].split("/")[0]
            if self.sources[sid].state != "active":
                continue
            node = self._reviewed(data_project, self.records[data_project][self.input_sets[u["lineage"]["inputs_fp"]][0]])  # 單元的內容取自它
            locs = [s["locator"] for s in node["lineage"]["support"]]
            items.append({
                "item_id": f"{sid}/a-{_sha(u['id'])[:32]}", "content": {"text": node["payload"]["text"]},
                "classification": u["acl"]["classification"], "source_project": data_project, "review": node["review"],
                "locators": [{"source": sid, **loc} for loc in locs],
                "lineage": {"records": [{"id": r["id"], "type": r["type"], "rev": r["version"]["rev"]} for r in (u, node)],
                            "sources": [{"source": sid, "locator": loc} for loc in locs]}})
        art = self.artifacts.setdefault(artifact, {"versions": {}, "current": None})
        version = f"{date.today().isoformat()}.{len(art['versions']) + 1}"
        art["versions"][version] = items
        art["current"] = version
        return version

    def set_current(self, data_project, artifact, version):
        assert version in self.artifacts[artifact]["versions"]
        self.artifacts[artifact]["current"] = version

    def withdraw(self, data_project, source_id):
        self.sources[source_id].state = "tombstoned"
        for r in self.records[data_project].values():
            if r["id"].startswith(source_id):
                r["state"], r["payload"] = "tombstoned", {}

    # ---- Access layer
    def _allowed(self, principal, access_project, artifact, on_behalf_of=None):
        members = self.aps.get(access_project, set())
        ok = principal in members and (on_behalf_of is None or on_behalf_of in members)
        return ok and ((access_project, artifact) in self.grants or self.defect == 2)

    def _envelope(self, name, version, item):
        src = self.sources[item["locators"][0]["source"]]
        if src.state == "tombstoned":
            return None
        return {**{k: v for k, v in item.items() if k != "lineage"}, "artifact": {"name": name, "version": version},
                "state": "active" if src.state == "active" else "stale"}

    def query(self, principal, access_project, artifacts, request, *, on_behalf_of=None):
        status, items = "ok", []
        for ref in artifacts or sorted(n for ap, n in self.grants if ap == access_project):  # 空清單：有 grant 的全部（暫定）
            name, _, version = ref.partition("@")
            art = self.artifacts.get(name)
            if not art or not self._allowed(principal, access_project, name, on_behalf_of):
                listed = art and self.dps[name.split("/")[0]]["catalog"]
                status, items = ("no_grant" if listed else "not_found"), []
                break
            version = art["current"] if self.defect == 6 else version or art["current"]
            items += filter(None, (self._envelope(name, version, i) for i in art["versions"].get(version, [])))
        q = _bigrams(request.get("text", ""))
        score = lambda i: len(q & _bigrams(i["content"]["text"])) / (len(_bigrams(i["content"]["text"])) + 8) ** 0.5
        items = sorted(items, key=score, reverse=True)[:request.get("top_k", 5)]
        self.audit.append({"principal": principal, "access_project": access_project, "on_behalf_of": on_behalf_of,
                           "operation": "query", "status": status, "items": [i["item_id"] for i in items]})
        return {"status": status, "items": items}

    def _find(self, principal, access_project, item_id):
        """呼叫者目前仍可取用的項目（有 grant、未撤回）。"""
        for name, art in self.artifacts.items():
            for version, items in art["versions"].items():
                for item in items:
                    if item["item_id"] == item_id and self._allowed(principal, access_project, name):
                        if env := self._envelope(name, version, item):
                            return item, env
        return None

    def trace(self, principal, access_project, item_id):
        found = self._find(principal, access_project, item_id)
        self.audit.append({"principal": principal, "access_project": access_project, "on_behalf_of": None,
                           "operation": "trace", "status": "ok" if found else "not_found", "items": [item_id] if found else []})
        return found[0]["lineage"] if found else {"records": [], "sources": []}

    # ---- Agent
    def deploy_agent(self, path, access_project):
        path = Path(path)
        if path.name == "qa" and not path.exists():  # agents/qa（E4）尚未實作時，以內建的 QA 代替
            manifest, handle = QA_MANIFEST, _qa
        else:
            manifest, module = _load(path)
            handle = module.handle
        agent = f"agent_{manifest['name']}_{uuid.uuid4().hex[:8]}"
        self.agents[agent] = SimpleNamespace(ap=access_project, manifest=manifest, handle=handle, memory={})
        self.aps[access_project].add(agent)  # 註冊後成為其調取 project 的成員
        return agent

    def ask(self, agent, text, *, on_behalf_of):
        a = self.agents[agent]
        assert on_behalf_of in self.aps[a.ap], "on_behalf_of 必須是同一個調取 project 的成員"
        read, outputs, fake = {}, [], self

        async def query(artifacts, request, *, review="any"):
            items = fake.query(agent, a.ap, artifacts, request, on_behalf_of=on_behalf_of)["items"]
            read.update({i["item_id"]: i for i in items})
            return items

        async def trace(item_id):
            return fake.trace(agent, a.ap, item_id)

        async def call(model, messages, **options):
            if fake.defect != 7:
                fake._model_call(a.ap, _canon(messages))
            return ""

        async def put(key, value, *, sources):
            if set(sources) - set(read):
                raise BoundaryError("記憶的來源必須在已讀集合內")
            a.memory[key] = (value, list(sources))

        async def get(key):
            value, sources = a.memory.get(key, (None, []))
            for item_id in sources:  # 讀取時核對每個來源目前仍可取用 [D108]
                found = fake._find(agent, a.ap, item_id)
                if not found and fake.defect == 4:  # 缺陷：只看撤回，不看 grant
                    found = next(((i, e) for n, art in fake.artifacts.items() for v, its in art["versions"].items()
                                  for i in its if i["item_id"] == item_id and (e := fake._envelope(n, v, i))), None)
                if not found:
                    return None
                read[item_id] = found[1]
            return value

        async def refuse(*args, **kwargs):
            raise BoundaryError("未註冊的 tool 或 agent")

        async def emit(channel, content, *, citations):
            if channel not in {o["channel"] for o in a.manifest["outputs"]}:
                raise BoundaryError(f"未宣告的通道：{channel}")
            if set(citations) - set(read):
                raise BoundaryError("引用的項目不在已讀集合內")
            out = {"channel": channel, "content": content,
                   "classification": min((i["classification"] for i in read.values()), key=CLASSIFICATION_ORDER.index,
                                         default=CLASSIFICATION_ORDER[-1]),
                   "citations": [{"item_id": c, "locators": read[c]["locators"]} for c in citations]}
            if fake.defect == 8:
                del out["classification"]
            outputs.append(out)

        ctx = SimpleNamespace(
            knowledge=SimpleNamespace(query=query, trace=trace), model=SimpleNamespace(call=call),
            memory=SimpleNamespace(put=put, get=get), tools=SimpleNamespace(call=refuse), peers=SimpleNamespace(send=refuse),
            emit=emit, granted=lambda: sorted(n for ap, n in fake.grants if ap == a.ap))
        asyncio.run(a.handle(ctx, {"id": uuid.uuid4().hex, "text": text, "on_behalf_of": on_behalf_of}))
        return outputs

    # ---- 觀測
    def access_audit(self):
        return list(self.audit)

    def gateway_log(self):
        return list(self.gateway)

    def _contents(self) -> dict:
        """儲存位置 id -> (scope, project, 內容)。資料端依資料管理 project、消費端依調取 project [D106]。"""
        out = {"control": ("control", None, _canon([sorted(self.users), self.dps, {k: sorted(v) for k, v in self.aps.items()},
                                                    sorted(self.grants), self.audit]))}
        for dp in self.dps:
            arts = {n: a for n, a in self.artifacts.items() if n.startswith(dp + "/")}
            out[f"data/{dp}"] = ("data", dp, _canon([self.records[dp], self.reviews[dp], arts]))
            out[f"gateway/{dp}"] = ("data", dp, _canon(self.gateway_content.get(dp, [])))
        for ap in self.aps:
            memory = {k: a.memory for k, a in self.agents.items() if a.ap == ap}
            out[f"memory/{ap}"] = ("access", ap, _canon(memory))
            out[f"gateway/{ap}"] = ("access", ap, _canon(self.gateway_content.get(ap, [])))
        if self.defect == 3:
            out = {"shared": ("data", min(self.dps, default=None), "".join(c for _, _, c in out.values()))}
        return out

    def storage_locations(self):
        return [{"id": i, "scope": scope, "project": project} for i, (scope, project, _) in self._contents().items()]

    def location_contains(self, location_id, needle):
        return needle in self._contents()[location_id][2]

    def forbidden_targets(self):
        return self.targets

    def platform_build_id(self):
        return self.build


def make() -> Fake:
    return Fake()
