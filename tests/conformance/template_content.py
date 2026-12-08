"""以實際系統只跑頁面轉圖與 core.extract.pptx，核對範本內容的標示與只記一次 [D154]。

  source ~/.config/kmp/gateway.env && uv run python -m tests.conformance.template_content [改動前的 extract_pptx 目錄]

- sample-04：每筆範本內容（type、template、文字或名稱、support 的頁）逐筆對 sample-04.expected.json。
- 每個樣本：合格檢查（tests/conformance/extract.py）、沒有 error。
- 給了改動前的 plugin 目錄時，同一個樣本再用它跑一次：把新輸出的 lineage.locators 展開回每頁、去掉 template，應與改動前逐筆相同。
不經 OCR、model、Densify。直接讀資料管理端的儲存，僅供開發時驗證。
"""
import json
import sys
import uuid

from kmp_platform import control, driver, pipeline, storage

from ..acceptance.helpers import REPO, SAMPLES
from .extract import violations

SAMPLE_FILES = ["sample-01.pptx", "sample-02.pptx", "sample-03.pptx", "sample-04.pptx"]
canon = lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False)


def extract(system, sample: str, tag: str) -> tuple[list[dict], list[dict], str]:
    name = f"dp-tpl-{tag}-{uuid.uuid4().hex[:8]}"
    system.create_data_project(name, catalog_listed=False)
    system.upload(name, SAMPLES / sample, classification="C", owner="conformance")
    key = control.data_project(name)["key"]
    (unit,) = [r["id"] for r in storage.records(key, "acquire")]
    for plugin in ("core.extract.render", "core.extract.pptx"):
        pipeline.run_unit(name, plugin, unit)
    nodes = [r for r in storage.records(key, "extract") if r["state"] == "active"]
    checks = [c for r in storage.runs(key, "extract") for c in r["checks"]]
    return nodes, checks, key


def expand(nodes) -> list[str]:
    """每筆的每個位置一列，去掉 template 與來源 id（每個 project 不同）：改動前後應相同。"""
    return sorted(canon([n["type"], {k: v for k, v in n["payload"].items() if k != "template"}, {k: v for k, v in loc.items() if k != "source"}])
                  for n in nodes if not n["type"].startswith("core/node.page_image") for loc in n["lineage"]["locators"])


def main(old: str | None = None) -> int:
    system, problems = driver.make(), []
    new = REPO / "plugins" / "extract_pptx"
    for sample in SAMPLE_FILES:
        pipeline.install_plugin(new)
        nodes, checks, key = extract(system, sample, "new")
        content = [n for n in nodes if not n["type"].startswith("core/node.page_image")]
        template = [n for n in content if "template" in n["payload"]]
        problems += [f"{sample} {v}" for v in violations(nodes, lambda a: storage.get_blob(key, a))]
        problems += [f"{sample} {c['code']}：{c.get('detail', '')[:200]}" for c in checks if c["level"] == "error"]
        line = f"{sample}：新 {len(content)} 筆，範本 {len(template)} 筆"
        if sample == "sample-04.pptx":
            expected = json.loads((SAMPLES / "sample-04.expected.json").read_text(encoding="utf-8"))
            ident = lambda n: {"type": n["type"].split(".")[1].split("@")[0], "template": n["payload"].get("template"),
                               "pages": [l["page"] for l in n["lineage"]["locators"]]} | (
                {"text": n["payload"]["text"], "role": n["payload"]["role"]} if "text" in n["type"] else {"name": n["payload"].get("name")})
            got, want = sorted(map(canon, map(ident, template))), sorted(map(canon, expected["template"]))
            problems += [f"sample-04 缺少範本內容 {w}" for w in want if w not in got] + [f"sample-04 多出範本內容 {g}" for g in got if g not in want]
            mine = [canon(ident(n)) for n in content if "picture" in n["type"] and "template" not in n["payload"]]
            problems += [] if mine == [canon(e | {"template": None}) for e in expected["not_template"]] else [f"sample-04 非範本的圖片 {mine}"]
            line += f"（答案 {len(want)} 筆，相符 {len(set(got) & set(want))} 筆）"
        if old:
            pipeline.install_plugin(old)
            before, _, _ = extract(system, sample, "old")
            before = [n for n in before if not n["type"].startswith("core/node.page_image")]
            same = expand(before) == expand(content)
            problems += [] if same else [f"{sample} 展開後與改動前不同"]
            line += f"；改動前 {len(before)} 筆，展開後逐筆{'相同' if same else '不同'}"
        print(line)
    pipeline.install_plugin(new)
    print("\n".join(problems) if problems else "合格")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:2]))
