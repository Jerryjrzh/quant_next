"""Backtest Evaluator Module

Provides functions for evaluating and comparing backtest results.
Includes report generation, statistical significance testing, and risk analysis.
"""

import pandas as pd
import numpy as np
from typing import List, Dict, Any, Optional, Union
from datetime import datetime
import json
from .metrics import TradeRecord


class BacktestEvaluator:
    """Evaluates backtest results and generates reports."""

    @staticmethod
    def generate_report(result: Dict[str, Any]) -> str:
        """Generate a human-readable report from backtest metrics.

        Args:
            result: Dictionary of metrics (as returned by compute_metrics)

        Returns:
            Formatted report string
        """
        if "error" in result:
            return f"❌ Backtest Error: {result['error']}"

        lines = [
            "=" * 60,
            "BACKTEST PERFORMANCE REPORT",
            "=" * 60,
            f"Period: {result.get('total_days', 0)} trading days",
            "",
            "RETURNS",
            "-" * 60,
            f"Cumulative Return: {result.get('cumulative_return', 0):.2%}",
            f"Annualized Return: {result.get('annualized_return', 0):.2%}",
            f"Final Equity: ${result.get('final_equity', 0):,.2f}",
            "",
            "RISK METRICS",
            "-" * 60,
            f"Max Drawdown: {result.get('max_drawdown', 0):.2%}",
            f"Annualized Volatility: {result.get('volatility', 0):.2%}",
            f"Sharpe Ratio: {result.get('sharpe_ratio', 0):.2f}",
            f"Sortino Ratio: {result.get('sortino_ratio', 0):.2f}",
            f"Calmar Ratio: {result.get('calmar_ratio', 0):.2f}",
            "",
            "TRADE STATISTICS",
            "-" * 60,
            f"Number of Trades: {result.get('num_trades', 0)}",
            f"Win Rate: {result.get('win_rate', 0):.2%}",
            f"Average Trade Return: {result.get('avg_trade_return', 0):.2f}%",
            f"Profit Factor: {result.get('profit_factor', 0):.2f}",
            "",
            "=" * 60
        ]
        return "\n".join(lines)

    @staticmethod
    def compare_results(results: List[Dict[str, Any]], 
                        labels: Optional[List[str]] = None) -> pd.DataFrame:
        """Compare multiple backtest results side-by-side.

        Args:
            results: List of metric dictionaries
            labels: Optional list of labels for each result

        Returns:
            DataFrame with metrics as rows and results as columns
        """
        if labels is None:
            labels = [f"Strategy_{i+1}" for i in range(len(results))]
        
        # Ensure all results have same keys
        all_keys = set()
        for r in results:
            all_keys.update(r.keys())
        # Remove error keys if present
        all_keys.discard("error")
        
        # Build DataFrame
        data = {}
        for label, res in zip(labels, results):
            data[label] = {k: res.get(k, np.nan) for k in all_keys}
        
        df = pd.DataFrame(data)
        return df

    @staticmethod
    def save_results(result: Dict[str, Any], filepath: Union[str, Path]) -> None:
        """Save backtest results to JSON file.

        Args:
            result: Metrics dictionary
            filepath: Path to save JSON file
        """
        from pathlib import Path
        Path(filepath).parent.mkdir(parents=True, exist_ok=True)
        with open(filepath, 'w') as f:
            # Convert non-serializable objects (like Timestamp) to string
            serializable = {}
            for k, v in result.items():
                if isinstance(v, (pd.Timestamp, datetime)):
                    serializable[k] = v.isoformat()
                elif isinstance(v, (np.integer, np.floating)):
                    serializable[k] = float(v)
                elif isinstance(v, np.ndarray):
                    serializable[k] = v.tolist()
                else:
                    serializable[k] = v
            json.dump(serializable, f, indent=2)

    @staticmethod
    def load_results(filepath: Union[str, Path]) -> Dict[str, Any]:
        """Load backtest results from JSON file.

        Args:
            filepath: Path to JSON file

        Returns:
            Metrics dictionary
        """
        from pathlib import Path
        with open(filepath, 'r') as f:
            data = json.load(f)
        # Convert string dates back if needed (optional)
        return data

    @staticmethod
    def calculate_statistical_significance(returns_a: pd.Series,
                                           returns_b: pd.Series) -> Dict[str, float]:
        """Calculate statistical significance between two return series.

        Uses paired t-test on daily returns.

        Args:
            returns_a: First strategy's daily returns
            returns_b: Second strategy's daily returns

        Returns:
            Dictionary with t-statistic and p-value
        """
        from scipy import stats
        # Align indices
        aligned = pd.DataFrame({'A': returns_a, 'B': returns_b}).dropna()
        if len(aligned) < 2:
            return {"t_statistic": np.nan, "p_value": np.nan}
        
        t_stat, p_val = stats.ttest_rel(aligned['A'], aligned['B'])
        return {"t_statistic": t_stat, "p_value": p_val}


if __name__ == "__main__":
    # Example usage
    import pandas as pd
    import numpy as np
    
    # Create sample backtest results
    dates = pd.date_range("2020-01-01", periods=100)
    equity1 = pd.Series(np.cumprod(1 + np.random.normal(0.0005, 0.01, 100)) * 100000, index=dates)
    returns1 = equity1.pct_change().fillna(0)
    position1 = pd.Series([1 if i % 10 < 5 else 0 for i in range(len(dates))], index=dates)
    
    trades1 = [
        TradeRecord("TEST", dates[0], dates[10], 100, 110, 100, 1000, 10.0),
        TradeRecord("TEST", dates[20], dates[30], 105, 95, 100, -1000, -9.5)
    ]
    
    from processing.backtest.metrics import compute_metrics
    metrics1 = compute_metrics(returns1, position1, equity1, trades1)
    
    # Generate report
    report = BacktestEvaluator.generate_report(metrics1)
    print(report)
    
    # Save results
    BacktestEvaluator.save_results(metrics1, "/tmp/backtest_result.json")
    loaded = BacktestEvaluator.load_results("/tmp/backtest_result.json")
    print("\\nLoaded results keys:", list(loaded.keys()))