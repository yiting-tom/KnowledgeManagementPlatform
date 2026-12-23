"""cp950 嚴格解碼會不會「成功」解開其他編碼的位元組？用隨機抽字的字串量測。"""
import random, sys
sys.path.insert(0, '.')
from enc_exp import bad_ratio, looks_gb
random.seed(0)
def pool(enc, lo, hi):
    out = []
    for a in range(lo, hi):
        for b in range(0xA1, 0xFF):
            try: out.append(bytes([a, b]).decode(enc))
            except UnicodeDecodeError: pass
    return out
pools = {
 "gbk(GB2312 一級常用字)": ("gbk", pool("gbk", 0xB0, 0xD8)),
 "euc-kr(韓文音節)": ("euc-kr", pool("euc-kr", 0xB0, 0xC9)),
 "euc-jp(漢字一級)": ("euc-jp", pool("euc-jp", 0xB0, 0xD0)),
 "shift_jis(同 euc-jp 的字)": ("shift_jis", pool("euc-jp", 0xB0, 0xD0)),
}
print("來源編碼 | 字數 | cp950 解碼成功 | 成功且不可列印<2% | 再加 looks_gb 判斷後仍誤收")
for name, (enc, p) in pools.items():
    for k in (2, 5, 10, 50, 200):
        ok = clean = slip = 0; N = 2000
        for _ in range(N):
            s = "".join(random.choice(p) for _ in range(k))
            b = s.encode(enc)
            try: t = b.decode("cp950")
            except UnicodeDecodeError: continue
            ok += 1
            if bad_ratio(t) < 0.02:
                clean += 1
                if not looks_gb(b): slip += 1
        print(f"{name} | {k} | {ok/N:.1%} | {clean/N:.1%} | {slip/N:.1%}")
# 反向：真的 Big5 會不會被 looks_gb 誤判成 GB？
p = pool("cp950", 0xA4, 0xC7)  # 常用字區
p += [bytes([a, b]).decode("cp950") for a in range(0xA4, 0xC7) for b in range(0x40, 0x7F)]
for k in (10, 50, 200):
    fp = sum(looks_gb("".join(random.choice(p) for _ in range(k)).encode("cp950")) for _ in range(2000))
    print(f"Big5 常用字 {k} 字被 looks_gb 判成 GB 的比例: {fp/2000:.2%}")
