"""實驗：Cluster 依（來源、頁、id）排序後切批時，各來源佔擬主題批次的比例。用 plugin 的 fill，事實是合成的長度。
python3 batches.py <repo>"""
import sys, itertools
sys.path[:0] = [sys.argv[1] + "/packages/kmp-sdk/src", sys.argv[1] + "/plugins"]
from cluster_topics import fill
# 一份大表 3,000 筆事實（每筆 60 字）、20 份簡報各 30 筆（每筆 60 字）、5 張影像各 3 筆（每筆 80 字）
facts = [("big", i, 60) for i in range(3000)] + [(f"deck{d:02}", i, 60) for d in range(20) for i in range(30)] + [(f"img{d}", i, 80) for d in range(5) for i in range(3)]
size = lambda f: f[2] + 6
def report(name, items):
    b = fill(items, size, 12000)
    only_big = sum(all(f[0] == "big" for f in x) for x in b)
    srcs = [len({f[0] for f in x}) for x in b]
    print(f"| {name} | {len(b)} | {only_big}（{only_big/len(b):.0%}） | {max(srcs)} | {sum(1 for f in facts if f[0]=='big')/len(facts):.0%} |")
print("| 切批方式 | 批數 | 只含大表的批 | 一批最多幾個來源 | 大表佔事實的比例 |\n|---|---|---|---|---|")
report("現行：依來源、頁排序", sorted(facts))
by = {}
for f in sorted(facts): by.setdefault(f[0], []).append(f)
rr = [f for grp in itertools.zip_longest(*by.values()) for f in grp if f]
report("輪流取各來源（round-robin）", rr)
cap = [f for fs in by.values() for f in fs[:200]]   # 擬主題時每個來源最多取 200 筆
report("擬主題時每來源最多 200 筆", cap)
