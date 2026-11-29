# -*- coding: utf-8 -*-
"""数据驱动加载器：把测试参数从代码里抽到 data/*.json。

为什么要单独做一层而不是直接 json.load：
  1. 数据文件写错（少 id、类型不对）必须**在收集阶段就炸**，而不是让用例静默跳过；
  2. lru_cache 保证同一个文件只读一次，参数化时不会反复 IO；
  3. 用例里只需要 `load("search_keywords")`，改数据不改代码。
"""
import json
from functools import lru_cache
from typing import Any, Dict, List, Optional

from settings import DATA_DIR

# 每个数据集的最小必填字段，用来兜住「JSON 里漏字段」这类低级错误
_REQUIRED_KEYS: Dict[str, set] = {
    "search_keywords": {"id", "keyword", "expect"},
    "pagination_cases": {"id", "expect"},
    "injection_payloads": {"id", "value"},
}


@lru_cache(maxsize=None)
def load(name: str) -> List[Dict[str, Any]]:
    """读取 data/<name>.json，返回非空数组，并做结构校验"""
    path = DATA_DIR / (name if name.endswith(".json") else f"{name}.json")
    if not path.exists():
        raise FileNotFoundError(f"数据文件不存在: {path}")

    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError(f"{path.name} 必须是非空 JSON 数组")
    if not all(isinstance(c, dict) for c in data):
        raise ValueError(f"{path.name} 里每个元素必须是对象")

    required = _REQUIRED_KEYS.get(path.stem)
    if required:
        for i, case in enumerate(data):
            missing = required - set(case)
            if missing:
                raise ValueError(f"{path.name}[{i}] 缺少字段 {sorted(missing)}")

    ids = [c["id"] for c in data]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path.name} 中存在重复 id: {ids}")

    return data


def ids_of(name: str) -> List[str]:
    """pytest 参数化用的可读 id 列表"""
    return [c["id"] for c in load(name)]


# --------------------------------------------------------------------------- YAML
_YAML_REQUIRED_KEYS: Dict[str, set] = {
    "search_keywords": {"id", "keyword"},
}


@lru_cache(maxsize=None)
def load_yaml_list(name: str, required: Optional[set] = None) -> List[Dict[str, Any]]:
    """读取 data/<name>.yaml（顶层是数组），用于 UI 层参数化。

    和 JSON 版一样在 collect 阶段校验，数据写错会在 --collect-only 报错，
    而不是静默收集出 0 条用例然后「全绿」。
    """
    import yaml  # 延迟导入：接口层用例不需要 PyYAML 时不报错

    path = DATA_DIR / (name if name.endswith((".yaml", ".yml")) else f"{name}.yaml")
    if not path.exists():
        raise FileNotFoundError(f"数据文件不存在: {path}")

    data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    if not isinstance(data, list) or not data:
        raise ValueError(f"{path.name} 必须是非空 YAML 数组")

    need = required or _YAML_REQUIRED_KEYS.get(path.stem, {"id"})
    for i, case in enumerate(data):
        if not isinstance(case, dict):
            raise ValueError(f"{path.name}[{i}] 必须是对象")
        missing = need - set(case)
        if missing:
            raise ValueError(f"{path.name}[{i}] 缺少字段 {sorted(missing)}")

    ids = [c["id"] for c in data]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path.name} 中存在重复 id: {ids}")
    return data

