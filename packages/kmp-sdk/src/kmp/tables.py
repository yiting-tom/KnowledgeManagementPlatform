"""表格的共用工具，給各種格式的 Extract plugin 使用 [D134, D137, D140]。只用標準函式庫，不碰影像：影像由 plugin 自己讀。

三種來源的表格（原生表格、試算表、由辨識引擎從圖片還原的表格 [D143]）用同一套表頭判斷、可讀文字與底色規則，
下游才能用同一種方式處理 `core/node.table`。
"""
import colorsys

HUES = ((15, "紅"), (45, "橙"), (70, "黃"), (170, "綠"), (260, "藍"), (330, "紫"), (361, "紅"))  # 色相（度）的上限 -> 名稱
PALE = 0.12  # 飽和度低於這個值當作沒有色彩（黑、灰、白）
LINE = 0.6   # 邊界佔表格寬（或高）的比例超過這個值算是格線


def _hsv(hex_: str):
    return colorsys.rgb_to_hsv(*(int(hex_[i:i + 2], 16) / 255 for i in (0, 2, 4)))


def color(hex_: str) -> dict:
    """{"name", "hex"}。名稱依色相決定，淺色與深色同名（淺紅、深紅都是紅）；沒有色彩的依明暗分成黑、灰、白。"""
    h, sat, v = _hsv(hex_)
    name = ("黑" if v < 0.25 else "白" if v > 0.85 else "灰") if sat < PALE or v < 0.15 else next(n for limit, n in HUES if h * 360 < limit)
    return {"name": name, "hex": f"#{hex_}"}


def layout(cells: list[dict]) -> dict:
    """{(列, 欄): 涵蓋它的儲存格}。合併區只在起點格出現，這裡展開成每一格。"""
    return {(r, c): d for d in cells for r in range(d["row"], d["row"] + d.get("rowspan", 1)) for c in range(d["col"], d["col"] + d.get("colspan", 1))}


def header_rows(rows: int, cells: list[dict]) -> int:
    # ponytail: 第一列當表頭（含它往下合併的列）；只有一列時沒有表頭。多層表頭但第一列沒有合併的情況判斷不出來。
    return max((d.get("rowspan", 1) for d in cells if d["row"] == 0), default=0) if rows > 1 else 0


def header(grid: dict, head_rows: int, col: int) -> str:
    """某一欄的表頭文字；多層表頭以「 / 」相連。"""
    return " / ".join(dict.fromkeys(grid[r, col]["text"] for r in range(head_rows) if (r, col) in grid and grid[r, col]["text"]))


def finish(rows: int, cols: int, cells: list[dict], head_rows: int | None = None) -> dict:
    """`core/node.table` 的 payload（不含 origin）：標出表頭，並產生每列帶表頭的可讀文字。"""
    head_rows, grid = header_rows(rows, cells) if head_rows is None else head_rows, layout(cells)
    for d in cells:
        if d["row"] < head_rows:
            d["header"] = True

    def value(r, c):  # 底色常用來表示狀態（紅黃綠燈），寫進可讀文字；黑白灰多半只是裝飾
        d = grid.get((r, c), {"text": ""})
        tint = d.get("fill", {}).get("name")
        return d["text"] + (f"（{tint}底）" if tint and tint not in "黑白灰" else "")
    heads = [header(grid, head_rows, c) for c in range(cols)]
    text = "\n".join(" | ".join(f"{heads[c]}: {value(r, c)}" if heads[c] else value(r, c) for c in range(cols)) for r in range(head_rows, rows))
    return {"rows": rows, "cols": cols, "header_rows": head_rows, "cells": cells, "text": text}


def lines(profile) -> list[float]:
    """影像上貫穿表格的線的位置：格線，或兩種底色的交界。

    profile：沿著表格的高（找橫線）或寬（找直線），每個像素位置上「與前一個像素明暗不同」的像素所佔的比例，0–255。
    """
    groups = []
    for i, v in enumerate(profile):
        if i and v > 255 * LINE:  # 第 0 個沒有前一個像素可比
            groups[-1].append(i) if groups and i - groups[-1][-1] <= 3 else groups.append([i])
    return [sum(g) / len(g) for g in groups]


def snap(found: list[float], nominal: list[float], limit: float) -> list[float]:
    """把檔案裡的格線位置對到影像上找到的線。對不上時回傳檔案裡的位置。

    轉圖時列會被文字撐高，檔案裡的列高只是下限：第一條線對齊後，依序取之後的線。影像上少的（表格底部沒有線、
    或超出頁面）以檔案裡的大小接續，超出 limit 的不列出，所以回傳的可能比 nominal 短。
    """
    gaps = [b - a for a, b in zip(nominal, nominal[1:])]
    start = next((i for i, v in enumerate(found) if abs(v - nominal[0]) <= min(gaps) / 2), None)
    out = found[start:start + len(nominal)] if start is not None else []
    if len(out) < 2 or any(b - a < 0.8 * g for a, b, g in zip(out, out[1:], gaps)):  # 沒找到，或夾著不是格線的線
        return nominal
    for g in gaps[len(out) - 1:]:
        if out[-1] + g > limit + 1e-6:
            break
        out.append(out[-1] + g)
    return out


def keep_fills(seen: dict, cells: list[dict], head_rows: int) -> None:
    """seen 是從影像取樣的 {(列, 欄): 六碼色碼}；只把有意義的寫進儲存格的 fill [D134]。已經有 fill 的格不動。

    不算有意義的：表頭；沒有色彩的（白、灰）；與同一列大多數的格同色，而且還有別的列也是這個顏色（隔列變色、整張表同色）。
    整列同色、但只有這一列是這個顏色，視為被標示的一列。
    """
    same = lambda a, b: all(abs(int(a[i:i + 2], 16) - int(b[i:i + 2], 16)) <= 16 for i in (0, 2, 4))
    plain = lambda hex_: _hsv(hex_)[1] < PALE
    seen = {k: v for k, v in seen.items() if k[0] >= head_rows}
    row_color = {}
    for r in {r for r, _ in seen}:  # 每一列最多格用的顏色；平手時取沒有色彩的
        mine = [v for (rr, _), v in seen.items() if rr == r]
        row_color[r] = max(mine, key=lambda v: (sum(same(v, o) for o in mine), plain(v)))
    for d in cells:
        hex_ = seen.get((d["row"], d["col"]))
        if hex_ is None or "fill" in d or plain(hex_):
            continue
        base = row_color[d["row"]]
        if not same(hex_, base) or (len(row_color) >= 3 and sum(same(base, o) for o in row_color.values()) == 1):
            d["fill"] = color(hex_)
