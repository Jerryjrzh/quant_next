"""
数据模式定义模块 - 统一数据结构契约

根据架构设计文档，定义所有核心数据结构的标准化格式。
确保各层之间通过明确的接口契约进行通信。

Python 3.14 兼容性：使用 typing 和 dataclasses
"""

from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import List, Dict, Any, Optional, Protocol
import pandas as pd


# ── 枚举类型定义 ────────────────────────────────────────────────

class DataPeriod(Enum):
    """数据周期类型"""
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    MINUTE_5 = "5min"
    MINUTE_15 = "15min"
    MINUTE_30 = "30min"
    MINUTE_60 = "60min"


class AdjustmentType(Enum):
    """复权类型"""
    NONE = "none"
    FORWARD = "forward"  # 前复权
    BACKWARD = "backward"  # 后复权


class Market(Enum):
    """股票市场"""
    SHANGHAI = "sh"
    SHENZHEN = "sz"
    BEIJING = "bj"
    HK = "ds"


# ── 数据模型定义 ────────────────────────────────────────────────

@dataclass(frozen=True)
class StockMetadata:
    """股票元数据"""
    symbol: str                    # 股票代码 (如 "sh600519")
    name: Optional[str] = None     # 股票名称
    market: Market = Market.SHANGHAI
    sector: Optional[str] = None   # 所属行业
    industry: Optional[str] = None # 细分行业
    listed_date: Optional[datetime] = None
    is_active: bool = True
    is_st: bool = False            # 是否 ST 股票
    is_delisted: bool = False      # 是否退市


@dataclass(frozen=True)
class KlineData:
    """K线数据 - 标准化 DataFrame 结构"""
    
    # 必须包含的列（通过验证）
    date: pd.Series              # DatetimeIndex
    open: pd.Series              # float64, 开盘价
    high: pd.Series              # float64, 最高价
    low: pd.Series               # float64, 最低价
    close: pd.Series             # float64, 收盘价
    volume: pd.Series            # int64/float64, 成交量
    amount: Optional[pd.Series] = None  # float64, 成交额（可选）
    
    # 元数据
    period: DataPeriod = DataPeriod.DAILY
    adjustment: AdjustmentType = AdjustmentType.FORWARD
    stock_metadata: Optional[StockMetadata] = None
    
    def to_dataframe(self) -> pd.DataFrame:
        """转换为 DataFrame"""
        df = pd.DataFrame({
            "date": self.date,
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
        })
        
        if self.amount is not None:
            df["amount"] = self.amount
        
        # 设置日期索引
        df.set_index("date", inplace=True)
        return df
    
    @classmethod
    def from_dataframe(cls, df: pd.DataFrame, period: DataPeriod = DataPeriod.DAILY,
                       adjustment: AdjustmentType = AdjustmentType.FORWARD,
                       metadata: Optional[StockMetadata] = None) -> KlineData:
        """从 DataFrame 创建 KlineData"""
        
        # 验证必需列
        required_columns = ["open", "high", "low", "close", "volume"]
        for col in required_columns:
            if col not in df.columns:
                raise ValueError(f"缺少必需列: {col}")
        
        return cls(
            date=df.index,
            open=df["open"],
            high=df["high"],
            low=df["low"],
            close=df["close"],
            volume=df["volume"],
            amount=df.get("amount"),
            period=period,
            adjustment=adjustment,
            stock_metadata=metadata
        )


@dataclass(frozen=True)
class IndicatorResult:
    """技术指标计算结果"""
    
    indicator_name: str          # 指标名称 (如 "SMA", "MACD")
    values: pd.Series            # 指标值序列
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    def to_dataframe(self) -> pd.DataFrame:
        """转换为 DataFrame"""
        return pd.DataFrame({self.indicator_name: self.values})


@dataclass(frozen=True)
class ScreeningResult:
    """筛选结果 - 标准化输出格式"""
    
    timestamp: datetime = field(default_factory=datetime.now)
    mode: str = "weighted"       # 筛选模式
    min_score: float = 0.5       # 最低通过分数
    
    total_scanned: int = 0       # 总扫描数量
    passed_count: int = 0        # 通过数量
    pass_rate: float = 0.0       # 通过率
    
    passed_symbols: List[str] = field(default_factory=list)  # 通过的股票代码列表
    scores: Dict[str, float] = field(default_factory=dict)   # 每只股票的得分
    details: Dict[str, Any] = field(default_factory=dict)    # 详细结果（每只股票每个 Filter 的得分）


@dataclass(frozen=True)
class BacktestResult:
    """回测结果 - 标准化输出格式"""
    
    strategy_name: str           # 策略名称
    start_date: datetime         # 开始日期
    end_date: datetime           # 结束日期
    
    # 绩效指标
    cumulative_return: float = 0.0      # 累计收益率
    annualized_return: float = 0.0      # 年化收益率
    max_drawdown: float = 0.0           # 最大回撤
    sharpe_ratio: float = 0.0           # 夏普比率
    sortino_ratio: float = 0.0          # Sortino 比率
    calmar_ratio: float = 0.0           # Calmar 比率
    
    volatility: float = 0.0             # 年化波动率
    win_rate: float = 0.0               # 胜率
    num_trades: int = 0                 # 交易次数
    avg_trade_return: float = 0.0       # 平均单笔收益
    profit_factor: float = 0.0          # 盈亏比
    
    final_equity: float = 0.0           # 最终净值
    total_days: int = 0                 # 总交易日数
    
    trades: List[Dict[str, Any]] = field(default_factory=list)  # 交易记录


# ── 数据验证器协议 ────────────────────────────────────────────────

class DataValidator(Protocol):
    """数据验证器协议"""
    
    def validate_kline(self, df: pd.DataFrame) -> tuple[bool, List[str]]:
        """验证 K线数据结构"""
        ...
    
    def validate_indicators(self, df: pd.DataFrame, indicators: List[str]) -> tuple[bool, List[str]]:
        """验证指标数据完整性"""
        ...


# ── 工厂函数 ────────────────────────────────────────────────────────

def create_kline_metadata(symbol: str, market: Market = Market.SHANGHAI) -> StockMetadata:
    """创建股票元数据（便捷函数）"""
    return StockMetadata(
        symbol=symbol,
        market=market,
        is_active=True,
        is_st=False,
        is_delisted=False
    )


def validate_kline_structure(df: pd.DataFrame) -> tuple[bool, List[str]]:
    """验证 K线 DataFrame 结构是否符合标准"""
    
    errors = []
    
    # 检查必需列
    required_columns = ["open", "high", "low", "close", "volume"]
    for col in required_columns:
        if col not in df.columns:
            errors.append(f"缺少必需列: {col}")
    
    # 检查数据类型
    numeric_cols = ["open", "high", "low", "close", "volume"]
    for col in numeric_cols:
        if col in df.columns and not pd.api.types.is_numeric_dtype(df[col]):
            errors.append(f"列 '{col}' 类型不正确，应为数值类型")
    
    # 检查价格合理性（价格为正）
    price_cols = ["open", "high", "low", "close"]
    for col in price_cols:
        if col in df.columns:
            negative_count = (df[col] <= 0).sum()
            if negative_count > 0:
                errors.append(f"列 '{col}' 包含 {negative_count} 个非正值")
    
    # 检查逻辑关系（high >= open/close >= low）
    if all(col in df.columns for col in ["open", "high", "low"]):
        invalid_high = (df["high"] < df["open"]).sum() + (df["high"] < df["close"]).sum()
        invalid_low = (df["low"] > df["open"]).sum() + (df["low"] > df["close"]).sum()
        
        if invalid_high > 0:
            errors.append(f"存在 {invalid_high} 行 high < open/close")
        if invalid_low > 0:
            errors.append(f"存在 {invalid_low} 行 low > open/close")
    
    # 检查索引是否为 DatetimeIndex
    if not isinstance(df.index, pd.DatetimeIndex):
        errors.append("DataFrame 索引应为 DatetimeIndex")
    
    return (len(errors) == 0, errors)


# ── 模块导出 ────────────────────────────────────────────────────────

__all__ = [
    # 枚举类型
    "DataPeriod",
    "AdjustmentType", 
    "Market",
    
    # 数据模型
    "StockMetadata",
    "KlineData",
    "IndicatorResult",
    "ScreeningResult",
    "BacktestResult",
    
    # 协议
    "DataValidator",
    
    # 工厂函数
    "create_kline_metadata",
    
    # 验证器
    "validate_kline_structure",
]
