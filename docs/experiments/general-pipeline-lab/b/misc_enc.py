import random, sys
sys.path.insert(0, '.')
from enc_exp import bad_ratio, looks_gb, proposal
random.seed(1)
# 1) 西歐舊編碼 cp1252 的文字會不會被 cp950 解開
samples = ["Café crème, résumé naïve. Größe: 12 µm, Temperatur 85 °C. Señor Müller über Straße.",
           "Prix: 12,50 € — délai de 3 jours. Qualité contrôlée à 100 %.",
           "Zürich, Köln und Málaga: Maße ±0,5 mm."]
for s in samples:
    b = s.encode("cp1252")
    try:
        t = b.decode("cp950"); print("cp1252→cp950 成功:", repr(t[:60]), "bad", round(bad_ratio(t),3), "proposal→", proposal(b))
    except UnicodeDecodeError as e:
        print("cp1252→cp950 失敗", "proposal→", proposal(b))
# 2) Big5 文字會不會被嚴格 UTF-8 解開
p = [bytes([a, c]) for a in range(0xA4, 0xC7) for c in list(range(0x40, 0x7F)) + list(range(0xA1, 0xFF))]
for k in (1, 2, 5):
    n = 0
    for _ in range(5000):
        b = b"".join(random.choice(p) for _ in range(k))
        try: b.decode("utf-8"); n += 1
        except UnicodeDecodeError: pass
    print(f"Big5 {k} 字被 UTF-8 解開: {n/5000:.2%}")
# 3) 有 NUL 的 UTF-8（英文 UTF-16 無 BOM）
b = "Hello world, flow 12 L/min".encode("utf-16-le")
print("UTF-16LE 英文 decode utf-8 成功?", b.decode("utf-8")[:12].__repr__())
# 4) 中文 UTF-16 無 BOM 的 NUL 比例
b = "本手冊說明虛構設備的日常保養流程".encode("utf-16-le")
print("UTF-16LE 中文 NUL 比例", b.count(0)/len(b))
