"""產生 ../artifact-system.drawio（成品管理系統的工程圖），並以 draw.io 桌面版 CLI 2× 匯出各頁 PNG 到 ../diagrams/artifact/。

用法：python3 artifact_system.py [頁索引 ...]   # 不給頁索引時匯出全部頁
draw.io 執行檔可用環境變數 DRAWIO 覆寫。
依據：docs/artifact/artifact-management.md；openspec/changes/define-artifact-formats、access-four-formats、record-access-usage；
A1 第 6、7 節；design-notes D162–D177；packages/kmp-platform/src/kmp_platform/artifact.py、access.py、control.py、pipeline.py。
"""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import *  # noqa: E402,F403

OUT = Path(__file__).resolve().parent.parent
PNG = OUT / "diagrams" / "artifact"
DRAWIO = os.environ.get("DRAWIO", "/Applications/draw.io.app/Contents/MacOS/draw.io")

# ---------- 樣式：沿用 architecture.drawio 第 2、3、4 頁 ----------
LX = 40
I, CF, PR = False, C, True  # 已實作、已確認未實作、提案
_C4 = "rounded=1;arcSize=10;html=1;whiteSpace=wrap;fontSize=12;" + FONT
_CONF = "fontColor=#1B5E20;fillColor=#ffffff;strokeColor=#2E7D32;dashed=1;strokeWidth=2;"
_PROP = "fontColor=#3B2557;fillColor=#ffffff;strokeColor=#7A4FA0;dashed=1;strokeWidth=2;"


def _state(base, colors, s):
    return base + (colors if not s else (_CONF if s == C else _PROP))


def ctr(s=I):
    return _state(_C4, "fontColor=#ffffff;fillColor=#23A2D9;strokeColor=#0E7DAD;", s)


def ext(s=I):
    return _state(_C4, "fontColor=#ffffff;fillColor=#8C8496;strokeColor=#736782;", s)


def store(s=I):
    return _state("shape=cylinder3;size=12;boundedLbl=1;html=1;whiteSpace=wrap;fontSize=12;" + FONT,
                  "fontColor=#ffffff;fillColor=#23A2D9;strokeColor=#0E7DAD;", s)


def comp(s=I):
    return pick(s, IMPL_BOX, PROP_BOX).replace("fontSize=12", "fontSize=12;verticalAlign=middle")


PERSON = "shape=mxgraph.c4.person2;html=1;whiteSpace=wrap;fontSize=12;fontColor=#ffffff;fillColor=#083F75;strokeColor=#06315C;" + FONT
BOUND = ("rounded=1;arcSize=3;html=1;whiteSpace=wrap;fillColor=none;dashed=1;verticalAlign=top;align=left;spacingLeft=10;spacingTop=4;"
         "fontSize=13;fontStyle=1;pointerEvents=0;strokeColor=#0D5091;fontColor=#0D5091;" + FONT)
BOUND_PROP = BOUND.replace("strokeColor=#0D5091;fontColor=#0D5091;", "strokeColor=#7A4FA0;fontColor=#3B2557;strokeWidth=2;")
KEYLINE = BOUND.replace("strokeColor=#0D5091;fontColor=#0D5091;", "strokeColor=#B85450;fontColor=#B85450;strokeWidth=3;")
TRUST = BOUND.replace("strokeColor=#0D5091;fontColor=#0D5091;", "strokeColor=#B85450;fontColor=#B85450;").replace("fontSize=13", "fontSize=12")
# 資料流圖
ENTITY = "rounded=0;html=1;whiteSpace=wrap;fontSize=12;fillColor=#EDEBF0;strokeColor=#736782;" + FONT
PROC = "ellipse;html=1;whiteSpace=wrap;fontSize=12;fontColor=#ffffff;fillColor=#23A2D9;strokeColor=#0E7DAD;" + FONT
PROC_CONF = "ellipse;html=1;whiteSpace=wrap;fontSize=12;" + _CONF + FONT
DSTORE = "shape=partialRectangle;html=1;whiteSpace=wrap;fontSize=12;left=0;right=0;fillColor=#F2F7FB;strokeColor=#0E7DAD;strokeWidth=2;" + FONT
DSTORE_CONF = "shape=partialRectangle;html=1;whiteSpace=wrap;fontSize=12;left=0;right=0;fillColor=#ffffff;strokeColor=#2E7D32;dashed=1;strokeWidth=2;fontColor=#1B5E20;" + FONT
F_BASE = ("edgeStyle=orthogonalEdgeStyle;orthogonalLoop=1;jettySize=auto;endArrow=blockThin;endFill=1;html=1;fontSize=11;"
          "labelBackgroundColor=#ffffff;rounded=1;" + FONT)
F_CONTENT = F_BASE + "strokeColor=#B85450;strokeWidth=2;fontColor=#8F1D1D;fontStyle=1;"
F_CTRL = F_BASE + "strokeColor=#A0A0A0;dashed=1;fontColor=#828282;"
CELL = "rounded=0;html=1;whiteSpace=wrap;align=left;verticalAlign=top;spacingLeft=6;spacingTop=4;spacingRight=4;fontSize=11;fontColor=#222222;fillColor=#ffffff;strokeColor=#B0B0B0;" + FONT
HEAD = CELL.replace("fillColor=#ffffff", "fillColor=#0E7DAD").replace("fontColor=#222222", "fontColor=#ffffff") + "fontStyle=1;verticalAlign=middle;"

EI = E_IMPL + ORTHO
EC = E_CONF + ORTHO
EP = E_PROP + ORTHO


def ed(s):
    return EI if not s else (EC if s == C else EP)


def lab(title_, kind, desc, small=""):
    """C4 標籤：粗體名稱、[種類]、描述、小字（程式位置或出處）。"""
    t = f"<b>{escape(title_)}</b>"
    if kind:
        t += f"<br>[{escape(kind)}]"
    if desc:
        t += "<br><br>" + escape(desc).replace("\n", "<br>")
    if small:
        t += f"<br><font style='font-size:10px'>{escape(small)}</font>"
    return t


def clab(title_, desc="", small=""):
    t = f"<b>{escape(title_)}</b>"
    if desc:
        t += "<br>" + escape(desc).replace("\n", "<br>")
    if small:
        t += f"<br><font style='font-size:10px'>{escape(small)}</font>"
    return t


def V(p, x, y, w, hh, html_, style):
    return p.vertex(x, y, w, hh, "", style, html_text=html_)


LEG_KEY = "<font color='#B85450'><b>粗紅虛線框</b>：儲存帳號的界線（線內的平台程式才持有 Milvus、PostgreSQL、MinIO 的帳號）</font>"


# ======================================================================
def page1():
    p = Page("1 系統架構（總覽）")
    y0 = title(p, LX, 20, 2200, "成品管理系統 1：系統架構總覽（在平台中的位置與邊界）",
               "成品（artifact）＝pipeline 提供者的加工流程最後一步 Compose 產出、發佈給別人取用的資料。這套系統對 pipeline 提供者提供交付介面、對取用方提供取用介面，"
               "只有它（平台內的程式）持有三個儲存的帳號。是否合稱一個子系統（暫名「成品管理系統」）待需求方確認（design-notes 第 12 節），所以外框畫成紫色虛線。"
               "一份成品由若干成品部件（part）組成，每個部件屬於四種型別之一（D178）。部件發佈有最小版本（artifact.publish_parts），平台已實跑三份成品：GraphRAG 5 個部件、OKF 4 個、AAS 4 個。"
               "依據：docs/artifact/artifact-management.md 第 1–6 節；docs/archive/composite-artifact-impact.md；D162–D166、D173–D179；artifact.py、formats.py、mcp_server.py、access.py、control.py、pipeline.py。")
    T = y0 + 30
    # 儲存帳號的界線
    V(p, 340, T, 1580, 1040, "儲存帳號只在這條線內：pipeline 提供者的 plugin 服務與取用方都拿不到", KEYLINE)
    # 左：pipeline 提供者那一側
    owner = V(p, 70, T + 40, 220, 170, lab("pipeline 提供者", "Person", "寫 pipeline、架服務、註冊；\n宣告成品（部件清單）、\n決定何時發佈"), PERSON)
    svc = V(p, 60, T + 470, 240, 150, lab("自架 plugin 服務", "External System：最小版本已實作（services.py）",
                                         "pipeline 提供者以平台範本（packages/kmp-service）架設，可以做 Compose；拿不到任何儲存帳號，也不回呼平台（D156、D157）"), ext(I))
    # Pipeline 服務（加工流程）
    V(p, 380, T + 260, 330, 360, "Pipeline 服務（加工流程）[Container]", BOUND)
    blt = V(p, 400, T + 300, 290, 110, clab("內建 plugin（含 Compose：core.compose.chunks）",
                                            "平台團隊撰寫與審核，在此行程內執行；不直接連儲存靠程式審核，不是環境強制（D176）"), comp(I))
    rt = V(p, 400, T + 470, 290, 110, clab("執行與提交（Stage runtime）", "配發 id、算出處、驗證 core type；沒有依據的紀錄不提交",
                                           "pipeline._execute、storage.commit"), comp(I))
    ws = V(p, 410, T + 690, 270, 150, lab("工作區", "Store：PostgreSQL dp_<key>、MinIO dp-<key>",
                                          "加工產生的紀錄（含 Compose 的輸出）與撤回狀態；取用方讀不到"), store(I))
    # 成品管理系統
    V(p, 770, T + 240, 820, 300, "成品管理系統（暫名；是否合稱一個子系統待確認）", BOUND_PROP)
    dv = V(p, 795, T + 290, 280, 220, lab("交付介面（寫入側）", "現行：artifact.publish、publish_parts，在 Pipeline 服務的行程內",
                                          "讀 Compose 的輸出、補必備欄位、檢查部件間引用、取同一份快照、逐部件寫進三個儲存、登記版本並切換目前版。\n現行：publish_parts 逐部件寫入、檢查引用；沒有快照、宣告表、發佈把關"), ctr(I))
    sh = V(p, 1095, T + 300, 200, 200, clab("兩端共用的規則",
                                            "成品的部件清單（名稱、型別）\n命名與存放位置（dp_<key>_<h>）\n每筆的必備欄位\n版本表與目前版指標\n\n寫入側與讀取側是兩個行程、兩組帳號",
                                            "現行：部件位置記在 artifact_part_versions；沒有宣告表"), comp(I))
    ac = V(p, 1315, T + 290, 250, 220, lab("取用介面（讀取側）", "現行：MCP server（mcp_server，stdio）；Access layer 的 access.query／trace",
                                           "固定查法（依部件的型別、請求指定部件）、每次即時查取用許可、排除已撤回、每次寫取用紀錄。\n現行：MCP 已有四種型別的查法，沒有權限把關、不記取用紀錄"), ctr(I))
    # 上方：模型閘道、控制資料庫
    gw = V(p, 990, T + 40, 270, 120, lab("模型閘道", "Container：Model gateway", "建索引時取向量；查詢時把問句轉成向量"), ctr(I))
    db = V(p, 1340, T + 30, 330, 140, lab("管理中心的控制資料庫", "Store：PostgreSQL control",
                                          "project、成員、grant（取用許可）、成品與版本（artifacts、artifact_versions、current）。由管理中心（Control plane）管理"), store(I))
    # 下方：三個儲存與取用紀錄
    V(p, 760, T + 790, 680, 220, "成品儲存：每個部件版本一個位置，依部件的型別落在三個儲存；每個 project 各自的位置，互不共用", BOUND)
    V(p, 780, T + 840, 190, 150, lab("檢索索引部件", "Store：Milvus", "每個部件版本一個 collection；現行只建 BM25，不建語意向量"), store(I))
    V(p, 990, T + 840, 230, 150, lab("表格、關係圖部件", "Store：PostgreSQL（formats.py）", "每個部件版本一個 schema"), store(I))
    V(p, 1240, T + 840, 185, 150, lab("檔案目錄部件", "Store：MinIO（formats.py）", "每個部件版本一個前綴與 index.json"), store(I))
    log = V(p, 1480, T + 840, 300, 160, lab("取用紀錄", "Store：PostgreSQL access_log；已確認、未實作",
                                           "每次取用一筆，存取層直接寫入，不是獨立行程；不記回傳內容"), store(CF))
    note = V(p, 1640, T + 600, 260, 170,
             "<b>取用介面待確認的部分</b><br>網路形式已定為 MCP（D179），身分驗證待確認；discover、describe、select、list、read、match、traverse、follow 已在 MCP 示範實作，形狀仍是提案（D168–D172、D178 草案 Q11）。"
             "只開固定查法的原則已確認（D166）",
             NOTE.replace("strokeColor=#A0A0A0", "strokeColor=#7A4FA0;dashed=1").replace("fontColor=#404040", "fontColor=#3B2557").replace("fillColor=#F7F7F7", "fillColor=#FBF8FD"))
    # 右：取用方
    ag = V(p, 1980, T + 290, 240, 120, lab("Agent 系統", "External System", "另一個團隊開發與營運（D173）"), ext(I))
    ap = V(p, 1980, T + 450, 240, 110, lab("其他團隊的應用", "External System", ""), ext(I))

    # 連線
    p.edge(owner, dv, "發佈 publish、publish_parts（現行）；\n宣告成品 define（已確認、未實作）", EI, exit=(1, 0.35), entry=(0, 0.2),
           points=[(740, T + 100), (740, T + 334)], label_pos=-0.55)
    p.edge(rt, svc, "GET /manifest、POST /run（最小版本已實作）：\n輸入隨請求帶去，紀錄隨回應交回", EI + "startArrow=blockThin;startFill=1;",
           exit=(0, 0.5), entry=(1, 0.5), label_off=(-20, -95))
    p.edge(blt, rt, "回傳紀錄（StageResult）", EI, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(rt, ws, "提交", EI, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(ws, dv, "發佈時讀 Compose 的\n現行輸出（同一快照：\n已確認、未實作）", EI, exit=(1, 0.35), entry=(0.15, 1),
           points=[(837, T + 742)], label_pos=0.45)
    p.edge(dv, None, "逐部件寫入新版本\n（現行：publish_parts）", EI, exit=(0.62, 1), tp=(969, T + 790), label_pos=-0.1)
    p.edge(ac, None, "只讀（D163）", EI, exit=(0.3, 1), tp=(1390, T + 790))
    p.edge(dv, db, "登記版本、移動目前版\n（直接寫 control.artifact_versions）", EI, exit=(0.4, 0), entry=(0.08, 0),
           points=[(907, T + 18), (1366, T + 18)])
    p.edge(dv, gw, "取向量", EI, exit=(0.9, 0), entry=(0.18, 1))
    p.edge(ac, gw, "問句轉向量", EI, exit=(0.1, 0), entry=(0.85, 1), points=[(1340, T + 220), (1220, T + 220)])
    p.edge(ac, db, "每次即時查成員、grant、\n解析版本", EI, exit=(0.65, 0), entry=(0.48, 1))
    p.edge(ac, log, "每次寫一筆\n寫不進去即失敗\n（現行寫 control.audit）", EC, exit=(0.9, 1), entry=(0.2, 0), label_pos=0.1)
    p.edge(ws, ac, "已撤回的 id（不含內容）\n（已確認、未實作，D163）", EC, exit=(0.5, 1), entry=(0.55, 1),
           points=[(545, T + 1060 - 30), (1452, T + 1060 - 30)], label_pos=-0.2)
    p.edge(ag, ac, "MCP 工具（現行：stdio，本機示範，沒有權限把關）", EI, exit=(0, 0.5), entry=(1, 0.3))
    p.edge(ap, ac, "", EI, exit=(0, 0.5), entry=(1, 0.7), points=[(1950, T + 505), (1950, T + 444)])
    legend(p, 40, T + 1080, 780, [LEG_KEY, "線上沒有「現行」字樣的未實作部分寫在標籤上；兼含兩種狀態的線以已實作的部分決定線型"])
    return p


# ======================================================================
def page2():
    p = Page("2 元件")
    y0 = title(p, LX, 20, 2240, "成品管理系統 2：元件（交付端、取用端、兩端共用）",
               "每個元件下方的小字是程式位置（已實作）或出處（未實作）。元件之間的箭頭是一次發佈、一次取用依序經過的步驟。"
               "一份成品是若干成品部件（part）的組合，每個部件屬於四種型別之一（D178，已確認）；寫入與查法都依部件的型別。"
               "交付端的跨筆檢查、命名、清除為提案（D167）；部件間引用的檢查已確認、表示法為提案（D178、Q8）；"
               "取用端的四種型別查法、目錄與描述、指定部件與沿引用走已在型別層（formats.py）與 MCP 示範實作，沒有權限把關；它們的形狀與上限仍是提案（D168–D172、D178 草案），只開固定查法的原則已確認（D166）。")
    T = y0 + 30
    D = 110   # 引用檢查插入後，寫入器以下整段下移
    D2 = D + 70  # 取用端多一個查法（follow）後，最下段再下移
    BH = 1190 + D2
    # ---- 交付端 ----
    V(p, 300, T, 650, BH, "交付端（寫入側）　現行：artifact.publish、publish_parts，在 Pipeline 服務的行程內", BOUND)
    owner = V(p, 50, T + 30, 200, 160, lab("pipeline 提供者", "Person", ""), PERSON)
    MX, MW, SX, SW_ = 320, 300, 660, 270
    c1 = V(p, MX, T + 60, MW, 80, clab("發佈入口與前置檢查", "還有待處理的處理單位就拒絕",
                                         "artifact.publish(project)；D165。現行不檢查"), comp(CF))
    c2 = V(p, MX, T + 175, MW, 70, clab("取快照（開始）", "此刻全部現行紀錄的（id, rev）", "dp_<key>.snapshots；D165"), comp(CF))
    c3 = V(p, MX, T + 280, MW, 110, clab("讀輸出、對到部件、補必備欄位",
                                         "依部件宣告（composer、型別、label）選紀錄；沿依據算出處；填 rid、review、state、locators、lineage、retained。lineage_ids：已確認、未實作；label 與保留鍵 part：提案（Q6）",
                                         "artifact.publish、lineage_of"), comp(I))
    c4 = V(p, MX, T + 425, MW, 90, clab("跨筆檢查（部件內）", "同表同欄型別一致、路徑不重複、邊的兩端都有點；不合格整次拒絕",
                                        "D167（提案）"), comp(PR))
    c5 = V(p, MX, T + 545, MW, 85, clab("引用檢查（部件間）", "每個 refs 指到的部件在本次宣告中、且有這個鍵；不合格整次拒絕，不建任何位置",
                                        "artifact.publish_parts；D178 第 (3) 點；refs 的表示法仍是提案（Q8）"), comp(I))
    V(p, MX - 10, T + 545 + D, MW + 20, 330, "寫入器（依部件的型別；每個部件寫到自己的位置）", GROUP)
    WY = [T + 580 + D, T + 650 + D, T + 720 + D, T + 790 + D, T + 860 + D]
    w1 = V(p, MX, WY[0], MW, 56, clab("檢索索引寫入器", "每個部件一個 collection：文字、BM25、選填的向量", "formats.write；artifact.publish、publish_parts"), comp(I))
    w2 = V(p, MX, WY[1], MW, 56, clab("表格寫入器", "每個部件一個 schema：t_<表名> 與 items", "formats.write；D162、D164、D178"), comp(I))
    w3 = V(p, MX, WY[2], MW, 56, clab("關係圖寫入器", "每個部件一個 schema：nodes、edges 與 items", "formats.write；D162、D164、D178"), comp(I))
    w4 = V(p, MX, WY[3], MW, 56, clab("檔案目錄寫入器", "每個部件一個前綴：檔案與 index.json", "formats.write；D162、D164、D178"), comp(I))
    c6 = V(p, MX, T + 905 + D2, MW, 70, clab("再取快照比對", "不同就刪掉這次建的全部部件位置，整次作廢", "D165"), comp(CF))
    c7 = V(p, MX, T + 1010 + D2, MW, 110, clab("版本登記與切換目前版",
                                          "一個交易內寫 artifact_versions、移動 current。publish_parts 逐部件記位置、composer、label；記 cfg、snapshot：已確認、未實作",
                                          "artifact.publish、publish_parts"), comp(I))
    s1 = V(p, SX, T + 50, SW_, 100, clab("宣告與部件清單", "成品名稱＋部件清單：每個部件有名稱、型別、composer；同型別可有多個。<project>/chunks 視為只有一個部件",
                                         "artifact.define；D178（已確認）；label：Q6 提案。現行：部件清單是 publish_parts 的參數，沒有宣告表"), comp(CF))
    s2 = V(p, SX, T + 190, SW_, 120, clab("接收與逐筆檢查（提交時）",
                                          "沒有依據不提交；core type 的內容依 schema 驗證。新格式的名稱與路徑規則：提案（D167）",
                                          "在 Pipeline 框架：pipeline._execute"), comp(I))
    s3 = V(p, SX, T + 345, SW_, 100, clab("寫入中登記與孤兒清理", "先登記要建的位置（部件越多越多）再寫；失敗或作廢時依登記清除",
                                          "建議，待決（artifact-management 4.6；design-notes 第 12 節）。現行：publish_parts 失敗時刪掉已建的位置，不登記"), comp(PR))
    s4 = V(p, SX, T + 905 + D2, SW_, 85, clab("清除舊版", "刪該版本全部部件的位置、記 purged_at；不能清目前版", "artifact.purge；D167（提案）"), comp(PR))
    s5 = V(p, SX, T + 1020 + D2, SW_, 100, clab("抹除（安全性撤回）", "每個未清除的版本、每個部件刪掉 lineage_ids 相交的資料",
                                           "artifact.erase；A1 1.6、D163"), comp(CF))
    # ---- 中間：工作區、共用、儲存、控制資料庫 ----
    CX, CW = 990, 310
    ws = V(p, CX, T + 120, CW, 100, lab("工作區", "Store：PostgreSQL dp_<key>", "Compose 的輸出；撤回狀態"), store(I))
    V(p, CX - 10, T + 245, CW + 20, 410, "兩端共用", GROUP)
    V(p, CX, T + 280, CW, 85, clab("命名與存放規則", "位置都以 project 的 key 開頭：dp_<key>_<h>；<h> 由「成品@版本/部件」算",
                                   "artifact.publish、publish_parts（照 Q17 的提案實作）；D167"), comp(I))
    V(p, CX, T + 375, CW, 75, clab("必備欄位", "rid、review、state、locators、lineage、lineage_ids、retained；plugin 設定不了",
                                   "D164（已確認；現行不含 lineage_ids）"), comp(CF))
    V(p, CX, T + 460, CW, 85, clab("版本表與目前版指標", "加 snapshot：已確認未實作；artifact_part_versions：已實作；宣告表 artifact_parts、purged_at：未實作",
                                   "control.artifacts、artifact_versions；artifact.resolve；Q17"), comp(I))
    V(p, CX, T + 555, CW, 85, clab("部件間引用的鍵", "refs: [{part, key}]；鍵：節點 key、列 key、檔案 path、段落 key；不跨成品",
                                   "D178 草案（Q8、Q10）"), comp(PR))
    mv = V(p, CX + 30, WY[0] - 10, CW - 60, 75, lab("檢索索引部件", "Milvus", ""), store(I))
    pgs = V(p, CX + 30, WY[1] - 5, CW - 60, 175, lab("表格、關係圖部件", "PostgreSQL", "每個部件版本一個 schema"), store(I))
    mn = V(p, CX + 30, WY[3] + 40, CW - 60, 100, lab("檔案目錄部件", "MinIO", ""), store(I))
    db = V(p, CX, T + 1000 + D2, CW, 120, lab("控制資料庫", "Store：PostgreSQL control", "artifacts、artifact_versions、artifact_part_versions、members、grants；宣告表未實作"), store(I))
    # ---- 取用端 ----
    V(p, 1340, T, 650, BH, "取用端（讀取側）　現行：MCP server（mcp_server）；Access layer（access.query、access.trace）", BOUND)
    RX, RW, TX, TW = 1360, 300, 1700, 270
    r0 = V(p, RX, T + 40, RW, 70, clab("網路介面與身分驗證", "MCP（D179）；身分從 token 取得：待確認", "現行 mcp_server 只走 stdio、沒有權限把關"), comp(CF))
    r1 = V(p, RX, T + 140, RW, 85, clab("身分與許可", "成員與 grant 每次即時查（grant 涵蓋成品的全部部件）；沒上目錄的成品回「不存在」",
                                       "access._is_caller、control.grants；D178 第 (2) 點"), comp(I))
    r2 = V(p, RX, T + 255, RW, 85, clab("解析版本", "跟隨目前版或鎖定「名稱@版本」；已清除回 purged、翻頁記版本為提案",
                                       "artifact.resolve（讀版本表）"), comp(I))
    r3 = V(p, RX, T + 370, RW, 75, clab("驗證請求（指定部件）", "part 是否在該成品、操作是否屬於該部件的型別、名稱與參數", "D172、D178 草案 2.5（提案）"), comp(PR))
    r4 = V(p, RX, T + 470, RW, 75, clab("排除已撤回（可見集合）", "在儲存的查詢裡排除 lineage_ids 與已撤回 id 相交者；指向看不到的目標的 refs 拿掉（Q9 提案）", "D163；formats 的 hidden 參數已有，未接上"), comp(CF))
    V(p, RX - 10, T + 545 + D, RW + 20, 400, "依部件型別的固定查法", GROUP)
    q1 = V(p, RX, WY[0], RW, 56, clab("檢索 search", "BM25＋選填向量；省略 part＝全部檢索索引部件", "access._search、formats；mcp_server.search"), comp(I))
    q2 = V(p, RX, WY[1], RW, 56, clab("表格 select", "篩選、分組、聚合；不支援 join", "formats；mcp_server（無把關）；形狀 D168 提案"), comp(I))
    q3 = V(p, RX, WY[2], RW, 56, clab("關係圖 match、traverse", "找點；沿關係走，深度 1–5", "formats；mcp_server（無把關）；形狀 D168 提案"), comp(I))
    q4 = V(p, RX, WY[3], RW, 56, clab("檔案目錄 list、read", "列一層目錄；讀一個檔", "formats；mcp_server（無把關）；形狀 D168 提案"), comp(I))
    q5 = V(p, RX, WY[4], RW, 56, clab("沿引用走 follow（四種型別）", "沿一筆的 refs，或以鍵查目標部件", "mcp_server.follow（無把關）；Q11 提案"), comp(I))
    r6 = V(p, RX, T + 905 + D2, RW, 70, clab("上限", "每頁 20／最多 100、遍歷 200 個、回應 1 MB、10 秒", "D172（提案）"), comp(PR))
    r7 = V(p, RX, T + 1010 + D2, RW, 110, clab("寫取用紀錄", "每次一筆，被拒、出錯、逾時也記；寫不進去即失敗。現行寫 control.audit；記部件名與型別為提案",
                                          "D174、D175；現行 control.audit"), comp(CF))
    t1 = V(p, TX, T + 140, TW, 100, clab("目錄與描述", "discover：有哪些成品與部件、我有沒有 grant\ndescribe：各部件的表、欄、種類（只算看得到的）",
                                         "mcp_server.discover、describe（無把關）；D169 提案"), comp(I))
    t2 = V(p, TX, T + 270, TW, 100, clab("追溯 trace", "由一筆資料追回上游紀錄與原文位置；現行只在 Milvus 找、不排除已撤回；應找遍全部部件",
                                         "access.trace"), comp(I))
    t3 = V(p, TX, T + 400, TW, 100, clab("合成項目", "聚合、目錄、describe 以同一形狀回傳，附 based_on（參與的資料 id）",
                                         "D170（提案）"), comp(PR))
    cons = V(p, 2030, T + 20, 220, 110, lab("取用方", "External System", "其他團隊的應用、Agent 系統"), ext(I))
    log = V(p, 2030, T + 1000 + D2, 220, 120, lab("取用紀錄", "Store：access_log；已確認、未實作", ""), store(CF))

    # 交付端的連線
    p.edge(owner, c1, "發佈", EI, exit=(1, 0.6), entry=(0, 0.5))
    p.edge(owner, s1, "宣告", EC, exit=(1, 0.15), entry=(0.5, 0), points=[(795, T + 54 - 10)], label_pos=-0.6)
    for a, b, s in [(c1, c2, CF), (c2, c3, CF), (c3, c4, PR), (c4, c5, CF), (c6, c7, CF)]:
        p.edge(a, b, "", ed(s), exit=(0.5, 1), entry=(0.5, 0))
    p.edge(c5, None, "", EC, exit=(0.5, 1), tp=(MX + MW / 2, T + 545 + D))
    p.edge(None, c6, "", EC, sp=(MX + MW / 2, T + 875 + D), entry=(0.5, 0))
    p.edge(s1, c3, "", EC, exit=(0, 0.85), entry=(1, 0.25), points=[(632, T + 135), (632, T + 307)], label_pos=-0.2)
    p.edge(s2, ws, "提交紀錄", EI, exit=(1, 0.3), entry=(0.1, 1), points=[(1021, T + 226)])
    p.edge(ws, c3, "讀現行輸出", EI, exit=(0, 0.4), entry=(1, 0.6), points=[(646, T + 160), (646, T + 346)], label_pos=-0.6)
    p.edge(w1, mv, "", EI, exit=(1, 0.5), entry=(0, 0.5))
    p.edge(w2, pgs, "", EI, exit=(1, 0.5), entry=(0, 0.17))
    p.edge(w3, pgs, "", EI, exit=(1, 0.5), entry=(0, 0.54))
    p.edge(w4, mn, "", EI, exit=(1, 0.5), entry=(0, 0.25))
    p.edge(c7, db, "寫版本、移動 current", EI, exit=(0.5, 1), entry=(0.5, 1), points=[(MX + MW / 2, T + 1165 + D2), (CX + CW / 2, T + 1165 + D2)])
    # 取用端的連線
    p.edge(cons, r0, "請求", EC, exit=(0, 0.5), entry=(1, 0.5), points=[(1960, T + 75)])
    for a, b, s in [(r0, r1, CF), (r1, r2, I), (r2, r3, PR), (r3, r4, PR)]:
        p.edge(a, b, "", ed(s), exit=(0.5, 1), entry=(0.5, 0))
    p.edge(r4, None, "", EC, exit=(0.5, 1), tp=(RX + RW / 2, T + 545 + D))
    p.edge(None, r6, "", EP, sp=(RX + RW / 2, T + 945 + D), entry=(0.5, 0))
    p.edge(r6, r7, "", EC, exit=(0.5, 1), entry=(0.5, 0))
    p.edge(ws, r4, "已撤回的 id", EC, exit=(1, 0.6), entry=(0, 0.5), points=[(1325, T + 180), (1325, T + 507)], label_pos=-0.55)
    p.edge(q1, mv, "", EI, exit=(0, 0.5), entry=(1, 0.5))
    p.edge(q2, pgs, "", EI, exit=(0, 0.5), entry=(1, 0.17))
    p.edge(q3, pgs, "", EI, exit=(0, 0.5), entry=(1, 0.54))
    p.edge(q4, mn, "", EI, exit=(0, 0.5), entry=(1, 0.25))
    p.edge(r7, log, "", EC, exit=(1, 0.5), entry=(0, 0.5))
    legend(p, 40, T + BH + 30, 900, ["元件下方小字：已實作者為程式位置，未實作者為決策或文件出處",
                                  "中間的儲存：左邊的箭頭是交付端寫入，右邊的箭頭是取用端只讀；follow 依目標部件的型別讀對應的儲存（線未畫）",
                                  "抹除、清除舊版、寫入中登記與三個儲存的連線未畫，避免交錯；它們都只由交付端執行"])
    return p



# ======================================================================
def page3():
    p = Page("3 資料流與信任邊界")
    y0 = title(p, LX, 20, 2240, "成品管理系統 3：資料流與信任邊界",
               "紅色實線是帶知識內容的流，灰色虛線是控制與授權的流，紅色虛線框是信任邊界。編號沿用 architecture/README.md 第 3 節（4、5、6、7、8、15、16、17、S3、S4），"
               "本頁新增的以 M 開頭。每條跨越信任邊界的流在右側表中列出檢查點。")
    T = y0 + 30
    V(p, 40, T + 250, 330, 330, "pipeline 提供者的環境（每個服務各一）", TRUST)
    V(p, 430, T, 1240, 1000, "平台（平台團隊的程式；只有這裡持有儲存帳號）", TRUST)
    V(p, 1730, T + 180, 300, 200, "取用方（另一個團隊或其他應用）", TRUST)
    V(p, 1060, T + 1060, 330, 150, "Model 服務（平台外）", TRUST.replace("verticalAlign=top", "verticalAlign=bottom"))
    owner = V(p, 60, T + 60, 280, 80, "<b>pipeline 提供者</b>", ENTITY)
    svc = V(p, 80, T + 330, 260, 150, "<b>自架 plugin 服務</b><br>（最小版本已實作）<br>可做 Compose", PROC)
    pl = V(p, 470, T + 400, 210, 120, "<b>Pipeline 服務</b><br>執行與提交", PROC)
    dv = V(p, 560, T + 170, 260, 130, "<b>交付端</b><br>發佈", PROC)
    ac = V(p, 1250, T + 170, 260, 130, "<b>取用端</b><br>Access layer", PROC)
    gw = V(p, 900, T + 400, 240, 110, "<b>模型閘道</b>", PROC)
    db = V(p, 890, T + 40, 300, 80, "<b>控制資料庫</b><br>成員、grant、版本與目前版", DSTORE)
    ws = V(p, 470, T + 830, 260, 90, "<b>工作區</b><br>紀錄、撤回狀態", DSTORE)
    sv = V(p, 830, T + 830, 340, 90, "<b>成品儲存</b>（每個部件一個位置）<br>檢索索引（Milvus）；表格、關係圖（PostgreSQL）、<br>檔案目錄（MinIO）", DSTORE)
    log = V(p, 1280, T + 830, 260, 90, "<b>取用紀錄（access_log）</b><br>已確認、未實作", DSTORE_CONF)
    cons = V(p, 1750, T + 230, 260, 100, "<b>其他團隊的應用、Agent 系統</b>", ENTITY)
    model = V(p, 1090, T + 1090, 270, 70, "<b>Model 服務</b><br>embedding", ENTITY)

    p.edge(owner, dv, "M1 發佈、宣告成品（部件清單）", F_CTRL, exit=(1, 0.5), entry=(0.5, 0), points=[(690, T + 100)], label_pos=0.05)
    p.edge(pl, svc, "S3、S4（最小版本已實作）", F_CONTENT.replace("fontColor=#8F1D1D", "fontColor=#5B3A7E") + "startArrow=blockThin;startFill=1;",
           exit=(0, 0.5), entry=(1, 0.5), points=[(400, T + 460), (400, T + 405)])
    p.edge(pl, ws, "5 紀錄", F_CONTENT, exit=(0.5, 1), entry=(0.3, 0))
    p.edge(ws, dv, "M2 Compose 的輸出", F_CONTENT, exit=(0.85, 0), entry=(0.55, 1), points=[(700, T + 650)], label_pos=0.2)
    p.edge(dv, sv, "6 成品版本", F_CONTENT, exit=(0.85, 1), entry=(0.15, 0), points=[(781, T + 760), (881, T + 760)], label_pos=-0.2)
    p.edge(dv, db, "M3 登記版本、目前版", F_CTRL, exit=(0.8, 0), entry=(0, 0.5), points=[(768, T + 80)])
    p.edge(dv, gw, "4 chunk 文字", F_CONTENT, exit=(1, 0.75), entry=(0, 0.5), points=[(860, T + 267), (860, T + 455)], label_pos=0.3)
    p.edge(gw, model, "4、17（embedding）", F_CONTENT, exit=(1, 0.5), entry=(0.5, 0), points=[(1225, T + 455)], label_pos=0.15)
    p.edge(db, ac, "M5 成員、grant、版本", F_CTRL, exit=(1, 0.5), entry=(0.5, 0), points=[(1380, T + 80)])
    p.edge(ac, gw, "17 查詢文字", F_CONTENT, exit=(0, 0.75), entry=(0.7, 0), points=[(1068, T + 267)])
    p.edge(sv, ac, "7 項目", F_CONTENT, exit=(0.85, 0), entry=(0.2, 1), points=[(1119, T + 720), (1302, T + 720)], label_pos=0.3)
    p.edge(ac, log, "16 查詢內容、回傳項目的 id\n（已確認、未實作）", F_CONTENT.replace("#B85450", "#2E7D32").replace("fontColor=#8F1D1D", "fontColor=#1B5E20") + "dashed=1;",
           exit=(0.5, 1), entry=(0.38, 0), label_pos=0.45, label_off=(80, 0))
    p.edge(ws, ac, "15 已撤回的 id（已確認、未實作）", F_CTRL.replace("#A0A0A0", "#2E7D32").replace("fontColor=#828282", "fontColor=#1B5E20"),
           exit=(0.5, 1), entry=(1, 0.5), points=[(600, T + 970), (1600, T + 970), (1600, T + 235)], label_pos=-0.3)
    p.edge(cons, ac, "M4 請求（查詢文字、條件）", F_CONTENT, exit=(0, 0.2), entry=(1, 0.2))
    p.edge(ac, cons, "8 envelope（每筆帶出處）", F_CONTENT, exit=(1, 0.8), entry=(0, 0.8))

    rows = [("流", "內容", "從 → 到", "跨越的邊界與檢查點"),
            ("M1", "發佈、宣告成品（名稱與部件清單）的指令（不含內容）", "pipeline 提供者 → 交付端", "現行不檢查呼叫者；誰可以觸發發佈待決（design-notes 第 12 節）"),
            ("S3", "POST /run 的請求：輸入紀錄、來源檔（提案）", "Pipeline 服務 → 自架服務", "只送啟用該服務的 project（D158，提案）；送進去就收不回"),
            ("S4", "回應：紀錄（core/chunk@0、core/row@0 等），每筆帶依據", "自架服務 → Pipeline 服務",
             "沒有依據不提交、core type 依 schema 驗證（內建路徑已實作）；output_types、64 MB 上限、版本與註冊相符（提案）"),
            ("4、17", "發佈時的 chunk 文字；查詢文字", "模型閘道 → Model 服務", "gateway_log 記 project 與 model；17 計入調取 project"),
            ("M4", "請求：查詢文字、條件值", "取用方 → 取用端",
             "Access layer：成員與 grant 每次即時查、不洩漏未上目錄的成品（已實作）；身分現行是字串，驗證待確認。MCP 示範：stdio、不查 grant、不記取用紀錄"),
            ("8", "envelope：內容與出處", "取用端 → 取用方",
             "排除已撤回（已確認、未實作）；上限與分頁（提案）；寫取用紀錄（16）。交出去後平台收不回"),
            ]
    table(p, 1730, T + 420, [60, 150, 130, 210], rows, title_="跨越信任邊界的流與檢查點")
    p.vertex(1730, T + 1010, 550, 60,
             "同一個邊界內的流（5、6、7、15、16、M2、M3、M5）不跨信任邊界；6 的檢查為版本不可變、跨筆檢查（提案）與部件間引用檢查（publish_parts 已實作），7 只讀，15 只帶 id 不帶內容。",
             SUB)
    legend(p, 40, T + 1060, 900, ["<font color='#B85450'>━ 紅色實線：帶知識內容的流；┄ 紅色虛線框：信任邊界</font>",
                                  "<font color='#828282'>┄ 灰色虛線：控制與授權的流</font>",
                                  "流的狀態：綠色或標「已確認、未實作」＝已確認未實作；標「提案」＝提案"])
    return p


def table(p, x, y, widths, rows, title_="", states=None, size=11):
    """以矩形格子畫表格；states[i] 為第 i 列（不含表頭）的狀態，套在第一格與最後一格的框線。"""
    if title_:
        p.vertex(x, y, sum(widths), 24, title_, TITLE.replace("fontSize=16", "fontSize=13"))
        y += 28
    for r, row in enumerate(rows):
        hh = max(lines_needed(str(c), w - 12, size) for c, w in zip(row, widths)) * 15 + 12
        cx = x
        for k, (c, w) in enumerate(zip(row, widths)):
            if r == 0:
                st_ = HEAD
            else:
                st_ = CELL
                s = states[r - 1] if states else I
                if s and k in (0, len(row) - 1):
                    st_ = CELL.replace("strokeColor=#B0B0B0", "strokeColor=" + ("#2E7D32" if s == C else "#7A4FA0") + ";dashed=1;strokeWidth=2") \
                        .replace("fontColor=#222222", "fontColor=" + ("#1B5E20" if s == C else "#3B2557"))
                elif not s and k in (0, len(row) - 1):
                    st_ = CELL.replace("fillColor=#ffffff", "fillColor=#E3F2FB").replace("strokeColor=#B0B0B0", "strokeColor=#2086C9")
            p.vertex(cx, y, w, hh, str(c), st_ + f"fontSize={size};")
            cx += w
        y += hh
    return y


# ======================================================================
def page4():
    p = Page("4 兩個介面一覽")
    y0 = title(p, LX, 20, 2100, "成品管理系統 4：交付介面與取用介面的操作一覽",
               "每列第一格與「現況」格的框線表示現況（藍底實線＝已實作；綠色虛線＝已確認、未實作；紫色虛線＝提案、待確認）。"
               "取用介面的每個操作都帶呼叫者身分（principal、access_project、on_behalf_of），回傳一律 {status, items}，每筆是同一個 envelope（A1 7.1）。"
               "依據：artifact-management 第 3、5 節；define-artifact-formats design 2、7、8、11；access-four-formats design 2、3、7、8；A1 6、7.3；D178；docs/archive/composite-artifact-impact.md 第 2 節（草案）；artifact.py、formats.py、mcp_server.py、access.py。")
    W = [190, 160, 470, 440, 330]
    rows = [("操作", "誰呼叫", "輸入", "輸出", "現況"),
            ("Compose 回傳紀錄\n（內建 run()，或自架服務的 POST /run 回應）", "pipeline 提供者的加工流程",
             "該處理單位的輸入紀錄（自架服務：隨請求帶去）",
             "紀錄：core/chunk@0、core/row@0、core/file@0、core/graph.node@0、core/graph.edge@0，每筆帶依據；平台配發 id、算出處後提交到工作區",
             "回傳與提交的機制已實作；四種紀錄類型已實作，由 publish_parts 發佈（D164）；服務協定有最小版本（services.py，D161）"),
            ("宣告成品 define", "pipeline 提供者", "project、名稱 <project>/<自訂>、部件清單：每個部件的名稱、型別、composer（選填 label）",
             "登記成品與部件（control.artifacts；部件表 artifact_parts 為提案）",
             "宣告表：已確認、未實作（D178）\nlabel 與表的形狀：提案（Q6、Q17）\n現行：部件清單是 publish_parts 的參數"),
            ("發佈 publish", "pipeline 提供者（誰能觸發待決）", "現行：project、成品名稱；設計：只給 project，一次發佈該 project 宣告的全部成品",
             "各成品的新版本，含全部部件（同一快照）；或拒絕：有待處理單位、跨筆檢查不合格（提案）、部件間引用不存在、快照變動作廢",
             "已實作：publish 只收 <project>/chunks；publish_parts（最小版本）逐部件寫入、檢查引用、失敗時刪掉已建位置；都不檢查呼叫者。成品內同一快照、一起換版：已確認、未實作（D165、D178）；跨成品同一快照待確認（Q5）"),
            ("清除舊版 purge", "未定", "成品名稱、版本", "刪除該版本全部部件的位置、記 purged_at；之後查這版回 purged；不能清目前版",
             "提案（D167）"),
            ("抹除 erase（安全性撤回）", "平台（安全性撤回時；由誰觸發未定）", "project、受影響的紀錄 id", "每個未清除的版本刪掉 lineage_ids 相交的資料",
             "已確認、未實作（A1 1.6、D163）"),
            ]
    states = [I, CF, I, PR, CF]
    y = table(p, LX, y0 + 40, W, rows, title_="交付介面（pipeline 提供者那一側；寫入側）", states=states)
    rows2 = [("操作", "適用部件型別", "輸入（請求另帶 part：提案）", "輸出", "現況"),
             ("search 檢索", "檢索索引", "artifacts（可多個；空＝全部有 grant 的）、part（選填；省略＝全部檢索索引部件）、text、top_k（現行預設 5；提案上限 50）", "最相關的幾段，每筆一個 envelope（提案加 artifact.part）",
              "已實作（access.query）；排除已撤回：已確認、未實作；上限：提案"),
             ("trace 追溯", "全部（現行只限檢索索引）", "item_id", "上游紀錄（id、type、rev）與原文位置",
              "已實作（access.trace）：只在 Milvus 找、不排除已撤回；應找遍全部部件（D178 草案）"),
             ("discover 查目錄", "全部", "filter：名稱包含", "有 grant 的成品與已上目錄的成品（名稱、部件清單〔名稱、型別〕、所屬 project、granted）",
              "MCP 示範已實作（無把關）；形狀是提案（D169；部件清單 Q12）"),
             ("describe 看概要", "全部", "artifact、part（選填）", "一筆合成項目：部件清單與各部件的表與欄、節點與關係種類、檔案數、切塊數與自訂鍵（只算看得到的）", "MCP 示範已實作（無把關）；形狀是提案（D169、D170）"),
             ("select 篩選統計", "表格", "artifact、table、columns、where、group_by、aggregate、order_by、limit、cursor",
              "每列一筆；分組時每組一筆合成項目（附 based_on）", "MCP 示範已實作（無把關）；形狀是提案（D168）；原則已確認（D166）"),
             ("list 列目錄", "檔案目錄", "artifact、prefix、limit、cursor", "該層每個檔一筆；子目錄為合成項目", "MCP 示範已實作（無把關）；形狀是提案（D168）"),
             ("read 讀檔", "檔案目錄", "artifact、path、offset", "一段文字（最多 10 萬字元）；二進位檔只回中繼資料", "MCP 示範已實作（無把關）；形狀是提案（D168）"),
             ("match 找點", "關係圖", "artifact、kind、props、limit、cursor", "每個節點一筆", "MCP 示範已實作（無把關）；形狀是提案（D168）"),
             ("traverse 沿關係走", "關係圖", "artifact、start、direction、edge_kinds、node_kinds、depth（1–5）",
              "走到的節點與邊各一筆；超過 200 個回 truncated", "MCP 示範已實作（無把關）；形狀是提案（D168）"),
             ("follow 沿引用走", "全部", "artifact、part、item_id 與 to（沿該筆的 refs），或 key（以鍵查）",
              "目標部件中該鍵看得到的項目，每筆一個 envelope", "MCP 示範已實作（無把關）；形狀是提案（Q11）"),
             ]
    states2 = [I, I, I, I, I, I, I, I, I, I]
    y = table(p, LX, y + 40, W, rows2, title_="取用介面（取用方那一側；讀取側）", states=states2)
    note(p, LX, y + 20, 1590,
         "• 取用介面的網路形式定為 MCP（D179），身分驗證待確認。現行 mcp_server 只走 stdio、供本機示範，沒有權限把關、不記取用紀錄；Access layer 仍是平台行程內的 Python 函式，呼叫者身分是字串。\n"
         "• 所有取用操作共用同一條把關順序：身分與 grant → 解析版本 → 驗證請求 → 排除已撤回 → 呼叫者的條件 → 分組聚合 → 排序分頁 → 寫取用紀錄（D172，提案；見 sequence-1-query）。\n"
         "• 指定部件（D178 草案 2.5，提案）：search 以外的操作，成品只有一個該型別的部件時可省略 part，否則必填；op 與部件的型別不符回 bad_request。grant 涵蓋成品的全部部件（已確認）。\n"
         "• 狀態值：現行 ok、no_grant、not_found；提案另有 purged、bad_request、too_large、timeout。")
    legend(p, LX, y + 110, 760)
    return p


def note(p, x, y, w, text, prop=False):
    n = sum(lines_needed(t, w - 16, 11) for t in text.split("\n"))
    sty = pick(prop, NOTE, NOTE.replace("strokeColor=#A0A0A0", "strokeColor=#7A4FA0;dashed=1").replace("fontColor=#404040", "fontColor=#3B2557").replace("fillColor=#F7F7F7", "fillColor=#FBF8FD"))
    return p.vertex(x, y, w, n * 15 + 14, text, sty)


# ======================================================================
def page5():
    p = Page("5 發佈失敗時的處理")
    y0 = title(p, LX, 20, 1900, "成品管理系統 5：發佈在哪一步失敗、留下什麼",
               "左邊是設計中的發佈步驟（D165、D178，已確認、未實作；現行 publish_parts 有第 4、5、7 步，第 5 步失敗時刪掉已建的位置）；右邊是每一步失敗時的結果。一份成品有多個部件，第 5 步逐部件寫入，要建的位置隨部件數增加。"
               "共同點：版本紀錄與 current 最後才寫，所以取用方不會讀到寫一半的版本。缺口：跨部件、跨三個儲存的寫入不是原子操作，行程當掉會留下沒人知道的位置（artifact-management 4.6）。"
               "依據：define-artifact-formats design 8 與 Risks；artifact-management 4.6；design-notes 第 12 節；docs/archive/composite-artifact-impact.md 2.3、2.4；artifact.publish、publish_parts。")
    T = y0 + 40
    SX_, SWD, OX, OW = LX + 20, 380, LX + 560, 560
    steps = [
        ("1 檢查待處理單位", "pipeline.pending(project) 不為空就拒絕", CF,
         "拒絕，列出待處理的（plugin, 處理單位）。\n留下：無。目前版：不動。", CF),
        ("2 取快照 S1", "記下此刻全部現行紀錄的（id, rev）", CF,
         "文件沒有寫這一步失敗時怎麼辦（尚未設計）。\n推論：還沒建任何儲存位置、current 最後才動，所以目前版不動。", CF),
        ("3 讀輸出、補必備欄位、跨筆檢查", "跨筆檢查：同欄型別、路徑不重複、邊的兩端（D167，提案）", PR,
         "不合格：整次拒絕，列出違反處。\n留下：無（還沒建任何位置）。目前版：全部不動。", PR),
        ("4 部件間引用檢查", "每個 refs 指到的部件在本次宣告中、且有這個鍵（publish_parts 已實作；refs 的表示法仍是提案）", I,
         "不合格：整次拒絕，列出違反的引用。\n留下：無（在紀錄上檢查，還沒建任何位置）。目前版：全部不動。", I),
        ("5 逐部件寫入", "每個部件寫到自己的位置：Milvus collection、PostgreSQL schema 或 MinIO 前綴\n現行：publish_parts 逐部件寫入", I,
         "缺口：寫到某個部件時出錯或行程當掉，已建好的部件位置留下，沒有任何紀錄指向它們，之後也清不掉；安全性撤回也找不到它們。\n目前版：不動。"
         "現行 publish_parts：出錯時刪掉已建的位置；行程當掉時仍留下孤兒", I),
        ("6 再取快照 S2 比對", "不同表示期間有新的提交", CF,
         "不同：刪掉這次建的全部部件位置，整次作廢。\n留下：無（刪除途中當掉則同第 5 步的缺口）。目前版：不動。", CF),
        ("7 同一交易：寫版本、移動 current", "版本記 snapshot；每個部件記位置、composer、cfg\n現行 publish_parts：寫 version 與每個部件的位置、composer、label，移動 current", I,
         "交易失敗（例如兩次發佈同時進行，版本號以「現有版本數＋1」產生而撞號）：交易回滾，目前版不動；已寫好的位置成為孤兒。", I),
    ]
    y = T
    prev, outs = None, []
    for name, desc, s, out, os_ in steps:
        hh = 90
        b = V(p, SX_, y, SWD, hh, clab(name, desc), comp(s))
        n = sum(lines_needed(t, OW - 16, 11) for t in out.split("\n"))
        oh = max(hh, n * 15 + 16)
        o = note(p, OX, y + (hh - oh) / 2 if oh <= hh else y, OW, out, prop=(os_ == PR))
        outs.append(o)
        p.edge(b, o, "失敗時", ed(s), exit=(1, 0.5), entry=(0, 0.5) if oh <= hh else (0, hh / 2 / oh))
        if prev is not None:
            p.edge(prev, b, "", ed(s), exit=(0.5, 1), entry=(0.5, 0))
        prev = b
        y += max(hh, oh) + 40
    ok = V(p, SX_ + 90, y, 200, 50, "<b>完成</b>：取用方開始讀新版本", comp(I))
    p.edge(prev, ok, "", EI, exit=(0.5, 1), entry=(0.5, 0))
    fx = OX + OW + 130
    fix = V(p, fx, T + 540, 420, 170, clab("建議的最小補法（待需求方決定）",
                                            "• 寫入任何位置前，先在控制資料庫登記這次的版本與位置（登記時取號，避免撞號）\n"
                                            "• 成功後標為完成；失敗或作廢時依登記清除\n"
                                            "• 另有定期清理：刪掉逾時未完成的登記所指的位置",
                                            "artifact-management 4.6；design-notes 第 12 節；define-artifact-formats Risks（control.publish_attempts）"), comp(PR))
    p.edge(fix, outs[4], "補第 5–7 步\n的缺口", EP, exit=(0, 0.3), entry=(1, 0.5), label_pos=-0.4)
    note(p, fx, T + 770, 420,
         "• 撤回不經發佈：一般撤回在查詢時依出處排除，不改任何版本；見 swimlane-4-withdraw、sequence-1-query。\n"
         "• 發佈成功的順序見 sequence-5-publish-formats；版本的狀態見 state-4-artifact-version；一份成品的組成見 artifact-6-composition。")
    legend(p, fx, T + 920, 420)
    return p

# ======================================================================
def page6():
    p = Page("6 一份成品的組成")
    y0 = title(p, LX, 20, 2100, "成品管理系統 6：一份成品的組成（GraphRAG 例子：平台實跑的 graphrag-demo/graphrag，樣本為合成資料）",
               "一份成品（artifact）是若干成品部件（part）的組合；四種型別（檢索索引、表格、檔案目錄、關係圖）是部件的基本型別。"
               "已確認（D178，2026-12-10）：同型別可有多個部件、各有名稱；grant 只到成品；部件之間可以互相引用，發佈時由平台檢查，不合格整次不上架；不做成品樣板。"
               "本頁的五個部件由 samples/graphrag/e2e.py 以 artifact.publish_parts 發佈（最小版本）。部件的 label、refs 的表示法、位置的命名、follow 查法已照草案實作，仍待確認（design-notes 第 12 節 Q6–Q17）。")
    T = y0 + 40
    owner = V(p, 50, T + 60, 200, 150, lab("pipeline 提供者", "Person", "給出部件清單\n（不做樣板）"), PERSON)
    V(p, 310, T, 1460, 350, "成品 graphrag-demo/graphrag　版本與部件位置已實作（publish_parts）；grant、catalog 以整份成品為單位（已確認、未實作）", BOUND.replace("strokeColor=#0D5091;fontColor=#0D5091;", "strokeColor=#2E7D32;fontColor=#1B5E20;strokeWidth=2;"))
    PW, PH, PY = 260, 180, T + 120
    PX = [330, 615, 900, 1185, 1470]
    parts = [("passages", "檢索索引", "core.compose.chunks（內建）", "原文段落，一頁一段（19 段）"),
             ("communities", "檢索索引", "core.compose.graphrag（label communities）", "每頁一群的摘要（12 段）"),
             ("entities", "關係圖", "core.compose.graphrag", "實體與文件的點（18 個）、co_occurs 與 mentioned_in 的邊（43 條）"),
             ("attributes", "表格", "core.compose.graphrag", "頁裡表格的每個資料列（28 列、7 張表）"),
             ("sources", "檔案目錄", "core.compose.graphrag", "每份來源文件一個 Markdown 檔（2 個）")]
    pb = [V(p, x, PY, PW, PH, clab(f"部件 {n}", f"型別：{t}\ncomposer：{c}\n內容：{d}"), comp(I)) for x, (n, t, c, d) in zip(PX, parts)]
    # 部件間引用
    p.edge(pb[1], pb[2], "refs", EC, exit=(1, 0.5), entry=(0, 0.5))
    p.edge(pb[2], pb[3], "refs", EC, exit=(1, 0.5), entry=(0, 0.5))
    p.edge(pb[2], pb[4], "refs", EC, exit=(0.5, 0), entry=(0.5, 0), points=[(PX[2] + PW / 2, PY - 30), (PX[4] + PW / 2, PY - 30)], label_pos=0)
    p.edge(owner, None, "publish_parts(部件清單)", EC, exit=(1, 0.2), tp=(310, T + 90), label_pos=0, label_off=(0, -14))
    # 儲存
    SY = T + 470
    MX0, MW0, GX0, GW0, FX0, FW0 = 330, 470, 840, 490, 1370, 390
    mv = V(p, MX0, SY, MW0, 150, lab("Milvus", "Store：檢索索引部件；每個部件一個 collection",
                                      "collection dp_<key>_<h1>（passages）\ncollection dp_<key>_<h2>（communities）\n現行只建 BM25，不建語意向量"), store(I))
    pg = V(p, GX0, SY, GW0, 150, lab("PostgreSQL", "Store：表格、關係圖部件；每個部件一個 schema",
                                       "schema dp_<key>_<h3>（entities）：items、nodes、edges\nschema dp_<key>_<h4>（attributes）：items、tbl_<表頭的雜湊>"), store(I))
    mn = V(p, FX0, SY, FW0, 150, lab("MinIO", "Store：檔案目錄部件；每個部件一個前綴", "dp-<key>/artifacts/<h5>/ 與 index.json（sources）"), store(I))
    for k, (tgt, sx, sw) in enumerate([(mv, MX0, MW0), (mv, MX0, MW0), (pg, GX0, GW0), (pg, GX0, GW0), (mn, FX0, FW0)]):
        p.edge(pb[k], tgt, "", EP, exit=(0.5, 1), entry=(round((PX[k] + PW / 2 - sx) / sw, 4), 0))
    # 取用方
    cons = V(p, 1870, T + 110, 290, 160, lab("取用方", "External System", "例如另一個團隊的 agent。設計：有這份成品的 grant 時五個部件都讀得到，沒有就一個都讀不到。現行 MCP 示範沒有權限把關"), ext(I))
    p.edge(cons, None, "grant", EC, exit=(0, 0.5), tp=(1770, T + 190))
    # 說明
    NY = SY + 200
    note(p, LX, NY, 1000,
         "• 引用（refs）：communities 的一段摘要 → entities 的點（例如 lot:LT-24107）；entities 的點 → attributes 的列（例如 v_…/p4/r2）與 sources 的檔；文件點 doc:<來源 id> → 它的檔。"
         "passages 由內建切塊產生，不帶 refs、也沒有可被引用的 key（Q20，待確認）。\n"
         "• 發佈時的引用檢查（publish_parts 已實作）：被引用的部件在同一份成品的本次部件清單中、且有這個鍵；任一不存在，整次發佈被拒，不建任何位置。不能跨成品引用（Q10，提案）。\n"
         "• 撤回之後（Q9，提案，未實作）：取用時目標全部看不到的引用從回傳的 refs 拿掉，不透露被撤回的鍵。\n"
         "• 版本：一個版本包含全部部件的位置（已實作）；全部部件取同一快照、一起換版（已確認、未實作）；同一 project 的多份成品是否也同一快照待確認（Q5）。\n"
         "• 位置命名（Q17，提案，publish_parts 照它實作）：<hN> 為 sha1(\"graphrag-demo/graphrag@<版本>/<部件名>\") 的前 10 碼，箭頭為紫色虛線。", prop=False)
    note(p, LX + 1040, NY, 1050,
         "<一個典型的取用順序>（MCP 工具；docs/interfaces/graphrag-end-to-end.md 第 4 節有實際輸出）\n"
         "1. search（part = communities）找到相關的群組摘要\n"
         "2. follow（沿那一筆的 refs 到 entities）\n"
         "3. traverse（part = entities）沿關係走\n"
         "4. select（part = attributes）讀屬性；read（part = sources）讀原文\n"
         "設計上每一步都走完整的把關、各記一筆取用紀錄（未實作）。請求指定部件與 envelope 加部件名仍是草案（docs/archive/composite-artifact-impact.md 2.5）。", prop=True)
    legend(p, LX, NY + 140, 780, ["<font color='#1B5E20'>綠色虛線外框：一份成品（grant、版本的單位）；綠色虛線箭頭：部件間引用（publish_parts 已檢查；表示法提案）</font>",
                                   "<font color='#5B3A7E'>紫色虛線箭頭：部件寫到的位置（命名為草案，publish_parts 照它實作）</font>"])
    return p


pages = [(page1, "artifact-1-overview"), (page2, "artifact-2-components"), (page3, "artifact-3-dataflow"),
         (page4, "artifact-4-interfaces"), (page5, "artifact-5-publish-failure"),
         (page6, "artifact-6-composition")]

if __name__ == "__main__":
    xml = '<mxfile host="drawio" type="device">' + "".join(f().xml() for f, _ in pages) + '</mxfile>'
    (OUT / "artifact-system.drawio").write_text(xml, encoding="utf-8")
    for i in [int(a) for a in sys.argv[1:]] or range(len(pages)):
        subprocess.run([DRAWIO, "-x", "-f", "png", "-s", "2", "-b", "20", "-p", str(i), "-o", str(PNG / f"{pages[i][1]}.png"),
                        str(OUT / "artifact-system.drawio")], check=True, capture_output=True)
        print(pages[i][1])
