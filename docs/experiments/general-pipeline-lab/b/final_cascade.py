"""報告建議的完整串接：BOM → UTF-16 NUL → 二進位檢查 → UTF-8 → cp950+looks_gb → 拒收。"""
import codecs, sys, collections
sys.path.insert(0, '.')
import enc_exp
from enc_exp import utf16_guess, looks_gb, verdict

def detect(b):
    for bom, enc in ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16")):
        if b.startswith(bom): return enc
    if (g := utf16_guess(b)):
        try: b.decode(g); return g
        except UnicodeDecodeError: pass
    if any(x <= 0x08 for x in b[:4096]): return None  # 二進位
    try: b.decode("utf-8"); return "utf-8"
    except UnicodeDecodeError: pass
    try: b.decode("cp950")
    except UnicodeDecodeError: return None
    return None if looks_gb(b) else "cp950"

c = collections.Counter(); bad = []
for lang, base in enc_exp.TEXTS.items():
    for n in enc_exp.LENGTHS:
        text = (base * (n // len(base) + 1))[:n]
        for enc in enc_exp.ENCS:
            try: b = text.encode(enc)
            except UnicodeEncodeError: continue
            v = verdict(b, detect(b), text); c[v] += 1
            if v == "WRONG": bad.append((lang, n, enc))
print(dict(c)); print("WRONG:", bad)
