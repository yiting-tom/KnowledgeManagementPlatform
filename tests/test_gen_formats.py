"""samples/gen_formats.py 的八組合成資料（design 11.2，tasks 8.7）。

重跑得到逐位元組相同的檔，也和 repo 內 samples/formats/ 的檔相同。每組的已知答案（expected.json）經過 plugin 核對。
"""
import json
from pathlib import Path

import pytest

from kmp import safety
from kmp.reading import unsupported
from samples import gen_formats as gen

from .test_extract_pdf import run_on as pdf_run
from .test_extract_sheet import grid, loc, of
from .test_plugins import run_plugin

ROOT = Path(gen.__file__).parent / "formats"
expected = lambda group: json.loads((ROOT / group / "expected.json").read_text(encoding="utf-8"))
files = lambda root: sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and not p.name.startswith("."))  # 略過 .DS_Store


def test_reruns_are_byte_identical_and_match_the_repo(tmp_path):
    gen.main(tmp_path / "a")
    gen.main(tmp_path / "b")
    names = files(tmp_path / "a")
    assert names == files(tmp_path / "b") == [n for n in files(ROOT) if not n.startswith("large/")]  # large/ 在 .gitignore
    assert len({n.split("/")[0] for n in names}) == 7  # 第 7 組只有 --large 才產生
    for name in names:
        data = (tmp_path / "a" / name).read_bytes()
        assert data == (tmp_path / "b" / name).read_bytes() == (ROOT / name).read_bytes(), name


def test_large_groups_are_generated_outside_the_repo(tmp_path):
    gen.main(tmp_path, large=True)
    big = json.loads((tmp_path / "large" / "g7-scale" / "expected.json").read_text(encoding="utf-8"))
    assert big["topics"] == 800 and {len(t["facts"]) for t in big["items"]} == {5}
    assert len(list((tmp_path / "large" / "g7-scale").glob("*.md"))) == 80
    lines = (tmp_path / "large" / "g3-big-tables" / "big-list.csv").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3001
    for name in files(ROOT):  # --large 不改變其他組：大表用自己的亂數（stage 9：大表用掉共用的亂數，第 4 組的檔被改寫）
        if not name.startswith("large/"):
            assert (tmp_path / name).read_bytes() == (ROOT / name).read_bytes(), name


def test_number_formats_show_as_written_in_expected():
    """第 1 組：extract_sheet 讀出的 cell 文字等於 expected 的顯示字串（含 E1 的 41 個格式）。"""
    exp = expected("g1-number-formats")
    assert sum(c["sheet"] == "E1" for c in exp["cells"]) == 41
    _, recs = run_plugin("extract_sheet", (ROOT / "g1-number-formats" / "number-formats.xlsx").read_bytes(), "number-formats.xlsx")
    tables = {loc(t)["page"]: grid(t)[1] for t in of(recs, "table")}
    for cell in exp["cells"]:
        if cell["scored"]:
            page = 1 if cell["sheet"] == "E1" else 2
            got = tables[page][int(cell["cell"][1:]) - 2][1]
            assert got == cell["text"] or got.startswith(cell["text"] + "（"), cell  # 日期在顯示字串後加 ISO（design 7.2）


def test_chart_values_come_from_the_cache():
    exp = expected("g2-charts")
    _, recs = run_plugin("extract_sheet", (ROOT / "g2-charts" / "chart.xlsx").read_bytes(), "chart.xlsx")
    (chart,) = of(recs, "chart")
    assert {p["category"]: p["y"] for p in chart["payload"]["series"][0]["points"]} == exp["values"]


def test_topic_facts_are_in_the_files():
    exp = expected("g3-topics")
    assert len(exp["topics"]) == 8 and all(len({f["file"] for f in t["facts"]}) >= 3 for t in exp["topics"])
    for name, plugin_name in (("topics.md", "extract_text"), ("topics.txt", "extract_text"), ("topics.pptx", "extract_pptx"),
                              ("topics.xlsx", "extract_sheet")):
        _, recs = run_plugin(plugin_name, (ROOT / "g3-topics" / name).read_bytes(), name)
        text = json.dumps([r["payload"] for r in recs], ensure_ascii=False)
        for t in exp["topics"]:
            for f in t["facts"]:
                if f["file"] == name:
                    assert f"{f['value']:g}" in text and t["tool"] in text, (name, f)


def test_conflicts_and_versions_are_planted():
    exp = expected("g4-conflicts")
    assert {c["batch"] for c in exp["conflicts"]} == {"same", "cross"}
    assert all(c["values"][0]["value"] != c["values"][1]["value"] for c in exp["conflicts"])
    long = (ROOT / "g4-conflicts" / "et9-maintenance.md").read_text(encoding="utf-8")
    assert len(long) > 12000  # 超過 synthesize_topics 的 batch_chars
    assert (ROOT / "g4-conflicts" / "same.csv").read_text().splitlines()[1] == "ST-31,94.2"
    v = expected("g5-versions")["changed"][0]
    old, new = ((ROOT / "g5-versions" / v[k]).read_text(encoding="utf-8").splitlines() for k in ("old", "new"))
    assert [i for i, (a, b) in enumerate(zip(old, new)) if a != b] == [2]


def test_failures_are_reported_with_the_expected_codes(monkeypatch):
    """第 6 組：每個檔經過認領它的 plugin，拒收的代碼與 detail 等於 expected。"""
    from kmp_platform import pipeline
    from samples.pipeline import run as runner
    formats = {f for name in runner.PLUGINS for m in [pipeline.load_package(runner.REPO / "plugins" / name)[0]]
               if m["stage"] == "extract" for f in m.get("formats", [])}
    monkeypatch.setenv("KMP_NO_TOOLS", "1")  # 有沒有 LibreOffice 結果都一樣：這些檔在轉檔前就被擋下
    owner = {"pptx": "extract_pptx", "ppt": "extract_pptx", "xlsx": "extract_sheet", "csv": "extract_sheet",
             "txt": "extract_text", "svg": "extract_image"}
    for name, want in expected("g6-failures")["files"].items():
        data, ext = (ROOT / "g6-failures" / name).read_bytes(), name.rsplit(".", 1)[1]
        if want["status"] == "rejected_format":
            assert ext not in formats, name
            continue
        try:
            result = pdf_run(data) if ext == "pdf" else run_plugin(owner[ext], data, name)[0]
        except safety.Rejected as e:
            assert (want["status"], e.code) == ("failed", want["code"]), name
            assert want["detail"] in (None, e.detail), name
        else:
            assert want["status"] == "complete" and want["code"] in {c.code for c in result.checks}, name


def test_numcheck_cases_match_the_known_answers():
    cases = expected("g8-numcheck")["cases"]
    assert len(cases) >= 31 and any(c["known_limit"] for c in cases)
    for c in cases:
        blocked = bool(unsupported(c["claim"], c["source"]))
        assert blocked == ((c["expected"] == "unsupported") != c["known_limit"]), c


def test_content_is_fictional_and_has_no_local_paths():
    for name in files(ROOT):
        if name.startswith("large/"):
            continue
        data = (ROOT / name).read_bytes()
        assert b"/Users/" not in data and b"/home/" not in data, name
    assert "虛構" in (ROOT / "g3-topics" / "topics.md").read_text(encoding="utf-8")


def test_grade_reads_a_value_written_in_wan():
    """評分：答案是 38.2，事實寫「38.2 萬元」時算有這個數。沒有寫「萬」的數不可放大。"""
    from samples.pipeline.grade import has
    assert has("門市 A-7 的週營業額是 38.2 萬元。", 38.2)
    assert has("壓力是 38.2 mTorr", 38.2)
    assert not has("門市 A-7 的週營業額是 31.5 萬元。", 38.2)
    assert not has("費用是 382000 元", 38.2)
    assert not has("費用是 138.2 萬元", 38.2)


def test_no_publish_still_cleans_published_artifacts(tmp_path, monkeypatch):
    """bench runs --no-publish：清除時仍要拿到成品的名稱，否則先前發佈的成品會留在平台上。只有 build 不發佈。"""
    from samples.pipeline import bench, run
    seen = {}

    def stop(*a, **k):
        seen["build"] = dict(run.artifacts("formats-x"))
        raise KeyboardInterrupt
    monkeypatch.setattr(run, "clean", lambda project: seen.update(clean=dict(run.artifacts(project))))
    monkeypatch.setattr(run, "build", stop)
    with pytest.raises(KeyboardInterrupt):
        bench.runs(tmp_path, "x", 1, "formats-x", [], publish=False)
    assert "formats-x/okf-knowledge" in seen["clean"] and seen["build"] == {}
    assert "formats-x/okf-knowledge" in run.artifacts("formats-x")
