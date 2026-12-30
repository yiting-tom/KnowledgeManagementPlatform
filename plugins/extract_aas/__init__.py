"""Extract AAS（Asset Administration Shell）的 JSON [D289]：metamodel V3.x 的檔轉成共用層的表格，不呼叫 model，不連線。

接受 Environment，或只有一個 Submodel、一個 AssetAdministrationShell、一個 ConceptDescription 的檔。
V2 的結構、Value-only 的寫法與其他 JSON 都拒收，代碼固定，訊息不帶檔案內容。

輸出的頁（locator 的 kind 是 document）。每頁只有標題與資料清單（layout: list），所以 Densify 不問 model：
- 第 1 頁「AAS 總覽」：表 assets（每個 AAS 一列）、assetIds（specificAssetIds）、assetSubmodels（資產對 submodel）、submodels（每個 submodel 一列）。
- 第 2 頁「AAS 語意」：表 semantics。每個 semanticId 的名稱、說明、定義、單位，一種語言一列。相同的內容只寫一次。超過 200 列時分成數張。
- 第 3 頁起：idShort 相同的 submodel 共用一頁、一張元素表。只屬於一個資產時，表的名稱前面加上資產。每個元素一列，每列都帶資產、submodel、單位。
  parent1、parent2… 是上層的 idShort，idShort 是最後一段，依序以「.」相連就是官方的 idShortPath。
  SubmodelElementList 的元素寫成「清單[位置]」。
- 元素表太大時分成數張，一張一頁，表名前面加 part001、part002…。總覽的 submodels、assetSubmodels 表多一欄 table，寫每個 submodel 在哪一張。

- 上層分成數欄，長的說明與 semanticId 放在 semantics 表：core.densify.facts 對平均超過 30 字的欄逐列產生事實，大的 submodel 會有太多事實。
- value 是原字串。number 另存數字，給比較與排序用。超出 bigint、INF、NaN 時 number 是空的。
- 列依資產的識別碼與路徑排序，所以檔內順序改變時，紀錄的 id 不變。
- 單位取自元素自己的資料規格，或 semanticId 指到的 ConceptDescription。找不到就留空，不猜。
"""
import hashlib
import json
import math
import re
from collections import Counter

from kmp import safety, sheets, tables
from kmp.plugin import Check, Draft, StageResult

SHORT = 30       # core.densify.facts 的 long_text_chars 預設值：欄的平均字數超過它時，每列多一筆事實
PIECE = 1500     # 一格最多幾個字，超過時分成數列。一列的事實含數個長的欄，而檢索的一筆紀錄不能超過 65,536 位元組
NAME_MAX = 128   # submodel 的 idShort 的字數（規格的上限）。它會寫進每一列的位置
ROWS = 200       # 平台把不超過 200 列的表逐列切成檢索段落（artifact.ROWS_MAX）。semantics 表照它分張，所以每筆定義都搜尋得到
NAME_LANGS = 8   # 元素表最多幾種語言的名稱欄。全部的語言在 semantics 表
BIGINT = 2 ** 63
# 一張表估計超過 TABLE_MAX 位元組時分成數張。平台把一張表存成一筆 jsonb，PostgreSQL 的上限是 256 MB。估計 1.3 億的表，實測是 131 MB。
# 切點看內容，不看列號：滿 TABLE_MIN 之後優先切在 submodel 之間，滿 TABLE_SOFT 之後可以切在任何一列，所以檔案小改時其他張不變
TABLE_MIN, TABLE_SOFT, TABLE_MAX = 70_000_000, 110_000_000, 130_000_000
CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]")  # PostgreSQL 與 UTF-8 不收的字元
KINDS = {"assetAdministrationShells": "AssetAdministrationShell", "submodels": "Submodel", "conceptDescriptions": "ConceptDescription"}
INTS = {"integer", "int", "long", "short", "byte", "nonNegativeInteger", "positiveInteger", "nonPositiveInteger", "negativeInteger",
        "unsignedLong", "unsignedInt", "unsignedShort", "unsignedByte"}
FLOATS = {"decimal", "double", "float"}
NUM = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?", re.A)
EVENT = ("direction", "state", "messageTopic", "lastUpdate", "minInterval", "maxInterval")
ONLY = "本平台只支援 AAS 的 JSON（metamodel V3）"
NOT_AAS = (f"{ONLY}。這份 JSON 沒有 AAS 的內容，或是沒有型別的 Value-only 寫法。"
           "請從 AAS 工具匯出 Environment 或 Submodel 的一般（Normal）JSON。其他資料請轉成 csv、xlsx 或 md 後上傳。")


class Notes:
    """同一個代碼的 check 只留一筆：數量。target 是來源。"""

    def __init__(self):
        self.seen = {}

    def add(self, code: str, text: str, level: str = "info", n: int = 1):
        self.seen[code] = (level, text, self.seen.get(code, (0, 0, 0))[2] + n)

    def checks(self, target: str) -> list[Check]:
        return [Check(level, code, target, f"{n:,} 處：{text}") for code, (level, text, n) in sorted(self.seen.items())]


# ---- 讀 JSON ----

def load(data: bytes, max_bytes: int):
    """不可信的 JSON → Python 的值。數字保留原字串。重複的 key、NaN、Infinity、太深都拒收。"""
    safety.check_size(data, max_bytes)
    text = safety.decode_text(data, ("utf-8",))[0] if data.strip() else ""
    if not text.strip():
        safety.reject("empty_file", "檔案沒有可讀的文字。請確認檔案內容後重新上傳。")

    def pairs(items):
        d = dict(items)
        if len(d) < len(items):
            safety.reject("json_duplicate_key", "同一個 JSON 物件有重複的 key，不能判斷哪一個值正確。請修正後重新上傳。")
        return d
    constant = lambda _: safety.reject("json_invalid_number", "JSON 含 NaN 或 Infinity，不符 JSON 的規定。AAS 的特殊值要寫成字串，例如 \"INF\"。請修正後重新上傳。")
    try:
        return json.loads(text, object_pairs_hook=pairs, parse_constant=constant, parse_int=str, parse_float=str)
    except json.JSONDecodeError as e:
        safety.reject("corrupt_file", f"不是完整的 JSON：第 {e.lineno} 行第 {e.colno} 字起讀不下去。請重新匯出後上傳。")
    except RecursionError:
        too_deep()


def too_deep():
    safety.reject("json_too_deep", "JSON 的巢狀太深。請確認檔案的來源，或減少巢狀的層數後重新上傳。")


def limit(code: str, n: int, most: int, unit: str):
    """數到超過就停，所以訊息只寫上限，不寫總數。"""
    if n > most:
        safety.reject(code, f"本檔超過 {most:,} {unit}的上限。請把檔案依資產或 submodel 分成數份後上傳。")


def invalid(where: str):
    safety.reject("aas_invalid", f"{where}，不符 AAS V3 的 JSON 結構。請用 AAS 工具檢查並重新匯出後上傳。")


def environment(doc) -> dict[str, list[dict]]:
    """整份 JSON → Environment 的三個陣列。只有一個 Submodel、AAS 或 ConceptDescription 的檔包成 Environment。"""
    if not isinstance(doc, dict):
        safety.reject("json_not_aas", NOT_AAS)
    single = next((k for k, t in KINDS.items() if doc.get("modelType") == t), None)
    env = {k: [] for k in KINDS} | ({single: [doc]} if single else {k: doc[k] for k in KINDS if doc.get(k) is not None})
    lists = [v for v in env.values() if isinstance(v, list)]
    items = [x for v in lists for x in v if isinstance(x, dict)]
    old = lambda x: "name" in obj(x, "modelType")  # V2 的 modelType 是 {"name": …}，識別碼在 identification
    if old(doc) or any(old(x) or "identification" in x for x in items) or ("assets" in doc and KINDS.keys() & doc.keys()):
        safety.reject("aas_v2_unsupported", f"這是 AAS metamodel V2 的 JSON。{ONLY}。請用 AAS 工具轉成 V3 後重新上傳。")
    if not items or len(lists) < 3 or any(not isinstance(x, dict) or not isinstance(x.get("id"), str) or not x["id"].strip()
                                           or x.get("modelType") != t for k, t in KINDS.items() for x in env[k]):
        safety.reject("json_not_aas", NOT_AAS)
    return env


# ---- 讀欄位。型別不對的選填欄位當成沒有 ----

def items(x, key: str) -> list[dict]:
    return [i for i in v if isinstance(i, dict)] if isinstance(v := x.get(key), list) else []


def obj(x, key: str) -> dict:
    return v if isinstance(v := x.get(key), dict) else {}


def text(v) -> str:
    """純量 → 原字串。JSON 的數字已經是原字串。物件與陣列寫成 JSON。"""
    return "" if v is None else v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)


def langs(x, key: str) -> dict[str, str]:
    """[{language, text}] → {語言: 文字}，依語言排序。同一種語言有兩筆時以換行相連。"""
    out = {}
    for i in items(x, key):
        if t := text(i.get("text")):
            out.setdefault(text(i.get("language")) or "?", []).append(t)
    return {k: "\n".join(v) for k, v in sorted(out.items())}


def tagged(d: dict[str, str]) -> str:
    return "\n".join(f"{k}: {v}" for k, v in d.items() if v)


def reference(r) -> str:
    """Reference → 官方的文字寫法：(Submodel)https://…, (Property)Temperature。"""
    return ", ".join(f"({text(k.get('type'))}){text(k.get('value'))}" for k in items(r, "keys")) if isinstance(r, dict) else ""


def target(r) -> str:
    """Reference 最後一個 key 的值：它指到的識別碼。"""
    return text(keys[-1].get("value")) if isinstance(r, dict) and (keys := items(r, "keys")) else ""


def number(value: str, type_: str):
    """（數字或 None, 是否不合 valueType）。超出 bigint、INF、NaN 沒有數字，但不算錯。"""
    v, base = value.strip(), type_.removeprefix("xs:")
    if not v or base not in INTS | FLOATS:
        return None, False
    if not NUM.fullmatch(v):
        return None, v.lstrip("+-") not in ("INF", "NaN")
    if base in INTS:
        if not re.fullmatch(r"[+-]?\d+", v):
            return None, True
        n = int(v) if len(v) < 21 else BIGINT
        return (n if -BIGINT <= n < BIGINT else None), False
    n = float(v)
    return (n if math.isfinite(n) else None), False


# ---- 語意：名稱、定義、單位 ----

class Concepts:
    """conceptDescriptions 與元素自己的資料規格。查不到時欄位是空的。"""

    def __init__(self, concepts: list[dict]):
        self.by_id, self.used, self.cache = {}, set(), {}
        for c in concepts:
            self.by_id.setdefault(c["id"], c)

    @staticmethod
    def contents(x: dict) -> list[dict]:
        return [c for d in items(x, "embeddedDataSpecifications") if (c := obj(d, "dataSpecificationContent"))]

    def read(self, x: dict) -> dict:
        """一個元素或 ConceptDescription 自己帶的名稱、定義、單位。"""
        out = {"names": langs(x, "displayName"), "definitions": {}, "unit": "", "dataType": "", "values": ""}
        for c in self.contents(x):
            uom = c.get("modelType") == "DataSpecificationUom"
            unit = text(c.get("symbol")) if uom else text(c.get("unit")) or self.symbol(target(c.get("unitId")))
            values = "\n".join(f"{text(p.get('value'))} = {target(p.get('valueId'))}" for p in items(obj(c, "valueList"), "valueReferencePairs"))
            got = {"names": langs(c, "preferredName") or langs(c, "shortName"), "definitions": langs(c, "definition"), "unit": unit,
                   "dataType": text(c.get("dataType")), "values": values}
            out = {k: v or got[k] for k, v in out.items()}
        return out

    def symbol(self, unit_id: str) -> str:
        """unitId 指到的 DataSpecificationUom（V3.2）的符號。"""
        return next((s for c in self.contents(self.by_id.get(unit_id, {})) if c.get("modelType") == "DataSpecificationUom" and (s := text(c.get("symbol")))), "")

    def of(self, x: dict, semantic: str) -> dict:
        """元素自己的優先，沒有的欄位取自 semanticId 指到的 ConceptDescription。"""
        if semantic in self.by_id:
            self.used.add(semantic)
            if semantic not in self.cache:
                self.cache[semantic] = self.read(self.by_id[semantic])
        base = self.cache.get(semantic)
        if base and "displayName" not in x and "embeddedDataSpecifications" not in x:
            return base
        own = self.read(x)
        return {k: v or base[k] for k, v in own.items()} if base else own


# ---- 一個 submodel → 元素的列 ----

class Walk:
    def __init__(self, concepts: Concepts, notes: Notes, cfg: dict):
        self.concepts, self.notes, self.cfg, self.count, self.semantics = concepts, notes, cfg, 0, {}

    def submodel(self, s: dict) -> list[dict]:
        self.rows, self.name = [], text(s.get("idShort"))
        self.many(s, "submodelElements", (), (), 1, "submodel 的 submodelElements")
        self.extras(s, (), (), "")
        return self.rows

    def many(self, x: dict, key: str, parents: tuple, order: tuple, depth: int, where: str):
        """一組以 idShort 區分的元素。"""
        els = x.get(key)
        if els is None:
            return
        if not isinstance(els, list) or not all(isinstance(e, dict) for e in els):
            invalid(f"{where} 不是元素的陣列")
        names = [text(e.get("idShort")).strip() for e in els]
        if n := sum(k - 1 for v, k in Counter(names).items() if v):
            self.notes.add("duplicate_id_short", "同一層有相同的 idShort，每個都保留，路徑相同", "warning", n)
        for i, (e, name) in enumerate(zip(els, names)):
            if not name:
                self.notes.add("missing_id_short", "元素沒有 idShort，以在檔內的位置命名", "warning")
            self.one(e, parents, name or f"（沒有 idShort）[{i}]", order + ((name, -1 if name else i),), depth)

    def row(self, parents, name, order, type_, **more):
        self.count += 1
        limit("too_many_elements", self.count, self.cfg["max_elements"], "個元素")
        self.rows.append({"parents": parents, "idShort": name, "order": order, "modelType": type_} | more)

    def one(self, e: dict, parents: tuple, name: str, order: tuple, depth: int, inherited: str = ""):
        if depth > self.cfg["max_depth"]:
            too_deep()
        type_, value, more = text(e.get("modelType")), e.get("value"), {}
        semantic = target(e.get("semanticId")) or inherited
        inside, deeper = parents + (name,), depth + 1
        info = self.concepts.of(e, semantic)
        if semantic and semantic not in self.concepts.by_id:
            self.notes.add("concept_missing", "semanticId 指到的 ConceptDescription 不在檔內，沒有帶上它的單位與定義")
        if type_ == "Property":
            shown = text(value)
        elif type_ == "MultiLanguageProperty":
            shown = tagged(langs(e, "value"))
        elif type_ == "Range":
            more = {k: text(e.get(k)) for k in ("min", "max")}
            shown = tagged(more)
        elif type_ == "File":
            shown, more = text(value), {"contentType": text(e.get("contentType"))}
        elif type_ == "Blob":
            b = text(value).rstrip()
            size = len(b) * 3 // 4 - (len(b) - len(b.rstrip("=")))
            shown, more = f"Blob {size:,} 位元組，內容不輸出" if b else "", {"contentType": text(e.get("contentType"))}
        elif type_ == "ReferenceElement":
            shown = reference(value)
        elif type_ in ("RelationshipElement", "AnnotatedRelationshipElement"):
            shown = tagged({k: reference(e.get(k)) for k in ("first", "second")})
        elif type_ == "Entity":
            shown = tagged({"entityType": text(e.get("entityType")), "globalAssetId": text(e.get("globalAssetId"))}
                           | {f"specificAssetId {text(i.get('name'))}": text(i.get("value")) for i in items(e, "specificAssetIds")})
        elif type_ == "BasicEventElement":
            shown = tagged({"observed": reference(e.get("observed")), "messageBroker": reference(e.get("messageBroker"))} | {k: text(e.get(k)) for k in EVENT})
        elif type_ in ("SubmodelElementCollection", "SubmodelElementList", "Operation", "Capability"):
            shown = ""
        else:
            self.notes.add("unknown_model_type", "不認識的 modelType，或沒有 modelType。保留名稱與看得懂的值，沒有解讀其他欄位", "warning")
            children = isinstance(value, list) and value and all(isinstance(v, dict) and "modelType" in v for v in value)
            shown = "" if children else text(value)
            type_ = type_ or "（沒有 modelType）"
            if children:
                self.many(e, "value", inside, order, deeper, "元素的 value")
        n, wrong = number(shown, text(e.get("valueType"))) if type_ == "Property" else (None, False)
        if wrong:
            self.notes.add("value_not_numeric", "value 不是 valueType 說的數字，number 留空，value 照原文")
        self.row(parents, name, order, type_, value=shown, number=n, unit=info["unit"], valueType=text(e.get("valueType")), names=info["names"], **more)
        self.describe(e, name, semantic, info)
        self.extras(e, inside, order, text(e.get("valueType")))
        if type_ == "SubmodelElementCollection":
            self.many(e, "value", inside, order, deeper, "SubmodelElementCollection 的 value")
        elif type_ == "SubmodelElementList" and value is not None:
            if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
                invalid("SubmodelElementList 的 value 不是元素的陣列")
            for i, v in enumerate(value):
                self.one(v, parents, f"{name}[{i}]", order + (("", i),), deeper, target(e.get("semanticIdListElement")))
        elif type_ == "Entity":
            self.many(e, "statements", inside, order, deeper, "Entity 的 statements")
        elif type_ == "AnnotatedRelationshipElement":
            self.many(e, "annotations", inside, order, deeper, "AnnotatedRelationshipElement 的 annotations")
        elif type_ == "Operation":
            for k in ("inputVariables", "outputVariables", "inoutputVariables"):
                self.many({"v": [v.get("value") for v in items(e, k)]}, "v", inside + (k,), order + ((k, -1),), deeper, f"Operation 的 {k}")

    def extras(self, x: dict, parents: tuple, order: tuple, value_type: str):
        """qualifier、extension、valueId：各成一列，放在它所屬的元素之下。"""
        found = [("Qualifier", text(q.get("type")), text(q.get("value")), text(q.get("valueType"))) for q in items(x, "qualifiers")]
        found += [("Extension", text(q.get("name")), text(q.get("value")), text(q.get("valueType"))) for q in items(x, "extensions")]
        if v := reference(x.get("valueId")):
            found.append(("valueId", "valueId", v, ""))
        for type_, name, value, vt in found:
            self.row(parents, name or "（沒有名稱）", order + ((name, -1),), type_, value=value, number=number(value, vt)[0], valueType=vt)

    def describe(self, e: dict, name: str, semantic: str, info: dict):
        """semantics 表的一筆：semanticId、名稱、說明、定義都相同的元素合成一筆。"""
        described = tagged(langs(e, "description"))
        if not (semantic or described or info["names"] or info["definitions"]):
            return
        more = "\n".join(filter(None, (target(r) for r in items(e, "supplementalSemanticIds"))))
        key = (semantic, more, described, tagged(info["names"]), tagged(info["definitions"]), info["unit"], info["dataType"], info["values"])
        got = self.semantics.setdefault(key, {"idShort": set(), "submodel": set(), "info": info, "about": langs(e, "description")})
        got["idShort"].add(re.sub(r"\[\d+\]", "[]", name))
        got["submodel"].add(self.name)


# ---- 表 ----

def pieces(v: str) -> list[str]:
    return [v[i:i + PIECE] for i in range(0, len(v), PIECE)] or [""]


class Tables:
    """列（{表頭: 字串或（字串, 數字）}）→ 資料清單的 node.table。全部的表共用格數與字數的上限。"""

    def __init__(self, notes: Notes, cfg: dict):
        self.notes, self.cfg, self.cells, self.bytes = notes, cfg, 0, 0

    def clean(self, v: str) -> str:
        v, n = CONTROL.subn("", v)
        if n:
            self.notes.add("control_chars_removed", "移除控制字元與不成對的 surrogate", n=n)
        return v

    def make(self, sheet: str, heads: list[str], rows: list[dict], keep: tuple = (), unit: str = "") -> list[tuple[str, dict, int, set]]:
        """→ [(表名, node.table 的 payload, 估計的位元組, 這張表的 unit)]。通常只有一張。太大時分成數張，欄位相同，表名前面加 part001。

        heads 中整欄都是空的不輸出，除非在 keep。一格超過 PIECE 時分成數列，part 欄寫「第幾段/共幾段」。
        unit：儘量不切開的一組列，以這一欄的值區分。"""
        if not rows:
            return []
        out = []
        for r in rows:
            r = {h: v if isinstance(v, tuple) else self.clean(v) for h, v in r.items()}
            cut = {h: pieces(v) for h, v in r.items() if isinstance(v, str) and len(v) > PIECE}
            n = max(map(len, cut.values()), default=1)
            out += [r] if n == 1 else [r | {h: (p[i:] or [""])[0] for h, p in cut.items()} | {"part": f"{i + 1}/{n}"} for i in range(n)]
        used = {h for r in out for h, v in r.items() if v}
        heads = [h for h in [*heads, "part"] if h in used or h in keep]
        self.cells += (len(out) + 1) * len(heads)
        self.bytes += sum(len(t) if t.isascii() else len(t.encode()) for r in out for v in r.values() for t in [v[0] if isinstance(v, tuple) else v])
        limit("too_many_cells", self.cells, self.cfg["max_cells"], "格")
        limit("too_much_text", self.bytes, self.cfg["max_text_bytes"], "位元組文字（含每列重複的名稱）")
        parts = split(out, unit)
        return [(sheet if len(parts) == 1 else f"part{i:03d} {sheet}", self.table(heads, part), size, {r.get(unit) for r in part})
                for i, (part, size) in enumerate(parts, 1)]

    def table(self, heads: list[str], out: list[dict]) -> dict:
        cells = [{"row": 0, "col": c, "text": h, "header": True} for c, h in enumerate(heads)]
        for i, r in enumerate(out, 1):
            for c, h in enumerate(heads):
                if v := r.get(h):
                    if h == "value" and v.strip().casefold() in tables.NULL_WORDS:
                        self.notes.add("value_like_null", "value 是空值的寫法（例如 -、N/A），原文在表格，rdb 的值是 NULL")
                    shown, raw = v if isinstance(v, tuple) else (v, v)  # 帶 value：下游不由字串猜型別，007 與 1.10 不變
                    cells.append({"row": i, "col": c, "text": shown, "value": raw})
        return tables.finish(len(out) + 1, len(heads), cells, 1) | {"layout": "list"}


def weight(r: dict) -> int:
    """一列在 jsonb 的估計位元組：每格的鍵與結構約 70，文字存三次（text、value、整張表的可讀文字）。"""
    return sum(70 + 3 * (len(t) if t.isascii() else len(t.encode())) for v in r.values() if v for t in [v[0] if isinstance(v, tuple) else v])


def chance(key: str) -> float:
    """內容 → 0 到 1 的固定值。"""
    return int(hashlib.sha1(key.encode()).hexdigest()[:8], 16) / 2 ** 32


def split(rows: list[dict], unit: str) -> list[tuple[list[dict], int]]:
    """依 TABLE_MIN、TABLE_SOFT、TABLE_MAX 分張。切點只由附近的內容決定。"""
    sizes = [weight(r) for r in rows]
    if (total := sum(sizes)) <= TABLE_MAX:
        return [(rows, total)]
    out, start, size, group = [], 0, 0, 0  # group：目前這一組已經累積的大小
    for i, (r, w) in enumerate(zip(rows, sizes)):
        new = i > 0 and r.get(unit) != rows[i - 1].get(unit)
        # 機率和大小成正比：不論一組有幾列，平均在同樣的位元組數之後切一次
        if i > start and (size + w > TABLE_MAX or (size >= TABLE_MIN and new and chance(str(r.get(unit))) < 3 * group / (TABLE_SOFT - TABLE_MIN))
                          or (size >= TABLE_SOFT and chance(repr(r)) < 3 * w / (TABLE_MAX - TABLE_SOFT))):
            out.append((rows[start:i], size))
            start, size = i, 0
        group, size = w if new else group + w, size + w
    return out + [(rows[start:], size)]


def packed(title: str, found: list[tuple]) -> list[tuple[str, list]]:
    """表 → [(頁名, 這一頁的表)]，至少一頁。一頁合計不超過 TABLE_MAX，因為 core.densify.basic 把一頁存成一筆。"""
    pages, size = [(title, [])], 0
    for t in found:
        if pages[-1][1] and size + t[2] > TABLE_MAX:
            pages.append((f"{title} {len(pages) + 1}", []))
            size = 0
        pages[-1][1].append(t)
        size += t[2]
    return pages


def tail(v: str) -> str:
    return v if len(v) <= SHORT else "…" + v[1 - SHORT:]


def labels(pairs: list[tuple[str, str]]) -> list[str]:
    """[(idShort, 識別碼)] → 每個一個短的名稱：idShort、識別碼的尾段、識別碼的雜湊，取第一個不重複的。"""
    levels = [[n if len(n) <= SHORT else "" for n, _ in pairs], [tail(i) for _, i in pairs], ["id-" + hashlib.sha1(i.encode("utf-8", "replace")).hexdigest()[:10] for _, i in pairs]]
    counts, seen, out = [Counter(l) for l in levels], Counter(), []
    for i in range(len(pairs)):
        v = next((l[i] for l, c in zip(levels, counts) if l[i] and c[l[i]] == 1), levels[2][i])
        seen[v] += 1
        out.append(v if seen[v] == 1 else f"{v} #{seen[v]}")  # 同一個識別碼出現兩次
    return out


def short_enough(values: list[str]) -> bool:
    got = [v for v in values if v]
    return sum(map(len, got)) <= SHORT * len(got)


def element_table(make: Tables, sheet: str, rows: list[tuple[str, str, str, dict]], notes: Notes) -> list[tuple[str, dict, int, set]]:
    """[(資產, submodel, submodel 的代號, 元素的列)] → 元素表。見 Tables.make。"""
    used = Counter(l for *_, r in rows for l in r.get("names", ()))
    names = [l for l, _ in sorted(used.most_common(NAME_LANGS)) if short_enough([r.get("names", {}).get(l, "") for *_, r in rows])]
    unit = short_enough([r.get("unit", "") for *_, r in rows])
    if len(names) < len(used) or not unit:
        notes.add("names_only_in_semantics", "有些語言的名稱或單位太長、或語言太多，只在 semantics 表")
    depth = max((len(r["parents"]) for *_, r in rows), default=0)
    out = []
    for asset, sm, code, r in rows:
        n = r.get("number")
        d = {"asset": asset, "submodel": sm, "submodel id": code, "idShort": r["idShort"], "modelType": r["modelType"], "value": r["value"],
             "valueType": r.get("valueType", "")} | {f"parent{i}": p for i, p in enumerate(r["parents"], 1)}
        d |= {f"name {l}": r["names"][l] for l in names if l in r.get("names", ())} | {k: r[k] for k in ("min", "max", "contentType") if k in r}
        out.append(d | ({"number": (r["value"], n)} if n is not None else {}) | ({"unit": r["unit"]} if unit and r.get("unit") else {}))
    heads = ["asset", "submodel", "submodel id", *(f"parent{i + 1}" for i in range(depth)), "idShort", "modelType", *(f"name {l}" for l in names),
             "value", "number", "unit", "min", "max", "valueType", "contentType"]
    return make.make(sheet, heads, out, keep=("asset", "submodel", "submodel id", "idShort", "modelType", "value", "number", "unit", "valueType"), unit="submodel id")


def version(x: dict) -> str:
    a = obj(x, "administration")
    return ".".join(filter(None, (text(a.get("version")), text(a.get("revision")))))


def run(ctx, inputs, prev, cfg) -> StageResult:
    out, checks = [], []
    for src in inputs:
        got, notes = document(ctx.blob.read(src["id"]), src, cfg)
        out += got
        checks += notes.checks(src["id"])
    return StageResult(outputs=out, checks=checks)


def document(data: bytes, src, cfg: dict) -> tuple[list[Draft], Notes]:
    env, notes = environment(load(data, cfg["max_bytes"])), Notes()
    by_id = lambda key: sorted(env[key], key=lambda x: (x["id"], text(x.get("idShort"))))
    shells, submodels, concepts = map(by_id, KINDS)
    for xs in (shells, submodels, concepts):
        if n := len(xs) - len({x["id"] for x in xs}):
            notes.add("duplicate_id", "同一個 id 出現不只一次。AAS 與 submodel 都保留，ConceptDescription 取第一個", "warning", n)
    limit("too_many_ids", len(shells) + len(submodels), cfg["max_ids"], "個 AAS 與 submodel ")
    names = labels([(text(a.get("idShort")).strip(), a["id"]) for a in shells])
    short = labels([("", s["id"]) for s in submodels])
    if any(len(text(s.get("idShort"))) > NAME_MAX for s in submodels):
        invalid(f"submodel 的 idShort 超過 {NAME_MAX} 個字")
    title = lambda s: CONTROL.sub("", text(s.get("idShort"))).strip() or tail(s["id"])
    known, code_of = {s["id"]: title(s) for s in submodels}, {s["id"]: c for s, c in zip(submodels, short)}
    owners, links, assets, ids = {}, [], [], []
    for a, name in zip(shells, names):
        info = obj(a, "assetInformation")
        assets.append({"asset": name, "idShort": text(a.get("idShort")), "assetKind": text(info.get("assetKind")), "globalAssetId": text(info.get("globalAssetId")),
                       "assetType": text(info.get("assetType")), "aas id": a["id"], "version": version(a), "derivedFrom": reference(a.get("derivedFrom")),
                       "displayName": tagged(langs(a, "displayName")), "description": tagged(langs(a, "description"))})
        ids += sorted(({"asset": name, "name": text(i.get("name")), "value": text(i.get("value"))} for i in items(info, "specificAssetIds")), key=lambda r: tuple(r.values()))
        for sid in sorted({target(r) for r in items(a, "submodels")} - {""}):
            owners.setdefault(sid, []).append(name)
            links.append({"asset": name, "submodel": known.get(sid, ""), "submodel id": code_of.get(sid, tail(sid)),
                          "status": "in file" if sid in known else "missing", "id": sid if sid not in known and len(sid) > SHORT else ""})
    if n := sum(l["status"] == "missing" for l in links):
        notes.add("submodel_missing", "AAS 參照的 submodel 不在檔內。請匯出含全部 submodel 的檔，或另外上傳那些 submodel", "warning", n)
    if n := sum(s["id"] not in owners for s in submodels):
        notes.add("submodel_without_asset", "沒有 AAS 參照這個 submodel，asset 欄是空的", n=n)

    def asset(s) -> str:
        """一個 submodel 的資產。很多個時只寫數量，完整的對應在 assetSubmodels 表。"""
        joined = "、".join(got := owners.get(s["id"], []))
        return joined if len(joined) <= SHORT else f"{len(got)} assets"
    walk, groups, about = Walk(Concepts(concepts), notes, cfg), {}, []
    for s, code in zip(submodels, short):
        rows = sorted(walk.submodel(s), key=lambda r: (r["order"], r["modelType"], r["value"]))
        groups.setdefault(title(s), []).append((s, code, rows))
        about.append({"submodel": title(s), "submodel id": code, "id": s["id"], "asset": asset(s), "kind": text(s.get("kind")), "semanticId": target(s.get("semanticId")),
                      "version": version(s), "displayName": tagged(langs(s, "displayName")), "description": tagged(langs(s, "description")), "elements": (str(len(rows)), len(rows))})
    meaning = [({"idShort": "、".join(sorted(g["idShort"])), "submodel": "、".join(sorted(g["submodel"] - {""}))} , k[0], k[1], g["about"], g["info"])
               for k, g in walk.semantics.items()]
    meaning += [({"idShort": text(c.get("idShort"))}, c["id"], "", langs(c, "description"), walk.concepts.read(c)) for c in concepts if c["id"] not in walk.concepts.used]
    terms = []
    for who, semantic, more, described, info in meaning:
        for l in sorted({*described, *info["names"], *info["definitions"]}) or [""]:
            terms.append(who | {"semanticId": semantic, "supplementalSemanticIds": more, "language": l, "name": info["names"].get(l, ""), "description": described.get(l, ""),
                                "definition": info["definitions"].get(l, ""), "unit": info["unit"], "dataType": info["dataType"], "values": info["values"]})
    terms.sort(key=lambda r: tuple(r.values()) if "submodel" in r else (r["idShort"], "", *list(r.values())[1:]))

    parts = [terms[i:i + ROWS] for i in range(0, len(terms), ROWS)]
    limit("too_many_tables", len(groups) + len(parts), cfg["max_tables"], "張表")
    make = Tables(notes, cfg)
    taken = {"assets", "assetIds", "assetSubmodels", "submodels", "semantics"}
    elements, where, count = [], {}, 0  # where：submodel 的代號 → 它在哪幾張分開的表，只寫 part001，免得欄太長而逐列變成事實
    for name, group in sorted(groups.items()):
        rows = [(asset(s), name, code, r) for s, code, rs in group for r in rs]
        only = owners.get(group[0][0]["id"], []) if len(group) == 1 else []
        sheet = make.clean(f"{only[0]} {name}" if len(only) == 1 else name or "submodel") + " 元素" * (name in taken or name.startswith("semantics"))
        found = element_table(make, sheet, rows, notes)
        elements += [(t[0], [t]) for t in found] or [(sheet, [])]
        count += len(found) if len(found) > 1 else 0
        for t in found if len(found) > 1 else []:
            for code in t[3]:
                where.setdefault(code, []).append(t[0].split()[0])
        if not rows:
            notes.add("submodel_empty", "submodel 沒有元素，只列在總覽的 submodels 表")
    if where:
        notes.add("table_split", "元素表太大，分成數張。總覽的 submodels、assetSubmodels 表的 table 欄寫每個 submodel 在哪一張", n=count)
    for r in [*links, *about]:
        r["table"] = "、".join(where.get(r["submodel id"], []))
    head = lambda rows: list(dict.fromkeys(h for r in rows for h in r))
    simple = lambda sheet, rows, keep: make.make(sheet, head(rows), rows, keep=keep, unit=keep[0])
    overview = [*simple("assets", assets, ("asset", "globalAssetId")), *simple("assetIds", ids, ("asset", "name", "value")),
                *simple("assetSubmodels", links, ("asset", "submodel", "submodel id", "status")), *simple("submodels", about, ("submodel id", "submodel", "asset"))]
    meanings = [t for i, part in enumerate(parts, 1)
                for t in simple("semantics" + (f" {i}" if i > 1 else ""), part, ("idShort", "semanticId", "language", "name", "definition", "unit"))]
    (first, *more), (second, *rest) = packed("AAS 總覽", overview), packed("AAS 語意", meanings)
    pages = dict(enumerate([first, second, *elements, *more, *rest], 1))
    out = []
    for page, (name, found) in pages.items():
        if not found:
            continue
        at = lambda order, **more: [{"id": src["id"], "rev": src["version"]["rev"], "locator": {"page": page, "kind": "document", "label": name, "order": order} | more}]
        base = {"origin": "native", "visibility": "visible"}
        out += [Draft("core/node.container@0", base | {"kind": "document", "title": name}, at(0)), Draft("core/node.text@0", base | {"text": name, "role": "title"}, at(1))]
        out += [Draft("core/node.table@0", base | t, at(i, anchor=f"sheet:{sheet}", range=f"A1:{sheets.letter(t['cols'])}{t['rows']}")) for i, (sheet, t, *_) in enumerate(found, 2)]
    return out, notes
