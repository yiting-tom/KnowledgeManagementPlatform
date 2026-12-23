"""最小 md 解析（照提案 4.3 節的規則，逐行 regex）與 markdown-it-py（CommonMark + GFM table）的比較。
比較項目：標題（層級、文字）、程式碼區塊數、table 數。
用法：<repo>/.venv/bin/python -I md_exp.py
"""
import re
from markdown_it import MarkdownIt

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


def naive(md):
    """提案描述的最小解析：逐行看 #、=== / ---、``` / ~~~、四格縮排、| 表格。"""
    heads, codes, tables = [], 0, 0
    lines = md.split("\n")
    infence, prev = False, ""
    i = 0
    while i < len(lines):
        ln = lines[i]
        if re.match(r"^\s*(```|~~~)", ln):
            if not infence:
                codes += 1
            infence = not infence
        elif infence:
            pass
        elif m := re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", ln):
            heads.append((len(m.group(1)), m.group(2)))
        elif re.match(r"^=+\s*$", ln) and prev.strip():
            heads.append((1, prev.strip()))
        elif re.match(r"^-+\s*$", ln) and prev.strip():
            heads.append((2, prev.strip()))
        elif ln.startswith("    ") and not prev.strip():
            codes += 1
        elif ln.strip().startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|?\s*:?-+", lines[i + 1]):
            tables += 1
        prev = ln
        i += 1
    return heads, codes, tables


def ref(md):
    mdi = MarkdownIt("commonmark").enable("table")
    toks = mdi.parse(md)
    heads, codes, tables = [], 0, 0
    for j, t in enumerate(toks):
        if t.type == "heading_open":
            heads.append((int(t.tag[1]), toks[j + 1].content))
        elif t.type in ("fence", "code_block"):
            codes += 1
        elif t.type == "table_open":
            tables += 1
    return heads, codes, tables


if __name__ == "__main__":
    diff = 0
    for name, md in CASES.items():
        a, b = naive(md), ref(md)
        ok = a == b
        diff += not ok
        print(("ok  " if ok else "DIFF"), name, "" if ok else f"\n      naive={a}\n      ref  ={b}")
    print(f"\n{diff}/{len(CASES)} 個情況與 markdown-it-py 不同")
