import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from pathlib import Path

def generate_mock_data(symbol="000001", days=250):
    print(f"Generating mock data for {symbol}...")
    dates = pd.date_range("2024-01-01", periods=days)
    close = 10 + np.cumsum(np.random.randn(days) * 0.5)
    high = close + np.abs(np.random.randn(days) * 0.3)
    low = close - np.abs(np.random.randn(days) * 0.3)
    open_ = (high + low) / 2 + np.random.randn(days) * 0.1
    volume = np.random.randint(500000, 5000000, days)
    df = pd.DataFrame({
        "date": dates,
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume
    })
    df["date"] = df["date"].dt.strftime("%Y-%m-%d")
    output_path = Path(f"data/sample_data/{symbol}.csv")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)
    print(f"Saved {len(df)} rows to {output_path}")

if __name__ == "__main__":
    generate_mock_data("000001")
    generate_mock_data("600519")
    generate_mock_data("000034")
    generate_mock_data("^000300")
