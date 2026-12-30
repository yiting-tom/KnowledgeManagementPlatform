"""人工校驗疊加層 [D288]：原始紀錄不動，人的決定存在 reviews 表，每個階段讀輸入時才合併。

提交用 submit、submit_many（通過、退回、修改）與 add（補上漏讀的內容）。查詢用 decisions、unconfirmed 與 unreviewed（還沒有人看過的）。
審核政策用 policy 與 set_policy：none 或 all。all 時，有項目沒有人看過就不能發佈 [D291]。
View 是一次計算用的全部決定。pipeline 用它合併輸入，artifact 用它標出審核狀態。plugin 收到的紀錄結構和原本相同，所以都不用改。

檔案換新版、或同一來源重跑後 id 改變時，決定依「原始內容相同」沿用到新紀錄（見 _alike）。沿用在讀取時計算，不寫入。
"""
import copy
import json
import re
import warnings
from dataclasses import dataclass
from fnmatch import fnmatchcase
from functools import cached_property
from graphlib import TopologicalSorter

from jsonschema import Draft202012Validator

from kmp.revise import revise
from kmp.types import SCHEMAS

from . import control, pipeline, profile, storage
from .config import pg

HUMAN = "human"  # 補上的內容的 producer.plugin。保留名稱，plugin 不能用
EDITABLE = {"extract": "*", "densify": "core/unit.fact@*", "cluster": "core/relation@*", "synthesize": "core/knowledge.*"}  # 階段 -> 可以修改的 type
_RECORD = re.compile(r"\b(?:v_[0-9a-f]{12}|p_[0-9a-f]+)/[nurka]-[0-9a-f]{8,32}(?:\.\d+)?")
_REF = re.compile(r"(?:v_[0-9a-f]{12}|p_[0-9a-f]+)/[nurka]-[0-9a-f]{8,32}(?:\.\d+)?|assets/[0-9a-f]{64}")
_LOCATOR = Draft202012Validator({
    "type": "object", "additionalProperties": False, "required": ["page"], "properties": {
        "page": {"type": "integer", "minimum": 1}, "kind": {"enum": ["page", "slide", "sheet", "document"]}, "label": {"type": "string"},
        "region": {"type": "array", "minItems": 4, "maxItems": 4, "items": {"type": "number", "minimum": 0, "maximum": 1}},
        "range": {"type": "string", "pattern": r"^[A-Z]+[1-9]\d*(:[A-Z]+[1-9]\d*)?$"}, "order": {"type": "integer"}, "anchor": {"type": "string"}}})


class ReviewError(ValueError):
    """提交的決定不合格，沒有寫入。訊息說明原因與怎麼改。"""


@dataclass(frozen=True, eq=False)
class Decision:
    """一個目標的最後一筆決定，加上目標紀錄的資料。"""
    review: dict
    unit: str
    plugin: str
    live: bool
    stage: str
    type: str
    noop: bool  # 修改的值和原始內容相同：效果等於核准
    changed: bool  # 曾經有過通過以外的決定

    @property
    def target(self) -> str:
        return self.review["target_id"]

    @property
    def action(self) -> str:
        return "approve" if self.noop else self.review["action"]

    @property
    def same(self) -> tuple:  # 兩個決定的效果相同時，這個值相等
        return self.action, pipeline.canonical(None if self.noop else self.review.get("value"))

    @property
    def blocks(self) -> bool:
        """在新版找不到對應的紀錄時，要不要由人確認。通過不改變內容，所以不必。補上的內容不沿用就會消失，所以要。"""
        return self.action != ("reject" if self.plugin == HUMAN else "approve")


class View:
    """一個 project 全部的決定。建立時讀一次。沒有決定時，其他方法都不讀資料庫。"""
    # ponytail: 每次都載入全部的決定。決定多到成為負擔時，改成只讀要處理的單位與它的舊版

    def __init__(self, key: str):
        self.key, self._memo, self._human = key, {}, {}
        rows, last = storage.reviews(key), {}
        for r in rows:
            t = r["review"]["target_id"]
            last[t] = Decision(**r, changed=not (r["noop"] or r["review"]["action"] == "approve") or (t in last and last[t].changed))
        self.last: dict[str, Decision] = last
        self.units: dict[str, list[Decision]] = {}
        for d in last.values():
            self.units.setdefault(d.unit, []).append(d)

    @cached_property
    def sources(self) -> dict[str, dict]:
        return pipeline._sources(self.key)

    def lineup(self, unit: str) -> list[str]:
        """這個單位與它取代的全部舊版。"""
        return [unit, *(o["id"] for o in pipeline.older(self.sources, unit))] if unit in self.sources else [unit]

    def effective(self, unit: str) -> tuple[dict[str, Decision], list[Decision]]:
        """（{現行紀錄 id: 生效的決定}, 對不上的決定）。包含從舊版、從重跑前的紀錄沿用的決定。近的優先。"""
        if not self.last:
            return {}, []
        for u in reversed(self.lineup(unit)):  # 從最舊的一版算起
            if u not in self._memo:
                self._memo[u] = self._resolve(u)
        return self._memo[unit]

    def _resolve(self, unit: str) -> tuple[dict[str, Decision], list[Decision]]:
        mine = self.units.get(unit, [])
        used, left, groups, now = {d.target: d for d in mine if d.live}, [], [], {}
        # 同一個單位重跑後已經不是現行的紀錄。修改之後再通過，是人表示不再沿用
        gone, loose = [d for d in mine if not d.live and (d.blocks or not d.changed) and not (d.plugin == HUMAN and d.action == "reject")], {}
        same = _alike(self.key, [d.target for d in gone])
        for d in gone:
            loose.setdefault(same[d.target], []).append(d)
        groups += [(k, ds, True) for k, ds in loose.items()]
        # 取代的那一版：內容相同的每一筆，與它自己也對不上的
        if (prev := (self.sources.get(unit) or {"payload": {}})["payload"].get("supersedes")) in self._memo:
            was, unresolved = self._memo[prev]
            if was or unresolved:
                types, before = {d.type for d in [*was.values(), *unresolved]}, {}  # 沒有決定的型別不必比
                old = [r["id"] for r in storage.contents(self.key, prev) if r["type"] in types]
                same = _alike(self.key, [*old, *(d.target for d in unresolved)])
                for i in old:
                    d = was.get(i)
                    if not (d and d.plugin == HUMAN and d.action == "reject"):  # 撤掉的補上內容當作不存在
                        before.setdefault(same[i], []).append(d)
                for d in unresolved:
                    before.setdefault(same[d.target], []).append(d)
                groups += [(k, ds, False) for k, ds in before.items() if any(ds)]
        if not groups:
            return used, left
        types = {d.type for _, ds, _ in groups for d in ds if d}
        here = [r["id"] for r in storage.contents(self.key, unit) if r["type"] in types]
        for i, k in _alike(self.key, here).items():
            now.setdefault(k, []).append(i)
        stem = lambda i: re.sub(r"\.\d+$", "", i)
        for k, ds, rerun in groups:
            found = now.get(k, [])
            free = [i for i in found if i not in used]
            if found and not free:  # 每一筆都已經有更近的決定
                continue
            # 舊的有幾筆相同的內容，決定都一樣，新的筆數沒有變多：才不會用錯。
            # 重跑後只剩同內容的另一份時（id 只差序號），分不出人退回的是哪一份
            if free and None not in ds and len({d.same for d in ds}) == 1 and len(found) <= len(ds) \
                    and not (rerun and {stem(i) for i in found} & {stem(d.target) for d in ds}):
                used |= dict.fromkeys(free, ds[0])
            else:
                left += [d for d in dict.fromkeys(ds) if d and d.blocks]
        return used, left

    def of(self, record_id: str) -> Decision | None:
        unit, _, name = record_id.partition("/")
        return self.effective(unit)[0].get(record_id) if name and self.last else None

    def apply(self, records: list[dict]) -> list[dict]:
        """合併人的決定：退回的不在結果中，修改的換掉 payload 與 fingerprint。其他欄位不變，原本的紀錄物件不動。"""
        if not self.last:
            return records
        out, moved = [], self._moved(records)
        for r in records:
            d = self.of(r["id"])
            if d and d.action == "reject":
                continue
            if d and d.action == "correct" and (value := moved.get(r["id"], d.review["value"])) != r["payload"]:
                # 以原始的 fingerprint 代替 support 的：它已經包含 support 的內容
                fp = pipeline.fingerprint(r["type"], value, [r["version"]["fingerprint"]])
                r = r | {"payload": copy.deepcopy(value), "version": r["version"] | {"fingerprint": fp}}
            out.append(r)
        return out

    def _moved(self, records: list[dict]) -> dict[str, dict]:
        """{紀錄 id: 修改的值}：沿用來的修改裡提到舊版的紀錄時，換成新版對應的紀錄。"""
        todo = [(r, d) for r in records if (d := self.of(r["id"])) and d.action == "correct" and d.target != r["id"] and _ids(d.review["value"], d.unit)]
        if not todo:
            return {}
        olds = storage.latest(self.key, [d.target for _, d in todo])
        named = lambda r: [*_ids(r["payload"]), *(s["id"] for s in r["lineage"]["support"] if "locator" not in s)]
        same = _alike(self.key, [i for r, d in todo for x in (r, olds[d.target]) for i in named(x)])
        out = {}
        for r, d in todo:
            to = {}
            for i in dict.fromkeys(named(r)):
                to.setdefault(same.get(i), []).append(i)
            # 兩筆的內容相同，所以每個舊的 id 都有對應。內容相同的幾筆依出現的順序對應
            ids = {i: to[same[i]].pop(0) for i in dict.fromkeys(named(olds[d.target])) if to.get(same.get(i))} | {d.unit: r["id"].split("/")[0]}
            out[r["id"]] = _replace(d.review["value"], lambda i: ids.get(i, i), d.unit)
        return out

    def touches(self, unit: str) -> bool:
        """人的決定有沒有改變過這個單位（或它的舊版）的內容。project 層的單位看全部的決定。"""
        if not self.last:
            return False
        units = self.lineup(unit) if unit in self.sources else self.units
        return any(d.changed or d.plugin == HUMAN for u in units for d in self.units.get(u, []))

    def depends(self, records: list[dict]) -> bool:
        """這些紀錄本身或它們的上游，有沒有被人的決定改變過（包含之後收回的）。"""
        seen, todo = set(), {r["id"]: r for r in records}
        while todo:
            for i in todo:
                d = self.last.get(i) or self.of(i)
                if d and (d.changed or d.plugin == HUMAN):
                    return True
            seen |= todo.keys()
            up = {s["id"] for r in todo.values() for s in r["lineage"]["support"] if "locator" not in s} - seen
            todo = storage.latest(self.key, list(up)) if up else {}
        return False

    def emptied(self, run: dict | None, unit: str, raw, outputs) -> bool:
        """沒有輸入的單位，是不是因為人的決定才沒有輸入，而且還沒清掉舊輸出或失敗的紀錄。raw、outputs：讀原始輸入與現行輸出的函式。"""
        if not self.last or not self.touches(unit):
            return False
        if out := outputs():
            return bool(raw()) or self.depends(out)
        return bool(run) and run["status"] != "ok"

    def reviewed(self, record: dict, get=None) -> bool:
        """有人對這筆紀錄做過決定，或它不是 model 寫的，而且全部的上游都看過。model 寫的內容可能有錯，看過上游不算看過它 [D291]。"""
        if not self.last:
            return False
        get = get or (lambda i: storage.get(self.key, i))
        if record["id"] not in self._human:
            d = self.of(record["id"])
            ups = record["lineage"]["support"]
            self._human[record["id"]] = bool(d and d.action != "reject") or (
                bool(ups) and not _by_model(record) and all("locator" not in s and self.reviewed(get(s["id"]), get) for s in ups))
        return self._human[record["id"]]

    def unconfirmed(self, plugins: set[str] | None = None) -> list[tuple[str, Decision]]:
        """（現行的單位, 對不上的決定）。plugins：只看這些 plugin 的紀錄與人補上的內容。已停用的來源與等待中的新版不列入。"""
        if not self.last:
            return []
        held = pipeline.inactive(self.key)
        return [(u, d) for u in [*(i for i in self.sources if i not in held), f"p_{self.key}"] for d in self.effective(u)[1]
                if plugins is None or d.plugin == HUMAN or d.plugin in plugins]


# ---- 和版本無關的比對 ----

_same: dict[tuple[str, str], str] = {}  # （project 的 key, 紀錄 id）-> 比對值。id 由內容算出，同一個 id 的內容不會變，所以可以留在行程內


def _replace(x, to, unit: str = ""):
    """把 x 裡每一個紀錄 id 換成 to(id)。unit：另外也換這個來源 id。不看欄位名稱，所以外部 plugin 自訂的欄位也處理。"""
    if isinstance(x, str):
        x = _RECORD.sub(lambda m: to(m[0]), x)
        return re.sub(rf"\b{unit}\b(?!/[nurka]-)", lambda m: to(m[0]), x) if unit else x
    if isinstance(x, list):
        return [_replace(v, to, unit) for v in x]
    return {k: _replace(v, to, unit) for k, v in x.items()} if isinstance(x, dict) else x


def _ids(x, unit: str = "") -> list[str]:
    """x 裡的紀錄 id，依出現的順序。"""
    out = []
    _replace(x, lambda i: out.append(i) or i, unit)
    return out


def _alike(key: str, record_ids: list[str]) -> dict[str, str]:
    """{紀錄 id: 比對值}。type、payload 與依據的內容都相同時，比對值相同，不論是哪一版的來源。

    不用 fingerprint 比：payload 會指到同一來源的其他紀錄（OCR 的 target、圖形結構的 members），id 含來源的 id，換版後一定不同。
    這裡把 id 換成被指到的紀錄自己的比對值，support 也一樣，一層一層往上。"""
    if len(_same) > 500_000:  # ponytail: 滿了就全部清掉重算。經常發生時改成 LRU
        _same.clear()
    recs, todo = {}, {i for i in record_ids if (key, i) not in _same}
    up = lambda r: {*_ids(r["payload"]), *(s["id"] for s in r["lineage"]["support"] if "locator" not in s)}
    while todo:
        got = storage.latest(key, list(todo))
        recs |= got
        todo = {i for r in got.values() for i in up(r)} - recs.keys() - todo
        todo = {i for i in todo if (key, i) not in _same}
    value = lambda i: _same.get((key, i), i)  # 沒有這筆紀錄時用 id 本身
    for i in TopologicalSorter({i: up(r) & recs.keys() for i, r in recs.items()}).static_order():
        r, unit = recs[i], i.split("/")[0]
        payload = _replace(r["payload"], lambda x: "@" if x == unit else value(x), unit)
        if unit.startswith("p_"):  # 跨檔的紀錄（群的成員）依來源與 id 排序，換版後順序會變，所以只比有哪些
            payload = {k: sorted(v) if isinstance(v, list) and v and all(map(_RECORD.fullmatch, map(str, r["payload"][k]))) else v for k, v in payload.items()}
        support = sorted(value(s["id"]) for s in r["lineage"]["support"] if "locator" not in s)
        _same[key, i] = pipeline.sha(r["type"], pipeline.canonical(payload), *support)
    return {i: value(i) for i in record_ids}


# ---- 提交 ----

def _who(reason: str, reviewer: str) -> dict:
    for name, value in (("reason", reason), ("reviewer", reviewer)):
        if not isinstance(value, str) or not value.strip():
            raise ReviewError(f"{name} 必填")
    return {"reason": reason, "reviewer": reviewer}


def _json(value) -> None:
    try:
        text = json.dumps(value, ensure_ascii=False, allow_nan=False)
        text.encode()
    except (TypeError, ValueError) as exc:
        raise ReviewError(f"value 不是合法的 JSON：{exc}") from None
    if not isinstance(value, dict) or "\\u0000" in text:
        raise ReviewError("value 要是完整的 payload（JSON 物件），文字不能含 NUL 字元")


def _valid(type_: str, payload: dict) -> None:
    if type_ in SCHEMAS and (error := next(Draft202012Validator(SCHEMAS[type_]).iter_errors(payload), None)):
        raise ReviewError(f"不符合 {type_} 的 schema：{'.'.join(map(str, error.absolute_path))} {error.message}"[:300])


def _refs(value: dict, allowed: set[str]) -> None:
    if bad := sorted(set(_REF.findall(json.dumps(value))) - allowed):
        raise ReviewError(f"value 提到不屬於這筆紀錄的其他紀錄或資產：{'、'.join(bad[:5])}")


def _strings(x) -> set[str]:
    return {x} if isinstance(x, str) else set().union(*map(_strings, x.values() if isinstance(x, dict) else x)) if isinstance(x, (dict, list)) else set()


def _base(key: str, record: dict) -> list[str]:
    """這筆紀錄依據的、可以修改的紀錄。"""
    out, todo = [], [record]
    while todo and len(out) < 10:
        up = storage.latest(key, [s["id"] for r in todo for s in r["lineage"]["support"] if "locator" not in s])
        todo = []
        for r in up.values():
            (out.append(f"{r['id']}（{_stage(r['id'])} 的 {r['type']}）") if _editable(r) else todo.append(r))
    return out[:10]


def _stage(record_id: str) -> str:
    letter = record_id.partition("/")[2][:1]
    return next((s for s, x in pipeline.LAYER.items() if x == letter), "acquire")


def _by_model(record: dict) -> bool:
    """執行時用過 model，包含 OCR、表格辨識與 embedding。ponytail: 平台只記到一次執行，分不出其中哪幾筆不是 model 寫的，所以全部都要人看。"""
    return bool(record["version"]["producer"].get("model"))


def _editable(record: dict) -> bool:
    return fnmatchcase(record["type"], EDITABLE.get(_stage(record["id"]), ""))


def submit(project: str, target: str, action: str, *, fingerprint: str, reason: str, reviewer: str, value: dict | None = None) -> dict:
    """提交一筆決定，回傳寫入的 ReviewRecord。不合格時丟出 ReviewError，不寫入。

    action：approve（用原始內容，也用來收回之前的決定）、reject（不交給下游）、correct（payload 換成 value）。
    fingerprint：呼叫者看到的原始紀錄的 version.fingerprint。value：完整的 payload。表格只要改格子的 text，其他重複的內容由平台重算（見 kmp.revise）。
    目標已經不是現行紀錄時，只能表示不再沿用之前的決定：approve，補上的內容則是 reject。
    其他紀錄抄了這筆紀錄原本的文字時，用 warnings.warn 列出：平台不會改它們。"""
    one = {"target_id": target, "fingerprint": fingerprint, "action": action} | ({"value": value} if value is not None else {})
    res = submit_many(project, [one], reason=reason, reviewer=reviewer)
    if res["errors"]:
        raise ReviewError(res["errors"][0]["message"])
    return res["accepted"][0]


def submit_many(project: str, decisions: list[dict], *, reason: str = "", reviewer: str = "") -> dict:
    """一次提交很多筆，依序檢查，規則和 submit 相同。合格的寫入，不合格的不寫入。回傳 {accepted: [ReviewRecord], errors: [{target_id, message}]}。

    decisions：[{target_id, fingerprint, action, value?, reason?, reviewer?}]，其他的鍵不讀。沒有帶 reason、reviewer 的用參數的值。
    例如看過 unreviewed 列出的紀錄之後：submit_many(project, [r | {"action": "approve"} for r in 看過的], reason=…, reviewer=…)。"""
    key, accepted, errors, new = control.data_project(project)["key"], [], [], []
    with storage.locked(key):  # 和上傳、換版、其他提交互斥。執行中的單位不必等：它讀的是舊的決定，下一次 plan 會是待執行
        at, view, live, seen = storage.clock().isoformat(), View(key), {}, set()
        recs = storage.latest(key, [d["target_id"] for d in decisions if isinstance(d.get("target_id"), str)])
        for d in decisions:
            rec = recs.get(target := str(d.get("target_id")))
            if new and rec and (target in seen or d.get("action") == "correct" and _stage(target) not in ("extract", "densify")):  # 要看到同一批前面的決定：同一個目標，或兩個群改成同一個 label
                storage.add_reviews(key, new)
                new, view = [], View(key)
            try:
                doc = _checked(project, view, live, rec, d, _who(d.get("reason", reason), d.get("reviewer", reviewer)))
            except ReviewError as exc:
                errors.append({"target_id": d.get("target_id"), "message": str(exc)})
                continue
            accepted.append(doc | {"at": at})
            new.append(accepted[-1])
            seen.add(target)
        storage.add_reviews(key, new)
    return {"accepted": accepted, "errors": errors}


def _checked(project: str, view: View, live: dict[str, set[str]], rec: dict | None, d: dict, who: dict) -> dict:
    """檢查一筆決定，回傳要寫入的 ReviewRecord（不含 at）。live：每個單位現行紀錄的 id，同一批共用。"""
    target, action, value, key = d.get("target_id"), d.get("action"), d.get("value"), view.key
    if action not in ("approve", "reject", "correct"):
        raise ReviewError(f"還不支援 {action}（adjudicate 之後再做）。請用 approve、reject 或 correct")
    if (action == "correct") != (value is not None):
        raise ReviewError("correct 必須帶 value，其他的 action 不能帶 value")
    if not rec:
        raise ReviewError(f"project {project} 沒有紀錄 {target}")
    if _stage(target) == "acquire":
        raise ReviewError("來源檔案不能改。請改 extract 的紀錄，或上傳新版")
    if not _editable(rec):
        raise ReviewError(f"{target}（{_stage(target)} 的 {rec['type']}）是由其他紀錄產生的。它依據 {'、'.join(_base(key, rec))}。請改那些紀錄")
    old, human = view.last.get(target), rec["version"]["producer"]["plugin"] == HUMAN
    unit = target.split("/")[0]
    src = view.sources.get(unit)
    if unit not in live:
        live[unit] = {r["id"] for r in storage.contents(key, unit)}
    if target not in live[unit] or (src and src["state"] != "active"):
        close = "reject" if human else "approve"
        if not old or action != close:
            raise ReviewError(f"{target} 不是現行紀錄（重跑後已改變，或來源已被取代、移除）。請對新的紀錄提交決定。"
                              f"對它只能提交 {close}，表示不再沿用之前的決定")
    if d.get("fingerprint") != rec["version"]["fingerprint"]:
        raise ReviewError(f"{target} 的 fingerprint 和現行的原始紀錄不同。內容可能已經改變，請重新讀取再提交")
    if action == "correct":
        now = [r["payload"] for r in view.apply([rec])] if target in live[unit] else []
        value = _corrected(key, view, rec, [rec["payload"], *(p for p in now if p != rec["payload"])], value)
    if action != "approve" and _stage(target) == "extract":
        _warn_copies(key, rec, value or {})
    return {"target_id": target, "fingerprint": d["fingerprint"], "action": action} | ({"value": value} if action == "correct" else {}) | who


def _corrected(key: str, view: View, rec: dict, olds: list[dict], value: dict) -> dict:
    """檢查 value，並重算同一筆紀錄裡重複的內容。"""
    raw = rec["payload"]
    _json(value)
    _valid(rec["type"], value)
    if value.get("origin") != raw.get("origin"):
        raise ReviewError(f"origin 不能改，請保留 {raw.get('origin')}")
    if rec["type"].startswith("core/relation@"):
        if not set(value["members"]) <= set(raw["members"]):
            raise ReviewError("members 只能減少，不能加入新的成員：這筆關係沒有它們的出處")
        others = [r for r in view.apply(storage.records(key, "cluster", rec["id"].split("/")[0])) if r["id"] != rec["id"] and r["type"] == rec["type"]]
        if value.get("label") and value["label"] in {r["payload"].get("label") for r in others}:
            raise ReviewError(f"label「{value['label']}」和另一個群相同。label 在 project 內要唯一")
    if rec["type"].startswith("core/knowledge.") and value.get("topic") != raw.get("topic"):
        raise ReviewError("topic 是所屬群的 label，不能在這裡改。請改那個群")
    _refs(value, {s["id"] for s in rec["lineage"]["support"]} | set(_REF.findall(json.dumps(raw))))
    try:
        value = revise(rec["type"], olds, value)
    except ValueError as exc:
        raise ReviewError(str(exc)) from None
    _valid(rec["type"], value)
    return value


def _warn_copies(key: str, rec: dict, value: dict) -> None:
    """同一來源的其他紀錄在讀取時抄了這筆的文字（連接線兩端的文字、圖片所在格的表頭）。它們不會跟著變，所以提醒。"""
    gone = _strings(rec["payload"]) - _strings(value)
    copied = lambda p: {p.get("from_text"), p.get("to_text")} | {(p.get("cell") or {}).get(k) for k in ("row_header", "col_header")}
    if hit := [r["id"] for r in storage.records(key, "extract", rec["id"].split("/")[0]) if r["id"] != rec["id"] and copied(r["payload"]) & gone]:
        warnings.warn(f"這些紀錄仍有原本的文字，請一併檢查：{'、'.join(hit[:10])}" + (f" 等 {len(hit)} 筆" if len(hit) > 10 else ""), stacklevel=5)


def add(project: str, source: str, type: str, payload: dict, locator: dict, *, reason: str, reviewer: str) -> str:
    """補上來源裡漏讀的內容，回傳新紀錄的 id。它是一筆普通的 Extract 紀錄，producer.plugin 是 human。撤掉時對它提交 reject。

    locator：{page, region?, range?, …}（A1 1.3）。試算表的表格必須有 range。相同的內容與位置再補一次是同一筆，之前撤掉的會再生效。"""
    who = _who(reason, reviewer)
    if type not in SCHEMAS or not type.startswith("core/node."):
        raise ReviewError(f"只能補上共用的 core/node.* 紀錄，不能補 {type}")
    _json(payload)
    _valid(type, payload)
    if error := next(_LOCATOR.iter_errors(locator), None):
        raise ReviewError(f"locator 不正確（page 必填，從 1 起算）：{'.'.join(map(str, error.absolute_path))} {error.message}")
    if "layout" in payload and "range" not in locator:
        raise ReviewError("試算表的表格必須在 locator 給 range，例如 A1:D9。下游用它算出每一列的列號")
    try:
        payload = revise(type, [], payload)
    except ValueError as exc:
        raise ReviewError(str(exc)) from None
    key = control.data_project(project)["key"]
    with storage.locked(key):
        src = storage.get(key, source)
        if not src or not src["type"].startswith("core/source@"):
            raise ReviewError(f"project {project} 沒有來源 {source}")
        if src["state"] != "active":
            raise ReviewError(f"來源 {source} 已被取代或移除，不能補上內容")
        here = storage.records(key, "extract", source)
        _refs(payload, {r["id"] for r in here} | {x for r in here for x in _REF.findall(json.dumps(r["payload"]))})
        page = next((loc for r in here for loc in r["lineage"]["locators"] if loc["page"] == locator["page"]), {})
        locator = {k: page[k] for k in ("kind", "label") if k in page} | locator  # 頁層級的欄位，同一頁的紀錄都相同
        rid = f"{source}/{pipeline.LAYER['extract']}-{pipeline.sha(HUMAN, type, pipeline.canonical(payload), pipeline.canonical(locator))[:32]}"
        rec = storage.get(key, rid)
        if not rec:
            support, inputs_fp = [{"id": source, "rev": src["version"]["rev"], "locator": locator}], pipeline.sha(source)
            rec = {"id": rid, "type": type, "payload": payload,
                   "lineage": {"support": support, "inputs_fp": inputs_fp, "locators": pipeline._locators(support, {})}, "acl": src["acl"],
                   "version": {"rev": 1, "at": pipeline._now(), "producer": {"plugin": HUMAN, "plugin_version": "0", "cfg": profile.digest({})},
                               "fingerprint": pipeline.fingerprint(type, payload, [])}, "state": "active"}
            storage.append(key, "extract", HUMAN, source, rec, (inputs_fp, [source]))
        if not (old := View(key).last.get(rid)) or old.action != "approve":  # 誰補的、為什麼，記成一筆決定
            storage.add_reviews(key, [{"target_id": rid, "fingerprint": rec["version"]["fingerprint"], "action": "approve"} | who | {"at": storage.clock().isoformat()}])
    return rid


# ---- 查詢 ----

def decisions(project: str) -> list[dict]:
    """每個目標的最後一筆決定（ReviewRecord 的欄位），加上 type、stage、source、status、applies_to（生效的紀錄 id）。

    status：effective（用在目標本身）、carried（沿用到新紀錄）、unconfirmed（待確認，見 unconfirmed）、inactive（不再影響任何現行內容）。"""
    view, used = View(control.data_project(project)["key"]), {}
    if not view.last:
        return []
    for u in [*(i for i, s in view.sources.items() if s["state"] == "active"), f"p_{view.key}"]:
        for rid, d in view.effective(u)[0].items():
            used.setdefault(d.target, []).append(rid)
    todo = {d.target for _, d in view.unconfirmed(_enabled(project))}
    status = lambda t: "unconfirmed" if t in todo else "effective" if t in used.get(t, ()) else "carried" if t in used else "inactive"
    return [d.review | {"type": d.type, "stage": d.stage, "source": d.unit, "status": status(t), "applies_to": used.get(t, [])} for t, d in view.last.items()]


def unconfirmed(project: str) -> list[dict]:
    """待確認的決定：檔案換新版或重跑之後，找不到剛好對應的紀錄。有任何一筆時不能發佈。

    每筆是決定的欄位加上 type、source（現在的來源 id）、filename、candidates（內容相同的現行紀錄 id，零筆或多筆）。
    處理方法：需要時對新紀錄提交決定（或再補上一次），然後對 target_id 提交 approve。target_id 是補上的內容時提交 reject。"""
    view = View(control.data_project(project)["key"])
    return [d.review | {"type": d.type, "stage": d.stage, "source": u, "filename": _filename(view, u),
                        "candidates": _candidates(view.key, u, d)}
            for u, d in view.unconfirmed(_enabled(project))]


def _candidates(key: str, unit: str, d: Decision) -> list[str]:
    same = _alike(key, [d.target, *(here := [r["id"] for r in storage.contents(key, unit) if r["type"] == d.type])])
    return [i for i in here if same[i] == same[d.target]]


def unreviewed(project: str, parts: list[dict] | None = None) -> list[dict]:
    """還沒有人看過，而且成品用到的紀錄，依檔案與頁排序。全部都有決定之後，審核政策是 all 時也能發佈。先跑完 pipeline 再呼叫。

    每筆是 {target_id, fingerprint, type, stage, source, filename, pages}。不帶內容，用 storage.latest 讀。前兩個欄位可以直接交給 submit_many。
    parts：和 publish_parts 相同，只看這些部件。沒有給時看全部的 Compose 輸出。
    列的是成品沿 support 往上，每一條路最先遇到的可以提交決定的紀錄：知識、群、事實或 Extract 的紀錄。它們往上的紀錄不列出，因為對它們的決定就夠了。
    有修改或退回時，重跑後 model 可能寫出新的內容，要再列一次。先改正 Extract 的紀錄，再看 model 寫的內容，可以少看幾次。"""
    from . import artifact  # artifact 匯入這個模組，所以在這裡才匯入
    key = control.data_project(project)["key"]
    with pg().transaction():
        pg().execute("set transaction isolation level repeatable read")
        records, view = storage.records(key, "compose"), View(key)
        out = _unseen(view, records if parts is None else [r for p in parts for r in artifact._select(records, p)])[1]
        return _listed(view, out)


def _unseen(view: View, records: list[dict]) -> tuple[list[dict], list[dict]]:
    """（沒有人看過的項目, 要看哪些紀錄）。每一層的上游一次讀完，不逐筆讀。"""
    known, todo = {r["id"]: r for r in records}, {r["id"]: r for r in records}
    ups = lambda r: [s["id"] for s in r["lineage"]["support"] if "locator" not in s]
    while up := {i for r in todo.values() for i in ups(r)} - known.keys():
        todo = storage.links(view.key, list(up))
        known |= todo
    left = [r for r in records if not view.reviewed(r, known.get)]
    out, seen, stack = [], set(), left[::-1]
    while stack:
        r = stack.pop()
        if r["id"] in seen or view.reviewed(r, known.get) or ((d := view.of(r["id"])) and d.action == "reject"):  # 退回的會在重跑後消失
            continue
        seen.add(r["id"])
        # 後兩種往上看也沒有用，列出來讓訊息說明原因：model 寫的而不能提交決定，或有一條路直接到來源檔
        if _editable(r) or _by_model(r) or len(up := ups(r)) < max(1, len(r["lineage"]["support"])):
            out.append(r)
        else:
            stack += [known[i] for i in reversed(up)]
    return left, out


def _listed(view: View, records: list[dict]) -> list[dict]:
    rows = []
    for r in records:
        locators = r["lineage"].get("locators", [])
        source = r["id"].split("/")[0] if r["id"].split("/")[0] in view.sources else locators[0]["source"] if locators else ""
        rows.append({"target_id": r["id"], "fingerprint": r["version"]["fingerprint"], "type": r["type"], "stage": _stage(r["id"]), "source": source,
                     "filename": _filename(view, source), "pages": sorted({x["page"] for x in locators if x["source"] == source})})
    return sorted(rows, key=lambda r: (r["filename"], r["source"], r["pages"]))


def _enabled(project: str) -> set[str] | None:
    """啟用的 plugin。關閉的 plugin 沒有現行輸出，對它的決定不必確認。這個行程沒有載入 plugin 時無法判斷，回傳 None。"""
    overrides = pipeline._overrides(project)
    return {n for n in pipeline._plugins if pipeline._effective(project, overrides, n)[1]} or None


def _filename(view: View, unit: str) -> str:
    return view.sources[unit]["payload"]["filename"] if unit in view.sources else "全部檔案（跨檔的單位）"


# ---- 發佈前的檢查 ----

def require_applied(project: str, composers: list[str], head: str) -> View:
    """composers 的輸出還沒有用到人的決定，或有待確認的決定時，丟出 ReviewPending。回傳檢查時讀的 View，沿用都已算好。

    呼叫者在同一個資料庫快照內讀要發佈的紀錄。只看有人改過的文件與 project 層的單位：其他文件還沒處理時照常發佈。"""
    view = View(control.data_project(project)["key"])
    if not view.last:
        return view
    key, overrides, held = view.key, pipeline._overrides(project), pipeline.inactive(view.key)
    for u in (*view.sources, f"p_{key}"):
        view.effective(u)
    docs = [u for u in view.sources if u not in held and view.touches(u)]
    if not composers or not (docs or any(d.changed for d in view.units.get(f"p_{key}", []))):
        return view
    if missing := sorted(set(composers) - pipeline._plugins.keys()):
        raise pipeline.ReviewPending(f"{head}\n這個行程沒有載入 {'、'.join(missing)}，無法確認人的決定是否已用在成品。請載入全部的 plugin 再發佈")
    names = {n for n in pipeline._upstream(composers) if pipeline._effective(project, overrides, n)[1]}
    left = {}
    for n in sorted(names, key=lambda n: (pipeline.STAGES.index(pipeline._plugins[n][0]["stage"]), n)):
        manifest = pipeline._plugins[n][0]
        for u in docs if manifest["unit_of_work"] == "document" else [f"p_{key}"]:
            if not _applied(view, manifest, pipeline._effective(project, overrides, n)[0], u):
                left.setdefault(n, []).append(_filename(view, u))
    if left:
        raise pipeline.ReviewPending("\n".join([
            head, "人的決定還沒有用在這份成品。這些 plugin 要先重跑成功：",
            *(f"  {n}：{'、'.join(files[:10])}" + (f" 等 {len(files)} 份" if len(files) > 10 else "") for n, files in left.items()),
            "下一步：再執行一次 pipeline。有 plugin 失敗時，先排除原因，或修改、收回造成失敗的決定"]))
    if todo := view.unconfirmed(names):
        raise pipeline.ReviewPending("\n".join([
            head, "檔案換新版或重跑之後，這些人的決定找不到剛好對應的紀錄，需要確認：",
            *(f"  {d.target}（{d.action}，{d.type}）：{_filename(view, u)}" for u, d in todo[:20]), *([f"  等 {len(todo)} 筆"] if len(todo) > 20 else []),
            "下一步：需要時對新的紀錄提交同樣的決定，然後對上面的 id 提交 approve。補上的內容（human）則是重新補上，再對上面的 id 提交 reject。之後再執行一次 pipeline"]))
    return view


def _applied(view: View, manifest: dict, cfg: dict, unit: str) -> bool:
    """這個單位的現行輸出，是不是用現在的決定算出來的。"""
    raw, run = pipeline._raw_inputs(view.key, manifest, unit), storage.run(view.key, manifest["name"], unit)
    inputs, outputs = view.apply(raw), lambda: storage.records(view.key, manifest["stage"], unit, manifest["name"])
    if not inputs and not (out := outputs()) or not inputs and not raw and not view.depends(out):
        return True  # 沒有輸入，也沒有要清掉的舊輸出
    if run and run["input_fp"] == pipeline._input_fp(manifest, cfg, inputs):
        return run["status"] == "ok" or not view.depends(raw + outputs())  # 失敗的單位和人的決定無關時不擋
    return False


# ---- 審核政策 ----

POLICIES = ("none", "all")  # 尚未實作：依階段設定（D42）、抽樣（sample）


def policy(project: str) -> str:
    """none（預設）：沒有人看過的內容也能發佈，標成 auto-passed。all：要發佈的每個項目都要有人看過。"""
    return ((profile.current(project) or {}).get("overrides") or {}).get(profile.POLICY, "none")


def set_policy(project: str, value: str, *, by: str) -> int:
    """設定 project 的審核政策，回傳設定的版本。只影響之後的發佈：不重跑 pipeline，已發佈的版本不變。
    誰在何時改成什麼，記在 control.profiles（見 policy_history）。"""
    if value not in POLICIES:
        raise ValueError(f"審核政策只能是 {'、'.join(POLICIES)}，不能是 {value}")
    if not isinstance(by, str) or not by.strip():
        raise ValueError("by 必填：誰改了審核政策")
    if not (dp := control.data_project(project)):
        raise ValueError(f"沒有這個 project：{project}")
    with storage.locked(dp["key"]):
        return profile.set_policy(project, value, by)


def policy_history(project: str) -> list[dict]:
    """每一次修改審核政策：{policy, by, at}，舊的在前。"""
    return list(pg().execute("select overrides->>%s as policy, by, at from control.profiles where project = %s and changed ? %s order by version",
                             (profile.POLICY, project, profile.POLICY)))


def require_reviewed(project: str, view: View, records: list[dict], head: str) -> None:
    """審核政策是 all，而要發佈的 records 有任何一筆沒有人看過時，丟出 ReviewPending。呼叫者在讀 records 的同一個快照內呼叫。

    整次拒絕，不略過沒看過的項目：略過會讓部件間的引用斷掉，取用方也看不出少了什麼。
    處理報告不在 records 裡，所以不檢查：它由平台產生，只有檔名、狀態與數量，沒有可以給人看的上游紀錄。"""
    if policy(project) != "all":
        return
    left, todo = _unseen(view, records)
    if not left:
        return
    files = {}
    for r in _listed(view, todo):
        files.setdefault((r["filename"], r["source"]), []).append(r)
    pages = lambda rs: sorted({p for r in rs for p in r["pages"]})
    where = lambda ps: f"第 {'、'.join(map(str, ps[:10]))}{' 等 ' + str(len(ps)) if len(ps) > 10 else ''} 頁" if ps else "沒有頁"
    lines = [head, f"審核政策是 all，但有 {len(left)} 個項目含沒有人看過的內容。還要看 {len(todo)} 筆紀錄：",
             *(f"  {name}（{source}）：{len(rs)} 筆，{where(pages(rs))}" for (name, source), rs in list(files.items())[:20]),
             *([f"  等 {len(files)} 個檔"] if len(files) > 20 else []),
             "下一步：用 review.unreviewed 列出這些紀錄。看過後用 review.submit 或 submit_many 提交決定。有修改或退回時再執行一次 pipeline，然後發佈。"
             "不要求全部看過時，用 review.set_policy 把政策改成 none"]
    stuck = lambda model: "、".join(sorted({f"{r['version']['producer']['plugin']} 的 {r['type']}" for r in todo if not _editable(r) and _by_model(r) == model}))
    if bad := stuck(True):
        lines.append(f"其中 {bad} 由 model 產生，但這種紀錄不能提交決定，所以政策是 all 時不能發佈。請關閉這個 plugin，或請 plugin 的作者改成："
                     "model 寫的內容先存成 Extract 的紀錄、core/unit.fact、core/relation 或 core/knowledge.*，再由不用 model 的 plugin 組成這種紀錄")
    if bad := stuck(False):
        lines.append(f"其中 {bad} 直接取自來源檔，沒有可以提交決定的紀錄。要用 all 時，pipeline 需要先經過 Extract")
    raise pipeline.ReviewPending("\n".join(lines))
