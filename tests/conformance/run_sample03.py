"""以實際系統處理陷阱樣本 sample-03，執行合格檢查並核對預期結果（含圖片上的字，需要真的 OCR）。

  source ~/.config/kmp/gateway.env && export KMP_OCR_URL=… && uv run python -m tests.conformance.run_sample03 [樣本檔名]

違反清單為空且預期全部符合時結束碼為 0。直接讀資料管理端的儲存，僅供開發時驗證。
"""
import json
import sys
import uuid

from kmp_platform import control, driver, pipeline, storage

from ..acceptance.helpers import SAMPLES
from .extract import unmet, violations


def main(sample: str = "sample-03.pptx") -> int:
    system, name = driver.make(), f"dp-conf-{uuid.uuid4().hex[:8]}"
    system.create_data_project(name, catalog_listed=False)
    system.upload(name, SAMPLES / sample, classification="C", owner="conformance")
    run = system.run_pipeline(name)
    key = control.data_project(name)["key"]
    nodes, units = storage.records(key, "extract"), storage.records(key, "densify")
    units = [u | {"lineage": u["lineage"] | {"inputs": storage.input_ids(key, u)}} for u in units]  # 實際輸入集合存在 input_sets（D195）
    internal = {t for m, _, _ in pipeline._plugins.values() for t in m.get("internal_types", [])}
    problems = [f"執行失敗：{u}" for u in run["failed"]]
    problems += violations(nodes, lambda asset: storage.get_blob(key, asset), downstream=units, internal=internal)
    checks = [c for r in storage.runs(key, "extract") for c in r["checks"]]
    problems += [f"　{c['code']}：{c.get('detail', '')[:300]}" for c in checks if c["level"] == "error"]
    expected = SAMPLES / sample.replace(".pptx", ".expected.json")
    if expected.exists() and "traps" in (e := json.loads(expected.read_text(encoding="utf-8"))):
        page = lambda n: n["lineage"]["locators"][0]["page"]
        dump = lambda ns: "\n".join(json.dumps(n["payload"], ensure_ascii=False).replace("\\n", "\n") for n in ns)
        everything, ocr = dump(nodes) + json.dumps(checks, ensure_ascii=False), dump(n for n in nodes if n["type"].startswith("core/node.ocr"))
        for t in e["traps"]:
            here = dump(n for n in nodes if page(n) == t["slide"])
            problems += [f"第 {t['slide']} 頁 {t['trap']}：應出現 {x}" for x in t["text"] if x not in here]
            problems += [f"第 {t['slide']} 頁 {t['trap']}：OCR 應讀到 {x}" for x in t["ocr"] if x not in ocr]
            problems += [f"第 {t['slide']} 頁 {t['trap']}：不得出現 {x}" for x in t["no_text"] + t["no_ocr"] if x in everything]
            problems += [f"第 {t['slide']} 頁 {t['trap']}：應有檢查結果 {level} {code}" for level, code in t["checks"]
                         if not any(c["level"] == level and c["code"] == code and f"第 {t['slide']} 張" in c.get("detail", "") for c in checks)]
        problems += unmet(e, nodes)
    kinds = {}
    for n in nodes:
        kinds[n["type"]] = kinds.get(n["type"], 0) + 1
    print(f"project {name}：Extract {len(nodes)} 筆 {kinds}；Densify {len(units)} 筆；檢查結果 {len(checks)} 筆")
    print("\n".join(problems) if problems else "合格：違反清單為空，預期結果全部符合")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:2]))
