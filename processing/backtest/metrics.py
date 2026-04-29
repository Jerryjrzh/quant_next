"""Backtest Metrics Module

Contains functions for calculating performance metrics from backtest results.
Extracted from BacktestEngine for better modularity and reuse.
"""

import numpy as np
import pandas as pd
from typing import List, Dict, Any
from dataclasses import dataclass


@dataclass
class TradeRecord:
    """Simple trade record for metrics calculation."""
    symbol: str
    entry_date: pd.Timestamp
    exit_date: pd.Timestamp
    entry_price: float
    exit_price: float
    quantity: int
    pnl: float
    return_pct: float


def compute_metrics(returns: pd.Series,
                    position: pd.Series,
                    equity_curve: pd.Series,
                    trades: List[TradeRecord]) -> Dict[str, Any]:
    """Calculate backtest performance metrics.

    Args:
        returns: Series of asset returns (price changes)
        position: Series indicating position (0/1) over time
        equity_curve: Series of portfolio equity over time
        trades: List of completed trade records

    Returns:
        Dictionary of performance metrics
    """
    if len(equity_curve) < 2:
        return {"error": "Insufficient data to calculate metrics"}

    # Calculate net returns from equity curve (already includes costs)
    net_returns = equity_curve.pct_change().fillna(0)

    total_days = len(equity_curve)
    years = total_days / 252 if total_days > 0 else 1

    # 1. Cumulative return
    cumulative_return = (equity_curve.iloc[-1] / equity_curve.iloc[0]) - 1

    # 2. Annualized return
    annualized_return = ((1 + cumulative_return) ** (1/years)) - 1 if years > 0 else 0

    # 3. Maximum drawdown
    rolling_max = equity_curve.cummax()
    drawdown = (equity_curve - rolling_max) / rolling_max
    max_drawdown = drawdown.min()

    # 4. Sharpe ratio (assuming 2% risk-free rate)
    risk_free_rate = 0.02 / 252
    excess_returns = net_returns - risk_free_rate
    sharpe_ratio = np.sqrt(252) * excess_returns.mean() / excess_returns.std() if excess_returns.std() != 0 else 0

    # 5. Trade statistics
    num_trades = len(trades)
    if num_trades > 0:
        wins = sum(1 for t in trades if t.return_pct > 0)
        win_rate = wins / num_trades
        avg_trade_return = np.mean([t.return_pct for t in trades])
        profit_factor = sum(abs(t.pnl) for t in trades if t.pnl > 0) / max(1, sum(abs(t.pnl) for t in trades if t.pnl < 0))
    else:
        win_rate = avg_trade_return = profit_factor = 0

    # 6. Volatility and related ratios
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


if __name__ == "__main__":
    # Simple test
    import pandas as pd
    import numpy as np
    
    # Create dummy data
    dates = pd.date_range("2020-01-01", periods=100)
    equity = pd.Series(np.cumprod(1 + np.random.normal(0.0005, 0.01, 100)) * 100000, index=dates)
    returns = equity.pct_change().fillna(0)
    position = pd.Series([1 if i % 10 < 5 else 0 for i in range(len(dates))], index=dates)
    
    # Dummy trades
    trades = [
        TradeRecord("TEST", dates[0], dates[10], 100, 110, 100, 1000, 10.0),
        TradeRecord("TEST", dates[20], dates[30], 105, 95, 100, -1000, -9.5)
    ]
    
    metrics = compute_metrics(returns, position, equity, trades)
    print("Metrics:")
    for k, v in metrics.items():
        print(f"  {k}: {v}")