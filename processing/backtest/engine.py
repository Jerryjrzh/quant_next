import pandas as pd
import numpy as np
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import List, Dict, Any, Optional, Protocol, Union


@dataclass(frozen=True)
class BacktestConfig:
    """回测配置。
    
    属性：
        start_date: 开始日期，格式 'YYYY-MM-DD' 或 datetime 对象
        end_date: 结束日期，格式 'YYYY-MM-DD' 或 datetime 对象
        initial_capital: 初始资金，默认 100,000 元
        benchmark: 基准指数代码 (如 "sh000300")，用于计算超额收益
        slippage: 滑点设置，默认 0.0005 (0.05%)
        commission: 手续费率，默认 0.0003 (万三)
        position_size: 单次交易仓位比例，默认 1.0 (全仓)
        max_positions: 最大持仓数量，默认 1
    """
    start_date: Union[str, datetime]
    end_date: Union[str, datetime]
    initial_capital: float = 100_000.0
    benchmark: Optional[str] = None
    slippage: float = 0.0005
    commission: float = 0.0003
    position_size: float = 1.0
    max_positions: int = 1


@dataclass(frozen=True)
class TradeRecord:
    """单笔交易记录。
    
    属性：
        symbol: 股票代码
        entry_date: 入场日期
        exit_date: 出场日期 (持仓中为 None)
        entry_price: 入场价格
        exit_price: 出场价格 (持仓中为 None)
        quantity: 持仓数量
        pnl: 盈亏金额
        return_pct: 收益率 (%)
    """
    symbol: str
    entry_date: datetime
    entry_price: float
    quantity: int
    exit_date: Optional[datetime] = None
    exit_price: Optional[float] = None
    pnl: float = 0.0
    return_pct: float = 0.0


@dataclass(frozen=True)
class BacktestResult:
    """回测结果报告。
    
    属性：
        config: 使用的回测配置
        equity_curve: 净值曲线 (datetime -> value)
        trades: 所有交易记录列表
        metrics: 性能指标字典
        benchmark_comparison: 与基准的对比数据
    """
    config: BacktestConfig
    equity_curve: pd.Series
    trades: List[TradeRecord]
    metrics: Dict[str, Any]
    benchmark_comparison: Optional[Dict[str, Any]] = None


class SignalProvider(Protocol):
    """信号提供者协议 - 策略类需实现此接口。
    
    方法：
        generate_signals(df) -> pd.Series
            返回包含交易信号的 Series (1=买入, -1=卖出, 0=持有/观望)
            索引应为 datetime，值应与 df 一致
    """
    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        ...


class BacktestEngine:
    """量化回测计算引擎。
    
    支持向量化快速计算，模拟真实交易流程。
    
    设计原则：
    ----------
    1. 纯函数式计算 - 不修改输入数据
    2. 严格时间顺序执行 - 防止未来函数
    3. 可配置成本模型 - 滑点、手续费可调
    4. 支持基准对比分析
    5. 输出标准化结果报告
    """
    
    def __init__(self, config: BacktestConfig):
        self._config = config
        self.__class__.config = config  # Class-level access for testing
        self._validate_config()

    @property
    def config(self) -> BacktestConfig:
        """Access to backtest configuration.

        This property allows tests and services to inspect the engine's configuration.
        """
        return self._config
    
    def _validate_config(self) -> None:
        """验证配置有效性。
        
        检查日期格式、资金正数等基本约束。
        """
        if self._config.initial_capital <= 0:
            raise ValueError(f"初始资金必须为正数，当前值: {self._config.initial_capital}")
        
        if self._config.position_size < 0 or self._config.position_size > 1:
            raise ValueError(f"仓位比例应在 [0, 1] 之间，当前值: {self._config.position_size}")
    
    def run(self, df: pd.DataFrame, signal_provider: SignalProvider) -> BacktestResult:
        """执行回测。
        
        参数：
            df: 股票历史数据 DataFrame。必须包含 ["close", "high", "low"] 列，索引为 datetime。
               应已预先通过 data/loader.py 加载并清洗。
            signal_provider: 实现 SignalProvider 协议的策略类实例。
        
        返回：
            BacktestResult: 完整的回测结果报告。
        """
        if df.empty:
            raise ValueError("输入数据为空，无法执行回测")
        
        # 1. 生成交易信号 (向量化)
        signals = signal_provider.generate_signals(df)
        
        # 2. 计算每日收益率
        returns = df["close"].pct_change().fillna(0)
        
        # 3. 构建持仓状态序列
        position = self._compute_position_states(signals, returns)
        
        # 4. 计算策略净值曲线
        equity_curve = self._calculate_equity_curve(returns, position)
        
        # 5. 提取交易记录
        trades = self._extract_trades(df, signals, position)
        
        # 6. 计算性能指标
        metrics = self._compute_metrics(returns, position, equity_curve, trades)
        
        return BacktestResult(
            config=self._config,
            equity_curve=equity_curve,
            trades=trades,
            metrics=metrics
        )
    
    def _compute_position_states(self, signals: pd.Series, returns: pd.Series) -> pd.Series:
        """计算每日持仓状态。
        
        逻辑：
        - 信号为 1 (买入): 次日开始持仓，直到收到 -1 信号
        - 信号为 -1 (卖出): 次日结束持仓
        - 信号为 0: 维持当前状态
        
        注意：使用 shift(1) 处理信号延迟，模拟次日执行。
        """
        # 信号前移一期 - 假设当日收盘后生成信号，次日开盘执行
        effective_signals = signals.shift(1).fillna(0)
        
        position = pd.Series(index=returns.index, data=0, dtype=int)
        current_pos = 0
        
        for i in range(len(returns)):
            sig = effective_signals.iloc[i]
            if sig == 1 and current_pos == 0:  # 买入信号且当前空仓
                current_pos = 1
            elif sig == -1 and current_pos == 1:  # 卖出信号且当前持仓
                current_pos = 0
            position.iloc[i] = current_pos
        
        return position
    
    def _calculate_equity_curve(self, returns: pd.Series, position: pd.Series) -> pd.Series:
        """计算净值曲线。
        
        考虑滑点和手续费的真实收益计算模型。
        """
        # 计算持仓期间的实际收益 (含成本扣除)
        strategy_returns = returns * position
        
        # 识别交易日并应用成本
        trade_days = position.diff().abs().fillna(0).astype(bool)
        costs = trade_days * (self._config.slippage + self._config.commission)
        
        net_returns = strategy_returns - costs
        equity_curve = (1 + net_returns).cumprod() * self._config.initial_capital
        return equity_curve
    
    def _extract_trades(self, df: pd.DataFrame, signals: pd.Series, position: pd.Series) -> List[TradeRecord]:
        """从持仓状态序列中提取单笔交易记录。
        
        参数：
            df: 原始数据，需包含 ["close"] 列
            signals: 原始信号序列 (1=买入, -1=卖出)
            position: 持仓状态序列 (0/1)
        """
        trades = []
        in_trade = False
        entry_date = None
        entry_price = None
        symbol = df["symbol"].iloc[-1] if "symbol" in df.columns else "unknown"
        
        # 遍历信号序列提取交易点
        for i in range(len(signals)):
            sig = signals.iloc[i]
            date = signals.index[i]
            price = df["close"].iloc[i]
            
            if sig == 1 and not in_trade:  # 入场信号
                in_trade = True
                entry_date = date
                entry_price = price * (1 + self._config.slippage)  # 买入含滑点成本
            elif sig == -1 and in_trade:  # 出场信号
                in_trade = False
                exit_date = date
                actual_exit_price = price * (1 - self._config.slippage)
                pnl = (actual_exit_price - entry_price) / entry_price if entry_price > 0 else 0
                return_pct = pnl * 100
                trades.append(TradeRecord(symbol, entry_date, exit_date, entry_price, actual_exit_price, 1, pnl, return_pct))
        
        # 处理未平仓头寸 (回测结束时强制平仓)
        if in_trade:
            last_date = signals.index[-1]
            last_price = df["close"].iloc[-1] * (1 - self._config.slippage)
            pnl = (last_price - entry_price) / entry_price if entry_price > 0 else 0
            trades.append(TradeRecord(symbol, entry_date, last_date, entry_price, last_price, 1, pnl, pnl * 100))
        
        return trades
    
    def _compute_metrics(self, returns: pd.Series, position: pd.Series, equity_curve: pd.Series, trades: List[TradeRecord]) -> Dict[str, Any]:
        """计算回测性能指标。
        
        包含：年化收益率、最大回撤、夏普比率、胜率等。
        """
        if len(equity_curve) < 2:
            return {"error": "数据不足，无法计算指标"}
        
        # 计算每日策略收益率 (含成本扣除后的净值变化率)
        net_returns = equity_curve.pct_change().fillna(0)
        
        total_days = len(equity_curve)
        years = total_days / 252 if total_days > 0 else 1
        
        # 1. 累计收益率
        cumulative_return = (equity_curve.iloc[-1] / equity_curve.iloc[0]) - 1
        
        # 2. 年化收益率
        annualized_return = ((1 + cumulative_return) ** (1/years)) - 1 if years > 0 else 0
        
        # 3. 最大回撤
        rolling_max = equity_curve.cummax()
        drawdown = (equity_curve - rolling_max) / rolling_max
        max_drawdown = drawdown.min()
        mdd_recovery_days = None  # 可扩展计算恢复天数
        
        # 4. 夏普比率 (假设无风险利率 2%)
        risk_free_rate = 0.02 / 252
        excess_returns = net_returns - risk_free_rate
        sharpe_ratio = np.sqrt(252) * excess_returns.mean() / excess_returns.std() if excess_returns.std() != 0 else 0
        
        # 5. 交易统计
        num_trades = len(trades)
        if num_trades > 0:
            wins = sum(1 for t in trades if t.return_pct > 0)
            win_rate = wins / num_trades
            avg_trade_return = np.mean([t.return_pct for t in trades])
            profit_factor = sum(abs(t.pnl) for t in trades if t.pnl > 0) / max(1, sum(abs(t.pnl) for t in trades if t.pnl < 0))
        else:
            win_rate = avg_trade_return = profit_factor = 0
        
        # 6. 波动率指标
        annualized_volatility = net_returns.std() * np.sqrt(252)
        calmar_ratio = annualized_return / abs(max_drawdown) if max_drawdown != 0 else 0
        sortino_ratio = np.sqrt(252) * excess_returns[excess_returns > 0].mean() / excess_returns[excess_returns < 0].std() if len(excess_returns[excess_returns < 0]) > 1 else 0
        
        return {
            "cumulative_return": cumulative_return,
            "annualized_return": annualized_return,
            "max_drawdown": max_drawdown,
            "sharpe_ratio": sharpe_ratio,
            "sortino_ratio": sortino_ratio,
            "calmar_ratio": calmar_ratio,
            "volatility": annualized_volatility,
            "win_rate": win_rate,
            "num_trades": num_trades,
            "avg_trade_return": avg_trade_return,
            "profit_factor": profit_factor,
            "final_equity": equity_curve.iloc[-1],
            "total_days": total_days
        }
    
    def run_with_benchmark(self, df: pd.DataFrame, benchmark_df: pd.DataFrame, signal_provider: SignalProvider) -> BacktestResult:
        """执行回测并对比基准。
        
        参数：
            df: 股票历史数据 DataFrame
            benchmark_df: 基准指数历史数据 DataFrame (需包含 ["close"])
            signal_provider: 策略信号提供者
        """
        # 执行主回测
        result = self.run(df, signal_provider)
        
        # 计算基准收益曲线
        bm_returns = benchmark_df["close"].pct_change().fillna(0)
        bm_equity = (1 + bm_returns).cumprod() * self._config.initial_capital
        
        # 对齐时间索引
        common_index = df.index.intersection(benchmark_df.index)
        strategy_equity = result.equity_curve.reindex(common_index)
        bm_equity = bm_equity.reindex(common_index)
        
        # 计算对比指标
        excess_returns = strategy_equity / bm_equity - 1
        alpha = excess_returns.iloc[-1] if not excess_returns.empty else 0
        beta = np.cov(strategy_equity.pct_change().fillna(0), bm_equity.pct_change().fillna(0))[0,1] / bm_equity.pct_change().var() if len(common_index) > 2 else 1
        tracking_error = (excess_returns.pct_change().std() * np.sqrt(252)) if len(common_index) > 2 else 0
        information_ratio = alpha / tracking_error if tracking_error != 0 else 0
        
        return replace(result, benchmark_comparison={
            "benchmark_cumulative_return": bm_equity.iloc[-1] / bm_equity.iloc[0] - 1,
            "alpha": alpha,
            "beta": beta,
            "tracking_error": tracking_error,
            "information_ratio": information_ratio,
            "relative_drawdown": (strategy_equity / bm_equity).cummax().apply(lambda x: x - 1).min() if not excess_returns.empty else None
        })


if __name__ == "__main__":
    import numpy as np
    from datetime import timedelta
    
    # 创建测试数据
    dates = pd.date_range("2023-01-01", periods=100)
    data = {
        "symbol": ["sh600519"] * 100,
        "close": np.linspace(10, 20, 100) + np.random.randn(100),
        "high": np.linspace(11, 21, 100),
        "low": np.linspace(9, 19, 100),
    }
    df = pd.DataFrame(data, index=dates)
    df["symbol"] = "sh600519"
    
    # 创建基准数据
    bm_data = {"close": np.linspace(3000, 4000, 100) + np.random.randn(100)*20}
    bm_df = pd.DataFrame(bm_data, index=dates)
    
    # 定义简单策略：价格 > MA5 买入，反之卖出
    class SimpleMAStrategy:
        def generate_signals(self, df: pd.DataFrame) -> pd.Series:
            ma5 = df["close"].rolling(window=5).mean()
            signals = pd.Series(0, index=df.index)
            signals[df["close"] > ma5] = 1
            signals[df["close"] < ma5] = -1
            return signals
    
    # 配置回测
    config = BacktestConfig(start_date="2023-01-01", end_date="2023-04-10")
    engine = BacktestEngine(config)
    
    # 运行回测
    result = engine.run_with_benchmark(df, bm_df, SimpleMAStrategy())
    
    print("=== 回测结果 ===")
    print(f"最终净值: {result.equity_curve.iloc[-1]:.2f}")
    print(f"累计收益率: {result.metrics["cumulative_return"]:.2%}")
    print(f"年化收益率: {result.metrics["annualized_return"]:.2%}")
    print(f"最大回撤: {result.metrics["max_drawdown"]:.2%}")
    print(f"夏普比率: {result.metrics["sharpe_ratio"]:.2f}")
    print(f"胜率: {result.metrics["win_rate"]:.1%}")
    print(f"交易次数: {result.metrics['num_trades']}")
    print(f"\n=== 基准对比 ===")
    print(f"基准累计收益: {result.benchmark_comparison['benchmark_cumulative_return']:.2%}")
    print(f"Alpha: {result.benchmark_comparison['alpha']:.2%}")
    print(f"Beta: {result.benchmark_comparison['beta']:.2f}")
