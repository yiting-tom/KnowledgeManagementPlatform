"""Compose 資料清單（general-pipeline-formats design 5.3）：清單的每一列寫成一筆 core/row@0（rdb 部件），每張清單一張表卡（files 部件）。

- 讀 core.densify.basic 的頁單元：tables 中 layout 是 list 的表。報表與沒有清單的頁不在這裡處理，列進 dropped。
- 表名、欄名、型別、值都由 kmp.sheets.listing 算，與 core.densify.facts 的表說明一致。
  表名是 sheet 名稱加上（來源版本、sheet、範圍）的雜湊。欄名由 kmp.compose.column_names 產生，原表頭留在 labels。
- 每列有固定欄 source（來源）、page（sheet 的序號）、row（原檔的列號）。support 以 within 指到原檔的那一列。
- 值的型別依欄正規化（kmp.tables.column）：數字、布林、日期（ISO 8601）。型別混雜的欄寫成文字，留 info column_as_text。
  xlsx 的表帶 cell 的原始值（頁單元的 values），型別來自 cell。csv 的值由字串判斷。
- 設定 hidden: include 時 xlsx 的表帶隱藏的列（hidden_rows），每列多一欄 row_hidden。
- 表卡：表說明、樣本列、select 的範例。不列全部的列，不附 CSV 檔。
"""
from kmp import sheets
from kmp.compose import tables
from kmp.plugin import Check, Draft, Dropped, StageResult

LABELS = {"source": "來源", "page": "頁", "row": "列"}


def run(ctx, inputs, prev, cfg) -> StageResult:
    out, checks, dropped = [], [], []
    for unit in inputs:
        lists = [t for t in tables(unit) if t.get("layout") == "list"]
        if not lists:
            dropped.append(Dropped(unit["id"], "這一頁沒有資料清單"))
            continue
        loc = unit["lineage"]["locators"][0]
        sup = {"id": unit["id"], "rev": unit["version"]["rev"]}
        wrote = False
        for t in lists:
            sheet = sheets.listing(t["headers"], t.get("values") or t["rows"], source=loc["source"], sheet=t["sheet"], range_=t["range"],
                                   total=t.get("total_rows"), hidden_rows=t.get("hidden_rows"))
            if not sheet["records"]:
                continue
            wrote = True
            cols = sheet["columns"]
            labels = LABELS | ({"row_hidden": "隱藏的列"} if sheet["hidden"] is not None else {}) | {c["name"]: c["label"] for c in cols}
            for i, (row, _) in enumerate(sheet["records"]):
                within = {"range": f"{sheet['first_col']}{row}:{sheet['last_col']}{row}", "anchor": f"sheet:{t['sheet']} row:{row}"}
                values = {"source": loc["source"], "page": loc["page"], "row": row} | {c["name"]: c["values"][i] for c in cols}
                if sheet["hidden"] is not None:  # hidden: include（design 5.3）
                    values["row_hidden"] = row in sheet["hidden"]
                out.append(Draft("core/row@0", {"table": sheet["name"], "key": f"{sheet['name']}/r{row}", "values": values, "labels": labels},
                                 [sup | {"within": within}]))
            out.append(Draft("core/file@0", {"path": f"{sheet['name']}.md", "media_type": "text/markdown",
                                             "text": sheets.card(sheet, cfg["sample_rows"], cfg["top_values"])}, [sup]))
            checks += [Check("info", "column_as_text", unit["id"], f"表 {sheet['name']} 的欄 {c['name']}（{c['label']}）：{n}")
                       for c in cols for n in c["notes"]]
        if not wrote:
            dropped.append(Dropped(unit["id"], "資料清單沒有資料列"))
    return StageResult(outputs=out, checks=checks, dropped=dropped)
