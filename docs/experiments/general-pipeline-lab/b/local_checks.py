import io
from PIL import Image
print("Pillow", Image.__version__ if hasattr(Image,'__version__') else '', "MAX_IMAGE_PIXELS =", Image.MAX_IMAGE_PIXELS, "=", Image.MAX_IMAGE_PIXELS == 1024*1024*1024//4//3)
s = "a\nb\r\nc\rd\x0be\x0cf\x1cg\x85h\u2028i\u2029j"
print("splitlines:", s.splitlines())
print("split('\\n') after normalizing CRLF/CR:", s.replace("\r\n","\n").replace("\r","\n").split("\n"))
print("io.TextIOWrapper universal newlines:", io.TextIOWrapper(io.BytesIO("a\r\nb\rc\n".encode()), encoding="utf-8").read().__repr__())
from markdown_it import MarkdownIt
md = "---\ntitle: x\n---\n# H1\n\npara\n\n## H2\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n$$x^2$$\n\n文[^1]\n\n[^1]: 註腳\n"
for t in MarkdownIt("commonmark").enable("table").parse(md):
    if t.nesting >= 0 and t.type not in ("inline",): print(f"  {t.type:16s} map={t.map} tag={t.tag}")
