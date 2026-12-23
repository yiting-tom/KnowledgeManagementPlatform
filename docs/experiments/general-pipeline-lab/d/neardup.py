"""實驗：同一內容的不同格式、不同版本，在各種去重方法下的相似度。資料全部合成。只用標準函式庫與 Pillow。

python3 neardup.py
"""
import hashlib
import io
import re

from PIL import Image, ImageDraw

# ---- 合成文字：一份虛構的週報（簡報版） ----
SLIDES = [
    "腔體漏率週報\nEX-05 漏率 1.4 mTorr/10 min，EX-06 漏率 2.9 mTorr/10 min，規格 3.0。",
    "O-ring 更換\nEX-05 O-ring 已使用 3 個月，EX-06 已使用 4.5 個月。建議 EX-06 於 W42 更換。",
    "良率\nW40 良率 95.2%，W41 良率 94.8%，W42 目標 96.0%。缺陷數 W41 為 37 顆。",
    "下一步\n1. 量測 EX-07 漏率。2. 追蹤 W43 良率。3. 更新 PM 檢查表。",
]
NOTES = ["備忘：數據取自 MES 匯出。", "", "備忘：W41 有一批重工。", ""]
pptx_text = "\n".join(s + ("\n" + n if n else "") for s, n in zip(SLIDES, NOTES))
# 同一份簡報匯出的 PDF：沒有備忘稿、多了頁碼、換行位置不同
pdf_text = "\n".join(s.replace("，", "，\n") + f"\n{i + 1} / {len(SLIDES)}" for i, s in enumerate(SLIDES))
# 新版本：只改一個數字（EX-06 漏率 2.9 → 3.4，超出規格）
v2_text = pptx_text.replace("2.9 mTorr", "3.4 mTorr")
# 不相干的文件（同領域）
other_text = "\n".join([
    "蝕刻速率月報\nET-02 蝕刻速率 512 nm/min，均勻度 3.1%。",
    "腔體清潔\nET-02 每 200 RF 小時清潔一次，上次清潔在 W39。",
    "良率\n十月良率 93.7%，缺陷數 52 顆。",
])

# xlsx 與它匯出的 csv：可讀文字的寫法不同（xlsx 由 Extract 寫成「表頭：值」，csv 是逗號分隔）
rows = [("EX-05", "1.4", "3"), ("EX-06", "2.9", "4.5"), ("EX-07", "1.1", "1")]
xlsx_text = "\n".join(f"機台：{a}\uff1b漏率：{b}\uff1bO-ring 月數：{c}" for a, b, c in rows)
csv_text = "機台,漏率,O-ring 月數\n" + "\n".join(",".join(r) for r in rows)


def norm(t):
    return "".join(t.split()).casefold()


def shingles(t, k=5):
    t = norm(t)
    return {t[i:i + k] for i in range(max(1, len(t) - k + 1))}


def jaccard(a, b):
    a, b = shingles(a), shingles(b)
    return len(a & b) / len(a | b)


def simhash(t, k=3):
    v = [0] * 64
    for s in shingles(t, k):
        h = int.from_bytes(hashlib.md5(s.encode()).digest()[:8], "big")
        for i in range(64):
            v[i] += 1 if h >> i & 1 else -1
    return sum(1 << i for i in range(64) if v[i] > 0)


def hamming(a, b):
    return bin(a ^ b).count("1")


NUMS = re.compile(r"\d+(?:\.\d+)?%?")


def numbers(t):
    return sorted(set(NUMS.findall(t)))


pairs = [("pptx 與它匯出的 PDF", pptx_text, pdf_text), ("pptx 舊版與新版（改 1 個數字）", pptx_text, v2_text),
         ("pptx 與不相干的同領域文件", pptx_text, other_text), ("xlsx 與它匯出的 csv", xlsx_text, csv_text)]
print("| 配對 | sha256 相同 | 5-gram Jaccard | SimHash 漢明距離（64 位元） | 數字集合相同 | 只在一方的數字 |\n|---|---|---|---|---|---|")
for name, a, b in pairs:
    same = hashlib.sha256(a.encode()).digest() == hashlib.sha256(b.encode()).digest()
    na, nb = numbers(a), numbers(b)
    diff = sorted(set(na) ^ set(nb))
    print(f"| {name} | {'是' if same else '否'} | {jaccard(a, b):.3f} | {hamming(simhash(a), simhash(b))} | {'是' if na == nb else '否'} | {'、'.join(diff[:6]) or '無'} |")


# ---- 合成影像：一張長條圖，png、jpg（品質 75）、縮成一半、改一根長條 ----
def chart(values):
    im = Image.new("RGB", (640, 400), "white")
    d = ImageDraw.Draw(im)
    for i, v in enumerate(values):
        d.rectangle([60 + i * 110, 360 - v * 3, 140 + i * 110, 360], fill=(40, 90, 160))
        d.text((80 + i * 110, 365 - v * 3 - 15), str(v), fill="black")
    d.line([50, 360, 620, 360], fill="black")
    return im


def encode(im, fmt, **kw):
    buf = io.BytesIO()
    im.save(buf, fmt, **kw)
    return buf.getvalue()


def dhash(data, size=8):
    im = Image.open(io.BytesIO(data)).convert("L").resize((size + 1, size), Image.LANCZOS)
    px = list(im.getdata())
    return sum(1 << i for i, (a, b) in enumerate((px[r * (size + 1) + c], px[r * (size + 1) + c + 1]) for r in range(size) for c in range(size)) if a > b)


def ahash(data, size=8):
    im = Image.open(io.BytesIO(data)).convert("L").resize((size, size), Image.LANCZOS)
    px = list(im.getdata())
    m = sum(px) / len(px)
    return sum(1 << i for i, p in enumerate(px) if p > m)


base = chart([95, 80, 60, 70, 88])
png = encode(base, "PNG")
jpg = encode(base, "JPEG", quality=75)
half = encode(base.resize((320, 200)), "PNG")
changed = encode(chart([95, 80, 60, 70, 82]), "PNG")       # 最後一根 88 → 82：數字與高度都變
label_only = chart([95, 80, 60, 70, 88])
ImageDraw.Draw(label_only).rectangle([520, 85, 560, 100], fill="white")
ImageDraw.Draw(label_only).text((520, 85), "38", fill="black")  # 只改標籤文字 88 → 38，高度不變
label_only = encode(label_only, "PNG")
print("\n| 配對 | sha256 相同 | dHash 漢明距離（64 位元） | aHash 漢明距離（64 位元） |\n|---|---|---|---|")
for name, b in [("png 與 jpg（品質 75）", jpg), ("png 與縮成一半的 png", half), ("png 與改了一根長條的 png", changed),
                ("png 與只改了標籤數字的 png", label_only)]:
    print(f"| {name} | {'是' if hashlib.sha256(png).digest() == hashlib.sha256(b).digest() else '否'} | {hamming(dhash(png), dhash(b))} | {hamming(ahash(png), ahash(b))} |")
