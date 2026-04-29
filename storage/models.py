from datetime import datetime
from enum import Enum
from typing import List, Optional

from sqlalchemy import (
    BigInteger, Column, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# SQLite 兼容性修复：为 INTEGER PRIMARY KEY 添加默认值生成器
def _sqlite_autoincrement_default():
    """SQLite AUTOINCREMENT 替代方案 - 通过数据库查询获取下一个 ID。
    
    注意：此函数仅在测试环境中使用，生产环境应依赖 SQLite AUTOINCREMENT。
    """
    import sqlite3
    conn = sqlite3.connect(":memory:")
    try:
        cursor = conn.execute("SELECT MAX(id) FROM stocks")
        max_id = cursor.fetchone()[0] or 0
        return max_id + 1
    finally:
        conn.close()


class Base(DeclarativeBase):
    """ORM 模型基类。
    
    所有模型继承此类以共享配置（如命名约定）。
    """
    __generate_metadata_operations__ = True


class MarketType(Enum):
    """市场类型枚举。
    
    SH: 上海证券交易所 (600xxx, 688xxx)
    SZ: 深圳证券交易所 (000xxx, 300xxx)
    BJ: 北京证券交易所 (8xxx, 43xxxx)
    """
    SH = "sh"
    SZ = "sz"
    BJ = "bj"


class Stock(Base):
    """股票基础信息模型。
    
    存储股票的静态元数据，如名称、行业分类等。
    """
    __tablename__ = "stocks"
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), unique=True, index=True, comment="股票代码，如 'sh600519'")
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    market: Mapped[MarketType] = mapped_column(String(2), nullable=False)  # 存储为字符串以兼容不同数据库
    sector: Mapped[Optional[str]] = mapped_column(String(100), index=True, comment="行业分类")
    industry: Mapped[Optional[str]] = mapped_column(String(100), index=True, comment="细分行业")
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, onupdate=datetime.now)
    
    # 关系映射
    klines: Mapped[List["DailyKLine"]] = relationship("DailyKLine", back_populates="stock", cascade="all, delete-orphan")
    trades: Mapped[List["TradeRecord"]] = relationship("TradeRecord", back_populates="stock", cascade="all, delete-orphan")
    
    __table_args__ = (
        Index("idx_stock_market_sector", "market", "sector"),
    )


class DailyKLine(Base):
    """日线 K 线数据模型。
    
    存储股票每日价格、成交量等历史行情数据。
    使用复合主键 (symbol, date) 确保唯一性并优化查询性能。
    """
    __tablename__ = "daily_data"
    
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), ForeignKey("stocks.symbol", ondelete="CASCADE"), nullable=False)
    date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    open: Mapped[float] = mapped_column(Float, nullable=False)
    high: Mapped[float] = mapped_column(Float, nullable=False)
    low: Mapped[float] = mapped_column(Float, nullable=False)
    close: Mapped[float] = mapped_column(Float, nullable=False)
    volume: Mapped[float] = mapped_column(Float, comment="成交量（手）")
    amount: Mapped[float] = mapped_column(Float, comment="成交额（元）")
    turnover: Mapped[Optional[float]] = mapped_column(Float, comment="换手率 (%)")
    adj_factor: Mapped[float] = mapped_column(Float, default=1.0, comment="前复权因子")
    is_adjusted: Mapped[bool] = mapped_column(default=True)  # 是否已前复权处理
    
    # 关系映射
    stock: Mapped["Stock"] = relationship("Stock", back_populates="klines")
    
    __table_args__ = (
        UniqueConstraint("symbol", "date", name="uq_daily_klines_symbol_date"),
        Index("idx_klines_symbol_date", "symbol", "date"),  # 覆盖索引，优化范围查询
        Index("idx_klines_date", "date"),  # 全市场日期筛选
    )


class TradeRecord(Base):
    """交易记录模型。
    
    存储回测或实盘产生的单笔交易详情。
    """
    __tablename__ = "trade_records"
    
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(String(100), ForeignKey("backtest_results.task_id", ondelete="CASCADE"), index=True, comment="关联的回测任务 ID")
    strategy_name: Mapped[str] = mapped_column(String(100), index=True)
    symbol: Mapped[str] = mapped_column(String(20), ForeignKey("stocks.symbol", ondelete="CASCADE"), nullable=False)
    entry_date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    exit_date: Mapped[Optional[datetime]] = mapped_column(DateTime, index=True)
    entry_price: Mapped[float] = mapped_column(Float, nullable=False)
    exit_price: Mapped[Optional[float]] = mapped_column(Float)
    quantity: Mapped[int] = mapped_column(BigInteger, default=1)
    pnl: Mapped[float] = mapped_column(Float, comment="盈亏金额")
    return_pct: Mapped[float] = mapped_column(Float, comment="收益率 (%)")
    notes: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    
    # 关系映射
    stock: Mapped["Stock"] = relationship("Stock", back_populates="trades")
    
    __table_args__ = (
        Index("idx_trades_task", "task_id"),
        Index("idx_trades_symbol_date", "symbol", "entry_date"),
    )


class BacktestResult(Base):
    """回测结果汇总模型。
    
    存储单次完整回测的性能指标及元数据，关联交易记录详情。
    """
    __tablename__ = "backtest_results"
    
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    strategy_name: Mapped[str] = mapped_column(String(100), index=True)
    symbol: Mapped[Optional[str]] = mapped_column(String(20), index=True, comment="单股回测时记录股票代码")
    start_date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    end_date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    initial_capital: Mapped[float] = mapped_column(Float, default=100_000.0)
    final_equity: Mapped[float] = mapped_column(Float)
    cumulative_return: Mapped[float] = mapped_column(Float)
    annualized_return: Mapped[float] = mapped_column(Float)
    max_drawdown: Mapped[float] = mapped_column(Float)
    sharpe_ratio: Mapped[float] = mapped_column(Float)
    sortino_ratio: Mapped[Optional[float]] = mapped_column(Float)
    calmar_ratio: Mapped[Optional[float]] = mapped_column(Float)
    volatility: Mapped[float] = mapped_column(Float)
    win_rate: Mapped[float] = mapped_column(Float)
    num_trades: Mapped[int] = mapped_column(BigInteger, default=0)
    avg_trade_return: Mapped[float] = mapped_column(Float)
    profit_factor: Mapped[float] = mapped_column(Float)
    total_days: Mapped[int] = mapped_column(BigInteger)
    equity_curve_json: Mapped[str] = mapped_column(Text, comment="净值曲线 JSON 序列化")
    trades_count: Mapped[int] = mapped_column(BigInteger, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    status: Mapped[str] = mapped_column(String(20), default="completed")  # completed | failed | cancelled
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    
    trades: Mapped[List["TradeRecord"]] = relationship("TradeRecord", backref="backtest_result", cascade="all, delete-orphan")


class BenchmarkComparison(Base):
    """基准对比数据模型。
    
    存储回测结果与基准指数的对比指标，一对一关联 BacktestResult。
    """
    __tablename__ = "benchmark_comparisons"
    
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    backtest_result_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("backtest_results.id", ondelete="CASCADE"), unique=True)
    benchmark_symbol: Mapped[str] = mapped_column(String(20), nullable=False)
    benchmark_cumulative_return: Mapped[float] = mapped_column(Float)
    alpha: Mapped[float] = mapped_column(Float, comment="超额收益")
    beta: Mapped[float] = mapped_column(Float, comment="市场相关性系数")
    tracking_error: Mapped[float] = mapped_column(Float, comment="跟踪误差 (年化)")
    information_ratio: Mapped[float] = mapped_column(Float, comment="信息比率")
    relative_drawdown: Mapped[Optional[float]] = mapped_column(Float)
    
    backtest_result: Mapped["BacktestResult"] = relationship("BacktestResult", backref="benchmark")


def get_model_summary() -> str:
    """生成模型结构摘要。
    
    返回：
        str: 所有 ORM 模型的表名、字段及关系描述，用于文档或日志输出。
    """
    output = ["=== Database Model Summary ==="]
    for model in Base.__subclasses__():
        table_name = model.__tablename__
        columns = [col.name for col in model.__mapper__.columns]
        relationships = [rel.key for rel in model.__mapper__.relationships] if hasattr(model, "__mapper__") else []
        output.append(f"Table: {table_name}")
        output.append(f"  Columns: {', '.join(columns)}")
        if relationships:
            output.append(f"  Relationships: {', '.join(relationships)}")
    return "\n".join(output)
