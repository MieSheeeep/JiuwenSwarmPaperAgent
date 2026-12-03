"""项目根路径锚点：统一解析上游模块的两种目录布局。

上游模块有两种存放形态：
1. git submodule：``upstream/jiuwenswarm/agents/harness/common``
2. 交付包扁平副本：``upstream_jiuwen_rails/common``

测试通过本模块解析，避免把任一布局写死。
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_SUBMODULE_COMMON = ROOT / "upstream" / "jiuwenswarm" / "agents" / "harness" / "common"
_FLAT_COMMON = ROOT / "upstream_jiuwen_rails" / "common"


def resolve_upstream(*candidates: str) -> Path:
    """在两种上游布局中返回第一个存在的候选路径。

    ``candidates`` 是相对于 common 包的路径，例如
    ``"versioned_memory.py"`` 或 ``"rails/context_budget_rail.py"``。
    全部不存在时返回 submodule 布局下的首个候选，便于断言输出真实路径。
    """
    for relative in candidates:
        for base in (_SUBMODULE_COMMON, _FLAT_COMMON):
            path = base / relative
            if path.exists():
                return path
    return _SUBMODULE_COMMON / candidates[0]