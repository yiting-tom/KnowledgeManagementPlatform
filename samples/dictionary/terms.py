"""合成的詞條表（45 個 concept）與合成的保養紀錄。詞條取自 samples/gen_sample*.py 出現的縮寫與用語，不含真實資料。

`deck(path, tables)` 把表格寫成 pptx：每張投影片一個標題與一張表。平台照一般文件處理它（Extract → Densify → Compose）。
"""
from pptx import Presentation
from pptx.util import Inches, Pt

# 代號, 中文名, 英文名, 類別
CONCEPTS = [
    ("c:system", "製造資訊系統", "Manufacturing IT system", "system"),
    ("c:mes", "製造執行系統", "Manufacturing Execution System", "system"),
    ("c:eap", "設備自動化程式", "Equipment Automation Program", "system"),
    ("c:process-control", "製程管制", "Process Control", "method"),
    ("c:spc", "統計製程管制", "Statistical Process Control", "method"),
    ("c:fdc", "故障偵測與分類", "Fault Detection and Classification", "method"),
    ("c:ooc", "管制外", "Out of Control", "event"),
    ("c:ocap", "管制外處置計畫", "Out of Control Action Plan", "method"),
    ("c:control-limit", "管制界限", "Control Limit", "parameter"),
    ("c:ucl", "管制上限", "Upper Control Limit", "parameter"),
    ("c:lcl", "管制下限", "Lower Control Limit", "parameter"),
    ("c:cl", "中心線", "Center Line", "parameter"),
    ("c:usl", "規格上限", "Upper Spec Limit", "parameter"),
    ("c:maintenance", "設備維護", "Equipment Maintenance", "activity"),
    ("c:pm", "預防保養", "Preventive Maintenance", "activity"),
    ("c:pm-person", "專案經理", "Project Manager", "role"),
    ("c:seal-replace", "密封件更換", "Seal Replacement", "activity"),
    ("c:seasoning", "腔體調機", "Chamber Seasoning", "activity"),
    ("c:etcher", "蝕刻機台", "Etcher", "equipment"),
    ("c:chamber", "腔體", "Process Chamber", "equipment"),
    ("c:lid", "腔體上蓋", "Chamber Lid", "equipment"),
    ("c:o-ring", "O 形環", "O-ring", "part"),
    ("c:fkm", "氟橡膠", "Fluoroelastomer", "material"),
    ("c:chamber-param", "腔體參數", "Chamber Parameter", "parameter"),
    ("c:ch-press", "腔體壓力", "Chamber Pressure", "parameter"),
    ("c:tv-pos", "節流閥位置", "Throttle Valve Position", "parameter"),
    ("c:leak-rate", "漏率", "Leak Rate", "parameter"),
    ("c:defect", "缺陷", "Defect", "defect"),
    ("c:particle", "微粒", "Particle", "defect"),
    ("c:scratch", "刮傷", "Scratch", "defect"),
    ("c:residue", "殘留", "Residue", "defect"),
    ("c:metrology", "量測與分析", "Metrology and Analysis", "method"),
    ("c:sem", "掃描式電子顯微鏡", "Scanning Electron Microscope", "method"),
    ("c:tem", "穿透式電子顯微鏡", "Transmission Electron Microscope", "method"),
    ("c:cd", "關鍵尺寸", "Critical Dimension", "parameter"),
    ("c:problem-solving", "問題處理", "Problem Solving", "method"),
    ("c:rca", "根本原因分析", "Root Cause Analysis", "method"),
    ("c:8d", "8D 報告", "8D Report", "method"),
    ("c:ca", "矯正措施", "Corrective Action", "method"),
    ("c:pa", "預防措施", "Preventive Action", "method"),
    ("c:lot-disposition", "批處置", "Lot Disposition", "activity"),
    ("c:hold", "扣留", "Hold", "activity"),
    ("c:release", "放行", "Release", "activity"),
    ("c:rework", "重工", "Rework", "activity"),
    ("c:yield", "良率", "Yield", "parameter"),
]

# 代號, alias, lang, kind, primary。label 由 Compose 自動加上。PM 有兩個意思：主要的意思是預防保養
ALIASES = [
    ("c:mes", "MES", "en", "abbr", ""), ("c:eap", "EAP", "en", "abbr", ""), ("c:spc", "SPC", "en", "abbr", ""),
    ("c:fdc", "FDC", "en", "abbr", ""), ("c:fdc", "故障偵測", "zh", "synonym", ""),
    ("c:ooc", "OOC", "en", "abbr", ""), ("c:ooc", "out-of-control", "en", "synonym", ""), ("c:ooc", "超出管制", "zh", "synonym", ""),
    ("c:ocap", "OCAP", "en", "abbr", ""), ("c:ucl", "UCL", "en", "abbr", ""), ("c:lcl", "LCL", "en", "abbr", ""),
    ("c:cl", "CL", "en", "abbr", ""), ("c:usl", "USL", "en", "abbr", ""),
    ("c:pm", "PM", "en", "abbr", "Y"), ("c:pm", "保養", "zh", "synonym", ""), ("c:pm-person", "PM", "en", "abbr", ""),
    ("c:seal-replace", "更換 O-ring", "zh", "synonym", ""), ("c:seal-replace", "replace seal", "en", "synonym", ""),
    ("c:seasoning", "seasoning", "en", "synonym", ""),
    ("c:etcher", "蝕刻機", "zh", "synonym", ""), ("c:etcher", "etch tool", "en", "synonym", ""),
    ("c:chamber", "chamber", "en", "synonym", ""), ("c:chamber", "CH", "en", "abbr", ""), ("c:lid", "lid", "en", "synonym", ""),
    ("c:o-ring", "O 型環", "zh", "synonym", ""), ("c:o-ring", "seal", "en", "synonym", ""), ("c:fkm", "FKM", "en", "abbr", ""),
    ("c:ch-press", "CH_PRESS", "en", "abbr", ""), ("c:ch-press", "pressure", "en", "synonym", ""), ("c:ch-press", "壓力", "zh", "synonym", ""),
    ("c:tv-pos", "TV_POS", "en", "abbr", ""),
    ("c:leak-rate", "leak", "en", "synonym", ""), ("c:leak-rate", "洩漏率", "zh", "synonym", ""), ("c:particle", "顆粒", "zh", "synonym", ""),
    ("c:sem", "SEM", "en", "abbr", ""), ("c:tem", "TEM", "en", "abbr", ""), ("c:cd", "CD", "en", "abbr", ""),
    ("c:rca", "RCA", "en", "abbr", ""), ("c:rca", "Why-Why", "en", "synonym", ""), ("c:rca", "5 Why", "en", "synonym", ""),
    ("c:8d", "8D", "en", "abbr", ""), ("c:ca", "CA", "en", "abbr", ""), ("c:pa", "PA", "en", "abbr", ""),
    ("c:hold", "auto hold", "en", "synonym", ""), ("c:yield", "YE", "en", "abbr", ""),
]

RELATIONS = [  # 起點, kind, 終點。broader 是下位 → 上位
    *[(c, "broader", "c:system") for c in ("c:mes", "c:eap")],
    *[(c, "broader", "c:process-control") for c in ("c:spc", "c:fdc")],
    *[(c, "broader", "c:control-limit") for c in ("c:ucl", "c:lcl", "c:cl", "c:usl")],
    *[(c, "broader", "c:maintenance") for c in ("c:pm", "c:seal-replace", "c:seasoning")],
    *[(c, "broader", "c:chamber-param") for c in ("c:ch-press", "c:tv-pos", "c:leak-rate")],
    *[(c, "broader", "c:defect") for c in ("c:particle", "c:scratch", "c:residue")],
    *[(c, "broader", "c:metrology") for c in ("c:sem", "c:tem", "c:cd")],
    *[(c, "broader", "c:problem-solving") for c in ("c:rca", "c:8d", "c:ca", "c:pa", "c:ocap")],
    *[(c, "broader", "c:lot-disposition") for c in ("c:hold", "c:release", "c:rework")],
    ("c:chamber", "part_of", "c:etcher"), ("c:lid", "part_of", "c:chamber"), ("c:o-ring", "part_of", "c:lid"),
    ("c:ooc", "related", "c:ocap"), ("c:ooc", "related", "c:control-limit"), ("c:fdc", "related", "c:ooc"),
    ("c:seal-replace", "related", "c:o-ring"), ("c:o-ring", "related", "c:fkm"), ("c:leak-rate", "related", "c:o-ring"),
    ("c:mes", "related", "c:hold"),
]

# 詞條表：{投影片標題: (表頭, 列)}。表頭決定 core.compose.dictionary 怎麼讀這張表
DICTIONARY = {"concept": (["concept", "label", "label_en", "category"], [list(c) for c in CONCEPTS]),
              "alias": (["concept", "text", "lang", "kind", "primary"], [list(a) for a in ALIASES]),
              "relation": (["from", "kind", "to"], [list(r) for r in RELATIONS])}

# 合成的保養紀錄：另一份成品，查詢的對象。第 8 筆的 PM 指專案經理，用來看 query 時展開的限制
NOTES = {"保養紀錄": (["日期", "機台", "內容"], [
    ["2026-11-02", "EX-07", "週五 PM 後更換 O-ring，漏率回到規格內"],
    ["2026-11-05", "EX-03", "預防保養週期由 6 週改為 4 週"],
    ["2026-11-09", "EX-05", "保養後腔體壓力偏高，重做 seasoning"],
    ["2026-11-12", "EX-02", "密封件更換後 leak check 通過"],
    ["2026-11-16", "EX-09", "腔體調機 30 片後放行"],
    ["2026-11-19", "EX-04", "SPC 管制圖出現 OOC，依 OCAP 扣留批號"],
    ["2026-11-23", "—", "專案經理確認新機台的驗收時程"],
    ["2026-11-26", "—", "季度會議：PM 說明下一季的機台採購預算"],
])}


def deck(path, tables: dict, per_slide: int = 20) -> None:
    """{標題: (表頭, 列)} → pptx。一張表超過 per_slide 列時分成多張投影片，每張都帶表頭。"""
    prs = Presentation()
    for title, (head, rows) in tables.items():
        for n in range(0, len(rows), per_slide):
            slide = prs.slides.add_slide(prs.slide_layouts[5])  # 只有標題
            slide.shapes.title.text = title
            part = rows[n:n + per_slide]
            table = slide.shapes.add_table(len(part) + 1, len(head), Inches(0.3), Inches(1.4), Inches(9.4), Inches(0.25) * (len(part) + 1)).table
            for r, values in enumerate([head, *part]):
                for c, v in enumerate(values):
                    table.cell(r, c).text = v
                    table.cell(r, c).text_frame.paragraphs[0].font.size = Pt(9)
    prs.save(path)
