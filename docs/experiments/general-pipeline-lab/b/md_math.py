from markdown_it import MarkdownIt
m = MarkdownIt("commonmark").enable(["table", "strikethrough"])
for src in ["面積 $a*b*c$ 與 $x_1 + y_1$", "$$\nE = m c^2 \\\\ F = m*a*b\n$$", "路徑 C:\\new\\table 與 \\*星號\\*", "~~已刪除~~ 的值 12"]:
    toks = m.parseInline(src) if "\n" not in src else m.parse(src)
    plain = []
    for t in toks:
        for c in (t.children or []):
            if c.type in ("text", "code_inline"): plain.append(c.content)
    print(repr(src), "->", repr("".join(plain)), "| html:", m.render(src).strip()[:80])
