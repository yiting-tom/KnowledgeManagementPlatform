"""Extract 的合格檢查：與格式無關，任何格式的 Extract plugin 的輸出都要通過 [D128, D130, D135]。

    violations(records, read_blob) -> ["<record id>：<違反了什麼>", …]

records 是一個資料管理 project 的 Extract 現行輸出（含階段內部 type）；read_blob(asset) 回傳影像的位元組。
另外給 downstream（其他階段的 record）與 internal（階段內部 type 的集合）時，檢查下游沒有收到階段內部 type。
每種格式另外要附自己的陷阱樣本（pptx：samples/sample-03。txt、md：tests/test_extract_text.py 的合成檔。AAS 的 json：tests/test_extract_aas.py。
點陣影像：tests/test_extract_image.py 的合成影像），這裡不含格式專屬的檢查。
"""
import io
import json

from jsonschema import Draft202012Validator
from PIL import Image

from kmp.types import SCHEMAS

DECODABLE = {"image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp", "image/tiff"}
ASPECT_TOLERANCE = 0.1  # 影像的長寬比與它在頁面上的範圍框可以差多少


def violations(records: list[dict], read_blob, *, downstream: list[dict] = (), internal: set[str] = frozenset()) -> list[str]:
    out, by_id = [], {r["id"]: r for r in records}
    bad = lambda r, message: out.append(f"{r['id']}：{message}")
    containers = {(l["source"], l["page"]): r for r in records if r["type"].startswith("core/node.container") for l in r["lineage"].get("locators", [])}
    seen = set()
    for r in records:
        p, locators = r["payload"], r["lineage"].get("locators", [])
        if not locators:
            bad(r, "沒有來源位置（lineage.locators）")
        for l in locators:
            if (l["source"], l["page"]) not in containers:
                bad(r, f"第 {l['page']} 個容器沒有 container record")
        if r["type"] not in SCHEMAS:
            continue
        for e in Draft202012Validator(SCHEMAS[r["type"]]).iter_errors(p):  # 含「payload 不得有位置」
            bad(r, f"payload 不符 schema：{'.'.join(map(str, e.absolute_path))} {e.message}"[:200])
        origin, support = p.get("origin"), r["lineage"]["support"]
        if origin == "native" and not all("locator" in s for s in support):
            bad(r, "origin 為 native，但 support 沒有指向來源版本")
        if origin in ("ocr", "model") and not r["version"]["producer"].get("model"):
            bad(r, f"origin 為 {origin}，但沒有 gateway 回報的 model")
        key = (r["type"], json.dumps(p, sort_keys=True, ensure_ascii=False), json.dumps(locators, sort_keys=True))
        if key in seen:
            bad(r, "同一個位置有內容完全相同的另一筆 node")
        seen.add(key)

        kind = r["type"].split(".")[1].split("@")[0]
        if kind == "table" and isinstance(p.get("cells"), list):
            used = set()
            for c in p["cells"]:
                area = {(c["row"] + i, c["col"] + j) for i in range(c.get("rowspan", 1)) for j in range(c.get("colspan", 1))}
                if any(row >= p["rows"] or col >= p["cols"] for row, col in area):
                    bad(r, f"儲存格 ({c['row']}, {c['col']}) 超出列欄數")
                if area & used:
                    bad(r, f"儲存格 ({c['row']}, {c['col']}) 與其他儲存格重疊")
                used |= area
        if kind in ("picture", "page_image") and p.get("asset") and p.get("media_type") in DECODABLE:
            try:
                im = Image.open(io.BytesIO(read_blob(p["asset"])))
                im.load()
            except Exception:
                bad(r, "影像無法解碼")
                continue
            box, page = (locators[0].get("region") if locators else None), containers.get((locators[0]["source"], locators[0]["page"])) if locators else None
            size = page and (page["payload"].get("width"), page["payload"].get("height"))
            if box and size and all(size) and box[2] > box[0] and box[3] > box[1]:
                on_page = (box[2] - box[0]) * size[0] / ((box[3] - box[1]) * size[1])
                if abs(im.width / im.height / on_page - 1) > ASPECT_TOLERANCE:  # 多半是沒有套用裁切或旋轉
                    bad(r, f"影像的長寬比（{im.width / im.height:.2f}）與頁面上的範圍框（{on_page:.2f}）不符")
        if kind == "structure":
            for m in p.get("members", []):
                if m not in by_id:
                    bad(r, f"成員不存在：{m}")
            if p.get("kind") == "mark":  # 被標記的文字必須是成員原文的一段 [D140]
                if "mark" not in p:
                    bad(r, "kind 為 mark，但沒有標記的種類")
                texts = [by_id[m]["payload"].get("text", "") for m in p.get("members", []) if m in by_id]
                if "target_text" in p and "cell" not in p and not any(p["target_text"] in t for t in texts):
                    bad(r, f"target_text 不是成員原文的一段：{p['target_text']}")
        if kind in ("ocr", "figure", "figure_type") and p.get("target") not in by_id:
            bad(r, f"target 不存在：{p.get('target')}")
    for d in downstream:
        for i in d["lineage"]["inputs"]:
            if i in by_id and by_id[i]["type"] in internal:
                bad(d, f"收到階段內部 type：{by_id[i]['type']}")
    return out


def unmet(expected: dict, records: list[dict]) -> list[str]:
    """陷阱樣本裡需要頁面影像或視覺 model 才看得出來的預期（expected.json 的 marks 與 tables），哪些沒有達成。"""
    out, by_id = [], {r["id"]: r for r in records}
    page = lambda r: r["lineage"]["locators"][0]["page"]
    kind = lambda r: r["type"].split("@")[0].split("/")[-1].split(".")[-1]
    for e in expected.get("marks", []):
        want = {k: v for k, v in e.items() if k not in ("slide", "target")}

        def hit(r):
            p = r["payload"]
            got = {k: [p["cell"]["row"], p["cell"]["col"]] if k == "cell" and "cell" in p else p.get(k) for k in want}
            return (kind(r) == "structure" and p.get("kind") == "mark" and page(r) == e["slide"] and got == want
                    and ("target" not in e or any(kind(by_id[m]) == e["target"] for m in p["members"] if m in by_id)))
        if not any(hit(r) for r in records):
            out.append(f"第 {e['slide']} 頁：沒有相符的標記 {want}")
    for e in expected.get("tables", []):
        want = {k: v for k, v in e.items() if k != "slide"}

        def facts(p):
            got = {"origin": p["origin"], "rows": p["rows"], "cols": p["cols"], "header_rows": p["header_rows"], "cells": len(p["cells"]),
                   "blank": sum(not c["text"] and not c.get("header") for c in p["cells"]),
                   "fills": {f"{c['row']},{c['col']}": c["fill"]["name"] for c in p["cells"] if "fill" in c}}
            return {k: got[k] for k in want}
        found = [facts(r["payload"]) for r in records if kind(r) == "table" and page(r) == e["slide"]]
        if want not in found:
            out.append(f"第 {e['slide']} 頁：沒有相符的表格 {want}；實際為 {found}")
    return out
