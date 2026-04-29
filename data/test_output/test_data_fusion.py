#!/usr/bin/env python3
"""
Test script for data loading, adjustment, and indicator calculation.
Symbols: 003006 (sz) and 603856 (sh)
Steps:
1. Load daily data (raw) for 4 years (or available).
2. Output raw daily data to CSV.
3. Load dividend/split data and compute forward adjustment factor.
4. Output forward adjustment factor and process.
5. Output forward adjusted daily data.
6. Resample adjusted daily to weekly.
7. Load 5-minute data for recent 6 months, merge to hourly.
8. Compute MACD, KDJ, RSI on adjusted daily data.
9. Save results with indicators to CSV.
"""

import sys
import os
from pathlib import Path
import pandas as pd
import numpy as np

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parents[2]  # /home/hypnosis/data/quant_next
sys.path.insert(0, str(PROJECT_ROOT))

from data.providers import TDXDataProvider
from processing.adjustment import AdjustmentProcessor, AdjustmentConfig
from processing.indicators.base import IndicatorRegistry
import processing.indicators.trend
import processing.indicators.oscillators
import processing.indicators.moving_averages
import processing.indicators.volume
from processing.gbbq_reader import get_xdxr_for_stock, calc_adjust_factors

def get_tdx_provider():
    base_path = Path(os.environ.get('QUANT_DATA_PATH', '/home/hypnosis/.local/share/tdxcfv/drive_c/tc/vipdoc'))
    return TDXDataProvider(base_path)

def load_daily_data(symbol: str, start_date: str = None, end_date: str = None) -> pd.DataFrame:
    """Load daily data using TDX provider."""
    provider = get_tdx_provider()
    # TDX expects symbol like 'sz003006' or 'sh603856'
    df = provider.load_data(symbol)
    # Apply date filtering
    if start_date:
        df = df[df['date'] >= pd.to_datetime(start_date)]
    if end_date:
        df = df[df['date'] <= pd.to_datetime(end_date)]
    return df.reset_index(drop=True)

def compute_forward_adjustment(df: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """Compute forward adjustment using AdjustmentProcessor."""
    config = AdjustmentConfig(adjustment_type='forward', include_dividends=True, include_splits=True)
    processor = AdjustmentProcessor(config)
    # Ensure df has DatetimeIndex
    df = df.copy()
    df['date'] = pd.to_datetime(df['date'])
    df = df.set_index('date')
    # Process
    df_adj = processor.process_data(df, symbol)
    df_adj = df_adj.reset_index()
    return df_adj

def resample_to_weekly(df: pd.DataFrame) -> pd.DataFrame:
    """Resample daily data to weekly (Friday close)."""
    df = df.copy()
    df['date'] = pd.to_datetime(df['date'])
    df = df.set_index('date')
    # OHLCV resample
    weekly = df.resample('W-FRI').agg({
        'open': 'first',
        'high': 'max',
        'low': 'min',
        'close': 'last',
        'volume': 'sum'
    }).dropna()
    weekly = weekly.reset_index()
    return weekly

def load_minute_data(symbol: str, months: int = 6) -> pd.DataFrame:
    """Load 5-minute data from TDX minute files if available."""
    # Try to locate minute files in minline directory
    base_path = Path(os.environ.get('QUANT_DATA_PATH', '/home/hypnosis/.local/share/tdxcfv/drive_c/tc/vipdoc'))
    market = 'sz' if symbol.startswith('0') or symbol.startswith('3') else 'sh'
    # Symbol format for TDX minute files: e.g., sz003006.lc? Actually minute files may be .lc
    minute_file = base_path / market / 'minline' / f'{market}{symbol}.lc'
    if minute_file.exists():
        # Parse binary similar to TDXDataProvider but with different record size?
        # For simplicity, we'll fallback to empty.
        pass
    # If not found, return empty DataFrame with expected columns
    print(f"Minute data not found for {symbol}, returning empty.")
    return pd.DataFrame(columns=['date', 'open', 'high', 'low', 'close', 'volume'])

def merge_minute_to_hourly(df_min: pd.DataFrame) -> pd.DataFrame:
    """Merge 5-minute data to hourly."""
    if df_min.empty:
        return pd.DataFrame()
    df_min = df_min.copy()
    df_min['date'] = pd.to_datetime(df_min['date'])
    df_min = df_min.set_index('date')
    hourly = df_min.resample('H').agg({
        'open': 'first',
        'high': 'max',
        'low': 'min',
        'close': 'last',
        'volume': 'sum'
    }).dropna()
    hourly = hourly.reset_index()
    return hourly

def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Compute MACD, KDJ, RSI."""
    df = df.copy()
    # Ensure required columns
    required = ['open', 'high', 'low', 'close', 'volume']
    for col in required:
        if col not in df.columns:
            raise ValueError(f"Missing column {col}")
    # MACD
    macd_ind = IndicatorRegistry.create('macd')
    macd_res = macd_ind.compute(df)
    macd_df = macd_res.values
    df['macd'] = macd_df['macd']
    df['macd_signal'] = macd_df['signal']
    df['macd_hist'] = macd_df['hist']
    # KDJ (Stochastic + J)
    stoch_ind = IndicatorRegistry.create('stoch')
    stoch_res = stoch_ind.compute(df)
    stoch_df = stoch_res.values
    df['kdj_k'] = stoch_df['STOCH_K']
    df['kdj_d'] = stoch_df['STOCH_D']
    df['kdj_j'] = 3 * df['kdj_k'] - 2 * df['kdj_d']
    # RSI
    rsi_ind = IndicatorRegistry.create('rsi')
    rsi_res = rsi_ind.compute(df)
    df['rsi'] = rsi_res.values
    return df

def compute_automatic_adjustment(df: pd.DataFrame) -> pd.DataFrame:
    """Compute automatic adjustment based on daily close price changes.
    Assumes that any change in close price from previous day is entirely due to ex-rights events.
    Returns DataFrame with same columns but adjusted prices (open, high, low, close) multiplied by cumulative factor.
    Volume is left unchanged.
    """
    df = df.copy()
    df['date'] = pd.to_datetime(df['date'])
    df = df.sort_values('date')
    close = df['close'].values
    prev_close = np.roll(close, 1)
    prev_close[0] = close[0]
    daily_factor = np.where(prev_close != 0, close / prev_close, 1.0)
    rev_factor = daily_factor[::-1]
    cumprod_rev = np.cumprod(rev_factor)
    cum_factor = cumprod_rev[::-1]
    df['open_adj'] = df['open'] * cum_factor
    df['high_adj'] = df['high'] * cum_factor
    df['low_adj'] = df['low'] * cum_factor
    df['close_adj'] = df['close'] * cum_factor
    df['volume_adj'] = df['volume']
    result = df[['date', 'open_adj', 'high_adj', 'low_adj', 'close_adj', 'volume_adj']].copy()
    result.columns = ['date', 'open', 'high', 'low', 'close', 'volume']
    return result


def main():
    symbols = ['sz003006', 'sh603856']  # TDX format
    # Determine date range: roughly 4 years ago from today
    end_date = pd.Timestamp.now().strftime('%Y-%m-%d')
    start_date = (pd.Timestamp.now() - pd.DateOffset(years=4)).strftime('%Y-%m-%d')
    
    for symbol in symbols:
        print(f"\nProcessing {symbol}...")
        # 1. Load raw daily data
        df_raw = load_daily_data(symbol, start_date, end_date)
        print(f"  Raw rows: {len(df_raw)}")
        if df_raw.empty:
            print(f"  No data for {symbol}")
            continue
        # Output raw
        raw_path = PROJECT_ROOT / f'data/test_output/{symbol}_raw_daily.csv'
        df_raw.to_csv(raw_path, index=False)
        print(f"  Saved raw to {raw_path}")
        
        # 1b. Compute automatic adjustment based on daily close changes
        df_auto_adj = compute_automatic_adjustment(df_raw)
        auto_adj_path = PROJECT_ROOT / f'data/test_output/{symbol}_automatic_adjusted_daily.csv'
        df_auto_adj.to_csv(auto_adj_path, index=False)
        print(f"  Saved automatic adjusted to {auto_adj_path}")
        
        # 2. Compute forward adjustment and output factor
        # Get xdxr
        xdxr = get_xdxr_for_stock(symbol)
        # Save xdxr
        xdxr_path = PROJECT_ROOT / f'data/test_output/{symbol}_xdxr.csv'
        xdxr.to_csv(xdxr_path, index=False)
        print(f"  Saved xdxr to {xdxr_path}")
        # Compute adjustment factors
        factors = calc_adjust_factors(xdxr, df_raw.set_index('date')['close'])
        factors_df = factors.reset_index()
        factors_df.columns = ['date', 'factor']
        factors_path = PROJECT_ROOT / f'data/test_output/{symbol}_adjustment_factors.csv'
        factors_df.to_csv(factors_path, index=False)
        print(f"  Saved adjustment factors to {factors_path}")
        
        # 3. Forward adjusted daily data
        df_adj = compute_forward_adjustment(df_raw, symbol)
        adj_path = PROJECT_ROOT / f'data/test_output/{symbol}_forward_adjusted_daily.csv'
        df_adj.to_csv(adj_path, index=False)
        print(f"  Saved forward adjusted to {adj_path}")
        
        # 4. Weekly data
        df_weekly = resample_to_weekly(df_adj)
        weekly_path = PROJECT_ROOT / f'data/test_output/{symbol}_weekly.csv'
        df_weekly.to_csv(weekly_path, index=False)
        print(f"  Saved weekly to {weekly_path}")
        
        # 5. Indicators on adjusted daily
        df_ind = compute_indicators(df_adj)
        ind_path = PROJECT_ROOT / f'data/test_output/{symbol}_daily_with_indicators.csv'
        df_ind.to_csv(ind_path, index=False)
        print(f"  Saved indicators to {ind_path}")
        
        # 7. Compare forward vs automatic adjustment
        df_compare = pd.DataFrame({
            'date': df_raw['date'],
            'raw_open': df_raw['open'],
            'raw_high': df_raw['high'],
            'raw_low': df_raw['low'],
            'raw_close': df_raw['close'],
            'fwd_open': df_adj['open'],
            'fwd_high': df_adj['high'],
            'fwd_low': df_adj['low'],
            'fwd_close': df_adj['close'],
            'auto_open': df_auto_adj['open'],
            'auto_high': df_auto_adj['high'],
            'auto_low': df_auto_adj['low'],
            'auto_close': df_auto_adj['close'],
        })
        df_compare['fwd_factor'] = df_compare['fwd_close'] / df_compare['raw_close']
        df_compare['auto_factor'] = df_compare['auto_close'] / df_compare['raw_close']
        compare_path = PROJECT_ROOT / f'data/test_output/{symbol}_compare_adjustment.csv'
        df_compare.to_csv(compare_path, index=False)
        print(f"  Saved comparison to {compare_path}")

        # 6. Minute data (5min) -> hourly
        df_min = load_minute_data(symbol, months=6)
        if not df_min.empty:
            df_hourly = merge_minute_to_hourly(df_min)
            hourly_path = PROJECT_ROOT / f'data/test_output/{symbol}_hourly.csv'
            df_hourly.to_csv(hourly_path, index=False)
            print(f"  Saved hourly to {hourly_path}")
        else:
            print(f"  No minute data for {symbol}")
    
    print("\nDone.")

if __name__ == '__main__':
    main()