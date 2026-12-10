"""範例的自我檢驗。python3 samples/graphrag/test_graphrag_sample.py 或 pytest samples/graphrag/ 都能跑。"""
import copy
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from check_parts import check  # noqa: E402
from demo import PARTS, build  # noqa: E402


def _broken(change):
    records = copy.deepcopy(build()[2])
    change(records)
    return check(PARTS, records)


def test_sample_passes():
    report = check(PARTS, build()[2])
    assert report["errors"] == [] and report["counts"]["communities"] == 2


def test_checker_catches_mistakes():
    def bad_ref(rs):
        next(r for r in rs if r["type"] == "core/graph.node@0" and "refs" in r["payload"])["payload"]["refs"][0]["key"] = "T-99"

    def bad_edge(rs):
        next(r for r in rs if r["type"] == "core/graph.edge@0")["payload"]["to"] = "part:P-0"

    def bad_type(rs):
        next(r for r in rs if r["type"] == "core/row@0")["payload"]["values"]["since"] = "2021"

    def no_support(rs):
        rs[0]["support"] = []

    for change, expect in [(bad_ref, "attributes 中不存在的鍵 T-99"), (bad_edge, "的 to 沒有這個點"),
                           (bad_type, "欄 since 型別不一致"), (no_support, "support 是空的")]:
        errors = _broken(change)["errors"]
        assert any(expect in e for e in errors), (change.__name__, errors)


def test_label_typo_is_a_warning_and_duplicate_pick_is_an_error():
    report = _broken(lambda rs: [r["payload"].update(part="community") for r in rs if r["payload"].get("part") == "communities"])
    assert report["counts"]["communities"] == 0 and len(report["warnings"]) == 2
    report = check([*PARTS, {"name": "summaries", "type": "retrieval", "composer": "demo.compose.graph", "label": "communities"}],
                   build()[2])
    assert any("分不開" in e for e in report["errors"])


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
