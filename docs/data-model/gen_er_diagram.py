"""產生 docs/data-model/er-diagram.drawio 與第 11 節的 Mermaid；給第三個參數時另產生 docs/data-model/er-by-component.drawio（依 C4 元件分頁）。
三者出自同一份實體定義。

用法：python3 docs/data-model/gen_er_diagram.py docs/data-model/er-diagram.drawio <Mermaid 輸出檔> [docs/data-model/er-by-component.drawio]
"""
import html
import sys

OUT_DRAWIO, OUT_MD = sys.argv[1], sys.argv[2]
OUT_COMP = sys.argv[3] if len(sys.argv) > 3 else None

# 實體：id -> (標題, 存放位置, 狀態, 欄位 [(型別, 名稱, 鍵, 說明, 狀態[, D])])
# 狀態（全專案統一的三種標示）：0 已實作（實線）；C 已確認、尚未實作（綠色虛線）；P 提案、待需求方確認（橘色虛線）。
# 欄位的狀態為 0 時與所屬實體相同；不為 0 時以「＋」標出，表示該表上另外新增、狀態不同的欄位。
# 第六個值 D 表示「完整欄位」：只畫在 er-by-component.drawio 的擁有者頁，er-diagram.drawio 與 Mermaid 不畫。
P = "P"
C = "C"
D = "full"
E = {
 "DATA_PROJECT": ("data_projects", "control", False, [("text", "name", "PK", "", 0), ("text", "key", "UK", "sha1 前 12 碼", 0), ("boolean", "catalog_listed", "", "", 0)]),
 "ACCESS_PROJECT": ("access_projects", "control", False, [("text", "name", "PK", "", 0)]),
 "USER": ("users", "control", False, [("text", "name", "PK", "", 0)]),
 "MEMBER": ("members", "control", False, [("text", "access_project", "PK", "", 0), ("text", "principal", "PK", "人或 agent，不參照 users", 0)]),
 "GRANT": ("grants", "control", False, [("text", "access_project", "PK", "", 0), ("text", "artifact", "PK", "artifact 名稱，不檢查存在", 0)]),
 "AUDIT": ("audit", "control", False, [("bigint", "seq", "PK", "", 0), ("text", "principal", "", "", 0), ("text", "access_project", "", "呼叫方給的值", 0), ("text", "operation", "", "query 或 trace", 0), ("jsonb", "items", "", "item id 陣列", 0),
                                      ("timestamptz", "at", "", "", 0, D), ("text", "on_behalf_of", "", "被代表的使用者", 0, D), ("text", "status", "", "ok、no_grant、not_found", 0, D)]),
 "GATEWAY_LOG": ("gateway_log", "control", False, [("bigint", "seq", "PK", "", 0), ("text", "project", "", "資料管理或調取 project", 0), ("text", "model", "", "", 0), ("boolean", "cached", "", "", 0), ("timestamptz", "at", "", "", 0, D)]),
 "PROFILE": ("profiles", "control", False, [("text", "project", "PK", "資料管理 project", 0), ("int", "version", "PK", "", 0), ("jsonb", "overrides", "", "提案：服務的啟用也記在這裡", 0), ("text", "by", "", "", 0),
                                      ("jsonb", "base", "", "被覆蓋項目當時預設值的雜湊", 0, D), ("jsonb", "changed", "", "這次改了哪些路徑", 0, D), ("timestamptz", "at", "", "", 0, D)]),
 "ARTIFACT": ("artifacts", "control", False, [("text", "name", "PK", "", 0), ("text", "project", "", "資料管理 project", 0), ("text", "current", "", "目前的 version", 0), ("text", "format", "", "retrieval、rdb、files、graph（D165）", C), ("text", "composer", "", "D164", C)]),
 "ARTIFACT_VERSION": ("artifact_versions", "control", False, [("text", "name", "PK", "", 0), ("text", "version", "PK", "", 0), ("text", "collection", "", "提案改名 location（D167）", 0), ("text", "embed_model", "", "", 0), ("text", "snapshot", "", "A1 第 6 節、D165", C), ("jsonb", "composer", "", "plugin、plugin_version", C), ("jsonb", "cfg", "", "A1 第 6 節", C), ("timestamptz", "purged_at", "", "舊版清除（D167）", P), ("timestamptz", "at", "", "", 0, D)]),
 "SERVICE": ("services", "control", C, [("text", "name", "PK", "全平台唯一", 0), ("text", "url", "", "", 0), ("text", "project", "", "註冊它的資料管理 project", 0), ("text", "max_classification", "", "D177 取消（原 D158）", P), ("text", "build", "", "D161", P), ("text", "status", "", "健康狀態", 0), ("timestamptz", "up_since", "", "", 0),
                                      ("int", "timeout", "", "D161", P, D), ("jsonb", "manifest", "", "", 0, D), ("jsonb", "defaults", "", "", 0, D), ("text", "by", "", "", 0, D), ("timestamptz", "at", "", "", 0, D)]),
 "RECORD": ("records", "dp_<key>", False, [("text", "id", "PK", "", 0), ("int", "rev", "PK", "", 0), ("text", "plugin", "", "", 0), ("text", "unit", "", "處理單位", 0), ("boolean", "live", "", "現行輸出", 0), ("jsonb", "doc", "", "整筆 record", 0),
                                      ("bigint", "seq", "", "提交順序", 0, D), ("text", "stage", "", "", 0, D)]),
 "RUN": ("runs", "dp_<key>", False, [("text", "plugin", "PK", "", 0), ("text", "unit", "PK", "", 0), ("text", "input_fp", "", "輸入指紋", 0), ("text", "status", "", "ok、failed；提案加 unavailable（D161）", 0), ("jsonb", "checks", "", "", 0),
                                      ("text", "stage", "", "", 0, D), ("timestamptz", "at", "", "", 0, D), ("int", "（連不上次數）", "", "欄位名待定", P, D)]),
 "CALL_CACHE": ("call_cache", "dp_<key>", False, [("text", "key", "PK", "", 0), ("jsonb", "response", "", "", 0), ("timestamptz", "at", "", "清理時依它刪最舊的", 0, D)]),
 "SNAPSHOT": ("snapshots", "dp_<key>", C, [("text", "snapshot", "PK", "s_ 加雜湊", 0), ("text", "id", "PK", "", 0), ("int", "rev", "", "", 0)]),
 "BLOB": ("物件", "bucket dp-<key>", False, [("text", "name", "PK", "sources/id 或 assets/sha256", 0), ("text", "content_type", "", "物件屬性", 0, D)]),
 "PUBLISHED_ITEM": ("entity", "Milvus dp_<key>_<h>", False, [("varchar", "id", "PK", "chunk 的 record id", 0), ("varchar", "text", "", "", 0), ("json", "meta", "", "envelope 與 lineage", 0), ("array", "lineage_ids", "", "D163", C),
                                      ("sparse", "sparse", "", "BM25，由 text 算出", 0, D), ("float[]", "dense", "", "選填，有 embedding 時", 0, D)]),
 "ITEMS": ("items", "schema dp_<key>_<h>", C, [("text", "rid", "", "主鍵提案未寫", 0), ("text", "classification", "", "自填標籤（D177）", 0), ("text", "review", "", "", 0), ("text", "state", "", "", 0), ("jsonb", "lineage", "", "另有 locators、retained", 0), ("array", "lineage_ids", "", "", 0)]),
 "T_ROW": ("t_<表名> 的列", "schema dp_<key>_<h>", C, [("text", "rid", "", "", 0), ("any", "自訂欄位", "", "由 values 推得", 0)]),
 "NODES": ("nodes", "schema dp_<key>_<h>", C, [("text", "rid", "", "", 0), ("text", "key", "", "可重複", 0), ("text", "kind", "", "", 0), ("jsonb", "props", "", "", 0)]),
 "EDGES": ("edges", "schema dp_<key>_<h>", C, [("text", "rid", "", "", 0), ("text", "from", "", "節點的 key", 0), ("text", "to", "", "節點的 key", 0), ("text", "kind", "", "", 0), ("jsonb", "props", "", "", 0)]),
 "INDEX_ENTRY": ("index.json 的項目", "artifacts/<h>/", C, [("text", "path", "", "", 0), ("text", "rid", "", "", 0), ("text", "classification", "", "標籤（D177）；餘同 items", 0)]),
 "FILE_OBJECT": ("檔案物件", "artifacts/<h>/", C, [("text", "path", "", "text 或複製來的 asset", 0)]),
}

# 關係：(a, a 的基數, b, b 的基數, 說明, 是否提案)。基數為「對方一筆對應幾筆本方」：one ||、zo |o、zm 0..n、om 1..n
R = [
 ("R1", "DATA_PROJECT", "one", "RECORD", "zm", "schema dp_<key>", 0),
 ("R2", "DATA_PROJECT", "one", "RUN", "zm", "schema dp_<key>", 0),
 ("R3", "DATA_PROJECT", "one", "CALL_CACHE", "zm", "schema dp_<key>", 0),
 ("R4", "DATA_PROJECT", "one", "BLOB", "zm", "bucket dp-<key>", 0),
 ("R5", "DATA_PROJECT", "one", "PROFILE", "zm", "profiles.project", 0),
 ("R6", "DATA_PROJECT", "one", "ARTIFACT", "zm", "artifacts.project", 0),
 ("R7", "ARTIFACT", "one", "ARTIFACT_VERSION", "om", "name", 0),
 ("R8", "ARTIFACT", "zo", "ARTIFACT_VERSION", "one", "current", 0),
 ("R9", "ARTIFACT_VERSION", "one", "PUBLISHED_ITEM", "zm", "collection", 0),
 ("R10", "PUBLISHED_ITEM", "zm", "RECORD", "om", "id = chunk 的 id", 0),
 ("R11", "RECORD", "zm", "RECORD", "zm", "lineage.support、inputs", 0),
 ("R12", "RECORD", "zm", "BLOB", "zo", "payload.blob、asset", 0),
 ("R13", "RUN", "zo", "RECORD", "zm", "plugin、unit", 0),
 ("R14", "ACCESS_PROJECT", "one", "MEMBER", "zm", "members.access_project", 0),
 ("R15", "ACCESS_PROJECT", "one", "GRANT", "zm", "grants.access_project", 0),
 ("R16", "GRANT", "zm", "ARTIFACT", "zo", "artifact 名稱", 0),
 ("R17", "ACCESS_PROJECT", "zo", "AUDIT", "zm", "audit.access_project", 0),
 ("P1", "DATA_PROJECT", "one", "SERVICE", "zm", "services.project（註冊者）", C),
 ("P2", "PROFILE", "zm", "SERVICE", "zm", "overrides 的 enabled", P),
 ("P3", "SERVICE", "zo", "RUN", "zm", "runs.plugin = name", C),
 ("P4", "DATA_PROJECT", "one", "SNAPSHOT", "zm", "schema dp_<key>", C),
 ("P5", "SNAPSHOT", "zm", "RECORD", "one", "id、rev", C),
 ("P6", "ARTIFACT_VERSION", "zm", "SNAPSHOT", "zm", "snapshot", C),
 ("P7", "ARTIFACT_VERSION", "one", "ITEMS", "zm", "location = schema", C),
 ("P8", "ITEMS", "one", "T_ROW", "zo", "rid", C),
 ("P9", "ITEMS", "one", "NODES", "zo", "rid", C),
 ("P10", "ITEMS", "one", "EDGES", "zo", "rid", C),
 ("P11", "EDGES", "zm", "NODES", "om", "from = key", C),
 ("P12", "EDGES", "zm", "NODES", "om", "to = key", C),
 ("P13", "ITEMS", "zm", "RECORD", "om", "rid = record id", C),
 ("P14", "ARTIFACT_VERSION", "one", "INDEX_ENTRY", "zm", "location = 前綴", C),
 ("P15", "INDEX_ENTRY", "one", "FILE_OBJECT", "one", "path", C),
 ("P16", "INDEX_ENTRY", "zm", "RECORD", "om", "rid = record id", C),
]
RD = {r[0]: r for r in R}

# ---------- 樣式 ----------
BLUE, BLUE_D, ORANGE, ORANGE_D, GREY = "#23A2D9", "#0E7DAD", "#C2571A", "#8F3F12", "#828282"
GREEN, GREEN_D = "#2E7D32", "#1B5E20"
DASH = "dashed=1;dashPattern=6 3;"
# 狀態 -> (線與字的顏色, 深色字, 底色)
TONE = {C: (GREEN, GREEN_D, "#E3F1E4"), P: (ORANGE, ORANGE_D, "#FBE3D3")}
LABEL = {C: "已確認、未實作", P: "提案"}


def filled(st):  # 擁有的實體：已實作為藍底實線，其餘依狀態上色並畫虛線
    if not st:
        return f"fillColor={BLUE};strokeColor={BLUE_D};fontColor=#ffffff;"
    line, dark, fill = TONE[st]
    return f"fillColor={fill};strokeColor={line};fontColor={dark};{DASH}"
ARROW = {"one": "ERmandOne", "zo": "ERzeroToOne", "zm": "ERzeroToMany", "om": "ERoneToMany"}
W = 250
ROW = 17
HEAD = 40


def esc(s):
    return html.escape(s, quote=True)


cells = []


def vertex(cid, value, style, x, y, w, h, parent="1"):
    cells.append(f'<mxCell id="{cid}" value="{esc(value)}" style="{style}" vertex="1" parent="{parent}"><mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')


def rows_of(eid, full=False):
    return [r for r in E[eid][3] if full or len(r) == 5]


def height(eid, stub=False, full=False):
    return 46 if stub else HEAD + ROW * len(rows_of(eid, full)) + 8


def entity(page, eid, x, y, stub=False, names_only=False, w=W, full=False):
    title, store, prop, _ = E[eid]
    rows = rows_of(eid, full)
    cid = f"{page}-{eid}"
    if names_only:
        style = (f"rounded=1;arcSize=12;html=1;whiteSpace=wrap;fontSize=12;fontStyle=1;"
                 + filled(prop))
        label = f"{title}<br><span style=\"font-size:10px;font-weight:normal\">{esc(store)}</span>"
        vertex(cid, label, style, x, y, w, 46)
        return cid, (x, y, w, 46)
    h = height(eid, stub, full)
    head = filled(prop) if prop or not stub else "fillColor=#EDEBF0;fontColor=#404040;strokeColor=#8C8496;"
    label = f"{title}<br><span style=\"font-size:10px;font-weight:normal\">{esc(store)}{'（見他頁）' if stub else ''}</span>"
    vertex(cid, label, f"swimlane;html=1;whiteSpace=wrap;startSize={HEAD if not stub else 46};fontSize=12;fontStyle=1;swimlaneFillColor=#ffffff;rounded=0;collapsible=0;{head}", x, y, w, h)
    if not stub:
        lines = []
        for typ, name, key, note, rp, *_ in rows:
            k = f"<b>{key}</b>&nbsp;" if key else "&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"
            n = f" <span style=\"color:#707070\">{esc(note)}</span>" if note else ""
            line = f"{k}{esc(name)}{n}"
            if rp:
                line = f"<span style=\"color:{TONE[rp][0]}\">＋{esc(name)}{n.replace('#707070', TONE[rp][0])}</span>"
                line = ("&nbsp;" * 6) + line
            lines.append(line)
        vertex(f"{cid}-body", "<br>".join(lines), "text;html=1;whiteSpace=wrap;align=left;verticalAlign=top;spacingLeft=8;spacingTop=2;fontSize=11;fontColor=#202020;", 0, HEAD, w, h - HEAD, parent=cid)
    return cid, (x, y, w, h)


def edge(page, rid, ex=None, ey=None, nx=None, ny=None, pts=(), label=True, lx=None, ly=None):
    _, a, ac, b, bc, text, prop = RD[rid]
    color = TONE[prop][0] if prop else GREY
    st = (f"edgeStyle=orthogonalEdgeStyle;rounded=0;html=1;fontSize=11;fontColor={TONE[prop][1] if prop else '#404040'};labelBackgroundColor=#ffffff;"
          f"strokeColor={color};strokeWidth=1.3;startArrow={ARROW[ac]};endArrow={ARROW[bc]};startFill=0;endFill=0;startSize=12;endSize=12;")
    if prop:
        st += DASH
    for k, v in (("exitX", ex), ("exitY", ey), ("entryX", nx), ("entryY", ny)):
        if v is not None:
            st += f"{k}={v};"
    if ex is not None:
        st += "exitDx=0;exitDy=0;"
    if nx is not None:
        st += "entryDx=0;entryDy=0;"
    geo = '<mxGeometry relative="1" as="geometry">'
    if lx is not None:
        geo = f'<mxGeometry x="{lx}" y="{ly or 0}" relative="1" as="geometry"><mxPoint as="offset"/>'
        geo = f'<mxGeometry x="{lx}" relative="1" as="geometry"><mxPoint x="0" y="{ly or 0}" as="offset"/>'
    if pts:
        geo += '<Array as="points">' + "".join(f'<mxPoint x="{px}" y="{py}"/>' for px, py in pts) + "</Array>"
    geo += "</mxGeometry>"
    cells.append(f'<mxCell id="{page}-{rid}" value="{esc(esc(text)) if label else ""}" style="{st}" edge="1" parent="1" source="{page}-{a}" target="{page}-{b}">{geo}</mxCell>')


def group(cid, text, x, y, w, h, color=BLUE_D):
    vertex(cid, text, f"rounded=1;arcSize=2;html=1;whiteSpace=wrap;fillColor=none;dashed=1;verticalAlign=top;align=left;spacingLeft=10;spacingTop=4;fontSize=12;fontStyle=1;pointerEvents=0;strokeColor={color};fontColor={color};", x, y, w, h)


def title(cid, text, x, y, w=1400):
    vertex(cid, esc(text), "text;html=1;whiteSpace=wrap;align=left;verticalAlign=top;fontSize=16;fontStyle=1;fontColor=#0D5091;", x, y, w, 30)


def note(cid, text, x, y, w, h):
    vertex(cid, text, "rounded=0;html=1;whiteSpace=wrap;align=left;verticalAlign=top;spacingLeft=8;spacingTop=4;fontSize=11;fillColor=#ffffff;strokeColor=#999999;fontColor=#303030;", x, y, w, h)


def legend(page, x, y):
    vertex(f"{page}-lg", "<b>圖例</b>", "rounded=0;html=1;whiteSpace=wrap;align=left;verticalAlign=top;spacingLeft=8;spacingTop=4;fontSize=12;fillColor=#ffffff;strokeColor=#999999;", x, y, 330, 330)
    sw = [("已實作", filled(0)), ("已確認、未實作", filled(C)), ("提案、待確認", filled(P)), ("他頁的實體", "fillColor=#EDEBF0;strokeColor=#8C8496;fontColor=#404040;")]
    for i, (t, st) in enumerate(sw):
        vertex(f"{page}-lg{i + 1}", t, f"rounded=0;html=1;fontSize=11;fontStyle=1;{st}", x + 12 + (i % 2) * 155, y + 32 + (i // 2) * 30, 145, 24)
    vertex(f"{page}-lg5", f"<span style=\"color:{GREEN}\">＋欄位</span>／<span style=\"color:{ORANGE}\">＋欄位</span>：表上另外新增、狀態不同的欄位<br><b>PK</b> 主鍵　<b>UK</b> 唯一",
           "text;html=1;whiteSpace=wrap;align=left;verticalAlign=top;fontSize=11;", x + 12, y + 94, 310, 36)
    # 基數示意：四種線端
    for i, (k, t) in enumerate((("one", "恰一筆"), ("zo", "零或一筆"), ("zm", "零或多筆"), ("om", "一或多筆"))):
        yy = y + 146 + i * 22
        vertex(f"{page}-lgp{i}", "", "point;", x + 20, yy, 1, 1)
        vertex(f"{page}-lgq{i}", "", "point;", x + 90, yy, 1, 1)
        cells.append(f'<mxCell id="{page}-lge{i}" style="html=1;strokeColor={GREY};startArrow=none;endArrow={ARROW[k]};endFill=0;endSize=12;" edge="1" parent="1" source="{page}-lgp{i}" target="{page}-lgq{i}"><mxGeometry relative="1" as="geometry"/></mxCell>')
        vertex(f"{page}-lgt{i}", t, "text;html=1;align=left;verticalAlign=middle;fontSize=11;", x + 100, yy - 10, 120, 20)
    rel_legend(page, x, y + 238)
    vertex(f"{page}-lgn", "所有關係都只在程式中以名稱或 id 相連，資料庫沒有外鍵", "text;html=1;whiteSpace=wrap;align=left;verticalAlign=top;fontSize=11;fontColor=#B85450;", x + 12, y + 296, 316, 24)


def rel_legend(page, x, y):  # 兩種未實作的關係線，各佔 22 高
    for j, st in enumerate((C, P)):
        yy = y + 10 + j * 22
        vertex(f"{page}-lgs{j}", "", "point;", x + 20, yy, 1, 1)
        vertex(f"{page}-lgs{j}b", "", "point;", x + 90, yy, 1, 1)
        cells.append(f'<mxCell id="{page}-lgse{j}" style="html=1;strokeColor={TONE[st][0]};{DASH}endArrow=none;strokeWidth=1.3;" edge="1" parent="1" source="{page}-lgs{j}" target="{page}-lgs{j}b"><mxGeometry relative="1" as="geometry"/></mxCell>')
        vertex(f"{page}-lgst{j}", f"{LABEL[st]}的關係", "text;html=1;align=left;verticalAlign=middle;fontSize=11;", x + 100, yy - 10, 200, 20)


pages = []


def page(name, w, h):
    global cells
    pages.append((name, w, h, cells))
    cells = []


# ================= 1 總覽 =================
pg = "ov"
title(f"{pg}-t", "1 總覽：整個系統的資料（只列實體與關係；欄位見第 2–4 頁）", 20, 10)
cx = lambda c: 40 + 240 * c
ry = lambda r: 100 + 120 * r
group(f"{pg}-g1", "PostgreSQL schema control（全平台一個）", 20, 60, 1890, 350)
vertex(f"{pg}-g2", "PostgreSQL schema dp_&lt;key&gt;（每個資料管理 project 一個）", f"rounded=1;arcSize=2;html=1;whiteSpace=wrap;fillColor=none;dashed=1;verticalAlign=bottom;align=left;spacingLeft=10;spacingBottom=4;fontSize=12;fontStyle=1;pointerEvents=0;strokeColor={BLUE_D};fontColor={BLUE_D};", 1220, 440, 450, 345)
vertex(f"{pg}-g4", "每個 artifact version 一個位置（Milvus collection 已實作；PostgreSQL schema 與 MinIO 前綴已確認、未實作，D162）", f"rounded=1;arcSize=2;html=1;whiteSpace=wrap;fillColor=none;dashed=1;verticalAlign=bottom;align=left;spacingLeft=10;spacingBottom=4;fontSize=12;fontStyle=1;pointerEvents=0;strokeColor={GREEN};fontColor={GREEN};", 30, 560, 1170, 345)
pos = {
 "USER": (0, 0), "MEMBER": (1, 0), "PROFILE": (5, 0),
 "GATEWAY_LOG": (0, 1), "ACCESS_PROJECT": (1, 1), "GRANT": (2, 1), "ARTIFACT": (3, 1), "DATA_PROJECT": (5, 1), "SERVICE": (7, 1),
 "AUDIT": (1, 2), "ARTIFACT_VERSION": (3, 2),
 "BLOB": (4, 3), "CALL_CACHE": (6, 3),
 "PUBLISHED_ITEM": (0, 4), "ITEMS": (3, 4), "RECORD": (5, 4), "RUN": (6, 4),
 "INDEX_ENTRY": (0, 5), "SNAPSHOT": (6, 5),
 "FILE_OBJECT": (0, 6), "T_ROW": (2, 6), "NODES": (3, 6), "EDGES": (4, 6),
}
for eid, (c, r) in pos.items():
    entity(pg, eid, cx(c), ry(r), names_only=True, w=170)
ov_edges = [
 ("R14", dict(ex=0.5, ey=0, nx=0.5, ny=1)), ("R17", dict(ex=0.5, ey=1, nx=0.5, ny=0)),
 ("R15", dict(ex=1, ey=0.5, nx=0, ny=0.5)), ("R16", dict(ex=1, ey=0.5, nx=0, ny=0.5)),
 ("R6", dict(ex=0, ey=0.5, nx=1, ny=0.5)), ("R7", dict(ex=0.3, ey=1, nx=0.3, ny=0)), ("R8", dict(ex=0.7, ey=1, nx=0.7, ny=0)),
 ("R5", dict(ex=0.5, ey=0, nx=0.5, ny=1)), ("P1", dict(ex=1, ey=0.5, nx=0, ny=0.5)),
 ("P2", dict(ex=1, ey=0.5, nx=0.5, ny=0, pts=[(1805, 123)])),
 ("P3", dict(ex=0.5, ey=1, nx=1, ny=0.5, pts=[(1805, 603)])),
 ("R1", dict(ex=0.5, ey=1, nx=0.5, ny=0)),
 ("R3", dict(ex=0.9, ey=1, nx=0.5, ny=0, pts=[(1393, 423), (1565, 423)])),
 ("R4", dict(ex=0.1, ey=1, nx=0.5, ny=0, pts=[(1257, 423), (1085, 423)])),
 ("R2", dict(ex=0.7, ey=1, nx=0.5, ny=0, pts=[(1359, 543), (1565, 543)])),
 ("R12", dict(ex=0, ey=0.2, nx=0.5, ny=1, pts=[(1085, 589)])),
 ("P13", dict(ex=1, ey=0.5, nx=0, ny=0.5)),
 ("R13", dict(ex=0, ey=0.5, nx=1, ny=0.5)),
 ("R11", dict(ex=0.75, ey=0, nx=0.95, ny=0, pts=[(1367, 558), (1401, 558)])),
 ("R10", dict(ex=0.8, ey=0, nx=0.2, ny=0, pts=[(176, 543), (1274, 543)])),
 ("P16", dict(ex=1, ey=0.5, nx=0.3, ny=1, pts=[(1291, 723)])),
 ("P5", dict(ex=0, ey=0.3, nx=0.8, ny=1, pts=[(1376, 714)])),
 ("P4", dict(ex=1, ey=0.85, nx=1, ny=0.5, pts=[(1685, 259), (1685, 723)])),
 ("P6", dict(ex=1, ey=0.7, nx=0, ny=0.8, pts=[(1455, 372), (1455, 737)])),
 ("P7", dict(ex=0.5, ey=1, nx=0.5, ny=0)),
 ("R9", dict(ex=0.1, ey=1, nx=0.5, ny=0, pts=[(777, 423), (125, 423)])),
 ("P14", dict(ex=0.2, ey=1, nx=0, ny=0.5, pts=[(794, 433), (20, 433), (20, 723)])),
 ("P8", dict(ex=0.2, ey=1, nx=0.5, ny=0, pts=[(794, 783), (605, 783)])),
 ("P9", dict(ex=0.5, ey=1, nx=0.5, ny=0)),
 ("P10", dict(ex=0.8, ey=1, nx=0.5, ny=0, pts=[(896, 783), (1085, 783)])),
 ("P11", dict(ex=0, ey=0.3, nx=1, ny=0.3)), ("P12", dict(ex=0, ey=0.7, nx=1, ny=0.7)),
 ("P15", dict(ex=0.5, ey=1, nx=0.5, ny=0)),
]
assert sorted(r for r, _ in ov_edges) == sorted(r[0] for r in R)
for rid, kw in ov_edges:
    edge(pg, rid, label=False, **kw)
note(f"{pg}-n1", "users 沒有被其他表參照（members、audit 的 principal 都是自由文字）。<br>gateway_log.project 可以是資料管理 project 或調取 project 的名稱，所以不畫成關係。",
     30, 930, 600, 52)
note(f"{pg}-n2", "&lt;key&gt; = 資料管理 project 名稱的 sha1 前 12 碼；&lt;h&gt; = sha1(artifact 名稱@version) 前 10 碼。<br>每個實體方塊的第二行是它的存放位置。",
     650, 930, 600, 52)
legend(pg, 1570, 800)
page("1 總覽", 1930, 1150)


# ================= 2 資料管理 project 內 =================
pg = "dp"
title(f"{pg}-t", "2 資料管理 project 內的資料（schema dp_<key> 與 bucket dp-<key>）", 20, 10)
vertex(f"{pg}-g1", "PostgreSQL schema dp_&lt;key&gt;（每個資料管理 project 一個）", f"rounded=1;arcSize=2;html=1;whiteSpace=wrap;fillColor=none;dashed=1;verticalAlign=bottom;align=left;spacingLeft=10;spacingBottom=4;fontSize=12;fontStyle=1;pointerEvents=0;strokeColor={BLUE_D};fontColor={BLUE_D};", 330, 220, 1150, 420)
vertex(f"{pg}-g2", "MinIO bucket dp-&lt;key&gt;", f"rounded=1;arcSize=2;html=1;whiteSpace=wrap;fillColor=none;dashed=1;verticalAlign=bottom;align=right;spacingRight=10;spacingBottom=4;fontSize=12;fontStyle=1;pointerEvents=0;strokeColor={BLUE_D};fontColor={BLUE_D};", 720, 700, 400, 130)
entity(pg, "SERVICE", 360, 70, stub=True)
entity(pg, "DATA_PROJECT", 40, 380)
entity(pg, "RUN", 360, 270)
entity(pg, "RECORD", 740, 290)
entity(pg, "CALL_CACHE", 360, 520)
entity(pg, "SNAPSHOT", 1200, 290)
entity(pg, "BLOB", 740, 730)
edge(pg, "P3", ex=0.5, ey=1, nx=0.5, ny=0)
edge(pg, "R2", ex=0.5, ey=0, nx=0, ny=0.5, pts=[(165, 336)])
edge(pg, "R1", ex=1, ey=0.45, nx=0, ny=0.9)
edge(pg, "R3", ex=0.5, ey=1, nx=0, ny=0.5, pts=[(165, 561)])
edge(pg, "R4", ex=0.3, ey=1, nx=0.5, ny=1, pts=[(115, 850), (865, 850)], lx=-0.2)
edge(pg, "P4", ex=0.1, ey=1, nx=0.5, ny=1, pts=[(65, 890), (1325, 890)], lx=0.3)
edge(pg, "R13", ex=1, ey=0.3, nx=0, ny=0.13)
edge(pg, "R12", ex=0.5, ey=1, nx=0.5, ny=0)
edge(pg, "R11", ex=0.25, ey=0, nx=0.75, ny=0, pts=[(802, 250), (927, 250)])
edge(pg, "P5", ex=0, ey=0.4, nx=1, ny=0.26)
note(f"{pg}-n1", "records 保留每個 id 的全部 rev，主鍵 (id, rev)。只以 id 相連的關係（第 4 頁的 entity.id、items.rid、index.json 的 rid）對到該 id 的每個 rev，所以 records 那端是一或多筆。<br>"
     "runs 一列代表一個（plugin, 處理單位）最近一次執行；上傳也寫一列（plugin core.acquire.upload）。"
     "關閉選用 plugin（storage.retire）時刪掉 runs 的列、輸出留在 records 但不再現行，所以 record 對 run 是零或一筆。<br>"
     "一筆 record 的 payload 最多指一個 blob（來源的 blob 或 asset）；asset 依內容命名，可被多筆 record 共用。",
     1530, 410, 330, 190)
note(f"{pg}-n2", "<b>提案（host-plugin-services，D161）</b>：runs.status 加 unavailable，並累計以同一輸入指紋連不上的次數（欄位名提案未寫）；"
     "服務型 plugin 的 producer.plugin_version 記為 &lt;version&gt;+&lt;build&gt;（在 records.doc 內，不是新欄位）。<br>"
     "<b>提案（define-artifact-formats，D167）</b>：snapshots 主鍵 (snapshot, id)。快照本身（一次發佈出自同一快照）已確認（D165）。", 1530, 625, 330, 110)
legend(pg, 1530, 60)
page("2 資料管理 project", 1880, 940)

# ================= 3 Control plane =================
pg = "cp"
title(f"{pg}-t", "3 Control plane（schema control，全平台一個）", 20, 10)
entity(pg, "USER", 40, 70)
entity(pg, "GATEWAY_LOG", 40, 330)
entity(pg, "MEMBER", 360, 70)
entity(pg, "ACCESS_PROJECT", 360, 330)
entity(pg, "AUDIT", 360, 520)
entity(pg, "GRANT", 760, 330)
entity(pg, "ARTIFACT", 1160, 300)
entity(pg, "ARTIFACT_VERSION", 1160, 560)
entity(pg, "PROFILE", 1560, 70)
entity(pg, "DATA_PROJECT", 1560, 320)
entity(pg, "SERVICE", 1560, 520)
edge(pg, "R14", ex=0.5, ey=0, nx=0.5, ny=1)
edge(pg, "R17", ex=0.5, ey=1, nx=0.5, ny=0)
edge(pg, "R15", ex=1, ey=0.5, nx=0, ny=0.4)
edge(pg, "R16", ex=1, ey=0.6, nx=0, ny=0.59)
edge(pg, "R6", ex=0, ey=0.5, nx=1, ny=0.52)
edge(pg, "R7", ex=0.3, ey=1, nx=0.3, ny=0)
edge(pg, "R8", ex=0.75, ey=1, nx=0.75, ny=0)
edge(pg, "R5", ex=0.5, ey=0, nx=0.5, ny=1)
edge(pg, "P1", ex=0.5, ey=1, nx=0.5, ny=0)
edge(pg, "P2", ex=1, ey=0.5, nx=1, ny=0.3, pts=[(1870, 128), (1870, 570)])
note(f"{pg}-n1", "users 只由 create_user 寫入，沒有被任何表參照：members.principal、audit.principal、profiles.by 都是自由文字。",
     40, 140, 250, 76)
note(f"{pg}-n2", "gateway_log.project 是呼叫方的 project 名稱，可能是資料管理 project，也可能是調取 project（agent 查詢時），所以不畫成關係。不記送出的內容。",
     40, 440, 250, 92)
note(f"{pg}-n3", "grants.artifact 寫入時不檢查 artifact 是否存在；audit.access_project 是呼叫方給的值，不一定是存在的調取 project。",
     760, 470, 300, 76)
note(f"{pg}-n4", "<b>已確認、未實作（D156）</b>：服務註冊表。<b>提案（D158、D161）</b>：服務在其他 project 的啟用不另立表，寫在該 project 的 profiles.overrides：{&lt;name&gt;: {enabled: true}}；"
     "健康狀態記在 services.status（up、down、changed）與 up_since。services 另有 timeout、manifest、defaults、by、at。",
     1560, 760, 330, 110)
note(f"{pg}-n5", "<b>提案（define-artifact-formats，D167）</b>：artifact_versions.collection 改名 location，存 Milvus collection、PostgreSQL schema 或 MinIO 前綴。",
     1160, 790, 330, 64)
legend(pg, 40, 660)
page("3 Control plane", 1960, 1010)

# ================= 4 Artifact 的四種格式 =================
pg = "af"
title(f"{pg}-t", "4 Artifact 的四種格式（每個 artifact version 一個位置）", 20, 10)
entity(pg, "RECORD", 30, 70, stub=True)
entity(pg, "ARTIFACT_VERSION", 620, 60)
entity(pg, "SNAPSHOT", 1060, 70, stub=True)
gb = lambda cid, t, x, y, w, h, col: vertex(cid, t, f"rounded=1;arcSize=2;html=1;whiteSpace=wrap;fillColor=none;dashed=1;verticalAlign=bottom;align=left;spacingLeft=10;spacingBottom=4;fontSize=12;fontStyle=1;pointerEvents=0;strokeColor={col};fontColor={col};", x, y, w, h)
gb(f"{pg}-g1", "retrieval：Milvus collection<br>dp_&lt;key&gt;_&lt;h&gt;（已實作）", 15, 300, 280, 230, BLUE_D)
gb(f"{pg}-g2", "rdb、graph：PostgreSQL schema dp_&lt;key&gt;_&lt;h&gt;（已確認、未實作，D162）", 330, 300, 910, 480, GREEN)
gb(f"{pg}-g3", "files：bucket dp-&lt;key&gt; 的<br>artifacts/&lt;h&gt;/（已確認、未實作）", 1270, 300, 300, 410, GREEN)
entity(pg, "PUBLISHED_ITEM", 30, 350)
entity(pg, "ITEMS", 620, 350)
entity(pg, "T_ROW", 350, 600)
entity(pg, "NODES", 620, 600)
entity(pg, "EDGES", 960, 600)
entity(pg, "INDEX_ENTRY", 1295, 350)
entity(pg, "FILE_OBJECT", 1295, 580)
edge(pg, "R9", ex=0.2, ey=1, nx=0.5, ny=0, pts=[(670, 270), (155, 270)])
edge(pg, "P7", ex=0.5, ey=1, nx=0.5, ny=0)
edge(pg, "P14", ex=0.8, ey=1, nx=0.5, ny=0, pts=[(820, 270), (1420, 270)])
edge(pg, "P6", ex=1, ey=0.2, nx=0, ny=0.5)
edge(pg, "R10", ex=0.5, ey=0, nx=0.5, ny=1)
edge(pg, "P13", ex=0, ey=0.5, nx=1, ny=0.5, pts=[(310, 425), (310, 93)], lx=0.8)
edge(pg, "P16", ex=1, ey=0.5, nx=0.5, ny=0, pts=[(1600, 399), (1600, 50), (155, 50)])
edge(pg, "P8", ex=0.2, ey=1, nx=0.5, ny=0, pts=[(670, 560), (475, 560)])
edge(pg, "P9", ex=0.5, ey=1, nx=0.5, ny=0)
edge(pg, "P10", ex=0.8, ey=1, nx=0.5, ny=0, pts=[(820, 560), (1085, 560)])
edge(pg, "P11", ex=0, ey=0.35, nx=1, ny=0.4)
edge(pg, "P12", ex=0, ey=0.7, nx=1, ny=0.8)
edge(pg, "P15", ex=0.5, ey=1, nx=0.5, ny=0)
note(f"{pg}-n1", "<b>必備欄位</b>（每筆都有，平台填寫）：rid、classification、review、state、locators、lineage、lineage_ids、retained（選填）。"
     "classification 依 D177 只是資料負責人自填的標籤，平台不解讀（待確認）。"
     "位置：retrieval 在 entity 上（meta 加 lineage_ids 欄位）、rdb 與 graph 在 items、files 在 index.json。<br>"
     "lineage_ids = rid、沿 support 追到的全部上游 record id、全部來源版本 id；撤回時以「與已撤回 id 有交集」排除。",
     20, 800, 760, 70)
note(f"{pg}-n2", "內容來自 Compose 的 record type：core/chunk@0 → retrieval；core/row@0（table、values）→ t_&lt;table&gt;；"
     "core/graph.node@0、core/graph.edge@0 → nodes、edges；core/file@0（path、media_type、text 或 asset）→ 檔案物件。<br>"
     "一個 rdb 或 graph 版本的 schema 只放一種格式，items 每列恰對應一張資料表的一列。同一個 key 可有多筆節點，邊連到每一筆。",
     800, 800, 790, 70)
note(f"{pg}-n3", "四種格式與落點已確認（D162–D166）；表的切法、命名、快照比對與舊版清除是設計者的提案（D167）。提案沒有寫 items 的主鍵、index.json 的確切結構與複製後 asset 的物件名稱。", 1270, 720, 300, 72)
legend(pg, 1640, 60)
page("4 Artifact 格式", 1990, 900)

# ---------- 輸出 drawio ----------
with open(OUT_DRAWIO, "w") as f:
    f.write('<mxfile host="drawio" version="24.0.0">\n')
    for name, w, h, cs in pages:
        f.write(f'<diagram id="{esc(name)}" name="{esc(name)}"><mxGraphModel dx="{w}" dy="{h}" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="{w}" pageHeight="{h}" math="0" shadow="0"><root><mxCell id="0"/><mxCell id="1" parent="0"/>\n')
        f.write("\n".join(cs))
        f.write("\n</root></mxGraphModel></diagram>\n")
    f.write("</mxfile>\n")

# ---------- 輸出 Mermaid ----------
ML = {"one": "||", "zo": "|o", "zm": "}o", "om": "}|"}
MR = {"one": "||", "zo": "o|", "zm": "o{", "om": "|{"}


def mermaid(ents, rels, attrs=True, stubs=()):
    out = ["```mermaid", "erDiagram"]
    for rid in rels:
        _, a, ac, b, bc, text, prop = RD[rid]
        out.append(f'    {a} {ML[ac]}{".." if prop else "--"}{MR[bc]} {b} : "{text}"')
    for eid in ents:
        t, store, prop, _ = E[eid]
        rows = rows_of(eid)
        lab = f"{store}.{t}" if not store.startswith(("bucket", "Milvus", "artifacts")) else f"{store} {t}"
        lab += f"（{LABEL[prop]}）" if prop else ""
        if not attrs or eid in stubs:
            out.append(f'    {eid}["{lab}"]')
            continue
        out.append(f'    {eid}["{lab}"] {{')
        for typ, name, key, nt, rp in rows:
            name = "custom_columns" if name == "自訂欄位" else name
            c = (f"{LABEL[rp]}：" if rp and not nt.startswith("提案") else "") + nt
            out.append(f'        {typ} {name}{" " + key if key else ""}{f" " + chr(34) + c + chr(34) if c else ""}')
        out.append("    }")
    out.append("```")
    return "\n".join(out)


all_rel = [r[0] for r in R]
md = []
md.append("#### 11.1 總覽\n\n" + mermaid(list(E), all_rel, attrs=False))
md.append("#### 11.2 資料管理 project 內\n\n" + mermaid(["DATA_PROJECT", "RECORD", "RUN", "CALL_CACHE", "SNAPSHOT", "BLOB", "SERVICE"],
                                                    ["R1", "R2", "R3", "R4", "R11", "R12", "R13", "P3", "P4", "P5"], stubs=("SERVICE",)))
md.append("#### 11.3 Control plane\n\n" + mermaid(["USER", "GATEWAY_LOG", "ACCESS_PROJECT", "MEMBER", "GRANT", "AUDIT", "DATA_PROJECT", "PROFILE", "ARTIFACT", "ARTIFACT_VERSION", "SERVICE"],
                                                ["R5", "R6", "R7", "R8", "R14", "R15", "R16", "R17", "P1", "P2"]))
md.append("#### 11.4 Artifact 的四種格式\n\n" + mermaid(["ARTIFACT_VERSION", "PUBLISHED_ITEM", "ITEMS", "T_ROW", "NODES", "EDGES", "INDEX_ENTRY", "FILE_OBJECT", "RECORD", "SNAPSHOT"],
                                                 ["R9", "R10", "P6", "P7", "P8", "P9", "P10", "P11", "P12", "P13", "P14", "P15", "P16"], stubs=("RECORD", "SNAPSHOT")))
with open(OUT_MD, "w") as f:
    f.write(("\n\n".join(md) + "\n").replace("<", "#lt;").replace(">", "#gt;"))
print("pages", [(p[0], sum(1 for c in p[3] if 'edge="1"' in c)) for p in pages])

# =====================================================================================
# 依 C4 元件分頁：docs/data-model/er-by-component.drawio。實體沿用上面的 E 與 R，另加這個檔才有的實體與關係。
# 擁有＝負責寫入（程式中執行寫入的元件），畫完整欄位；參照＝只讀或經他人寫入，只畫鍵與「它對這個實體做什麼」。
# =====================================================================================
if OUT_COMP:
    E.update({
     # 取用紀錄（D174、D175 (1)–(5) 已確認；欄位見 openspec/changes/record-access-usage/design.md 第 2 節）
     "ACCESS_LOG": ("records", "PostgreSQL schema access_log", C, [
         ("bigserial", "seq", "PK", "", 0), ("timestamptz", "at", "", "呼叫時間", 0), ("text", "principal", "", "人或 agent", 0),
         ("text", "access_project", "", "調取 project", 0), ("text", "on_behalf_of", "", "被代表的人，可為 null", 0),
         ("text", "operation", "", "query（日後 query.<op>）、discover、trace", 0), ("jsonb", "artifacts", "", "請求的參照，原樣", 0),
         ("jsonb", "resolved", "", "解析到的 name、version、format", 0), ("jsonb", "request", "", "請求本身，含查詢文字與條件值", 0),
         ("text", "status", "", "ok、no_grant、not_found…", 0), ("jsonb", "items", "", "回傳項目的 item_id，不記內容", 0),
         ("int", "item_count", "", "", 0), ("int", "bytes", "", "回應大小", 0), ("int", "duration_ms", "", "", 0),
         ("jsonb", "classifications", "", "等級分布：D177 取消", 0)]),
     "DG_ASSET": ("asset", "Dagster 自管", P, [("list", "asset key", "", "[<階段>, <plugin 名稱的 . 換成 _>]", 0)]),
     "DG_PARTITION": ("分割（動態，全部 asset 共用）", "Dagster 自管", P, [("text", "分割鍵", "", "<project>/<處理單位>", 0)]),
     "DG_RUN": ("執行（run）", "Dagster 自管", P, [
         ("text", "run key", "", "<asset>:<分割鍵>:<輸入指紋>；服務型另加 up_since", 0), ("list", "asset_selection", "", "一個 asset", 0),
         ("text", "partition_key", "", "", 0), ("json", "metadata", "", "plugin、階段、處理單位、狀態、筆數", 0)]),
    })
    R += [
     ("X1", "ACCESS_LOG", "zm", "PUBLISHED_ITEM", "zm", "items 的 item_id", C),
     ("D1", "DG_ASSET", "one", "DG_RUN", "zm", "asset_selection", P),
     ("D2", "DG_PARTITION", "one", "DG_RUN", "zm", "partition_key", P),
     ("D3", "DATA_PROJECT", "one", "DG_PARTITION", "zm", "分割鍵的 <project>", P),
     ("D4", "DG_RUN", "zm", "RUN", "zo", "run_unit 提交", P),
     ("D5", "SERVICE", "zo", "DG_RUN", "zm", "up_since 併入 run key", P),
    ]
    RD.update({r[0]: r for r in R})
    pages, cells = [], []
    REF_FILL = "#F4F4F4"

    def own(page, eid, x, y, w=W):
        return entity(page, eid, x, y, w=w, full=True)

    def ref(page, eid, x, y, tag, w=W):
        title, store, prop, rows = E[eid]
        keys = [f"<b>{r[2]}</b>&nbsp;{esc(r[1])}" for r in rows if r[2]] or [f"<span style=\"color:#707070\">鍵未定：</span>{esc(rows[0][1])}"]
        lines = keys + [f"<i style=\"color:#555555\">{esc(tag)}</i>"]
        h = HEAD + ROW * len(lines) + 8
        line = (f"strokeColor={TONE[prop][0]};fontColor={TONE[prop][1]};{DASH}" if prop else f"strokeColor={BLUE_D};fontColor=#404040;")
        vertex(f"{page}-{eid}", f"{esc(title)}<br><span style=\"font-size:10px;font-weight:normal\">{esc(store)}</span>",
               f"swimlane;html=1;whiteSpace=wrap;startSize={HEAD};fontSize=12;fontStyle=1;swimlaneFillColor=#ffffff;rounded=0;collapsible=0;fillColor={REF_FILL};{line}",
               x, y, w, h)
        vertex(f"{page}-{eid}-body", "<br>".join(lines), "text;html=1;whiteSpace=wrap;align=left;verticalAlign=top;spacingLeft=8;spacingTop=2;fontSize=11;fontColor=#202020;",
               0, HEAD, w, h - HEAD, parent=f"{page}-{eid}")

    def box(cid, text, x, y, w, h, color):  # 儲存的分組框，標題在左下
        vertex(cid, text, f"rounded=1;arcSize=2;html=1;whiteSpace=wrap;fillColor=none;dashed=1;verticalAlign=bottom;align=left;spacingLeft=10;spacingBottom=4;fontSize=12;fontStyle=1;pointerEvents=0;strokeColor={color};fontColor={color};", x, y, w, h)

    def legend_c(page, x, y):
        vertex(f"{page}-lg", "<b>圖例</b>", "rounded=0;html=1;whiteSpace=wrap;align=left;verticalAlign=top;spacingLeft=8;spacingTop=4;fontSize=12;fillColor=#ffffff;strokeColor=#999999;", x, y, 340, 390)
        sw = [("擁有・已實作", filled(0)), ("參照・已實作", f"fillColor={REF_FILL};strokeColor={BLUE_D};fontColor=#404040;"),
              ("擁有・已確認、未實作", filled(C)), ("參照・已確認、未實作", f"fillColor={REF_FILL};strokeColor={GREEN};fontColor={GREEN_D};{DASH}"),
              ("擁有・提案", filled(P)), ("參照・提案", f"fillColor={REF_FILL};strokeColor={ORANGE};fontColor={ORANGE_D};{DASH}")]
        for i, (t, st) in enumerate(sw):
            vertex(f"{page}-lgb{i}", t, f"rounded=0;html=1;fontSize=11;fontStyle=1;{st}", x + 12 + (i % 2) * 160, y + 32 + (i // 2) * 30, 150, 24)
        vertex(f"{page}-lg4", "擁有＝這個元件負責寫入，列出全部欄位。<br>參照＝別人擁有，只列鍵與這個元件對它做什麼。<br>"
               f"<span style=\"color:{GREEN}\">＋欄位</span>／<span style=\"color:{ORANGE}\">＋欄位</span>：表上另外新增、狀態不同的欄位　<b>PK</b> 主鍵　<b>UK</b> 唯一",
               "text;html=1;whiteSpace=wrap;align=left;verticalAlign=top;fontSize=11;", x + 12, y + 124, 320, 52)
        for i, (k, t) in enumerate((("one", "恰一筆"), ("zo", "零或一筆"), ("zm", "零或多筆"), ("om", "一或多筆"))):
            yy = y + 196 + i * 22
            vertex(f"{page}-lgp{i}", "", "point;", x + 20, yy, 1, 1)
            vertex(f"{page}-lgq{i}", "", "point;", x + 90, yy, 1, 1)
            cells.append(f'<mxCell id="{page}-lge{i}" style="html=1;strokeColor={GREY};startArrow=none;endArrow={ARROW[k]};endFill=0;endSize=12;" edge="1" parent="1" source="{page}-lgp{i}" target="{page}-lgq{i}"><mxGeometry relative="1" as="geometry"/></mxCell>')
            vertex(f"{page}-lgt{i}", t, "text;html=1;align=left;verticalAlign=middle;fontSize=11;", x + 100, yy - 10, 120, 20)
        rel_legend(page, x, y + 284)
        vertex(f"{page}-lgn", "關係都只在程式中以名稱或 id 相連，資料庫沒有外鍵。兩端都是參照的關係不畫，見擁有者那一頁",
               "text;html=1;whiteSpace=wrap;align=left;verticalAlign=top;fontSize=11;fontColor=#B85450;", x + 12, y + 342, 320, 40)

    def head(page, text, sub):
        title(f"{page}-t", text, 20, 10)
        vertex(f"{page}-t2", esc(sub), "text;html=1;whiteSpace=wrap;align=left;verticalAlign=top;fontSize=12;fontColor=#505050;", 20, 38, 1500, 22)

    # ---------- 1 對照表 ----------
    pg = "c1"
    head(pg, "1 對照：C4 元件 → 擁有的實體 → 儲存", "依 docs/architecture/architecture.drawio 第 2、4、6 頁。擁有＝程式中負責寫入；「—」為沒有自己的持久資料。")
    MAP = [
     ("第 2 頁容器", "Control plane", "users、data_projects、access_projects、members、grants", "PostgreSQL schema control", "讀 artifacts（grants.artifact 只存名稱）。audit 表在 control 但程式中只有 Access layer 寫（見下一列）；D174 後留給 control plane 自己的管理操作（未實作）", "2"),
     ("", "Model gateway", "gateway_log", "PostgreSQL schema control", "寫 call_cache（經儲存介面，schema dp_&lt;key&gt;）；讀 data_projects", "3"),
     ("", "Access layer", "audit（呼叫 control.audit 函式寫入；D174 後不再寫）", "PostgreSQL schema control", "讀 members、grants、data_projects、artifacts、artifact_versions、Milvus entity。已確認、未實作：寫取用紀錄（D174）、讀撤回狀態與四種格式（D162–D166）", "4"),
     ("", "取用紀錄（access_log，已確認、未實作）", "access_log.records（由 Access layer 直接寫入，不是獨立行程）", "PostgreSQL schema access_log（D175 (2)）", "誰能讀、保留多久待定（D175 (6)）", "5"),
     ("", "Dagster（D112–D115 已確認；asset 粒度為提案 D159）", "asset、分割、執行（Dagster 自管，不展開）", "Dagster 自己的資料庫（種類提案未寫）", "讀 data_projects、runs（經 pending_runs）、services", "6"),
     ("", "Pipeline 服務", "見第 4 頁各元件（下列）", "", "", "7–14"),
     ("第 4 頁 Pipeline 服務", "上傳入口", "—", "—", "經儲存介面寫 records（core/source）、runs、物件 sources/", "7"),
     ("", "Stage runtime", "—", "—", "經儲存介面讀寫 records、runs；讀 profiles", "8"),
     ("", "Handle 服務", "—", "—", "經儲存介面讀 sources/、讀寫 assets/", "9"),
     ("", "發佈", "artifacts、artifact_versions、Milvus entity；已確認、未實作：snapshots、items、t_&lt;表名&gt;、nodes、edges、index.json 的項目、檔案物件",
      "control；Milvus collection dp_&lt;key&gt;_&lt;h&gt;；已確認、未實作：dp_&lt;key&gt;.snapshots、schema dp_&lt;key&gt;_&lt;h&gt;、MinIO artifacts/&lt;h&gt;/", "讀 records、data_projects", "10"),
     ("", "儲存介面", "records、runs、call_cache、物件（sources/、assets/）", "PostgreSQL schema dp_&lt;key&gt;；MinIO bucket dp-&lt;key&gt;", "讀 data_projects（key）", "11"),
     ("", "服務註冊與健康檢查（已確認 D156、未實作）", "services", "PostgreSQL schema control", "讀 data_projects、profiles", "12"),
     ("", "服務代理（已確認 D156、未實作）", "—", "—", "寫 services.status（down）；讀 profiles、records、物件；runs 的 unavailable", "13"),
     ("", "（圖上未列）Project 的設定", "profiles", "PostgreSQL schema control", "經儲存介面改 records.live、刪 runs（關閉選用 plugin）", "14"),
     ("", "契約與不變量", "—（只計算 id、指紋、classification、lineage，存進 records.doc）", "—", "", "無"),
     ("", "審核疊加層", "—（未實作；審核紀錄屬 review-before-publish 提案，不在本檔）", "—", "", "無"),
     ("", "撤回傳播", "—（未實作；D163 已確認：已發佈的 artifact 改由 access layer 查詢時過濾）", "—", "", "無"),
     ("", "內建 plugin", "—（只經 ctx；輸出由框架提交）", "—", "見第 15 頁", "無"),
     ("第 6 頁 Extract", "11 個 extract plugin", "—（輸出是 records 的列與 assets/ 的物件）", "—", "Record 與 asset、Gateway 的快取、Project 的設定", "15"),
    ]
    STORES = [
     ("控制資料庫", "control 的 users、data_projects、access_projects、members、grants、audit、gateway_log、profiles、artifacts、artifact_versions；已確認、未實作 services"),
     ("Gateway 紀錄", "control.gateway_log（一張表，不依 project 分開）；快取在各 project 的 dp_&lt;key&gt;.call_cache"),
     ("來源副本（MinIO）", "bucket dp-&lt;key&gt; 的 sources/&lt;來源版本 id&gt;"),
     ("衍生資料（PostgreSQL）", "dp_&lt;key&gt; 的 records、runs、call_cache；已確認、未實作 snapshots。asset（bucket 的 assets/）在 C4 圖上沒有自己的方塊"),
     ("檢索索引（Milvus）", "collection dp_&lt;key&gt;_&lt;h&gt; 的 entity"),
     ("RDB、Graph（PostgreSQL，已確認、未實作）", "schema dp_&lt;key&gt;_&lt;h&gt; 的 items、t_&lt;表名&gt;、nodes、edges"),
     ("檔案系統（MinIO，已確認、未實作）", "bucket dp-&lt;key&gt; 的 artifacts/&lt;h&gt;/：index.json 的項目、檔案物件"),
     ("服務註冊表（第 4 頁，已確認、未實作）", "control.services"),
     ("取用紀錄（已確認、未實作；C4 圖上的名稱以 docs/architecture/ 為準）", "access_log.records"),
    ]
    td = "border:1px solid #B0B0B0;padding:3px 6px;vertical-align:top;"
    th = td + "background:#0E7DAD;color:#ffffff;font-weight:bold;"
    t1 = (f'<table style="border-collapse:collapse;font-size:12px;width:100%;"><tr>'
          + "".join(f'<td style="{th}">{h}</td>' for h in ("C4 頁", "元件", "擁有（負責寫入）的實體", "存放位置", "只讀或經他人寫入", "本檔頁"))
          + "</tr>" + "".join("<tr>" + "".join(f'<td style="{td}">{c}</td>' for c in row) + "</tr>" for row in MAP) + "</table>")
    t2 = (f'<table style="border-collapse:collapse;font-size:12px;width:100%;"><tr><td style="{th}">C4 的儲存方塊</td><td style="{th}">對應的實體</td></tr>'
          + "".join(f'<tr><td style="{td}">{a}</td><td style="{td}">{b}</td></tr>' for a, b in STORES) + "</table>")
    vertex(f"{pg}-tb", t1, "text;html=1;whiteSpace=wrap;align=left;verticalAlign=top;overflow=fill;", 20, 70, 1700, 640)
    vertex(f"{pg}-t3", "<b>C4 的儲存方塊 → 實體</b>", "text;html=1;align=left;verticalAlign=top;fontSize=13;fontColor=#0D5091;", 20, 720, 600, 24)
    vertex(f"{pg}-tb2", t2, "text;html=1;whiteSpace=wrap;align=left;verticalAlign=top;overflow=fill;", 20, 750, 1300, 300)
    page("1 對照表", 1740, 1060)

    # ---------- 2 Control plane ----------
    pg = "c2"
    head(pg, "2 Control plane", "擁有 schema control 中使用者、兩種 project、成員、grant 的表（control.py）；audit 表也在這裡，但只有 Access layer 寫")
    own(pg, "USER", 40, 80, 270)
    own(pg, "MEMBER", 420, 80, 270)
    own(pg, "ACCESS_PROJECT", 420, 300, 270)
    ref(pg, "AUDIT", 420, 480, "Access layer 寫（見第 4 頁）", 270)
    own(pg, "GRANT", 840, 300, 270)
    ref(pg, "ARTIFACT", 1260, 300, "讀（grants 只存名稱）", 270)
    own(pg, "DATA_PROJECT", 1260, 520, 270)
    ref(pg, "PROFILE", 1680, 420, "Project 的設定擁有", 270)
    ref(pg, "SERVICE", 1680, 640, "服務註冊擁有", 270)
    edge(pg, "R14", ex=0.5, ey=0, nx=0.5, ny=1)
    edge(pg, "R17", ex=0.5, ey=1, nx=0.5, ny=0)
    edge(pg, "R15", ex=1, ey=0.5, nx=0, ny=0.4)
    edge(pg, "R16", ex=1, ey=0.5, nx=0, ny=0.5)
    edge(pg, "R6", ex=0.5, ey=0, nx=0.5, ny=1)
    edge(pg, "R5", ex=1, ey=0.3, nx=0, ny=0.5)
    edge(pg, "P1", ex=1, ey=0.8, nx=0, ny=0.5)
    note(f"{pg}-n1", "users 只由 create_user 寫入，沒有被任何表參照：members.principal、audit.principal、profiles.by 都是自由文字。", 40, 170, 330, 60)
    note(f"{pg}-n2", "members 另由 agent_runtime.deploy 寫入（部署的 agent 成為成員）。Agent 已劃出範圍，這段程式還在。", 40, 245, 330, 60)
    note(f"{pg}-n3", "control.audit 函式定義在 control.py，但只有 access.query、access.trace 呼叫它，所以擁有者畫在 Access layer。<br><b>已確認、未實作（D174）</b>：access layer 改寫取用紀錄、不再寫 audit；audit 留給 control plane 自己的管理操作（D18 的成員異動，未實作）。",
         720, 560, 380, 92)
    note(f"{pg}-n4", "grants.artifact 寫入時不檢查 artifact 是否存在；audit.access_project 是呼叫方給的值。", 840, 420, 300, 60)
    note(f"{pg}-n5", "data_projects.key（名稱的 sha1 前 12 碼）組成 schema dp_&lt;key&gt;、bucket dp-&lt;key&gt; 與 collection dp_&lt;key&gt;_&lt;h&gt; 的名稱，見第 11 頁。",
         1260, 660, 300, 76)
    legend_c(pg, 40, 680)
    page("2 Control plane", 2000, 1100)

    # ---------- 3 Model gateway ----------
    pg = "c3"
    head(pg, "3 Model gateway", "擁有 control.gateway_log；呼叫快取 call_cache 的寫入經儲存介面（gateway.py 的 _cached）")
    own(pg, "GATEWAY_LOG", 40, 80, 270)
    ref(pg, "DATA_PROJECT", 420, 80, "讀：呼叫方是否為資料管理 project、取 key", 270)
    ref(pg, "CALL_CACHE", 420, 240, "讀寫，經儲存介面（cache_get、cache_put）", 270)
    note(f"{pg}-n1", "gateway_log.project 是呼叫方的 project 名稱，可能是資料管理 project，也可能是調取 project（access layer 以它算查詢向量時），所以不畫成關係。不記送出的內容（A1 5.2 的內容紀錄屬 M2）。",
         40, 240, 330, 110)
    note(f"{pg}-n2", "快取只對資料管理 project：呼叫方不是資料管理 project 時不讀也不寫 call_cache，但仍寫 gateway_log。", 420, 380, 360, 60)
    legend_c(pg, 820, 80)
    page("3 Model gateway", 1200, 500)

    # ---------- 4 Access layer ----------
    pg = "c4"
    head(pg, "4 Access layer", "擁有 control.audit（每次請求寫一筆，經 control.audit 函式）；讀成員、grant、版本與 serving store（access.py）")
    group(f"{pg}-g1", "PostgreSQL schema control", 20, 70, 920, 380)
    ref(pg, "MEMBER", 40, 100, "讀：呼叫者是否為成員")
    ref(pg, "GRANT", 340, 100, "讀：有 grant 的 artifact")
    ref(pg, "DATA_PROJECT", 640, 100, "讀：catalog_listed")
    ref(pg, "ARTIFACT", 40, 230, "讀：current")
    ref(pg, "ARTIFACT_VERSION", 340, 230, "讀：collection、embed_model")
    own(pg, "AUDIT", 640, 230, 270)
    group(f"{pg}-g2", "Milvus", 960, 70, 290, 380)
    ref(pg, "PUBLISHED_ITEM", 980, 100, "讀：檢索、trace 讀 meta")
    group(f"{pg}-g3", "已確認、未實作（D162–D166、D174）；操作的形狀為提案（access-four-formats，D168–D172）", 20, 470, 1230, 300, GREEN)
    ref(pg, "ACCESS_LOG", 40, 510, "寫：每次呼叫一筆，直接寫入（D174）")
    ref(pg, "RECORD", 340, 510, "讀：已撤回的 id")
    ref(pg, "ITEMS", 640, 510, "讀：rdb、graph 的可見集合")
    ref(pg, "T_ROW", 940, 510, "讀：select")
    ref(pg, "NODES", 40, 640, "讀：match、traverse")
    ref(pg, "EDGES", 340, 640, "讀：traverse")
    ref(pg, "INDEX_ENTRY", 640, 640, "讀：list、過濾")
    ref(pg, "FILE_OBJECT", 940, 640, "讀：read")
    note(f"{pg}-n1", "audit 以外都是參照：表與集合的擁有者見第 2、5、10、11 頁。查詢向量經 Model gateway 算（呼叫方記為調取 project）。", 1290, 480, 380, 60)
    note(f"{pg}-n2", "D163 下讀 dp_&lt;key&gt;.records 只為撤回狀態，不讀內容（原本另讀 classification 取較高者，已由 D177 取消）；但同一個資料庫帳號讀得到全部 schema（D116；C4 README 第 5 節第 10 項）。取用紀錄這一版也與其他 schema 同一個帳號（record-access-usage design 3）。", 1290, 555, 380, 92)
    legend_c(pg, 1290, 70)
    page("4 Access layer", 1700, 800)

    # ---------- 5 取用紀錄 ----------
    pg = "c5"
    head(pg, "5 取用紀錄（access_log，已確認、未實作）", "D174、D175 (1)–(5) 已確認：access layer 每次呼叫直接寫入一筆（同步 insert），不是獨立行程；記查詢內容與回傳項目的 id，不記回傳內容")
    own(pg, "ACCESS_LOG", 40, 80, 340)
    ref(pg, "PUBLISHED_ITEM", 560, 80, "items 中的 item_id；四種格式的 rid 都可能", 270)
    ref(pg, "AUDIT", 560, 240, "D174：access layer 不再寫（已確認）", 270)
    edge(pg, "X1", ex=1, ey=0.3, nx=0, ny=0.5)
    note(f"{pg}-n1", "<b>已確認</b>（record-access-usage design 1–4）：PostgreSQL 中另立的 schema access_log、一張只追加的表 records；"
         "每次呼叫（query、日後的 query.&lt;op&gt; 與 discover、trace；被拒、錯誤、逾時也記）一筆；寫不進去時該次取用失敗。"
         "不記：回傳的內容、回應的錯誤文字、憑證與 token。<br>"
         "<b>本版範圍</b>：與其他 schema 同一個資料庫帳號，「只能 insert 的帳號」與以 schema 隔開讀者在帳號分離前不成立（design-notes 第 12 節待決）。<br>"
         "<b>待定</b>（D175 (6)）：誰能讀、保留多久；查詢條件值是否視同 D73 的混放。", 560, 400, 460, 190)
    legend_c(pg, 1060, 80)
    page("5 取用紀錄", 1430, 490)

    # ---------- 6 Dagster ----------
    pg = "c6"
    head(pg, "6 Dagster（以 Dagster 排程已確認 D112–D115；本頁的 asset、分割、run key 為提案 run-on-dagster、D159）", "Dagster 自己的資料庫只畫平台會用到的概念，內部的表不展開；不保存知識內容")
    box(f"{pg}-g1", "Dagster 自己的資料庫（Dagster 自管；種類提案未寫）", 20, 70, 770, 400, ORANGE)
    own(pg, "DG_ASSET", 40, 100, 340)
    own(pg, "DG_PARTITION", 40, 300, 340)
    own(pg, "DG_RUN", 420, 180, 350)
    ref(pg, "SERVICE", 960, 70, "讀：status、up_since", 270)
    ref(pg, "RUN", 960, 210, "讀 plan（pending_runs）；run_unit 寫", 270)
    ref(pg, "DATA_PROJECT", 960, 380, "讀：control.data_projects()", 270)
    edge(pg, "D1", ex=0.5, ey=1, nx=0, ny=0.25, pts=[(210, 209)])
    edge(pg, "D2", ex=0.5, ey=0, nx=0, ny=0.8, pts=[(210, 273)])
    edge(pg, "D3", ex=0, ey=0.5, nx=1, ny=0.5, lx=0.3)
    edge(pg, "D4", ex=1, ey=0.6, nx=0, ny=0.4)
    edge(pg, "D5", ex=0, ey=0.5, nx=0.7, ny=0, pts=[(665, 111)])
    note(f"{pg}-n1", "每個 plugin 一個 asset（D159，待確認）；分割鍵 &lt;project&gt;/&lt;處理單位&gt;；run key 中的輸入指紋由 plan 算出。"
         "同一 run key 只建立一次執行，所以同一份輸入不重跑。", 20, 540, 500, 60)
    note(f"{pg}-n2", "<b>待定</b>：同一單位以同一指紋連不上滿 3 次記為失敗（host-plugin-services 第 6 節），次數存在 runs 的哪個欄位提案未寫。", 540, 540, 420, 60)
    legend_c(pg, 1280, 70)
    page("6 Dagster", 1650, 640)

    # ---------- 7–9 Pipeline 服務中沒有自己的表的元件 ----------
    def refs_page(pg, name, sub, items, notes, h=420):
        head(pg, name, sub)
        for i, (eid, tag) in enumerate(items):
            ref(pg, eid, 40 + i * 300, 80, tag, 270)
        for j, (t, hh) in enumerate(notes):
            note(f"{pg}-n{j}", t, 40 + j * 430, 250, 410, hh)
        lx = 40 + max(len(items) * 300, len(notes) * 430) + 20
        legend_c(pg, lx, 80)
        page(name, lx + 380, max(h, 500))

    refs_page("c7", "7 上傳入口", "Acquire（pipeline.upload）：沒有自己的表，寫入都經儲存介面", [
        ("DATA_PROJECT", "讀：key"), ("BLOB", "寫 sources/<id>，經儲存介面"), ("RECORD", "寫 core/source，經儲存介面"), ("RUN", "寫 core.acquire.upload 一列")],
        [("來源版本 id 為 v_ 加 12 碼十六進位，上傳時隨機產生。來源副本、record 與執行紀錄的擁有者是儲存介面（第 11 頁）。", 60)])
    refs_page("c8", "8 Stage runtime", "切分處理單位、呼叫 plugin、逐單位提交（pipeline.plan、run_unit、_execute）：沒有自己的表", [
        ("RECORD", "讀輸入、寫輸出，經儲存介面"), ("RUN", "讀寫：輸入指紋、狀態、檢查"), ("PROFILE", "讀：生效的設定"), ("DATA_PROJECT", "讀：key")],
        [("一個（plugin, 處理單位）的輸出與執行紀錄在同一個交易內提交（storage.commit）。待處理不存，每次由 plan 依 records 與 runs 算出。", 76),
         ("record 的 id、指紋、classification、lineage 由「契約與不變量」計算後放進 records.doc；那個元件沒有自己的儲存。", 60)])
    refs_page("c9", "9 Handle 服務", "接 plugin 的 ctx 回呼（pipeline._execute 的 read_blob、put_blob）：沒有自己的表", [
        ("BLOB", "讀 sources/、assets/；寫 assets/，經儲存介面")],
        [("ctx.model、ctx.ocr 經 Model gateway；它寫的 gateway_log 與 call_cache 見第 3 頁。實際輸入集合記在 records.doc 的 lineage.inputs，由框架提交。", 76)],
        h=360)

    # ---------- 10 發佈 ----------
    pg = "c10"
    head(pg, "10 發佈", "artifact.publish：建立 artifact version 並寫入 serving store；已確認、未實作（D162–D166）：另寫快照與三種新格式")
    dy = 200
    ref(pg, "RECORD", 30, 70 + dy, "讀：Compose 的現行輸出", 250)
    own(pg, "ARTIFACT", 620, 70)
    ref(pg, "DATA_PROJECT", 1060, 87, "讀：key", 250)
    own(pg, "ARTIFACT_VERSION", 620, 60 + dy)
    own(pg, "SNAPSHOT", 1060, 70 + dy)
    box(f"{pg}-g1", "retrieval：Milvus collection<br>dp_&lt;key&gt;_&lt;h&gt;（已實作）", 15, 300 + dy, 280, 290, BLUE_D)
    box(f"{pg}-g2", "rdb、graph：PostgreSQL schema dp_&lt;key&gt;_&lt;h&gt;（已確認、未實作，D162）", 330, 300 + dy, 910, 480, GREEN)
    box(f"{pg}-g3", "files：bucket dp-&lt;key&gt; 的<br>artifacts/&lt;h&gt;/（已確認、未實作）", 1270, 300 + dy, 300, 410, GREEN)
    own(pg, "PUBLISHED_ITEM", 30, 350 + dy)
    own(pg, "ITEMS", 620, 350 + dy)
    own(pg, "T_ROW", 350, 600 + dy)
    own(pg, "NODES", 620, 600 + dy)
    own(pg, "EDGES", 960, 600 + dy)
    own(pg, "INDEX_ENTRY", 1295, 350 + dy)
    own(pg, "FILE_OBJECT", 1295, 580 + dy)
    edge(pg, "R6", ex=0, ey=0.5, nx=1, ny=0.5)
    edge(pg, "R7", ex=0.3, ey=1, nx=0.3, ny=0)
    edge(pg, "R8", ex=0.75, ey=1, nx=0.75, ny=0)
    edge(pg, "P4", ex=0.7, ey=1, nx=0.7, ny=0)
    edge(pg, "P5", ex=0.2, ey=0, nx=0.2, ny=0, pts=[(1110, 220), (80, 220)], lx=0.1)
    edge(pg, "P6", ex=1, ey=0.2, nx=0, ny=0.3)
    edge(pg, "R9", ex=0.2, ey=1, nx=0.5, ny=0, pts=[(670, 270 + dy), (155, 270 + dy)])
    edge(pg, "P7", ex=0.5, ey=1, nx=0.5, ny=0)
    edge(pg, "P14", ex=0.8, ey=1, nx=0.5, ny=0, pts=[(820, 270 + dy), (1420, 270 + dy)])
    edge(pg, "R10", ex=0.5, ey=0, nx=0.5, ny=1)
    edge(pg, "P13", ex=0, ey=0.5, nx=1, ny=0.5, pts=[(310, 425 + dy), (310, 319.5)], lx=0.8)
    edge(pg, "P16", ex=1, ey=0.5, nx=0.5, ny=0, pts=[(1600, 399 + dy), (1600, 250), (155, 250)], lx=0.3)
    edge(pg, "P8", ex=0.2, ey=1, nx=0.5, ny=0, pts=[(670, 760), (475, 760)])
    edge(pg, "P9", ex=0.5, ey=1, nx=0.5, ny=0)
    edge(pg, "P10", ex=0.8, ey=1, nx=0.5, ny=0, pts=[(820, 760), (1085, 760)])
    edge(pg, "P11", ex=0, ey=0.35, nx=1, ny=0.4)
    edge(pg, "P12", ex=0, ey=0.7, nx=1, ny=0.8)
    edge(pg, "P15", ex=0.5, ey=1, nx=0.5, ny=0)
    note(f"{pg}-n1", "Milvus collection 與 control 的兩張表由 artifact.py 直接寫入，不經儲存介面。collection 建好後，同一個交易內寫 artifact_versions 並移動 artifacts.current。<br>"
         "<b>提案（D167）</b>：發佈前後各算一次快照（s_ 加雜湊），不同就刪掉這次建的全部位置；快照存在 dp_&lt;key&gt;.snapshots，提案沒有寫是否經儲存介面。",
         20, 1000, 760, 76)
    note(f"{pg}-n2", "<b>待定</b>：items 的主鍵、index.json 的確切結構、複製進版本前綴的 asset 的物件名稱（提案未寫）。<br>"
         "必備欄位 rid、classification、review、state、locators、lineage、lineage_ids、retained 由平台填寫；retrieval 放在 entity 的 meta。",
         800, 1000, 770, 76)
    legend_c(pg, 1640, 60)
    page("10 發佈", 2000, 1100)

    # ---------- 11 儲存介面 ----------
    pg = "c11"
    head(pg, "11 儲存介面", "storage.py：容器內唯一執行 dp_<key> 與 bucket dp-<key> 讀寫的模組，每次操作限定一個資料管理 project")
    box(f"{pg}-g1", "PostgreSQL schema dp_&lt;key&gt;（每個資料管理 project 一個）", 330, 180, 1130, 520, BLUE_D)
    box(f"{pg}-g2", "MinIO bucket dp-&lt;key&gt;", 720, 730, 420, 160, BLUE_D)
    ref(pg, "SERVICE", 360, 75, "服務型 plugin 的 runs 列", 250)
    ref(pg, "DATA_PROJECT", 40, 420, "讀：key 組成 schema 與 bucket 名", 250)
    own(pg, "RUN", 360, 230)
    own(pg, "RECORD", 760, 230)
    own(pg, "CALL_CACHE", 360, 560)
    ref(pg, "SNAPSHOT", 1180, 250, "發佈擁有（已確認、未實作）", 250)
    own(pg, "BLOB", 760, 760)
    edge(pg, "P3", ex=0.5, ey=1, nx=0.5, ny=0)
    edge(pg, "R2", ex=0.5, ey=0, nx=0, ny=0.5, pts=[(165, 322)])
    edge(pg, "R1", ex=1, ey=0.5, nx=0, ny=0.8, pts=[(700, 469.5), (700, 377.2)])
    edge(pg, "R3", ex=0.5, ey=1, nx=0, ny=0.5, pts=[(165, 609.5)])
    edge(pg, "R4", ex=0.3, ey=1, nx=0.5, ny=1, pts=[(115, 910), (885, 910)], lx=-0.2)
    edge(pg, "R13", ex=1, ey=0.3, nx=0, ny=0.3)
    edge(pg, "R12", ex=0.5, ey=1, nx=0.5, ny=0)
    edge(pg, "R11", ex=0.25, ey=0, nx=0.75, ny=0, pts=[(822, 200), (947, 200)])
    edge(pg, "P5", ex=0, ey=0.4, nx=1, ny=0.32)
    note(f"{pg}-n1", "<b>誰經儲存介面讀寫</b><br>上傳入口：records、runs、sources/<br>Stage runtime：records、runs<br>Handle 服務：讀 sources/、讀寫 assets/<br>"
         "Project 的設定：storage.retire 把關閉的 plugin 的輸出設為非現行、刪它的 runs<br>發佈：讀 records<br><b>Model gateway（另一個容器）</b>：call_cache",
         1500, 480, 380, 170)
    note(f"{pg}-n2", "records 保留每個 id 的全部 rev。runs 一列是一個（plugin, 處理單位）最近一次執行。call_cache 每個 project 最多 50,000 筆，超過刪最舊的。<br>"
         "<b>提案（host-plugin-services，D161）</b>：runs.status 加 unavailable，並累計連不上的次數（欄位名待定）。", 1500, 670, 380, 120)
    legend_c(pg, 1500, 70)
    page("11 儲存介面", 1920, 950)

    # ---------- 12 服務註冊與健康檢查 ----------
    pg = "c12"
    head(pg, "12 服務註冊與健康檢查（註冊與監控已確認 D156、未實作；細節為提案 host-plugin-services、D158、D161）", "register_service、remove_service、check_service 讀寫服務註冊表 control.services")
    ref(pg, "DATA_PROJECT", 40, 80, "讀：註冊者的 project", 270)
    ref(pg, "PROFILE", 40, 260, "讀：哪些 project 啟用", 270)
    own(pg, "SERVICE", 530, 80, 270)
    ref(pg, "RUN", 1000, 80, "服務型 plugin 的執行紀錄", 270)
    edge(pg, "P1", ex=1, ey=0.5, nx=0, ny=0.2)
    edge(pg, "P2", ex=1, ey=0.5, nx=0, ny=0.91)
    edge(pg, "P3", ex=1, ey=0.2, nx=0, ny=0.5)
    note(f"{pg}-n1", "status 有兩個寫入者：健康檢查寫 up、down、changed；服務代理在 POST /run 連不上時也寫 down。<br>"
         "在其他 project 啟用不另立表，寫在該 project 的 profiles.overrides：{&lt;name&gt;: {enabled: true}}。", 1000, 240, 400, 92)
    legend_c(pg, 1440, 80)
    page("12 服務註冊與健康檢查", 1800, 500)

    # ---------- 13 服務代理 ----------
    refs_page("c13", "13 服務代理", "已確認 D156、未實作；協定為提案 D161。服務型 plugin 的 run：組請求、送出 POST /run、檢查回應後交回 Stage runtime。沒有自己的表", [
        ("SERVICE", "寫 status = down（連不上時）"), ("PROFILE", "讀：是否啟用"), ("RECORD", "讀：請求的輸入與 prev"),
        ("BLOB", "讀：請求帶的 blob；回應的 blob 經儲存介面寫"), ("RUN", "提案（D161）：記 unavailable 與次數")],
        [("<b>待定</b>：runs 的 unavailable 與連不上次數由哪個函式寫入、次數的欄位名（host-plugin-services 第 6 節只寫「runs 中該列記為 unavailable 並累計」）。", 76),
         ("回應的輸出照內建 plugin 的路徑由 Stage runtime 提交到 records。", 44)])

    # ---------- 14 Project 的設定 ----------
    pg = "c14"
    head(pg, "14 Project 的設定 profile", "pipeline.set_profile → profile.save；C4 第 4 頁沒有這個元件，第 6 頁標為 [Control plane]")
    ref(pg, "DATA_PROJECT", 40, 80, "讀：key", 270)
    own(pg, "PROFILE", 460, 80, 270)
    ref(pg, "SERVICE", 900, 80, "提案（D158）：啟用寫在 overrides", 270)
    ref(pg, "RECORD", 900, 240, "改 live = false，經 storage.retire", 270)
    ref(pg, "RUN", 900, 400, "刪關閉的 plugin 的列，經 storage.retire", 270)
    edge(pg, "R5", ex=1, ey=0.5, nx=0, ny=0.3)
    edge(pg, "P2", ex=1, ey=0.3, nx=0, ny=0.61)
    note(f"{pg}-n1", "每次修改存一個新版本，主鍵 (project, version)。overrides 只記改過的項目；base 用來找出「平台之後改了預設」的項目。", 460, 280, 380, 76)
    legend_c(pg, 1220, 80)
    page("14 Project 的設定", 1580, 560)

    # ---------- 15 Extract ----------
    refs_page("c15", "15 Extract 階段", "C4 第 6 頁的 plugin 都沒有自己的儲存：輸出經框架提交成 records 的列，影像存成 asset", [
        ("RECORD", "寫：每個 plugin 的輸出（依 type）"), ("BLOB", "寫 assets/：頁面影像、圖片"), ("PROFILE", "讀：提示詞、門檻、開關、model"),
        ("CALL_CACHE", "經 gateway：model 與 OCR 的結果")],
        [("<b>寫的 type</b>（前綴 core.extract. 省略）：render → page_image；pptx → text、table、chart、picture、container、pptx/connector、pptx/shape；"
          "pdf → page_image、container、text、table、picture；ocr → ocr；figure_type → figure_type；table_image → table（origin: ocr）；"
          "blocks → structure；marks → structure（mark）；highlight → structure（emphasis）；figure → figure；page → structure、figure", 110),
         ("C4 第 6 頁的「Record 與 asset」即第 11 頁的 records 與 bucket；「Gateway」的快取即 call_cache；「Project 的設定 profile」見第 14 頁。", 76)], h=420)

    with open(OUT_COMP, "w") as f:
        f.write('<mxfile host="drawio" version="24.0.0">\n')
        for name, w, h, cs in pages:
            f.write(f'<diagram id="{esc(name)}" name="{esc(name)}"><mxGraphModel dx="{w}" dy="{h}" grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="{w}" pageHeight="{h}" math="0" shadow="0"><root><mxCell id="0"/><mxCell id="1" parent="0"/>\n')
            f.write("\n".join(cs))
            f.write("\n</root></mxGraphModel></diagram>\n")
        f.write("</mxfile>\n")
    print("component pages", [(p[0], sum(1 for c in p[3] if 'edge="1"' in c)) for p in pages])
