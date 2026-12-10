"""產生 ../behavior.drawio，並以 draw.io 桌面版 CLI 2× 匯出各頁 PNG 到 ../diagrams/behavior/。

用法：python3 build.py [頁索引 ...]   # 不給頁索引時匯出全部頁
draw.io 執行檔可用環境變數 DRAWIO 覆寫。
"""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from swim import *; from seq import *; from state import *  # noqa: E402,F401,F403

pages = [(swim1,"swimlane-1-upload-to-access"),(swim2,"swimlane-2-plugin-service"),(swim3,"swimlane-3-grant"),(swim4,"swimlane-4-withdraw"),
         (seq1,"sequence-1-query"),(seq2,"sequence-2-run-unit"),(seq3,"sequence-3-plugin-service-call"),(seq4,"sequence-4-publish-current"),(seq5,"sequence-5-publish-formats"),
         (state1,"state-1-processing-unit"),(state2,"state-2-record"),(state3,"state-3-review"),(state4,"state-4-artifact-version"),(state5,"state-5-grant"),(state6,"state-6-plugin-service")]
OUT = Path(__file__).resolve().parent.parent
PNG = OUT / "diagrams" / "behavior"
DRAWIO = os.environ.get("DRAWIO", "/Applications/draw.io.app/Contents/MacOS/draw.io")

if __name__ == "__main__":
    xml = '<mxfile host="drawio" type="device">' + "".join(f().xml() for f, _ in pages) + '</mxfile>'
    (OUT / "behavior.drawio").write_text(xml, encoding="utf-8")
    for i in [int(a) for a in sys.argv[1:]] or range(len(pages)):
        subprocess.run([DRAWIO, "-x", "-f", "png", "-s", "2", "-b", "20", "-p", str(i), "-o", str(PNG / f"{pages[i][1]}.png"), str(OUT / "behavior.drawio")],
                       check=True, capture_output=True)
        print(pages[i][1])
