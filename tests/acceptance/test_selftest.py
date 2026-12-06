"""測試框架的自我檢驗，不需設定 KMP_DRIVER。"""
import json

import pytest

from . import test_acceptance
from .fake import DEFECTS, Fake
from .helpers import QUESTIONS, SAMPLES

FAKE_HIT_RATE = "0.2"  # fake 只做字面比對，改寫後的題目實測命中 5/20；頁碼錯位時為 0


@pytest.fixture(autouse=True)
def _fake_threshold(monkeypatch):
    monkeypatch.setenv("KMP_HIT_RATE", FAKE_HIT_RATE)


TESTS = {int(name.split("_")[1]): fn for name, fn in vars(test_acceptance).items() if name.startswith("test_")}


def test_fake_passes_all(tmp_path):
    assert sorted(TESTS) == list(range(1, 10))
    fake = Fake()
    for n, test in sorted(TESTS.items()):
        (tmp_path / str(n)).mkdir()
        test(fake, tmp_path / str(n))


@pytest.mark.parametrize("n", sorted(DEFECTS), ids=lambda n: f"{n}-{DEFECTS[n]}")
def test_defect_fails_its_test(n, tmp_path):
    with pytest.raises(AssertionError):
        TESTS[n](Fake(defect=n), tmp_path)


def test_questions_match_expected():
    facts = {(f["slide"], f["fact"]): f["kind"] for f in json.loads((SAMPLES / "sample-02.expected.json").read_text("utf-8"))["facts"]}
    for q in QUESTIONS:
        assert q["question"] and 1 <= q["slide"] <= 10
        assert facts[(q["slide"], q["fact"])] == q["kind"], q
    native = {k for k, kind in facts.items() if kind in ("text", "table")}
    assert native == {(q["slide"], q["fact"]) for q in QUESTIONS if q["kind"] in ("text", "table")}  # 全數納入
    assert len(native) >= 15 and sum(q["kind"] == "image-only" for q in QUESTIONS) == 10


def test_questions_are_paraphrased(capsys):
    """計分題須為改寫：只做字面比對的 fake 不得全數命中。"""
    TESTS[1](Fake(), None)
    hits, scored = map(int, capsys.readouterr().out.split("命中率 ")[1].split("；")[0].split("/"))
    assert hits < scored
