from dataclasses import dataclass
from typing import List, Optional

import numpy as np
import pandas as pd

from processing.screening.base_filter import BaseFilter, FilterResult


@dataclass(frozen=True)
class MomentumConfig:
    """动量筛选配置。
    
    属性：
        period: 计算周期（如 RSI 周期，ROC 天数）
        threshold: 通过阈值 (passed = value >= threshold)
        score_func: 自定义评分函数，不提供时使用默认线性映射
    """
    period: int = 14
    threshold: float = 0.5  # ROC 默认为 0.05 即 5%
    rsi_overbought: float = 70.0
    rsi_oversold: float = 30.0


class RSIMomentumFilter(BaseFilter):
    """RSI (相对强弱指数) 动量筛选。
    
    逻辑：
        - RSI > threshold: 强势多头，通过
        - RSI < oversold: 超卖区域，可能反弹机会（可选配置）
    
    默认行为：RSI >= 50 通过，表示处于相对强势区间。
    """
    
    def __init__(self, config: Optional[MomentumConfig] = None):
        super().__init__()
        self.config = config or MomentumConfig()
        self._rsi_series: Optional[pd.Series] = None  # 缓存计算结果
    
    def name(self) -> str:
        return f"RSI_{self.config.period}"
    
    def category(self) -> str:
        return "momentum"
    
    def description(self) -> str:
        return (f"RSI {self.config.period} 动量筛选。要求 RSI >= {self.config.threshold * 100:.0f}%，"
                f"表示价格处于相对强势区间。超买阈值: {self.config.rsi_overbought}，"
                f"超卖阈值: {self.config.rsi_oversold}")
    
    def expect_columns(self) -> List[str]:
        return ["close"]
    
    def _calculate_rsi(self, close: pd.Series, period: int = 14) -> float:
        """计算 RSI 指标。
        
        算法：RSI = 100 * (UP / (UP + DOWN))
        其中 UP 为上涨幅度和 DOWN 为下跌幅度的平均值。
        """
        delta = close.diff()
        up = delta.clip(lower=0)
        down = -delta.clip(upper=0)
        
        avg_gain = up.rolling(window=period).mean().iloc[-1]
        avg_loss = down.rolling(window=period).mean().iloc[-1]
        
        if avg_loss == 0:
            return 100.0 if avg_gain > 0 else 50.0
        
        rs = avg_gain / avg_loss
        return 100 * rs / (1 + rs)
    
    def apply(self, df: pd.DataFrame) -> FilterResult:
        """执行 RSI 筛选。
        
        参数：
            df: 必须包含 "close" 列，行数应 >= period + 1
        
        返回：
            FilterResult: 结果对象
        """
        if len(df) < self.config.period + 1:
            return FilterResult(symbol="unknown", passed=False, score=0.0, reason="数据不足")
        
        rsi = self._calculate_rsi(df["close"], self.config.period)
        self._rsi_series = df["close"].diff().clip(lower=0).rolling(window=self.config.period).mean()  # 仅缓存最后一次计算的中间结果示例
        
        passed = rsi >= (self.config.threshold * 100)
        score = min(max(rsi / 100, 0.0), 1.0)  # RSI 值直接映射为分数，越高越强
        
        reason = f"RSI={rsi:.2f} >= {self.config.threshold * 100:.0f}%" if passed else f"RSI={rsi:.2f} < {self.config.threshold * 100:.0f}%"
        if rsi > self.config.rsi_overbought:
            reason += " (超买)"
        elif rsi < self.config.rsi_oversold:
            reason += " (超卖)"
        
        return FilterResult(symbol="unknown", passed=passed, score=score, reason=reason)


class ROCMomentumFilter(BaseFilter):
    """ROC (变动率) 动量筛选。
    
    逻辑：
        - ROC = (当前价 - N日前价) / N日前价 * 100%
        - ROC > threshold: 上涨势头强，通过
    
    默认行为：N=14, ROC >= 5% 通过。
    """
    
    def __init__(self, config: Optional[MomentumConfig] = None):
        super().__init__()
        self.config = config or MomentumConfig()
    
    def name(self) -> str:
        return f"ROC_{self.config.period}"
    
    def category(self) -> str:
        return "momentum"
    
    def description(self) -> str:
        return (f"ROC {self.config.period} 日变动率筛选。要求 ROC >= {self.config.threshold * 100:.0f}%，"
                f"表示股价在过去 {self.config.period} 个交易日内有足够上涨幅度。")
    
    def expect_columns(self) -> List[str]:
        return ["close"]
    
    def apply(self, df: pd.DataFrame) -> FilterResult:
        """执行 ROC 筛选。
        
        参数：
            df: 必须包含 "close" 列，行数应 >= period + 1
        
        返回：
            FilterResult: 结果对象
        """
        if len(df) < self.config.period + 1:
            return FilterResult(symbol="unknown", passed=False, score=0.0, reason="数据不足")
        
        current_price = df["close"].iloc[-1]
        n_days_ago_price = df["close"].iloc[-(self.config.period + 1)]
        roc = (current_price - n_days_ago_price) / n_days_ago_price if n_days_ago_price != 0 else 0
        
        passed = roc >= self.config.threshold
        score = min(max((roc + 0.2) / 0.5, 0.0), 1.0)  # 将 ROC 从 [-0.2, 0.3] 映射到 [0, 1]
        
        reason = f"ROC={roc*100:.2f}% >= {self.config.threshold * 100:.0f}%" if passed else f"ROC={roc*100:.2f}% < {self.config.threshold * 100:.0f}%"
        
        return FilterResult(symbol="unknown", passed=passed, score=score, reason=reason)


class MomentumCompositeFilter(BaseFilter):
    """动量综合筛选 - 组合多个动量指标。
    
    逻辑：
        - 同时计算 RSI 和 ROC
        - 根据权重加权评分
        - 所有子项通过 或 加权分高于阈值 时通过
    
    默认行为：RSI (权重0.6) + ROC (权重0.4)，综合分 >= 0.5 通过。
    """
    
    def __init__(self, config: Optional[MomentumConfig] = None):
        super().__init__()
        self.config = config or MomentumConfig()
        self._rsi_filter = RSIMomentumFilter(self.config)
        self._roc_filter = ROCMomentumFilter(self.config)
    
    def name(self) -> str:
        return "MOMENTUM_COMPOSITE"
    
    def category(self) -> str:
        return "momentum"
    
    def description(self) -> str:
        return (f"动量综合筛选。结合 RSI_{self._rsi_filter.name()} 和 ROC_{self._roc_filter.name()}，"
                f"加权评分机制：RSI权重0.6 + ROC权重0.4")
    
    def expect_columns(self) -> List[str]:
        return self._rsi_filter.expect_columns()  # 两者都只需要 close
    
    def apply(self, df: pd.DataFrame) -> FilterResult:
        """执行综合动量筛选。
        
        参数：
            df: 必须包含 "close" 列，行数应 >= period + 1
        
        返回：
            FilterResult: 结果对象
        """
        rsi_res = self._rsi_filter.apply(df)
        roc_res = self._roc_filter.apply(df)
        
        # 加权评分
        composite_score = rsi_res.score * 0.6 + roc_res.score * 0.4
        passed = composite_score >= 0.5  # 综合分阈值设为 0.5
        
        reason = f"RSI:{rsi_res.score:.2f}, ROC:{roc_res.score:.2f} -> Composite:{composite_score:.2f}"
        if passed:
            reason += " (通过)"
        else:
            reason += " (未通过)"
        
        return FilterResult(symbol="unknown", passed=passed, score=composite_score, reason=reason)


def momentum_filter_factory(filter_type: str = "composite", **config) -> BaseFilter:
    """动量筛选条件工厂函数。

    参数：
        filter_type: 筛选类型，可选 [\"rsi\", \"roc\", \"composite\", \"reversed_short\"] (默认 composite)
        **config: MomentumConfig 的配置项（period, threshold 等）

    返回：
        BaseFilter 子类实例
    """
    cfg = MomentumConfig(**config) if config else None

    if filter_type == "rsi":
        return RSIMomentumFilter(cfg)
    elif filter_type == "roc":
        return ROCMomentumFilter(cfg)
    elif filter_type == "composite" or not filter_type:
        return MomentumCompositeFilter(cfg)
    elif filter_type == "reversed_short":
        return ReversedShortFilter(**config)
    else:
        raise ValueError(f"Unsupported momentum filter type: {filter_type}")


class ReversedShortFilter(BaseFilter):
    """REVERSED_SHORT 策略筛选。

    核心逻辑：寻找满足以下条件中至少两个的股票，表明下跌动能衰竭，可能反转。

    1. 修正的MACD底背离：价格在近期低位，但MACD指标已明显回升。
    2. 可靠的放量突破：价格上穿MA20，且成交量显著大于20日均量。
    3. 放宽的RSI超卖启动：RSI从35以下的超卖/低位区金叉回升。
    4. （新增）价格在 MA60 上方，确认中期趋势向上（仅作为止损条件，不计入主要条件）。
    """

    def __init__(self, lookback_period: int = 60, rsi_period: int = 14,
                 macd_fast: int = 8, macd_slow: int = 21, macd_signal: int = 6,
                 volume_multiplier: float = 1.5, ma20_period: int = 20, ma60_period: int = 60,
                 rsi_oversold: float = 35.0, macd_recovery_threshold: float = 0.3):
        super().__init__()
        self.lookback_period = lookback_period
        self.rsi_period = rsi_period
        self.macd_fast = macd_fast
        self.macd_slow = macd_slow
        self.macd_signal = macd_signal
        self.volume_multiplier = volume_multiplier
        self.ma20_period = ma20_period
        self.ma60_period = ma60_period
        self.rsi_oversold = rsi_oversold
        self.macd_recovery_threshold = macd_recovery_threshold

    def name(self) -> str:
        return "REVERSED_SHORT"

    def category(self) -> str:
        return "momentum"

    def description(self) -> str:
        return ("REVERSED_SHORT 策略：寻找满足以下条件中至少两个的股票，表明下跌动能衰竭，可能反转。\n"
                "1. 修正的MACD底背离：价格在近期低位，但MACD指标已明显回升。\n"
                "2. 可靠的放量突破：价格上穿MA20，且成交量显著大于20日均量。\n"
                "3. 放宽的RSI超卖启动：RSI从35以下的超卖/低位区金叉回升。\n"
                "4. 价格在 MA60 上方，确认中期趋势向上（仅作为止损条件，不计入主要条件）。"
               )

    def expect_columns(self) -> List[str]:
        return ["open", "high", "low", "close", "volume"]

    def _calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        # MA20 and MA60
        df['ma20'] = df['close'].rolling(window=self.ma20_period).mean()
        df['ma60'] = df['close'].rolling(window=self.ma60_period).mean()
        # Volume MA20
        df['volume_ma20'] = df['volume'].rolling(window=20).mean()
        # MACD
        ema_fast = df['close'].ewm(span=self.macd_fast, adjust=False).mean()
        ema_slow = df['close'].ewm(span=self.macd_slow, adjust=False).mean()
        df['macd'] = ema_fast - ema_slow
        df['macd_signal'] = df['macd'].ewm(span=self.macd_signal, adjust=False).mean()
        # RSI
        delta = df['close'].diff()
        up = delta.clip(lower=0)
        down = -delta.clip(upper=0)
        ma_up = up.rolling(window=self.rsi_period).mean()
        ma_down = down.rolling(window=self.rsi_period).mean()
        df['rsi'] = 100 - (100 / (1 + ma_up / ma_down))
        return df

    def apply(self, df: pd.DataFrame) -> FilterResult:
        if len(df) < max(self.lookback_period, self.ma60_period, 20) + 1:
            return FilterResult(symbol="unknown", passed=False, score=0.0, reason="数据不足")

        df = self._calculate_indicators(df)

        # 只检查最后一个交易日
        current_idx = -1
        current_data = df.iloc[current_idx]
        prev_data = df.iloc[current_idx - 1]

        conditions_met = 0

        # --- 条件1：修正的MACD底背离检查 ---
        lookback_period = self.lookback_period
        recent_data = df.iloc[-lookback_period:]
        price_trough_date = recent_data['close'].idxmin()
        macd_at_trough = df.loc[price_trough_date]['macd']
        current_macd = current_data['macd']

        # 背离条件：价格创新低但 MACD 明显回升（用绝对差值，避免负数乘法陷阱）
        if (df.index[current_idx] - price_trough_date).days > 3:
            macd_recovery = current_macd - macd_at_trough  # 正值表示 MACD 已回升
            price_still_low = current_data['close'] < df.loc[price_trough_date]['close'] * 1.15
            # MACD 回升幅度需超过其自身绝对值的 30%（用绝对值避免符号问题）
            if macd_recovery > abs(macd_at_trough) * self.macd_recovery_threshold and price_still_low:
                conditions_met += 1

        # --- 条件2：RSI超卖区启动 ---
        if prev_data['rsi'] < self.rsi_oversold and current_data['rsi'] > prev_data['rsi']:
            conditions_met += 1

        # --- 条件3：可靠的放量突破MA20 ---
        if (prev_data['close'] < prev_data['ma20'] and \
            current_data['close'] > current_data['ma20'] and \
            current_data['volume'] > current_data['volume_ma20'] * self.volume_multiplier):
            conditions_met += 1

        # --- 条件4（新增）：价格在 MA60 上方，确认中期趋势向上 ---
        # 只有在中期趋势健康时才加分，避免在深度下跌中抄底
        # 此条件不计入主要条件，仅作为额外检查，如果不满足则直接不通过
        if not pd.isna(current_data['ma60']) and current_data['close'] > current_data['ma60']:
            # 趋势向上，条件满足，但不增加 conditions_met
            pass
        else:
            # 趋势不向上，直接不通过
            return FilterResult(symbol="unknown", passed=False, score=0.0, reason="价格未在 MA60 上方，中期趋势不佳")

        # 如果满足至少2个条件，则产生信号
        if conditions_met >= 2:
            # 计算一个简单的得分：条件满足的数量（2或3）除以 3
            score = conditions_met / 3.0
            return FilterResult(symbol="unknown", passed=True, score=score, reason=f"满足 {conditions_met}/3 条件")
        else:
            return FilterResult(symbol="unknown", passed=False, score=0.0, reason=f"仅满足 {conditions_met}/3 条件")
