"""切頁規則的頁大小分布（合成的三種 md 文件型態）。
規則 A：提案（split_level 標題開新頁，超過 page_chars 續切）。
規則 B：A 加上「同一父標題下、相鄰的小段合併，直到 target 字」。
"""
import random, statistics
random.seed(7)
S = "流量低於每分鐘十二公升時請先關閉電源再通知維修單位。"  # 26 字的句子


def para(n):
    return (S * (n // len(S) + 1))[:n]


def doc_runbook():  # 很多短的 H2 段
    out = ["# 操作手冊"]
    for i in range(30):
        out += [f"## 步驟 {i}", para(random.randint(60, 400))]
    return out


def doc_spec():  # H1/H2/H3，H2 段落長
    out = []
    for a in range(4):
        out.append(f"# 第 {a} 章")
        for b in range(random.randint(2, 5)):
            out.append(f"## {a}.{b} 節")
            for c in range(random.randint(0, 4)):
                out += [f"### {a}.{b}.{c}", para(random.randint(300, 2500))]
            out.append(para(random.randint(100, 1500)))
    return out


def doc_flat():  # 只有一個 H1，下面很長
    return ["# 會議逐字稿"] + [para(random.randint(80, 600)) for _ in range(80)]


def sections(lines, level):
    """依層級 <= level 的標題切段。回傳 [(標題路徑, 字數)]。"""
    secs, path, cur = [], [], 0
    for ln in lines:
        if ln.startswith("#"):
            lv = len(ln) - len(ln.lstrip("#"))
            if lv <= level:
                if cur or secs == []:
                    secs.append((tuple(path), cur))
                cur = 0
            path = [p for p in path if p[0] < lv] + [(lv, ln)]
        else:
            cur += len(ln)
    secs.append((tuple(path), cur))
    return [s for s in secs if s[1] > 0]


def split_long(secs, cap):
    out = []
    for p, n in secs:
        while n > cap:
            out.append((p, cap)); n -= cap
        out.append((p, n))
    return out


def merge_small(secs, target):
    """相鄰且父路徑相同的段合併，總字數不超過 target。"""
    out = []
    for p, n in secs:
        if out and out[-1][0][:-1] == p[:-1] and out[-1][1] + n <= target:
            out[-1] = (p, out[-1][1] + n)
        else:
            out.append((p, n))
    return out


def stats(pages):
    s = [n for _, n in pages]
    return f"頁數 {len(s):3d}  最小 {min(s):5d}  中位數 {int(statistics.median(s)):5d}  最大 {max(s):5d}  <300 字的頁 {sum(x < 300 for x in s):3d}"


if __name__ == "__main__":
    for name, fn in [("runbook", doc_runbook), ("spec", doc_spec), ("flat", doc_flat)]:
        lines = fn()
        total = sum(len(l) for l in lines if not l.startswith("#"))
        print(f"== {name}（內文 {total} 字）")
        for lv in (1, 2, 3):
            a = split_long(sections(lines, lv), 3000)
            b = split_long(merge_small(sections(lines, lv), 1500), 3000)
            print(f"  level {lv} 規則A {stats(a)}")
            print(f"  level {lv} 規則B {stats(b)}")
