"""把 graph JSON 送進平台，直到 agent 查得到。先啟動服務：python -m kmp_service samples/graph_json/my_graph --port 8091

    python samples/graph_json/run.py samples/graph_json/graph.json    # 上傳（同名時取代舊版）、執行、發佈、開放
    python samples/graph_json/run.py clean                            # 刪掉示範的 project、artifact 與註冊

需要平台的三個儲存。不呼叫 model。正式環境由 Dagster 執行 plugin，見 docs/engineering/03-write-a-pipeline.md 第 6 節。
"""
import sys
from pathlib import Path

from kmp_dagster import load_platform
from kmp_platform import artifact, control, pipeline, report, services, storage
from kmp_platform.config import pg

PROJECT, ARTIFACT, SERVICE = "graph-json-sample", "graph-json-sample/graph", "http://127.0.0.1:8091"
PARTS = [{"name": "graph", "type": "graph", "composer": "myteam.compose.graph"},
         {"name": "report", "type": "files", "composer": report.COMPOSER}]  # 處理報告。有它，查詢結果才會附檔名


def build(path: Path) -> str:
    load_platform(["extract_aas"])
    if not control.data_project(PROJECT):
        storage.create_project(control.create_data_project(PROJECT, catalog_listed=False))
    services.register_service(SERVICE, project=PROJECT, timeout=600, by="my-team")
    pipeline.set_profile(PROJECT, {"core.extract.aas": {"enabled": False}}, by="my-team")  # 這個 project 的 JSON 不是 AAS
    old = pipeline.same_name(PROJECT, path.name)
    pipeline.upload(PROJECT, path, classification="C", owner="my-team", supersedes=old[0]["id"] if old else None)
    for _, done, _ in pipeline.run_rounds(PROJECT):
        for r in done:
            print(r["plugin"], r["status"], r["outputs"], "筆")
            if r["status"] != "ok":
                sys.exit("plugin 失敗，沒有發佈。看服務的畫面找原因。修好檔案後再執行一次")
    artifact.publish_parts(PROJECT, ARTIFACT, PARTS)
    return artifact.release(ARTIFACT, artifact.build(ARTIFACT), by="my-team")


def clean() -> None:
    control.init()
    artifact.drop(ARTIFACT)
    for r in pg().execute("select name from control.services where project = %s", (PROJECT,)).fetchall():
        services.remove_service(r["name"], by="my-team")
    if dp := control.data_project(PROJECT):
        storage.drop_project(dp["key"])
        pg().execute("delete from control.profiles where project = %s", (PROJECT,))
        pg().execute("delete from control.data_projects where name = %s", (PROJECT,))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    if sys.argv[1] == "clean":
        clean()
    else:
        print("已開放", build(Path(sys.argv[1])))
