"""txt 與 md 的 Extract：core.extract.text（design 4.2、4.3、6）。以假的 ctx 執行，不呼叫 model，不連線，不讀其他檔。

測試資料都由這裡的程式產生，內容是虛構的。三種合成 md 的產生方式照研究 general-pipeline-lab/b/page_exp.py。
"""
import base64
import builtins
import io
import json
import random
import re
import socket
import unicodedata
from collections import Counter

import pytest
import yaml
from markdown_it import MarkdownIt
from PIL import Image

from kmp import safety
from kmp_platform.pipeline import record_hash

from .conformance.extract import violations
from .test_plugins import PLUGINS, kind, make_ctx, plugin, records

CFG = yaml.safe_load((PLUGINS / "extract_text" / "defaults.yaml").read_text(encoding="utf-8"))


def est(s: str) -> float:
    """估計 token：中日韓字數加上其他字元數除以 2（spec extract-text）。"""
    n = len(re.findall(r"[\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff\uff00-\uffef]", s))
    return n + (len(s) - n) / 2


def extract(data, name="a.md", module=None, **cfg):
    """回傳（result, records, blobs）。data 是 str 時以 UTF-8 編碼。"""
    manifest, loaded, defaults = plugin("extract_text")
    module = module or loaded
    blobs = {"src": data.encode() if isinstance(data, str) else data}
    src = {"id": "src", "type": "core/source@1", "version": {"rev": 1}, "payload": {"filename": name}}
    result = module.run(make_ctx(blobs), [src], [], defaults | cfg)
    return result, records(result, manifest, [src]), blobs


def nodes(recs, what="text"):
    return [r for r in recs if kind(r) == what]


loc = lambda r: r["lineage"]["locators"][0]
codes = lambda result: {c.code for c in result.checks}


def pages(recs):
    """{page: [record]}，依輸出的順序。"""
    out = {}
    for r in recs:
        out.setdefault(loc(r)["page"], []).append(r)
    return out


def lines_of(anchor: str) -> tuple[int, int]:
    a, b = re.match(r"line:(\d+)-(\d+)", anchor).groups()
    return int(a), int(b)


def size(page_records) -> float:
    return sum(est(r["payload"].get("text", "")) for r in page_records if kind(r) in ("text", "table"))


# ---- 3.1 manifest ----

def test_manifest_declares_formats_and_config():
    manifest, _, defaults = plugin("extract_text")
    assert manifest["formats"] == ["txt", "md"] and manifest["models"] == [] and manifest["deterministic"]
    props = manifest["config_schema"]["properties"]
    assert set(props) == {"page_target", "page_max", "node_max", "split_level", "max_pages", "on_limit", "encodings"} == set(defaults)
    assert tuple(props["encodings"]["items"]["enum"]) == safety.ENCODINGS
    assert "markdown-it-py" in (PLUGINS / "extract_text" / "pyproject.toml").read_text(encoding="utf-8")


# ---- 3.2 txt ----

def test_txt_line_numbers_follow_newline_only():
    """\\r\\n 與 \\r 先轉成 \\n。\\x85、\\u2028、\\x0b 不是換行（splitlines 會在這些字切行）。"""
    raw = "第一行\r\n第二行\x85仍是第二行\r第三行\u2028仍是第三行\n\n第五行\x0b仍是第五行\n"
    result, recs, _ = extract(raw, "a.txt")
    want = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\x0b", "").split("\n")
    assert len(raw.replace("\r\n", "\n").replace("\r", "\n").splitlines()) != len(want) - 1  # splitlines 的行號會不同
    got = nodes(recs)
    assert [r["payload"]["text"] for r in got] == ["第一行\n第二行\x85仍是第二行\n第三行\u2028仍是第三行", "第五行仍是第五行"]
    for r in got:
        a, b = lines_of(loc(r)["anchor"])
        assert r["payload"]["text"].split("\n") == want[a - 1:b]
    assert [loc(r)["page"] for r in got] == [1, 1] and all(loc(r)["kind"] == "document" for r in recs)
    assert "control_chars_removed" in codes(result)


@pytest.mark.parametrize("raw, starts", [
    ("甲\n\f乙\n丙", [1, 2]),          # \f 在行首：新頁從這一行開始
    ("甲\f\n乙\n丙", [1, 2]),          # \f 在行尾：新頁從下一行開始
    ("甲\n\n乙\f丙\n丁", [1, 4]),      # \f 在行中：頁界對齊到行界，這一行留在前一頁
])
def test_txt_form_feed_is_a_page_break(raw, starts):
    result, recs, _ = extract(raw, "a.txt")
    assert [lines_of(loc(rs[0])["anchor"])[0] for _, rs in sorted(pages(recs).items())] == starts
    assert [loc(rs[0])["label"] for _, rs in sorted(pages(recs).items())] == [f"第 {n} 行起" for n in starts]
    assert "\f" not in "".join(r["payload"].get("text", "") for r in recs)


def test_txt_control_chars_removed_with_count():
    result, recs, _ = extract("色碼\x1b[31m紅\x1b[0m與\x0e換碼\n第二行\ttab", "a.txt")
    assert nodes(recs)[0]["payload"]["text"] == "色碼[31m紅[0m與換碼\n第二行\ttab"
    check = next(c for c in result.checks if c.code == "control_chars_removed")
    assert check.level == "info" and "3" in check.detail


def test_txt_keeps_leading_spaces_of_fixed_width_table():
    table = "項目      數值   單位\n  流量    12.4   L/min\n  溫度    81.2   °C"
    _, recs, _ = extract(table, "a.txt")
    assert nodes(recs)[0]["payload"]["text"] == table


def test_txt_log_is_text_with_info():
    log = "\n".join(f"2026-03-01 12:00:{i:02d} INFO pump-2 flow=12.4" for i in range(20)) + "\n結束"
    result, recs, _ = extract(log, "a.txt")
    assert "looks_like_log" in codes(result) and nodes(recs)
    result, _, _ = extract("一般的文字\n第二行", "a.txt")
    assert "looks_like_log" not in codes(result)


def test_txt_long_text_without_punctuation_is_hard_split():
    result, recs, _ = extract("流量低於每分鐘十二公升時請先關閉電源再通知維修單位" * 200, "a.txt")
    got = nodes(recs)
    assert len(got) > 1 and all(est(r["payload"]["text"]) <= CFG["node_max"] for r in got)
    assert "paragraph_split" in codes(result)
    assert "".join(r["payload"]["text"] for r in got) == "流量低於每分鐘十二公升時請先關閉電源再通知維修單位" * 200


def test_txt_long_single_line_is_hard_split():
    result, recs, _ = extract("x" * 5000, "a.txt")
    assert "paragraph_split" in codes(result) and all(est(r["payload"]["text"]) <= CFG["node_max"] for r in nodes(recs))


def test_txt_splits_at_sentence_end_not_decimal_point():
    sentence = "腔體的漏率為 1.5 sccm。量測值 2.75 在範圍內! Next value is 3.25 ok. "
    result, recs, _ = extract(sentence * 60, "a.txt")
    got = [r["payload"]["text"] for r in nodes(recs)]
    assert len(got) > 1 and "paragraph_split" not in codes(result)
    assert all(not re.search(r"\d\.$", t) and not re.match(r"^\d", t) for t in got)  # 不在 1. 與 5 之間切
    assert all(re.search(r"[。!.]\s*$", t) for t in got[:-1])


def test_txt_utf16_without_bom_english():
    text = "The coolant flow must stay above 12 L/min."
    _, recs, _ = extract(text.encode("utf-16-le"), "a.txt")
    assert nodes(recs)[0]["payload"]["text"] == text


@pytest.mark.parametrize("data, code", [
    (b"", "empty_file"),
    (b" \n\t\r\n  ", "empty_file"),
    (b"\xef\xbb\xbf", "empty_file"),
    ("本手册说明虚构设备的日常保养流程操作人员".encode("gbk"), "text_encoding_unknown"),
    (b"%PDF-1.7\n1 0 obj", "format_mismatch"),
    (b"PK\x03\x04 zip", "format_mismatch"),
])
def test_txt_rejects(data, code):
    with pytest.raises(safety.Rejected) as err:
        extract(data, "a.txt")
    assert type(err.value).__name__ == code
    if code == "text_encoding_unknown":
        assert "UTF-8" in str(err.value) and "本手" not in str(err.value) and "utf-8" in str(err.value)
    if code == "format_mismatch":
        assert re.search("pdf|zip", str(err.value))


def test_txt_max_pages_rejects_or_truncates():
    text = "\n\n".join(f"第 {i} 段。" + "流量低於每分鐘十二公升時請先關閉電源。" * 30 for i in range(40))
    with pytest.raises(safety.Rejected) as err:
        extract(text, "a.txt", max_pages=3)
    assert type(err.value).__name__ == "too_many_pages" and "上限 3 頁" in str(err.value)
    result, recs, _ = extract(text, "a.txt", max_pages=3, on_limit="truncate")
    assert len(pages(recs)) == 3 and next(c for c in result.checks if c.code == "text_truncated").level == "warning"


def test_txt_encodings_setting_allows_gbk():
    data = "本手册说明虚构设备的日常保养流程操作人员".encode("gbk")
    _, recs, _ = extract(data, "a.txt", encodings=["utf-8", "gbk"])
    assert nodes(recs)[0]["payload"]["text"] == "本手册说明虚构设备的日常保养流程操作人员"


# ---- 3.3 md ----

# 研究 general-pipeline-lab/b/md_exp.py 的 29 個情況
CASES = {
    "atx_no_space": "#標題沒空格\n\n內文",
    "atx_indent3": "   # 三格縮排仍是標題",
    "atx_indent4": "    # 四格縮排是程式碼",
    "atx_closing": "## 標題 ##\n",
    "escaped_hash": "\\# 不是標題",
    "setext_h1": "第一章\n===\n內文",
    "setext_multiline": "第一行\n第二行\n---\n",
    "hr_not_setext": "段落\n\n---\n\n段落二",
    "list_then_dash": "- 項目\n---\n",
    "fence_backtick": "```\n# 不是標題\n```\n# 是標題",
    "fence_long": "````\n```\n# 不是標題\n```\n````\n# 是標題",
    "fence_unclosed": "```python\n# 不是標題\n\n# 也不是標題",
    "fence_tilde_indented": "  ~~~\n# 不是標題\n  ~~~\n",
    "fence_in_list": "- 項目\n\n  ```\n  # 不是標題\n  ```\n",
    "indented_code_needs_blank": "段落\n    # 這行是段落的延續，不是程式碼\n",
    "blockquote_heading": "> # 引用內的標題\n> 內文",
    "list_heading": "- # 清單內的標題",
    "html_block": "<div>\n# 不是標題（HTML 區塊直到空行）\n</div>\n\n# 是標題",
    "html_comment": "<!--\n# 不是標題\n-->\n# 是標題",
    "table_basic": "| a | b |\n|---|---|\n| 1 | 2 |",
    "table_no_outer_pipe": "a | b\n--|--\n1 | 2",
    "table_escaped_pipe": "| a | b |\n|---|---|\n| x \\| y | 2 |",
    "table_code_pipe": "| a | b |\n|---|---|\n| `x|y` | 2 |",
    "not_table_no_delim": "| a | b |\n| 1 | 2 |",
    "table_after_para": "段落\n| a | b |\n|---|---|\n| 1 | 2 |",
    "front_matter_dashes": "---\ntitle: x\n---\n# 標題",
    "tab_heading": "#\t用 Tab 分隔的標題",
    "heading_7": "####### 七個井號不是標題",
    "empty_heading": "#\n內文",
}


def reference(md):
    """markdown-it-py（commonmark 加 table）的標題與表格數，照 md_exp.py 的 ref。"""
    toks = MarkdownIt("commonmark").enable("table").parse(md)
    heads = [(int(t.tag[1]), toks[j + 1].content) for j, t in enumerate(toks) if t.type == "heading_open"]
    return heads, sum(t.type == "table_open" for t in toks)


@pytest.mark.parametrize("name", list(CASES))
def test_md_headings_match_markdown_it(name):
    """標題與表格和 markdown-it-py 一致。例外：front matter 先取出（design 4.3 前處理 1），空的標題沒有文字可以輸出。"""
    _, recs, _ = extract(CASES[name])
    heads, tables = reference(CASES[name])
    if name == "front_matter_dashes":
        heads = [(1, "標題")]
        assert [r["payload"]["text"] for r in nodes(recs) if r["payload"]["role"] == "body"] == ["title: x"]
    got = [(r["payload"]["level"], r["payload"]["text"]) for r in nodes(recs) if r["payload"]["role"] == "heading" and "level" in r["payload"]]
    assert got == [h for h in heads if h[1]]
    assert len(nodes(recs, "table")) == tables
    assert "#" not in "".join(r["payload"]["text"] for r in nodes(recs) if r["payload"]["role"] == "heading")


def test_md_math_is_kept_verbatim():
    md = "面積 $a*b*c$ 與 $x_1 + y_1$，價格 $5 和 $10。\n\n$$\nE = m c^2 \\\\ F = m*a*b\n$$\n\n行內 \\(a*b*c\\) 結束\n\n# 下一節"
    _, recs, _ = extract(md)
    texts = [r["payload"]["text"] for r in nodes(recs)]
    assert "面積 $a*b*c$ 與 $x_1 + y_1$，價格 $5 和 $10。" in texts
    assert "$$\nE = m c^2 \\\\ F = m*a*b\n$$" in texts and "行內 \\(a*b*c\\) 結束" in texts
    heading = next(r for r in nodes(recs) if r["payload"]["text"] == "下一節")
    assert lines_of(loc(heading)["anchor"])[0] == 9  # 多行數學式之後的行號不變


def test_md_front_matter_footnote_strike_comment():
    md = ("---\ntitle: 保養手冊\nversion: 2\n---\n# 保養\n\n漏率需低於上限[^1]，~~舊值 5~~ 新值 3。\n\n"
          "<!-- 審閱者：下一版補圖 -->\n\n[^1]: 量測條件為 25°C\n")
    _, recs, _ = extract(md)
    by_text = {r["payload"]["text"]: r for r in nodes(recs)}
    fm = by_text["title: 保養手冊\nversion: 2"]
    assert fm["payload"]["role"] == "body" and "front_matter" in loc(fm)["anchor"] and lines_of(loc(fm)["anchor"]) == (2, 3)
    note = by_text["量測條件為 25°C"]
    assert note["payload"]["role"] == "footnote" and lines_of(loc(note)["anchor"]) == (11, 11)
    assert "漏率需低於上限[^1]，〔已刪除〕舊值 5〔已刪除〕 新值 3。" in by_text
    comment = by_text["<!-- 審閱者：下一版補圖 -->"]
    assert comment["payload"] | {} == {"origin": "native", "visibility": "retained", "retained_as": "comment", "role": "comment",
                                       "text": "<!-- 審閱者：下一版補圖 -->"}
    assert not any("title:" in r["payload"]["text"] for r in nodes(recs) if r["payload"]["role"] == "heading")


def test_md_footnote_inside_code_is_code():
    _, recs, _ = extract("```\n[^1]: 這是程式碼\n```\n")
    assert [r["payload"]["role"] for r in nodes(recs)] == ["body"] and nodes(recs)[0]["payload"]["text"] == "[^1]: 這是程式碼"


def test_md_lists_links_html():
    md = ("1. 關閉電源\n2. 更換濾網\n   - [ ] 舊濾網回收\n   - [x] 記錄\n\n"
          "詳見 [保養規範](https://example.invalid/spec) 與 [附錄](appendix.md)。\n\n"
          "<div>\n<script>alert(1)</script><p>HTML 區塊的文字</p>\n</div>\n")
    result, recs, _ = extract(md)
    items = [(r["payload"]["text"], r["payload"].get("level")) for r in nodes(recs) if r["payload"]["role"] == "list_item"]
    assert items == [("1. 關閉電源", 1), ("2. 更換濾網", 1), ("[ ] 舊濾網回收", 2), ("[x] 記錄", 2)]
    link = next(r for r in nodes(recs) if "保養規範" in r["payload"]["text"])
    assert link["payload"]["text"] == "詳見 保養規範 與 附錄。"
    assert [(s["start"], s["end"], s["link"]) for s in link["payload"]["spans"]] == [(3, 7, "https://example.invalid/spec"), (10, 12, "appendix.md")]
    assert next(c for c in result.checks if c.code == "external_link").detail.startswith("1 ")
    html = [r["payload"]["text"] for r in nodes(recs) if "HTML" in r["payload"]["text"]]
    assert html == ["HTML 區塊的文字"]
    md = "[x](javascript:alert(1)) 與 [y](data:text/html,abc)"
    _, recs, _ = extract(md)
    assert "spans" not in nodes(recs)[0]["payload"]  # 危險的網址不寫進 spans


def _png(w=40, h=30) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "red").save(buf, "PNG")
    return buf.getvalue()


def test_md_images_are_never_fetched_or_read(monkeypatch):
    """網址與相對路徑的圖片：不連線、不讀檔，輸出「〔圖片：alt〕」並留 image_reference_not_loaded。data: 的 PNG 成為 picture。"""
    opened, connected = [], []
    real_open = builtins.open
    monkeypatch.setattr(builtins, "open", lambda f, *a, **k: opened.append(str(f)) or real_open(f, *a, **k))
    monkeypatch.setattr(socket.socket, "connect", lambda self, addr: connected.append(addr))
    monkeypatch.setattr(socket, "create_connection", lambda addr, *a, **k: connected.append(addr))
    png = base64.b64encode(_png()).decode()
    svg = base64.b64encode(b"<svg xmlns='http://www.w3.org/2000/svg'/>").decode()
    md = (f"![流程圖](images/flow.png)\n\n![遠端](https://example.invalid/a.png)\n\n![內嵌](data:image/png;base64,{png})\n\n"
          f"![向量](data:image/svg+xml;base64,{svg})\n\n<img src=\"http://example.invalid/b.png\" alt=\"HTML 圖\">\n\n"
          f"![假的](data:image/png;base64,{base64.b64encode(b'not a png').decode()})\n")
    result, recs, blobs = extract(md)
    assert not connected and not [f for f in opened if "flow.png" in f or "example" in f]
    texts = [r["payload"]["text"] for r in nodes(recs)]
    assert texts == ["〔圖片：流程圖〕", "〔圖片：遠端〕", "〔圖片：向量〕", "〔圖片：HTML 圖〕", "〔圖片：假的〕"]
    pics = nodes(recs, "picture")
    assert len(pics) == 1 and pics[0]["payload"]["alt"] == "內嵌" and pics[0]["payload"]["media_type"] == "image/png"
    assert blobs[pics[0]["payload"]["asset"]] == _png()
    check = next(c for c in result.checks if c.code == "image_reference_not_loaded")
    assert check.detail.startswith("5 ")
    assert violations(recs, blobs.__getitem__) == []


def test_md_data_image_over_the_limit_is_not_decoded(monkeypatch):
    _, module, _ = plugin("extract_text")
    monkeypatch.setattr(module, "DATA_MAX", 100)
    decoded = []
    monkeypatch.setattr(module.base64, "b64decode", lambda *a, **k: decoded.append(1))
    result, recs, _ = extract(f"![大](data:image/png;base64,{'A' * 400})", module=module)
    assert not decoded and not nodes(recs, "picture") and "image_reference_not_loaded" in codes(result)


def test_md_table_is_one_node_with_header():
    _, recs, _ = extract("# 量測\n\n| 機台 | 漏率 |\n|---|---|\n| EX-07 | 1.5 |\n| EX-08 |  |\n")
    t = nodes(recs, "table")[0]["payload"]
    assert (t["rows"], t["cols"], t["header_rows"]) == (3, 2, 1) and t["text"] == "機台: EX-07 | 漏率: 1.5\n機台: EX-08 | 漏率: "


# ---- 3.4 切頁 ----

S = "流量低於每分鐘十二公升時請先關閉電源再通知維修單位。"  # 26 字的句子


def para(n):
    return (S * (n // len(S) + 1))[:n]


def doc_runbook(rng):  # 很多短的 H2 段
    out = ["# 操作手冊"]
    for i in range(30):
        out += [f"## 步驟 {i}", para(rng.randint(60, 400))]
    return out


def doc_spec(rng):  # H1/H2/H3，H2 段落長
    out = []
    for a in range(4):
        out.append(f"# 第 {a} 章")
        for b in range(rng.randint(2, 5)):
            out.append(f"## {a}.{b} 節")
            for c in range(rng.randint(0, 4)):
                out += [f"### {a}.{b}.{c}", para(rng.randint(300, 2500))]
            out.append(para(rng.randint(100, 1500)))
    return out


def doc_flat(rng):  # 只有一個 H1，下面很長
    return ["# 會議逐字稿"] + [para(rng.randint(80, 600)) for _ in range(80)]


def synthetic():
    rng = random.Random(7)
    return {name: "\n\n".join(fn(rng)) for name, fn in [("runbook", doc_runbook), ("spec", doc_spec), ("flat", doc_flat)]}


DOCS = synthetic()


def check_pages(md, recs, cfg, result=None):
    """page 是頁首在正規化後文字中的字元位移（從 1 起算），label 是給人看的位置。頁不重疊。
    每頁不超過 page_max。例外：不能切的單一表列，這時要有 info block_over_page_max。"""
    lines, by_page, last, last_b = md.split("\n"), pages(recs), 0, 0
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line) + 1)
    for page, rs in sorted(by_page.items()):
        container = rs[0]
        assert kind(container) == "container" and container["payload"]["kind"] == "document" and loc(container)["order"] == 0
        a, b = lines_of(loc(container)["anchor"])
        label = loc(container)["label"]
        assert {loc(r)["label"] for r in rs} == {label} and page > last  # 同一頁的 label 都相同，page 遞增
        assert starts[a - 1] < page <= starts[a] and lines[a - 1].strip()  # page 落在頁首那一行之內
        if label == f"第 {a} 行起":
            assert page == starts[a - 1] + 1 and a > last_b
        else:  # 同一行內的續頁
            assert re.fullmatch(rf"第 {a} 行(第 \d+ 字起|（續 \d+）)", label) and a >= last_b
        last, last_b = page, b
        assert [loc(r)["order"] for r in rs] == list(range(len(rs)))
        if size(rs) > cfg["page_max"]:  # 只有不能切的表列
            assert [kind(r) for r in rs[1:] if r["payload"].get("role") != "heading"] == ["table"] and "block_over_page_max" in codes(result)
        for r in rs[1:]:
            x, y = lines_of(loc(r)["anchor"])
            assert a <= x <= y <= b
            if r["payload"].get("origin") == "native" and kind(r) == "text" and r["payload"]["role"] != "heading":
                assert r["payload"]["text"].split("\n")[0].strip() in lines[x - 1]
    return by_page


@pytest.mark.parametrize("name", list(DOCS))
def test_pages_stay_within_page_max_and_do_not_overlap(name):
    md = DOCS[name]
    result, recs, _ = extract(md)
    by_page = check_pages(md, recs, CFG, result)
    sizes = sorted(size(rs) for rs in by_page.values())
    print(name, len(sizes), "頁", "最小", sizes[0], "中位數", sizes[len(sizes) // 2], "最大", sizes[-1],
          "超過 page_max 的頁", sum(s > CFG["page_max"] for s in sizes))
    body = "".join(r["payload"]["text"] for r in nodes(recs) if r["payload"]["role"] == "body")
    assert body.replace("\n", "") == "".join(l for l in md.split("\n") if not l.startswith("#"))  # 內容沒有遺漏也沒有重複


def test_runbook_small_sections_merge_under_their_parent():
    _, recs, _ = extract(DOCS["runbook"])
    by_page = pages(recs)
    assert len(by_page) < 30 / 2  # 30 個小節合併
    for page, rs in sorted(by_page.items()):
        first = rs[1]["payload"]  # 合併的頁的第一筆是共同的父標題路徑，括號內是合併的範圍
        assert first["role"] == "heading" and first["origin"] == "program" and first["text"].startswith("操作手冊")
        assert all(lines_of(loc(r)["anchor"])[0] >= lines_of(loc(rs[0])["anchor"])[0] for r in rs)
    assert all(size(rs) <= CFG["page_target"] for rs in by_page.values())  # 合併的頁含頁首的標題路徑也不超過 page_target


def test_continued_pages_start_with_the_heading_path():
    _, recs, _ = extract(DOCS["spec"])
    by_page = pages(recs)
    continued = [rs for rs in by_page.values() if rs[1]["payload"]["text"].endswith("（續）")]
    assert continued
    for rs in continued:
        assert rs[1]["payload"]["role"] == "heading" and " > " in rs[1]["payload"]["text"]
        assert loc(rs[0])["anchor"].endswith(rs[1]["payload"]["text"].removesuffix("（續）"))
    first = by_page[min(by_page)][1]["payload"]
    assert (first["text"], first["origin"]) == ("第 0 章 > 0.0 節", "program")
    _, recs, _ = extract("# 單層\n\n內文")
    assert [r["payload"]["text"] for r in nodes(recs)] == ["單層", "內文"]  # 頁首的標題就是標題路徑時不重複


def test_changing_page_target_keeps_pages_whose_start_is_the_same():
    md = DOCS["runbook"] + "\n\n# 附錄\n\n" + para(4000)
    _, before, _ = extract(md)
    _, after, _ = extract(md, page_target=500)
    a, b = pages(before), pages(after)
    same = set(a) & set(b)
    assert same and set(a) != set(b)
    ident = lambda rs: [record_hash(r["type"], r["payload"], ["src"]) for r in rs]
    unchanged = [p for p in same if loc(a[p][0])["anchor"] == loc(b[p][0])["anchor"]]  # 起點與終點都相同的頁
    assert unchanged
    for p in unchanged:
        assert ident(a[p]) == ident(b[p])
    # 一般內容的 node 不受 page_target 影響
    native = lambda recs: [r["payload"] for r in recs if r["payload"].get("origin") == "native" and kind(r) != "container"]
    assert native(before) == native(after)


LONG = ("腔體的漏率為 7 mTorr/min，良率 15.3%，出貨 1,234 片。" + "Cafe\u0301 👩\u200d🔧 檢查流量，記錄溫度 81.2°C 與壓力 3.5 kPa；"
        "請先關閉電源再通知維修單位。") * 200
NUMBERS = re.compile(r"\d[\d.,]*(?:\s?(?:%|°C|[A-Za-z]+(?:/[A-Za-z]+)?))?")


@pytest.mark.parametrize("name", ["a.md", "a.txt"])
def test_single_line_of_10000_chars_is_split_into_pages(name):
    """很長的一行切成數頁：每頁不超過 page_max，page 不重複。數字與單位、組合字元不被切開。"""
    line = LONG[:10000]
    md = "# 長行\n\n" + line + "\n" if name == "a.md" else line
    result, recs, _ = extract(md, name)
    by_page = check_pages(md, recs, CFG, result)
    labels = [loc(rs[0])["label"] for _, rs in sorted(by_page.items())]
    print(name, len(by_page), "頁", "最大", max(size(rs) for rs in by_page.values()), labels[:3])
    assert len(by_page) > 3 and "block_over_page_max" not in codes(result)
    body = [r["payload"]["text"] for r in nodes(recs) if r["payload"]["role"] == "body"]
    assert "".join(body) == line  # 沒有遺漏，也沒有重複
    assert sorted(t for b in body for t in NUMBERS.findall(b)) == sorted(NUMBERS.findall(line))
    assert not [b for b in body if unicodedata.combining(b[0]) or b[0] in "\u200d\ufe0f"]
    n = 3 if name == "a.md" else 1
    if name == "a.txt":  # txt 的欄是精確的：第 K 字就是原檔那一行的第 K 個字
        for _, rs in sorted(by_page.items())[1:]:
            k = int(re.fullmatch(r"第 1 行第 (\d+) 字起", loc(rs[0])["label"])[1])
            first = next(r for r in rs if kind(r) == "text" and r["payload"]["origin"] == "native")
            assert line[k - 1:].startswith(first["payload"]["text"]) and f"col:{k}-" in loc(first)["anchor"]
    else:  # md 的欄是近似的：不寫數字
        assert labels[0] == "第 1 行起" and labels[1:] == [f"第 {n} 行（續 {i}）" for i in range(1, len(labels))]


def test_hard_cut_keeps_numbers_and_units_whole():
    line = "量測值15.3%與7mTorr及1,234片" * 400  # 沒有任何標點與空白：只能硬切
    result, recs, _ = extract(line, "a.txt")
    body = [r["payload"]["text"] for r in nodes(recs)]
    assert "paragraph_split" in codes(result) and "".join(body) == line
    assert sorted(t for b in body for t in NUMBERS.findall(b)) == sorted(NUMBERS.findall(line))


def test_long_code_block_and_table_are_split():
    code = "\n\n".join(f"def step_{i}(x):\n    return [v * 0.5 for v in x if v > {i}]" for i in range(200))
    rows = "\n".join(f"| EX-{i:03d} | {i}.5 | 流量低於每分鐘十二公升時請先關閉電源 |" for i in range(300))
    md = f"# 程式\n\n```python\n{code}\n```\n\n# 表\n\n| 機台 | 漏率 | 備註 |\n|---|---|---|\n{rows}\n"
    result, recs, _ = extract(md)
    check_pages(md, recs, CFG, result)
    assert "block_over_page_max" not in codes(result)
    parts = nodes(recs, "table")
    assert len(parts) > 1 and all(p["payload"]["cells"][0]["text"] == "機台" and p["payload"]["header_rows"] == 1 for p in parts)
    assert sum(p["payload"]["rows"] - 1 for p in parts) == 300
    code_nodes = [r for r in nodes(recs) if r["payload"]["text"].startswith("def ")]
    assert len(code_nodes) > 1 and "\n\n".join(r["payload"]["text"] for r in code_nodes) == code


def test_single_huge_table_row_is_the_exception_with_info():
    md = "| a | b |\n|---|---|\n| " + "流量" * 2000 + " | 1 |\n"
    result, recs, _ = extract(md)
    assert "block_over_page_max" in codes(result) and len(nodes(recs, "table")) == 1


def test_untitled_long_md_and_cut_inside_list():
    md = "\n".join(f"- 第 {i} 項：" + para(120) for i in range(60))
    result, recs, _ = extract(md)
    check_pages(md, recs, CFG, result)
    assert len(pages(recs)) > 1 and all(r["payload"]["role"] == "list_item" for r in nodes(recs))


# ---- 3.5 合格檢查 ----

@pytest.mark.parametrize("name", ["runbook", "spec", "flat"])
def test_conformance_md(name):
    _, recs, blobs = extract(DOCS[name])
    assert violations(recs, blobs.__getitem__) == []


def test_conformance_txt_and_mixed_md():
    _, recs, blobs = extract("甲\n\f乙\n\n" + "流量低於每分鐘十二公升" * 300, "a.txt")
    assert violations(recs, blobs.__getitem__) == []
    png = base64.b64encode(_png()).decode()
    md = (f"---\na: 1\n---\n# 一\n\n同樣的段落\n\n同樣的段落\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n![圖](data:image/png;base64,{png})\n\n"
          "<!-- 註解 -->\n\n[^1]: 註腳\n")
    _, recs, blobs = extract(md)
    assert violations(recs, blobs.__getitem__) == [] and nodes(recs, "picture")


# ---- 下游：頁碼改成行號之後（要特別確認的事 2、3）----

def facts_answer(prompt: str) -> str:
    """假的 Densify model：每個元素一筆事實，內容照抄元素（數字都在引用的元素裡）。"""
    listed = re.findall(r"^(n\d+) \[[^\]]+\] (.*)$", prompt, re.M)
    return json.dumps({"facts": [{"text": t, "refs": [c]} for c, t in listed], "skipped": []}, ensure_ascii=False)


def test_densify_prompt_of_a_page_stays_near_page_max():
    """Densify 一頁一次 model 呼叫。提示扣掉固定的說明後，是這一頁的元素加上每行的代號，所以不超過頁的大小加代號的長度。"""
    from kmp.reading import reader
    manifest, module, cfg = plugin("densify_facts")
    fixed = est(cfg["prompt"].format(topic="", nodes="") + module.FORMAT)
    for name, md in DOCS.items():
        _, recs, _ = extract(md)
        by_page, ctx = pages(recs), make_ctx({}, facts_answer)
        res = module.run(ctx, [r for r in recs if kind(r) != "container"], [], cfg)
        assert not [c for c in res.checks if c.level == "error"]
        biggest = max(by_page.values(), key=size)
        sent = [est(c["prompt"]) - fixed for c in ctx.calls]
        assert len(sent) == len(by_page) and all(c["max_tokens"] == cfg["max_tokens"] for c in ctx.calls)
        assert max(sent) <= size(biggest) + 8 * len(biggest) + est(biggest[1]["payload"]["text"])  # 代號「n12 [body] 」與主題
        print(name, "提示扣掉說明的最大估計 token", max(sent), "說明", fixed)


def test_page_target_change_keeps_downstream_ids(monkeypatch, tmp_path):
    """改 page_target 後重跑（在平台上）：起點與終點都沒變的頁保留同一個 page，Extract 的 node、Densify 的單元 id 不變，
    Cluster 沿用舊的群，不再問 model 這些單元。改變的頁的單元是新的 id，只問它們。"""
    from kmp_platform import control, gateway, pipeline, storage
    from kmp_platform.config import pg
    from .acceptance.helpers import uniq
    try:
        control.init()
    except Exception as exc:
        pytest.skip(f"儲存未啟動：{type(exc).__name__}")
    monkeypatch.setattr(pipeline, "_plugins", {})
    for name in ("extract_text", "densify_basic", "densify_facts", "cluster_topics"):
        pipeline.install_plugin(PLUGINS / name)
    assigned = []

    def fake(project, model, messages, *, allowed, cache=True, **options):
        p = messages[0]["content"][0]["text"]
        if '"assign"' in p:
            units = re.findall(r"^(u\d+) (.*)$", p, re.M)
            assigned.extend(t for _, t in units)
            return json.dumps({"assign": [{"unit": u, "topic": "t1"} for u, _ in units]}), model
        if '"topics"' in p:
            return json.dumps({"topics": [{"label": "保養", "note": "全部"}]}, ensure_ascii=False), model
        return facts_answer(p), model
    monkeypatch.setattr(gateway, "call", fake)

    def drain():
        while todo := pipeline.pending(dp):
            assert pipeline.run_unit(dp, *todo[0])["status"] == "ok"

    def snapshot():
        recs = {s: storage.records(key, s) for s in ("extract", "densify", "cluster")}
        by_page = pages(recs["extract"])
        span = {p: loc(rs[0])["anchor"] for p, rs in by_page.items()}
        units = {}
        for u in recs["densify"]:
            units.setdefault(loc(u)["page"], set()).add(u["id"])
        return span, {p: [r["id"] for r in rs] for p, rs in by_page.items()}, units, recs["cluster"], {u["id"]: u for u in recs["densify"]}

    dp = uniq("text")
    storage.create_project(control.create_data_project(dp, catalog_listed=False))
    key = control.data_project(dp)["key"]
    md = DOCS["runbook"] + "\n\n# 附錄\n\n" + para(4000)
    path = tmp_path / "manual.md"
    try:
        path.write_text(md, encoding="utf-8")
        pipeline.upload(dp, path, classification="C", owner="u")
        drain()
        span1, ids1, units1, rels1, all1 = snapshot()
        assert len(rels1) == 1
        pipeline.set_profile(dp, {"core.extract.text": {"page_target": 500}}, by="t")
        assigned.clear()
        drain()
        span2, ids2, units2, rels2, all2 = snapshot()
        same = [p for p in span1 if span2.get(p) == span1[p]]
        assert same and set(span1) != set(span2)
        for p in same:
            assert ids1[p] == ids2[p] and units1[p] == units2[p]  # 同一頁的 node 與單元 id 都不變
        kept = {u for p in same for u in units1[p] if all1[u]["type"] == "core/unit.fact@0"}
        assert kept and kept <= set(rels2[0]["payload"]["members"])  # 沿用舊的群
        new = [u for u in all2 if u not in all1 and all2[u]["type"] == "core/unit.fact@0"]
        assert new and Counter(all2[u]["payload"]["text"] for u in new) == Counter(assigned)  # 只問新的單元，沿用的不再問 model
        print("頁", len(span1), "→", len(span2), "起點與終點相同的頁", len(same), "沿用的事實", len(kept), "新的事實", len(new))
    finally:
        storage.drop_project(key)
        pg().execute("delete from control.data_projects where name = %s", (dp,))
