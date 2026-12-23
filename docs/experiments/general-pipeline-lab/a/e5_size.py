"""E5：openpyxl 一般模式讀大 sheet 的時間與記憶體。合成資料，10 欄（文字、日期、數字混合）。"""
import datetime as dt, resource, sys, time, os
from openpyxl import Workbook, load_workbook
n = int(sys.argv[1]); path = f"big_{n}.xlsx"
if not os.path.exists(path):
    wb = Workbook(write_only=True); ws = wb.create_sheet("data")
    ws.append(["lot", "date", "tool", "step", "v1", "v2", "v3", "v4", "flag", "note"])
    base = dt.datetime(2026, 1, 1)
    for i in range(n):
        ws.append([f"L{i:07d}", base + dt.timedelta(minutes=i), f"T{i % 37}", f"S{i % 11}", i * 0.1, i % 97, 1.0 / (i + 1), i, i % 2 == 0, "ok" if i % 5 else "check"])
    wb.save(path)
t = time.time(); wb = load_workbook(path, data_only=True); ws = wb["data"]
rows = sum(1 for _ in ws.iter_rows(values_only=True))
print(f"rows={n} file={os.path.getsize(path)/1e6:.1f}MB load+iter={time.time()-t:.1f}s maxrss={resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1e6:.0f}MB")
