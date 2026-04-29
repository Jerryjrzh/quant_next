#!/usr/bin/env python3
"""
Process 5-minute data for sh600398: parse, save CSV, resample to hourly, save CSV.
"""

import sys
import os
from datetime import datetime, timedelta

# Add quant_base backend to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'quant_base', 'backend'))

from data_loader import get_5min_data, resample_5min_to_other_timeframes
import pandas as pd

def main():
    symbol = 'sh600398'
    # Path to the .lc5 file
    base_path = os.path.expanduser("~/.local/share/tdxcfv/drive_c/tc/vipdoc")
    # Build path using the same logic as in data_loader
    from data_loader import _build_paths
    market, daily_file, min5_file = _build_paths(symbol, base_path)
    print(f"Market: {market}")
    print(f"5-min file: {min5_file}")
    
    if not os.path.exists(min5_file):
        print(f"File not found: {min5_file}")
        return 1
    
    # Load 5-minute data
    df_5min = get_5min_data(min5_file)
    if df_5min is None or df_5min.empty:
        print("Failed to load 5-minute data or data is empty.")
        return 1
    
    print(f"Loaded 5-minute data shape: {df_5min.shape}")
    print(f"Date range: {df_5min.index.min()} to {df_5min.index.max()}")
    
    # Determine cutoff for last 6 months
    max_date = df_5min.index.max()
    cutoff_date = max_date - pd.DateOffset(months=6)
    print(f"Cutoff date (6 months before {max_date}): {cutoff_date}")
    
    # Filter data
    df_5min_recent = df_5min[df_5min.index >= cutoff_date].copy()
    print(f"Filtered to last 6 months: {df_5min_recent.shape[0]} rows")
    
    if df_5min_recent.empty:
        print("No data in the last 6 months.")
        return 1
    
    # Save 5-minute CSV
    data_dir = os.path.join(os.path.dirname(__file__), '..', 'data')
    os.makedirs(data_dir, exist_ok=True)
    csv_5min_path = os.path.join(data_dir, f"{symbol}_5min.csv")
    df_5min_recent.to_csv(csv_5min_path)
    print(f"Saved 5-minute data to: {csv_5min_path}")
    
    # Resample to hourly
    # Use the provided resample function
    resampled = resample_5min_to_other_timeframes(df_5min_recent)
    df_hourly = resampled.get('60min')
    if df_hourly is None or df_hourly.empty:
        print("Failed to resample to hourly.")
        return 1
    
    print(f"Hourly data shape: {df_hourly.shape}")
    print(f"Hourly date range: {df_hourly['datetime'].min()} to {df_hourly['datetime'].max()}")
    
    # Save hourly CSV
    csv_hourly_path = os.path.join(data_dir, f"{symbol}_hourly.csv")
    df_hourly.to_csv(csv_hourly_path, index=False)
    print(f"Saved hourly data to: {csv_hourly_path}")
    
    # Optional: trading day check - ensure we have data for each trading day
    # We'll just print a warning if any trading day missing expected bars.
    # Expect 48 bars per trading day (9:30-15:00, 5-minute intervals)
    df_5min_recent = df_5min_recent.copy()
    df_5min_recent['date'] = df_5min_recent.index.date
    df_5min_recent['time'] = df_5min_recent.index.time
    # Count bars per day
    bars_per_day = df_5min_recent.groupby('date').size()
    expected_bars = 48
    missing_days = bars_per_day[bars_per_day != expected_bars]
    if not missing_days.empty:
        print(f"Warning: {len(missing_days)} days do not have {expected_bars} 5-minute bars.")
        for date, count in missing_days.head().items():
            print(f"  {date}: {count} bars")
    else:
        print("All trading days have expected 48 5-minute bars.")
    
    return 0

if __name__ == '__main__':
    sys.exit(main())