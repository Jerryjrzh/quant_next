#!/usr/bin/env python3
"""
Verify strategy by loading data and generating signals.
"""
import sys
import os
sys.path.insert(0, '/home/hypnosis/data/quant_next')

import pandas as pd
from data.loader import get_multi_timeframe_data
from logic.strategies.ma13_short import ma13_short_factory

def main():
    symbols = ['301330', 'sh600398']  # note: 301330 is without market prefix
    # We'll let the loader handle the prefix.
    strategy = ma13_short_factory()  # use default config
    
    for symbol in symbols:
        print(f"\n=== Processing {symbol} ===")
        data = get_multi_timeframe_data(symbol, None, adjustment='none')
        if not data['data_status']['daily_available']:
            print(f"No daily data for {symbol}")
            continue
        df = data['daily_data'].copy()
        print(f"Loaded {len(df)} rows from {df.index.min()} to {df.index.max()}")
        
        # Ensure we have close column
        if 'close' not in df.columns:
            print("Missing close column")
            continue
        
        # Calculate indicators
        df = strategy.calculate_indicators(df)
        # Generate signals
        signals = strategy._generate_signal_logic(df)
        df['signal'] = signals
        
        # Show last 5 rows with signal
        print("\nLast 5 rows:")
        print(df[['close', f"ma{strategy._config.ma_short}", f"ma{strategy._config.ma_long}", 'signal']].tail())
        
        # Count signals
        buy_signals = (df['signal'] == 1).sum()
        sell_signals = (df['signal'] == -1).sum()
        print(f"\nBuy signals: {buy_signals}, Sell signals: {sell_signals}")
        
        # Save to CSV for inspection
        output_file = f"{symbol}_ma13_signals.csv"
        df.to_csv(output_file)
        print(f"Saved detailed data to {output_file}")

if __name__ == '__main__':
    main()
