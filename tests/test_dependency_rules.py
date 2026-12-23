"""依賴規則（design.md 第 2 點）：掃描 import，不引入額外工具。目錄不存在時自動略過。"""
import ast
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
# (目錄, 允許的頂層模組；None 表示不限)。BANNED 列出各目錄不得 import 的模組，預設為 kmp_platform。
BANNED = {"packages/kmp-platform": "tests"}
# 單一檔案的例外：kmp.images 是影像正規化的共用函式（core.extract.image 與 core.extract.sheet），只多允許 PIL。
# 用到它的 plugin 自己宣告 pillow。SDK 的其他檔仍只能 import kmp 與標準函式庫
EXTRA = {"packages/kmp-sdk/src/kmp/images.py": {"PIL"}}
RULES = [
    ("packages/kmp-platform", None),
    ("packages/kmp-sdk", {"kmp"}),
    ("plugins", None),
    ("agents", None),
    ("tests/acceptance", None),
    ("tests/acceptance/agents", {"kmp", "pptx"}),
    ("tests/acceptance/plugins", {"kmp", "pptx"}),
]


def violations(root: Path = REPO) -> list[str]:
    out = []
    for rel, allowed in RULES:
        for path in sorted((root / rel).rglob("*.py")):  # 目錄不存在時 rglob 不產生任何項目
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    names = [node.module]
                else:
                    continue
                for top in {n.split(".")[0] for n in names}:
                    if top == BANNED.get(rel, "kmp_platform"):
                        out.append(f"{path.relative_to(root)}:{node.lineno}: 不得 import {top}")
                    elif allowed is not None and top not in allowed | EXTRA.get(path.relative_to(root).as_posix(), set()) \
                            and top not in sys.stdlib_module_names:
                        out.append(f"{path.relative_to(root)}:{node.lineno}: 不得依賴 {top}")
    return out


def test_dependency_rules():
    assert not violations(), "\n".join(violations())


def test_checker_reports_file_and_line(tmp_path):
    for rel, src in [("packages/kmp-sdk/src/kmp/x.py", "import os\nimport requests\n"),
                     ("plugins/p/p.py", "\nfrom kmp_platform.storage import x\n"),
                     ("tests/acceptance/agents/a/__init__.py", "import yaml\nfrom . import b\nimport kmp.agent\n")]:
        (tmp_path / rel).parent.mkdir(parents=True)
        (tmp_path / rel).write_text(src)
    assert violations(tmp_path) == [
        "packages/kmp-sdk/src/kmp/x.py:2: 不得依賴 requests",
        "plugins/p/p.py:2: 不得 import kmp_platform",
        "tests/acceptance/agents/a/__init__.py:1: 不得依賴 yaml",
    ]
