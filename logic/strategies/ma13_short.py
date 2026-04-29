from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional

import numpy as np
import pandas as pd

from logic.strategies.base_strategy import BaseStrategy, StrategyConfig


@dataclass(frozen=True)
class MA13ShortConfig(StrategyConfig):
    """MA13短线策略配置。
    
    参数说明：
        ma_short: 短期均线周期，默认 13 (核心信号线)
        ma_long: 长期趋势参考线周期，默认 26
        use_trend_filter: 是否启用长短期均线方向过滤 (默认 True)
        signal_smoothing: 信号平滑窗口，减少假信号 (默认 3)
    """
    ma_short: int = 13
    ma_long: int = 26
    use_trend_filter: bool = True
    signal_smoothing: int = 3


class MA13ShortStrategy(BaseStrategy):
    """MA13短线策略 - 基于均线交叉的快速交易信号生成。
    
    核心逻辑：
    ----------
    1.  **趋势识别**: 计算短期 (MA13) 和长期 (MA26) 移动平均线
    2.  **买入信号**: 短期均线上穿长期均线 (金叉)，且价格位于短期均线上方
    3.  **卖出信号**: 短期均线下穿长期均线 (死叉)，或价格跌破短期均线
    4.  **信号平滑**: 对原始信号进行滚动窗口处理，过滤高频噪声
    5.  **趋势增强**: 当 use_trend_filter 为 True 时，仅在 MA13 方向向上时允许买入
    
    设计特点：
        - 响应速度快，适合捕捉短期波段机会
        - 通过信号平滑机制降低假突破频率
        - 参数可灵活配置以适应不同市场环境
    """
    
    def __init__(self, config: MA13ShortConfig):
        super().__init__(config)
    
    def expect_columns(self) -> List[str]:
        """声明所需数据列。
        
        返回：
            List[str]: ["close"] - 仅需收盘价计算均线系统
        """
        return ["close"]
    
    def calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算 MA13 短线策略所需指标。
        
        参数：
            df: 输入数据，必须包含 close 列
        
        返回：
            pd.DataFrame: 包含原数据及新增均线指标的 DataFrame
        """
        df = df.copy()
        close = df["close"]
        ma_short_p = self._config.ma_short
        ma_long_p = self._config.ma_long
        
        # 计算长短期均线
        df[f"ma{ma_short_p}"] = close.rolling(window=ma_short_p).mean()
        df[f"ma{ma_long_p}"] = close.rolling(window=ma_long_p).mean()
        
        # 计算均线方向 (1: 上升, -1: 下降)
        df["ma_short_dir"] = np.sign(df[f"ma{ma_short_p}"].diff())
        
        return df
    
    def _generate_signal_logic(self, df: pd.DataFrame) -> pd.Series:
        """MA13 短线策略核心信号生成逻辑。
        
        参数：
            df: 已包含 ma13, ma26 等指标的 DataFrame
        
        返回：
            pd.Series: 交易信号序列 (1=买入, -1=卖出, 0=持有)
        """
        ma_short = self._config.ma_short
        ma_long = self._config.ma_long
        use_trend_filter = self._config.use_trend_filter
        smoothing = self._config.signal_smoothing
        
        close = df["close"]
        ma_short_col = df[f"ma{ma_short}"]
        ma_long_col = df[f"ma{ma_long}"]
        ma_short_dir = df["ma_short_dir"]
        
        # --- 1. 生成原始信号 ---
        raw_signals = pd.Series(0, index=df.index)
        
        # 金叉买入: 短期上穿长期，且价格在短期线上方
        buy_condition = (ma_short_col > ma_long_col) & (close > ma_short_col)
        if use_trend_filter:
            buy_condition &= (ma_short_dir == 1)  # 仅在 MA13 上升时允许买入
        raw_signals[buy_condition] = 1
        
        # 死叉卖出: 短期下穿长期，或价格跌破短期线
        sell_condition = (ma_short_col < ma_long_col) | (close < ma_short_col)
        raw_signals[sell_condition] = -1
        
        # --- 2. 信号平滑处理 ---
        if smoothing > 1:
            smoothed = raw_signals.rolling(window=smoothing).mean()
            final_signals = pd.Series(
                np.where(smoothed >= 0.3, 1, np.where(smoothed <= -0.3, -1, 0)),
                index=df.index
            )
        else:
            final_signals = raw_signals
        
        # --- 3. 持仓状态模拟 (确保信号序列逻辑一致性) ---
        in_position = False
        for i in range(len(final_signals)):
            sig = final_signals.iloc[i]
            if sig == 1 and not in_position:  # 买入且空仓 -> 入场
                final_signals.iloc[i] = 1
                in_position = True
            elif sig == -1 and in_position:  # 卖出且持仓 -> 出场
                final_signals.iloc[i] = -1
                in_position = False
            elif in_position:  # 持仓中，无反向信号 -> 继续持有
                final_signals.iloc[i] = 0
            else:  # 空仓且无买入信号 -> 观望
                final_signals.iloc[i] = 0
        
        return final_signals


def ma13_short_factory(**params) -> MA13ShortStrategy:
    """MA13 短线策略工厂函数。
    
    参数：
        **params: MA13ShortConfig 的配置项（ma_short, ma_long 等）
    
    返回：
        MA13ShortStrategy 实例
    """
    config = MA13ShortConfig(name="ma13_short", params=params)
    return MA13ShortStrategy(config)
