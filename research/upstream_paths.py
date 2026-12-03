"""统一解析上游 Rail 模块的两种目录布局。

框架贡献文件有两种存放形态：git submodule 的
``upstream/jiuwenswarm/agents/harness/common`` 与交付包扁平副本的
``upstream_jiuwen_rails/common``。两种布局内容一致，本模块统一锚点，
使生产代码与测试都不再写死任一布局。
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_SUBMODULE_COMMON = ROOT / "upstream" / "jiuwenswarm" / "agents" / "harness" / "common"
_FLAT_COMMON = ROOT / "upstream_jiuwen_rails" / "common"


def upstream_module(relative: str) -> Path:
    """返回相对 common 包的上游模块路径。

    查找顺序：submodule 布局优先，其次扁平副本；都不存在时返回
    submodule 布局路径，便于调用方断言或报错时展示真实期望位置。
    """
    for base in (_SUBMODULE_COMMON, _FLAT_COMMON):
        candidate = base / relative
        if candidate.exists():
            return candidate
    return _SUBMODULE_COMMON / relative