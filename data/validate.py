import sys
sys.path.insert(0, '/home/hypnosis/data/quant_next')
from data.loader import get_multi_timeframe_data, resample_5min_to_other_timeframes
import pandas as pd
import os

def save_df_to_csv(df, name):
    if df is not None and not df.empty:
        df.to_csv(name)
        print(f"Saved {name}")
    else:
        print(f"No data for {name}")

def main():
    stock_code = "301330"
    base_path = None  # use default
    
    print(f"Loading raw data for {stock_code}...")
    raw_data = get_multi_timeframe_data(stock_code, base_path, adjustment='none')
    if raw_data['data_status']['daily_available']:
        save_df_to_csv(raw_data['daily_data'], f"{stock_code}_daily_raw.csv")
    if raw_data['data_status']['min5_available']:
        save_df_to_csv(raw_data['min5_data'], f"{stock_code}_5min_raw.csv")
    
    print("\nLoading forward adjusted data...")
    adj_data = get_multi_timeframe_data(stock_code, base_path, adjustment='forward')
    if adj_data['data_status']['daily_available']:
        daily_adj = adj_data['daily_data']
        save_df_to_csv(daily_adj, f"{stock_code}_daily_adjforward.csv")
        # Resample daily to weekly
        weekly = daily_adj.resample('W').agg({
            'open': 'first',
            'high': 'max',
            'low': 'min',
            'close': 'last',
            'volume': 'sum',
            'amount': 'sum'
        }).dropna(subset=['open'])
        weekly = weekly[weekly['open'] > 0]
        save_df_to_csv(weekly, f"{stock_code}_weekly_adjforward.csv")
    else:
        print("No daily data after adjustment")
    
    if adj_data['data_status']['min5_available']:
        min5_adj = adj_data['min5_data']
        # Note: adjustment only affects daily data, so 5min remains raw? Actually adjustment only applied to daily.
        # We'll still use the 5min data (raw) for resample to hourly.
        resampled = resample_5min_to_other_timeframes(min5_adj)
        if '60min' in resampled:
            hourly = resampled['60min']
            save_df_to_csv(hourly, f"{stock_code}_hourly_adjforward.csv")
        else:
            print("No 60min data from resample")
    else:
        print("No 5min data")

if __name__ == "__main__":
    main()
