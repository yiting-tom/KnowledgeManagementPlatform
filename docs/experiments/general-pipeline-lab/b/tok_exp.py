"""字數換算 token：用本機已有的 tokenizer.json（只載入 tokenizer，不跑模型）。"""
import sys
sys.path.insert(0, '.')
from enc_exp import TW, CN, JP, EN, MIX
from tokenizers import Tokenizer
LOG = "2026-03-01 12:00:01 INFO  pump-2 flow=12.4 L/min temp=81.2C status=OK\n" * 5
CODE = "def flow(x):\n    return [v * 0.5 for v in x if v > 12]\n" * 5
TABLE = "| 項目 | 數值 | 單位 |\n|---|---|---|\n| 流量 | 12.4 | L/min |\n| 溫度 | 81.2 | °C |\n" * 3
for path in sys.argv[1:]:
    tk = Tokenizer.from_file(path)
    print(path.split('/')[-2])
    for name, t in [("zh-TW", TW), ("zh-CN", CN), ("ja", JP), ("en", EN), ("mix-TW", MIX * 5), ("log", LOG), ("code", CODE), ("md table", TABLE)]:
        n = len(tk.encode(t).ids)
        print(f"  {name:9s} 字數 {len(t):5d}  token {n:5d}  字/token {len(t)/n:.2f}  3000 字≈{3000*n/len(t):.0f} token")
