"""pytest 启动引导：统一项目根锚点与导入路径。

无论从仓库根目录、交付包目录还是任意工作目录调用 pytest，
都把项目根和 tests 目录加入 sys.path，使 ``research`` 与测试辅助模块
（如 ``_paths``）可以稳定导入。marker 注册见 ``pytest.ini``。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = Path(__file__).resolve().parent

for path in (str(ROOT), str(TESTS)):
    if path not in sys.path:
        sys.path.insert(0, path)