"""實驗：在合成的事實上量現行核對的誤放率，並確認 Synthesize 的核對依據含出處字串。

python3 -I numcheck_rate.py <repo>/packages/kmp-sdk/src
"""
import random
import sys

sys.path.insert(0, sys.argv[1])
from kmp.reading import unsupported  # noqa: E402

sys.path.insert(0, ".")
from numcheck import proposed  # noqa: E402

# 1. Synthesize 的 basis = 主題名稱 + 事實文字 + 〔文件 X 第 N 頁〕（plugins/synthesize_topics/__init__.py 第 105-106 行）
fact = "EX-05 的漏率為 1.4 mTorr/10 min"
basis = "腔體漏率" + fact + "〔文件 A 第 7 頁〕"
for claim in ("EX-05 的漏率為 7 mTorr/10 min", "EX-05 共 7 次", "Q3 EX-05 漏率 1.4"):
    print(f"basis 含頁碼：{claim!r} -> 現行不通過 {unsupported(claim, basis)}")
label = "2025 年第 4 季良率"
print(f"basis 含主題名稱：'良率 25%' 對 {label!r}+'良率 95%' -> 現行不通過 {unsupported('良率 25%', label + '良率 95%')}")

# 2. 誤放率：每筆來源有 k 個數，陳述換成一個不在來源中的數，看現行核對放過的比例
rng = random.Random(0)


def value(rng):
    kind = rng.random()
    if kind < 0.4:
        return str(rng.randint(1, 999))                       # 整數
    if kind < 0.8:
        return f"{rng.uniform(0, 100):.{rng.choice([1, 2])}f}"  # 小數
    return f"{rng.uniform(0, 100):.1f}%"                       # 百分比


print("\n| 來源的數字個數 | 陳述的數字 | 現行誤放率 | 改良版誤放率 |\n|---|---|---|---|")
for k in (1, 3, 8, 20):
    for what, gen in (("1 位整數", lambda r: str(r.randint(0, 9))), ("2 位整數", lambda r: str(r.randint(10, 99))),
                      ("1 位小數", lambda r: f"{r.uniform(0, 100):.1f}")):
        n, cur, new = 3000, 0, 0
        for _ in range(n):
            nums = [value(rng) for _ in range(k)]
            src = "\uff1b".join(f"項{chr(0x7532 + i)}：{x}" for i, x in enumerate(nums))
            while (c := gen(rng)) in nums:
                pass
            claim = f"項目的值為 {c}"
            cur += not unsupported(claim, src)
            new += not proposed(claim, src)
        print(f"| {k} | {what} | {cur / n:.1%} | {new / n:.1%} |")
