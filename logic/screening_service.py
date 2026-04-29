from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import List, Dict, Any, Optional

import numpy as np
import pandas as pd

from processing.screening.base_filter import BaseFilter, FilterResult


class ScreeningMode(Enum):
    """筛选模式。

    AND: 所有条件必须通过 (全票通过)
    OR: 任意一个条件通过即可
    WEIGHTED: 基于权重计算综合得分，超过阈值通过
    VOTE: 多数票通过机制
    """
    AND = "and"
    OR = "or"
    WEIGHTED = "weighted"
    VOTE = "vote"


@dataclass(frozen=True)
class ScreeningConfig:
    """筛选服务配置。

    属性：
        mode: 组合模式 (ScreeningMode 枚举)
        filters: Filter 配置列表，顺序决定执行优先级
        min_score: WEIGHTED 模式下的最低通过分数阈值
        require_all_data: 是否要求所有 Filter 的 expect_columns 都必须存在
    """
    mode: ScreeningMode = ScreeningMode.WEIGHTED
    filters: List[Dict[str, Any]] = field(default_factory=list)
    min_score: float = 0.5
    require_all_data: bool = True


class ScreeningService:
    """股票筛选服务编排类。

    负责：加载 Filter 配置 -> 执行筛选管线 -> 聚合结果 -> 输出通过名单。
    支持多种组合模式，可扩展自定义评分逻辑。
    """

    def __init__(self, config: Optional[ScreeningConfig] = None, data_loader: Any = None):
        self._config = config or ScreeningConfig()
        self._data_loader = data_loader  # 注入数据加载器，默认为单例
        if self._data_loader is None:
            from data.loader import loader
            self._data_loader = loader
        self._filters: List[BaseFilter] = []
        self._filter_weights: Dict[str, float] = {}  # Filter 名称 -> 权重映射
        self._load_filters()

    def _load_filters(self) -> None:
        """根据配置加载并实例化所有 Filter。

        Filter 配置格式示例：
            {"type": "rsi", "weight": 0.6, "params": {"period": 14}}
        """
        from processing.screening.momentum_filters import momentum_filter_factory

        for idx, cfg in enumerate(self._config.filters):
            f_type = cfg["type"]
            weight = float(cfg.get("weight", 1.0))
            params = cfg.get("params", {})
            filter_obj = momentum_filter_factory(filter_type=f_type, **params)
            self._filters.append(filter_obj)
            self._filter_weights[filter_obj.name()] = weight

    def screen(self, symbol_list: List[str]) -> Dict[str, Any]:
        """执行股票筛选。

        参数：
            symbol_list: 待筛选的股票代码列表

        返回：
            包含筛选结果的字典，包括时间戳、耗时、通过股票列表、得分等。
        """
        start_time = datetime.now()
        passed_symbols = []
        scores = {}
        results = {}

        for symbol in symbol_list:
            stock_data = self._data_loader.load(symbol)
            if stock_data is None or stock_data.empty:
                continue

            # 执行所有 Filter，收集结果
            symbol_results = []
            for filter_obj in self._filters:
                res = filter_obj.apply(stock_data)
                from dataclasses import replace
                res = replace(res, symbol=symbol)  # 修正 symbol (FilterResult 是 frozen dataclass)
                symbol_results.append(res)

            results[symbol] = symbol_results
            score = self._aggregate_score(symbol_results)
            scores[symbol] = score

            if self._is_passed(symbol_results, score):
                passed_symbols.append(symbol)

        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()

        return {
            "timestamp": end_time.isoformat(),
            "duration_sec": duration,
            "mode": self._config.mode.value,
            "min_score": self._config.min_score if self._config.mode == ScreeningMode.WEIGHTED else None,
            "total_scanned": len(symbol_list),
            "passed_count": len(passed_symbols),
            "pass_rate": len(passed_symbols) / max(1, len(symbol_list)),
            "passed_symbols": passed_symbols,
            "scores": scores,  # symbol -> score 映射
            "details": results  # symbol -> List[FilterResult] 详细结果
        }

    def _aggregate_score(self, filter_results: List[FilterResult]) -> float:
        """根据模式计算综合得分。

        参数：
            filter_results: 该股票通过所有 Filter 的结果列表 (顺序与 self._filters 一致)

        返回：
            float: 综合得分 (0-1)，越高表示越符合筛选条件
        """
        if not filter_results:
            return 0.0

        mode = self._config.mode

        # WEIGHTED 模式：加权平均分
        if mode == ScreeningMode.WEIGHTED:
            weighted_sum = 0.0
            total_weight = 0.0
            for idx, res in enumerate(filter_results):
                filter_obj = self._filters[idx]  # 利用顺序一致性获取 Filter 对象
                weight = self._filter_weights.get(filter_obj.name(), 1.0)
                weighted_sum += res.score * weight
                total_weight += weight
            return weighted_sum / total_weight if total_weight > 0 else 0.5

        # VOTE 模式：通过率作为得分
        elif mode == ScreeningMode.VOTE:
            passed_count = sum(1 for res in filter_results if res.passed)
            return passed_count / len(filter_results) if filter_results else 0.5

        # AND/OR 模式：简单映射为得分
        elif mode == ScreeningMode.AND:
            all_passed = all(res.passed for res in filter_results)
            return 1.0 if all_passed else 0.0
        elif mode == ScreeningMode.OR:
            any_passed = any(res.passed for res in filter_results)
            return 1.0 if any_passed else 0.0

        return 0.5  # 默认中性分

    def _is_passed(self, filter_results: List[FilterResult], score: float) -> bool:
        """根据模式判断是否通过筛选。

        参数：
            filter_results: 该股票所有 Filter 的结果列表
            score: 计算出的综合得分

        返回：
            bool: 是否通过
        """
        if not filter_results:
            return False

        mode = self._config.mode
        passed_count = sum(1 for res in filter_results if res.passed)
        total_filters = len(filter_results)

        # AND 模式：全票通过
        if mode == ScreeningMode.AND:
            return passed_count == total_filters

        # OR 模式：任意一个通过即可
        elif mode == ScreeningMode.OR:
            return passed_count > 0

        # VOTE 模式：多数票通过 (>=50%)
        elif mode == ScreeningMode.VOTE:
            return passed_count >= total_filters / 2

        # WEIGHTED 模式：综合分高于阈值
        elif mode == ScreeningMode.WEIGHTED:
            return score >= self._config.min_score

        return False


def screening_service_factory(config_dict: Optional[Dict[str, Any]] = None) -> ScreeningService:
    """筛选服务工厂函数。

    参数：
        config_dict: 配置字典，若为 None 则使用默认配置

    返回：
        ScreeningService 实例
    """
    if config_dict is None:
        return ScreeningService()

    mode = ScreeningMode[config_dict["mode"].upper()] if "mode" in config_dict else ScreeningMode.WEIGHTED
    filters = config_dict.get("filters", [])
    min_score = float(config_dict.get("min_score", 0.5))
    require_all_data = bool(config_dict.get("require_all_data", True))

    return ScreeningService(ScreeningConfig(mode, filters, min_score, require_all_data))