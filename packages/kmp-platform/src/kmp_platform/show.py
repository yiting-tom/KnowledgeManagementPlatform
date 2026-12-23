"""檢視各階段的產物與執行狀況，供校驗與監看。唯讀，直接讀資料管理端的儲存，不經 access layer。

  uv run python -m kmp_platform.show                      列出所有資料管理 project 與各階段的筆數
  uv run python -m kmp_platform.show <project>            處理報告（每個來源的狀態），再列每個階段的執行狀況與產物（每筆一行）
  uv run python -m kmp_platform.show <project> -s extract -p 3 --full   只看某階段、某頁，顯示完整內容與 lineage
                                                         （-p 比對 locator 的 page 整數。txt、md 的 page 是字元位移，行號看 label）
  uv run python -m kmp_platform.show <project> --plugin core.extract.ocr   只看某個 plugin 的產出、狀態與 checks
  uv run python -m kmp_platform.show <project> --html out.html   匯出成單一 HTML 檔：頁面影像疊上各元素的位置，旁邊列出各階段的產物
"""
import argparse
import base64
import json
from pathlib import Path

from . import control, pipeline, report, storage
from .config import pg
from .pipeline import STAGES


def overview() -> None:
    for p in pg().execute("select name, key from control.data_projects order by name"):
        counts = {r["stage"]: r["n"] for r in pg().execute(
            f"select stage, count(*) as n from dp_{p['key']}.records where live group by stage")}
        failed = pg().execute(f"select count(*) as n from dp_{p['key']}.runs where status <> 'ok'").fetchone()["n"]
        print(p["name"], " ".join(f"{s}={counts.get(s, 0)}" for s in STAGES), f"失敗的單位={failed}")


def project(name: str, stage: str | None, page: int | None, full: bool, plugin: str | None = None) -> None:
    key = control.data_project(name)["key"]
    if not (stage or page or plugin):
        print(report.text(report.build(name)) + ("" if pipeline._plugins else "\n（沒有載入 plugin：不判斷 pending 與 dead，plugin 一律當成非選用）"))
    for st in [stage] if stage else STAGES:
        runs = sorted((r for r in storage.runs(key, st) if plugin in (None, r["plugin"])), key=lambda r: r["at"])
        records = storage.records(key, st, plugin=plugin)
        if plugin and not runs and not records:
            continue
        print(f"\n== {st}：{len(records)} 筆，{len(runs)} 次執行（plugin × 處理單位）" + ("（沒有 plugin，原樣通過）" if not runs else ""))
        for r in runs:
            print(f"   [{r['status']}] {r['plugin']} {r['unit']} {r['at']:%m-%d %H:%M:%S}", json.dumps(r["checks"], ensure_ascii=False) if r["checks"] else "")
        for rec in records:
            pages = sorted({l["page"] for l in rec["lineage"].get("locators", [])})
            if page and page not in pages:
                continue
            text = rec["payload"].get("text") or json.dumps(rec["payload"], ensure_ascii=False)
            labels = [l.get("label") or f"p{l['page']}" for l in rec["lineage"].get("locators", [])]  # 有 label 時顯示 label
            head = f"{rec['id']}  {rec['type']}  {','.join(dict.fromkeys(labels)) or 'p-'}  {rec['acl']['classification']}  rev{rec['version']['rev']}  {rec['state']}"
            if full:
                producer = rec["version"]["producer"]
                print(f"\n-- {head}\n   producer: {producer}\n   support: {[s['id'] for s in rec['lineage']['support']]}\n{text}")
            else:
                print(f"   {head}  | {' '.join(text.split())[:70]}")


def export(name: str, out: str) -> None:
    """匯出成單一 HTML 檔，影像內嵌。內容與本模組其他指令一樣不經 access layer，檔案要當作管理者才能看的資料處理。"""
    key = control.data_project(name)["key"]
    records, runs, assets = [], [], {}
    uri = lambda p: assets.setdefault(p["asset"], f"data:{p['media_type']};base64,{base64.b64encode(storage.get_blob(key, p['asset'])).decode()}")
    for st in STAGES:
        runs += [{"stage": st, "plugin": r["plugin"], "unit": r["unit"], "status": r["status"], "checks": r["checks"]} for r in sorted(storage.runs(key, st), key=lambda r: r["at"])]
        records += [{"id": r["id"], "type": r["type"], "stage": st, "payload": r["payload"], "locators": r["lineage"].get("locators", []),
                     "support": [s["id"] for s in r["lineage"]["support"]], "producer": r["version"]["producer"], "rev": r["version"]["rev"], "state": r["state"]}
                    for r in storage.records(key, st)]
    images = {(r["locators"][0]["source"], r["locators"][0]["page"]): r["payload"] for r in records if r["type"].startswith("core/node.page_image")}
    for r in records:
        if r["type"].startswith("core/node.picture") and r["payload"].get("asset") and r["payload"].get("media_type", "").startswith("image/"):
            uri(r["payload"])
    labels = {(l["source"], l["page"]): l["label"] for r in records for l in r["locators"] if l.get("label")}
    pages = [{"source": s, "page": n, "label": labels.get((s, n), str(n)), "image": uri(images[s, n]) if (s, n) in images else None,
              "retained": (s, n) in images and images[s, n].get("visibility") == "retained"}
             for s, n in sorted({(l["source"], l["page"]) for r in records for l in r["locators"]})]
    order = [r["id"] for r in storage.records(key, "acquire")]  # 來源版本，依上傳順序
    data = json.dumps({"project": name, "pages": pages, "sources": order, "records": records, "runs": runs, "assets": assets}, ensure_ascii=False).replace("</", "<\\/")
    Path(out).write_text((Path(__file__).with_name("show.html")).read_text(encoding="utf-8").replace("/*DATA*/", data), encoding="utf-8")
    print(f"已寫入 {out}（{len(records)} 筆、{len(pages)} 頁）")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project", nargs="?")
    ap.add_argument("-s", "--stage", choices=STAGES)
    ap.add_argument("-p", "--page", type=int, help="locator 的 page 整數。txt、md 的 page 是字元位移，不是行號")
    ap.add_argument("--plugin", help="plugin 名稱，例如 core.extract.ocr")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--html", metavar="檔案", help="匯出成單一 HTML 檔")
    a = ap.parse_args()
    if a.project and a.html:
        export(a.project, a.html)
    else:
        project(a.project, a.stage, a.page, a.full, a.plugin) if a.project else overview()
