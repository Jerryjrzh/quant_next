from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional

import numpy as np
import pandas as pd

from logic.strategies.base_strategy import BaseStrategy, StrategyConfig


@dataclass(frozen=True)
class AbyssV2Config(StrategyConfig):
    """深渊筑底V2策略配置。
    
    参数说明：
        ma_short: 短期均线周期，用于捕捉短期趋势 (默认 13)
        ma_long: 长期均线周期，定义多头市场基准 (默认 60)
        rsi_period: RSI 计算周期 (默认 14)
        rsi_oversold: 超卖阈值，低于此值视为进入超卖区 (默认 35)
        rsi_rebound: RSI 回升确认阈值 (默认 45)
        volatility_ma: 波幅均线周期，用于计算波动率过滤 (默认 20)
        min_volatility_ratio: 最小波幅比率，低于此值不交易 (默认 1.2)
        atr_period: ATR 计算周期 (默认 14)
        stop_loss_mult: 止损倍数，基于 ATR 的 N 倍止损 (默认 2.0)
        take_profit_mult: 止盈倍数，基于 ATR 的 N 倍止盈 (默认 3.0)
    """
    ma_short: int = 13
    ma_long: int = 60
    rsi_period: int = 14
    rsi_oversold: float = 35.0
    rsi_rebound: float = 45.0
    volatility_ma: int = 20
    min_volatility_ratio: float = 1.2
    atr_period: int = 14
    stop_loss_mult: float = 2.0
    take_profit_mult: float = 3.0


class AbyssV2Strategy(BaseStrategy):
    """深渊筑底V2策略 - 基于超卖反弹与趋势确认的量化交易策略。
    
    核心逻辑：
    ----------
    1.  **市场环境过滤**: 价格必须在长期均线 (MA60) 之上，确保处于多头市场
    2.  **寻找“深渊”**: RSI 进入超卖区 (RSI < 35)，识别短期极度弱势状态
    3.  **确认反弹信号**: RSI 从超卖区回升至 rebound 阈值之上，且价格站上短期均线 (MA13)
    4.  **波动率过滤**: 当前波幅需大于历史平均波幅的 min_volatility_ratio 倍，确保行情活跃
    5.  **动态止损止盈**: 基于 ATR 计算自适应止损与止盈点位
    
    信号定义：
        - 买入 (1): 同时满足上述所有条件
        - 卖出 (-1): 价格跌破 MA13 或 触及动态止损/止盈点
        - 持有 (0): 其他情况，维持当前仓位状态
    """
    
    def __init__(self, config: AbyssV2Config):
        super().__init__(config)
        self._entry_price: Optional[float] = None  # 记录入场价格
        self._stop_loss: Optional[float] = None    # 当前止损价
        self._take_profit: Optional[float] = None  # 当前止盈价
    
    def expect_columns(self) -> List[str]:
        """声明所需数据列。
        
        返回：
            List[str]: ["close", "high", "low"] - 计算均线、RSI 和 ATR 所需
        """
        return ["close", "high", "low"]
    
    def calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算深渊筑底V2所需的所有技术指标。
        
        参数：
            df: 输入数据，必须包含 close, high, low 列
        
        返回：
            pd.DataFrame: 包含原数据及新增指标的 DataFrame
        """
        df = df.copy()
        close = df["close"]
        high = df["high"]
        low = df["low"]
        
        # --- 1. 均线系统 ---
        ma_short_period = self._config.ma_short
        ma_long_period = self._config.ma_long
        df[f"ma{ma_short_period}"] = close.rolling(window=ma_short_period).mean()
        df[f"ma{ma_long_period}"] = close.rolling(window=ma_long_period).mean()
        
        # --- 2. RSI 指标 ---
        rsi_period = self._config.rsi_period
        delta = close.diff()
        up = delta.clip(lower=0)
        down = -delta.clip(upper=0)
        avg_gain = up.rolling(window=rsi_period).mean()
        avg_loss = down.rolling(window=rsi_period).mean()
        rs = avg_gain / avg_loss.replace(0, np.nan)  # 避免除零
        df["rsi"] = 100 * rs / (1 + rs)
        df["rsi"] = df["rsi"].fillna(50)  # 填充 NaN 为中性值
        
        # --- 3. ATR 指标 (用于动态止损止盈) ---
        atr_period = self._config.atr_period
        true_range = pd.concat([
            high - low,
            (high - close.shift(1)).abs(),
            (low - close.shift(1)).abs()
        ], axis=1).max(axis=1)
        df["atr"] = true_range.rolling(window=atr_period).mean()
        
        # --- 4. 波幅指标 (用于活跃度过滤) ---
        volatility_ma_period = self._config.volatility_ma
        daily_range = (high - low) / close  # 日内波幅比率
        df["daily_range"] = daily_range
        df["volatility_ma"] = daily_range.rolling(window=volatility_ma_period).mean()
        
        return df
    
    def _generate_signal_logic(self, df: pd.DataFrame) -> pd.Series:
        """深渊筑底V2核心信号生成逻辑。
        
        参数：
            df: 已包含所有计算指标的 DataFrame
        
        返回：
            pd.Series: 交易信号序列 (1=买入, -1=卖出, 0=持有)
        """
        # 获取配置参数
        ma_short = self._config.ma_short
        ma_long = self._config.ma_long
        rsi_oversold = self._config.rsi_oversold
        rsi_rebound = self._config.rsi_rebound
        min_volatility_ratio = self._config.min_volatility_ratio
        stop_loss_mult = self._config.stop_loss_mult
        take_profit_mult = self._config.take_profit_mult
        
        # 提取计算好的指标列
        close = df["close"]
        ma_short_col = df[f"ma{ma_short}"]
        ma_long_col = df[f"ma{ma_long}"]
        rsi = df["rsi"]
        volatility_ma = df["volatility_ma"]
        daily_range = df["daily_range"]
        atr = df["atr"]
        
        # --- 信号生成准备 ---
        signals = pd.Series(0, index=df.index)
        in_position = False  # 当前持仓状态
        
        # 为了支持动态止损，需要逐行遍历（无法完全向量化）
        for i in range(len(df)):
            current_date = df.index[i]
            price = close.iloc[i]
            rsi_val = rsi.iloc[i]
            ma_short_val = ma_short_col.iloc[i]
            ma_long_val = ma_long_col.iloc[i]
            volatility_ratio = daily_range.iloc[i] / volatility_ma.iloc[i] if volatility_ma.iloc[i] > 0 else 1.0
            current_atr = atr.iloc[i]
            
            # --- 出场逻辑 (持仓时优先检查) ---
            if in_position:
                # 条件 A: 价格跌破短期均线 -> 趋势反转，止损出局
                trend_exit = price < ma_short_val
                
                # 条件 B: 触及动态止盈点
                take_profit_hit = self._take_profit is not None and price >= self._take_profit
                
                # 条件 C: 触及动态止损点
                stop_loss_hit = self._stop_loss is not None and price <= self._stop_loss
                
                if trend_exit or take_profit_hit or stop_loss_hit:
                    signals.iloc[i] = -1  # 卖出信号
                    in_position = False
                    self._entry_price = None
                    self._stop_loss = None
                    self._take_profit = None
                else:
                    signals.iloc[i] = 0  # 继续持有
            
            # --- 入场逻辑 (空仓时检查) ---
            else:
                # 条件 1: 价格在长期均线之上 -> 多头市场环境 ✓
                market_bullish = price > ma_long_val
                
                # 条件 2: RSI 进入超卖区 -> 寻找“深渊”底部的潜伏机会 ✓
                is_oversold = rsi_val < rsi_oversold
                
                # 条件 3: RSI 从超卖区回升且价格站上短期均线 -> 确认反弹信号 ✓
                rebound_confirmed = (rsi_val > rsi_rebound) and (price > ma_short_val)
                
                # 条件 4: 波幅活跃度过滤 -> 确保行情有足够的波动空间 ✓
                volatility_active = volatility_ratio >= min_volatility_ratio
                
                if market_bullish and is_oversold and rebound_confirmed and volatility_active:
                    signals.iloc[i] = 1  # 买入信号
                    in_position = True
                    self._entry_price = price
                    # 基于 ATR 设置动态止损止盈
                    self._stop_loss = price - current_atr * stop_loss_mult if not np.isnan(current_atr) else None
                    self._take_profit = price + current_atr * take_profit_mult if not np.isnan(current_atr) else None
                else:
                    signals.iloc[i] = 0  # 继续观望
        
        return signals


def abyss_v2_factory(**params) -> AbyssV2Strategy:
    """深渊筑底V2策略工厂函数。
    
    参数：
        **params: AbyssV2Config 的配置项（ma_short, ma_long, rsi_period 等）
    
    返回：
        AbyssV2Strategy 实例
    """
    config = AbyssV2Config(name="abyss_v2", params=params)
    return AbyssV2Strategy(config)
