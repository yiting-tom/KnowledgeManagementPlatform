"""由 sample-02.pptx 產生改版 sample-02-v2.pptx（關係：取代）。先跑 gen_sample02.py。

只改第 1、10 頁的原生文字與表格；第 2–9 頁逐位元組不動，用來驗證
「未變動的內容，審核紀錄在改版後仍對得回」與「鎖定舊版的結果不變」。
"""
import json
from pathlib import Path

from pptx import Presentation

OUT = Path(__file__).parent
CHANGES = [  # (頁, 舊文字, 新文字)
    (1, "W42 之後 lots ≥ 95.8%", "W42 之後 lots ≥ 96.2%"),
    (10, "預計 W50 完成 UAT", "已於 W50 完成 UAT"),
    (10, "On-going", "Done"),       # action 3、4 的狀態
    (10, "12/19", "01/09"),         # action 4 的期限延後
    (10, "Open", "Done"),           # action 6 的狀態
]


def runs(slide):
    for sh in slide.shapes:
        if sh.has_text_frame:
            yield from (r for p in sh.text_frame.paragraphs for r in p.runs)
        if sh.has_table:
            yield from (r for row in sh.table.rows for c in row.cells for p in c.text_frame.paragraphs for r in p.runs)


def build():
    prs = Presentation(OUT / "sample-02.pptx")
    hits = {c: 0 for c in CHANGES}
    for n, old, new in CHANGES:
        for r in runs(prs.slides[n - 1]):
            if old in r.text:
                r.text = r.text.replace(old, new)
                hits[(n, old, new)] += 1
    assert all(hits.values()), hits  # 每一項修改都必須真的改到
    prs.save(OUT / "sample-02-v2.pptx")

    base = json.loads((OUT / "sample-02.expected.json").read_text(encoding="utf-8"))
    facts = []
    for f in base["facts"]:
        t = f["fact"]
        for n, old, new in CHANGES:
            if f["slide"] == n:
                t = t.replace(old, new)
        facts.append({**f, "fact": t, "changed": t != f["fact"]})
    (OUT / "sample-02-v2.expected.json").write_text(json.dumps({
        "file": "sample-02-v2.pptx", "supersedes": "sample-02.pptx", "relation": "取代",
        "changed_slides": sorted({n for n, _, _ in CHANGES}),
        "unchanged_slides": [i for i in range(1, len(prs.slides) + 1) if i not in {n for n, _, _ in CHANGES}],
        "changes": [{"slide": n, "old": o, "new": w, "occurrences": hits[(n, o, w)]} for n, o, w in CHANGES],
        "facts": facts}, ensure_ascii=False, indent=2), encoding="utf-8")
    return hits


if __name__ == "__main__":
    hits = build()
    a, b = Presentation(OUT / "sample-02.pptx"), Presentation(OUT / "sample-02-v2.pptx")
    text = lambda s: [r.text for r in runs(s)]
    diff = [i + 1 for i, (x, y) in enumerate(zip(a.slides, b.slides)) if text(x) != text(y)]
    assert diff == [1, 10], diff          # 只有這兩頁的文字不同
    assert len(a.slides) == len(b.slides)
    print("ok: changed slides", diff, "| replacements", sum(hits.values()))
