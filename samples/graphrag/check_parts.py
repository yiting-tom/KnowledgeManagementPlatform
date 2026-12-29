"""本機檢查器：照提案（openspec/changes/define-artifact-formats）的宣告與發佈時檢查，做一個最小版本。

平台端只有示範用的 artifact.publish_parts 做了發佈時的檢查（docs/engineering/04-artifacts-and-mcp.md）；這裡讓資料負責人在交出去之前自己先查一遍。
輸入：宣告的部件清單、紀錄（每筆多帶一個 composer：是哪個 Compose 產生的，平台本來就知道）。
輸出：{"counts": {部件: 筆數}, "errors": [...], "warnings": [...]}。errors 不為空就代表發佈會被拒。
"""
import re
from collections import Counter

NAME = re.compile(r"^[a-z][a-z0-9_]{0,23}$")    # 部件名、label（提案，Q17）
IDENT = re.compile(r"^[a-z][a-z0-9_]{0,47}$")   # 表名、欄名（D167）
TYPES = {"retrieval": ["core/chunk@0"], "rdb": ["core/row@0"], "files": ["core/file@0"],
         "graph": ["core/graph.node@0", "core/graph.edge@0"]}
POSITION_KEYS = ("page", "bbox", "region", "shape_id", "locator")  # 與 kmp.types.POSITION_KEYS 相同
JSON_TYPE = {str: "text", int: "bigint", float: "double precision", bool: "boolean", dict: "jsonb", list: "jsonb"}


def key_of(rec):
    """被引用時的鍵：節點 key、列與段落的選填 key、檔案 path（提案，Q8）。邊沒有鍵。"""
    p = rec["payload"]
    return p.get("path") if rec["type"] == "core/file@0" else None if rec["type"] == "core/graph.edge@0" else p.get("key")


def check_declaration(parts):
    errors, names, picks = [], Counter(p["name"] for p in parts), set()
    for p in parts:
        if not NAME.match(p["name"]):
            errors.append(f"部件名不合規則：{p['name']}")
        if names[p["name"]] > 1:
            errors.append(f"部件名重複：{p['name']}")
        if p["type"] not in TYPES:
            errors.append(f"{p['name']}：沒有這種型別 {p['type']}")
        if "label" in p and not NAME.match(p["label"]):
            errors.append(f"{p['name']}：label 不合規則 {p['label']}")
        pick = (p["composer"], p["type"], p.get("label"))
        if pick in picks:  # 同型別多部件時，要靠 label 分得開
            errors.append(f"{p['name']}：與另一個部件的（composer、型別、label）相同，分不開")
        picks.add(pick)
    return sorted(set(errors), key=errors.index)


def check_record(rec):
    """單筆的形狀（平台在提交時以 payload_schema 擋掉）。"""
    t, p, bad = rec["type"], rec["payload"], []
    if not rec.get("support"):
        bad.append("support 是空的：每筆都要指出依據哪幾筆上游紀錄")
    if any(k in p for k in POSITION_KEYS):
        bad.append("payload 頂層不能有位置鍵（頁碼、座標由 support 推得）")
    if "part" in p and not isinstance(p["part"], str):
        bad.append("part 要是字串")
    if "key" in p and not (isinstance(p["key"], str) and p["key"]):
        bad.append("key 要是非空字串")
    refs = p.get("refs", [])
    if t == "core/graph.edge@0" and "refs" in p:
        bad.append("邊不能帶 refs（邊本身就是部件內的連結）")
    if not isinstance(refs, list) or not all(isinstance(r, dict) and set(r) == {"part", "key"} and NAME.match(str(r["part"]))
                                             and isinstance(r["key"], str) and r["key"] for r in refs):
        bad.append("refs 要是 [{part, key}] 的陣列")
    if t == "core/chunk@0" and not isinstance(p.get("text"), str):
        bad.append("段落要有 text")
    if t == "core/row@0":
        if not (isinstance(p.get("table"), str) and IDENT.match(p["table"]) and p["table"] != "items"):
            bad.append(f"表名不合規則：{p.get('table')}")
        if not isinstance(p.get("values"), dict) or any(not IDENT.match(c) or c == "rid" for c in p["values"]):
            bad.append("欄名不合規則（小寫英數與底線，不能叫 rid）")
    if t == "core/file@0":
        segs = str(p.get("path", "")).split("/")
        if not p.get("path") or p["path"].startswith("/") or len(p["path"]) > 512 or any(s in ("", ".", "..") for s in segs) \
                or p["path"] == "index.json":
            bad.append(f"路徑不合規則：{p.get('path')}")
        if not p.get("media_type") or ("text" in p) == ("asset" in p):
            bad.append("檔案要有 media_type，且 text 與 asset 二擇一")
    if t == "core/graph.node@0" and not (isinstance(p.get("key"), str) and isinstance(p.get("kind"), str)):
        bad.append("節點要有 key 與 kind")
    if t == "core/graph.edge@0" and not all(isinstance(p.get(k), str) for k in ("from", "to", "kind")):
        bad.append("邊要有 from、to、kind")
    return bad


def select(parts, records):
    """紀錄怎麼對到部件（提案，Q6）：composer、型別相同，且 payload 的 part 等於部件的 label（沒有 label 就不能帶 part）。"""
    return {p["name"]: [r for r in records if r["composer"] == p["composer"] and r["type"] in TYPES[p["type"]]
                        and r["payload"].get("part") == p.get("label")] for p in parts}


def check(parts, records):
    errors = check_declaration(parts)
    warnings = []
    ok = []
    for i, r in enumerate(records):
        bad = check_record(r)
        errors += [f"第 {i} 筆（{r['type']}）：{b}" for b in bad]
        ok += [] if bad else [r]
    chosen = select(parts, ok)  # 形狀不合的不提交，也就不參與下面的跨筆檢查
    picked, good = {id(r) for rs in chosen.values() for r in rs}, {id(r) for r in ok}
    for i, r in enumerate(records):  # 提案沒有規定：沒對到任何部件的紀錄就不會發佈，這裡提醒
        if id(r) in good - picked:
            warnings.append(f"第 {i} 筆（{r['type']}，part={r['payload'].get('part')}）沒有對到任何部件，不會發佈")
    types = {p["name"]: p["type"] for p in parts}
    keys = {name: {key_of(r) for r in rs} - {None} for name, rs in chosen.items()}
    for name, rs in chosen.items():
        cols = {}
        for r in rs:
            p = r["payload"]
            if r["type"] == "core/row@0":  # 同一表同一欄，非 null 值的 JSON 型別要一致
                for c, v in p["values"].items():
                    if v is not None:
                        cols.setdefault((p["table"], c), set()).add(JSON_TYPE.get(type(v), "?"))
            if r["type"] == "core/graph.edge@0":
                for end in ("from", "to"):
                    if p[end] not in keys[name]:
                        errors.append(f"{name}：邊 {p['from']} → {p['to']} 的 {end} 沒有這個點")
            for ref in p.get("refs", []):  # 部件間引用：目標部件在這次宣告中，且有這個鍵
                if ref["part"] not in types:
                    errors.append(f"{name}：{key_of(r) or r['type']} 指到不存在的部件 {ref['part']}")
                elif ref["key"] not in keys[ref["part"]]:
                    errors.append(f"{name}：{key_of(r) or r['type']} 指到 {ref['part']} 中不存在的鍵 {ref['key']}")
        errors += [f"{name}：表 {t} 的欄 {c} 型別不一致 {sorted(ts)}" for (t, c), ts in cols.items() if len(ts) > 1]
        paths = Counter(r["payload"]["path"] for r in rs if r["type"] == "core/file@0")
        errors += [f"{name}：路徑重複 {p}" for p, n in paths.items() if n > 1]
    return {"counts": {n: len(rs) for n, rs in chosen.items()}, "errors": errors, "warnings": warnings}
