from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Dict, Any, Optional, Protocol

import numpy as np
import pandas as pd


class SignalProvider(Protocol):
    """信号提供者协议 - 策略类需实现此接口。
    
    方法：
        generate_signals(df) -> pd.Series
            返回包含交易信号的 Series (1=买入, -1=卖出, 0=持有/观望)
            索引应为 datetime，值应与 df 一致
    """
    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        ...


@dataclass(frozen=True)
class StrategyConfig:
    """策略配置基类。
    
    属性：
        name: 策略名称
        params: 参数字典，key 为参数名，value 为具体值
        metadata: 元数据（作者、版本、描述等）
    """
    name: str
    params: Dict[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)


class BaseStrategy(ABC):
    """量化交易策略基类。
    
    设计契约：
    ----------
    1. 信号生成：generate_signals() 返回 -1/0/1 信号序列，兼容 BacktestEngine
    2. 参数驱动：所有硬编码参数必须通过 config.params 配置
    3. 数据依赖声明：expect_columns() 声明所需数据列
    4. 生命周期钩子：initialize -> calculate_indicators -> generate_signals
    5. 无状态计算：同一输入应产生相同输出，不修改原始 DataFrame
    6. 结果标准化：信号 Series 的索引必须与输入 df 一致
    
    使用示例：
    ----------
    class MyStrategy(BaseStrategy):
        def __init__(self, config: StrategyConfig):
            super().__init__(config)
        
        def expect_columns(self) -> List[str]:
            return ["close", "volume"]
        
        def calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
            df = df.copy()
            df["ma5"] = df["close"].rolling(5).mean()
            return df
        
        def generate_signals(self, df: pd.DataFrame) -> pd.Series:
            signals = pd.Series(0, index=df.index)
            signals[df["close"] > df["ma5"]] = 1
            signals[df["close"] < df["ma5"]] = -1
            return signals
    """
    
    def __init__(self, config: StrategyConfig):
        """初始化策略。
        
        参数：
            config: 策略配置对象，包含名称、参数及元数据
        """
        self._config = config
        self._indicators_df: Optional[pd.DataFrame] = None  # 计算后的指标缓存
    
    @property
    def name(self) -> str:
        """策略唯一标识名称。
        
        返回：
            str: 策略名称（如 "abyss_v2", "ma13_short"）
        """
        return self._config.name
    
    @property
    def params(self) -> Dict[str, Any]:
        """策略运行参数。
        
        返回：
            Dict: 参数字典，可通过 key 访问具体配置项
        """
        return self._config.params
    
    def get_param(self, key: str, default: Any = None) -> Any:
        """获取单个参数值（带默认值）。
        
        示例：
            period = strategy.get_param("ma_period", 20)
        """
        return self._config.params.get(key, default)
    
    @abstractmethod
    def expect_columns(self) -> List[str]:
        """声明策略运行所需的数据列。
        
        返回：
            List[str]: 必须包含的 DataFrame 列名（如 ["close", "high", "low"]）
        """
        pass
    
    @abstractmethod
    def calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算策略所需的所有技术指标。
        
        此方法在 generate_signals 之前被调用，结果缓存至 self._indicators_df 中。
        
        参数：
            df: 输入数据 DataFrame（包含 expect_columns() 所需列）
        
        返回：
            pd.DataFrame: 计算后的完整 DataFrame (含原数据 + 新指标)
        
        注意：
            - 必须返回 df 的副本，不得修改输入 df
            - 指标计算应处理 NaN 值（如 rolling 产生的空值）
            - 对于需要预热期的指标，请确保加载足够历史数据
        """
        pass
    
    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        """生成交易信号序列。
        
        此方法实现了 SignalProvider 协议，可直接传递给 BacktestEngine。
        
        参数：
            df: 输入数据 DataFrame（包含 expect_columns() 所需列）
        
        返回：
            pd.Series: 与 df 同索引的信号序列 (1=买入, -1=卖出, 0=持有/观望)
        
        工作流程：
            1. 调用 calculate_indicators 计算指标并缓存结果
            2. 基于指标生成交易信号
            3. 返回标准化信号 Series
        """
        # 1. 计算指标（如果尚未计算或数据已变更）
        if self._indicators_df is None or len(self._indicators_df) != len(df):
            self._indicators_df = self.calculate_indicators(df)
        
        # 2. 生成信号 (由子类实现具体逻辑)
        signals = self._generate_signal_logic(self._indicators_df)
        
        # 3. 验证并标准化输出
        return self._validate_signals(signals, df)
    
    @abstractmethod
    def _generate_signal_logic(self, df: pd.DataFrame) -> pd.Series:
        """具体信号生成逻辑（由子类实现）。
        
        参数：
            df: 已包含所有计算指标的 DataFrame
        
        返回：
            pd.Series: 原始交易信号序列 (1=买入, -1=卖出, 0=持有)
        
        注意：
            - 此方法仅负责逻辑实现，不处理验证和标准化
            - 应尽可能使用向量化操作而非循环
        """
        pass
    
    def _validate_signals(self, signals: pd.Series, df: pd.DataFrame) -> pd.Series:
        """验证并标准化信号输出。
        
        确保：
        1. 索引与输入 df 完全一致
        2. 值仅包含 {-1, 0, 1}
        3. 处理 NaN 和异常值
        
        参数：
            signals: 生成的原始信号序列
            df: 输入数据 DataFrame（用于校验索引）
        
        返回：
            pd.Series: 标准化后的信号序列
        """
        # 确保索引一致
        if not signals.index.equals(df.index):
            signals = signals.reindex(df.index).fillna(0)
        
        # 值范围约束到 {-1, 0, 1}
        signals = pd.Series(
            np.where(signals > 0, 1, np.where(signals < 0, -1, 0)),
            index=df.index
        )
        
        # 处理 NaN (视为观望信号)
        signals = signals.fillna(0).astype(int)
        
        return signals
    
    def __repr__(self) -> str:
        """策略对象的字符串表示。
        
        示例：
            <BaseStrategy name="abyss_v2" params={"ma_period": 13, "rsi_threshold": 50}>
        """
        params_str = ", ".join(f"{k}={v!r}" for k, v in self._config.params.items())
        return f"<{self.__class__.__name__} name={self._config.name!r} params={{{params_str}}}>"


def strategy_factory(strategy_type: str, **params) -> BaseStrategy:
    """策略工厂函数。
    
    参数：
        strategy_type: 策略类型标识符（如 "abyss_v2", "ma13_short"）
        **params: 策略运行参数
    
    返回：
        BaseStrategy 子类实例
    
    示例：
        strategy = strategy_factory("abyss_v2", ma_period=13, rsi_threshold=50)
    """
    # 此工厂函数在具体策略实现后扩展，目前仅定义接口规范
    raise NotImplementedError(
        "strategy_factory 需在具体策略类注册后实现。请参考 logic/strategies/__init__.py 中的注册机制。"
    )
