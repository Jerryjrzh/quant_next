#!/usr/bin/env python3
"""
Backtest MA crossover strategy for different MA pairs.
"""
import sys
sys.path.insert(0, '/home/hypnosis/data/quant_next')

import pandas as pd
import numpy as np
from data.loader import get_multi_timeframe_data

def compute_signals(df, short_window, long_window):
    """Generate signals based on MA crossover."""
    df = df.copy()
    # Ensure we have close
    if 'close' not in df.columns:
        return pd.Series(0, index=df.index)
    df[f'ma{short_window}'] = df['close'].rolling(window=short_window).mean()
    df[f'ma{long_window}'] = df['close'].rolling(window=long_window).mean()
    # Initialize signal
    signal = pd.Series(0, index=df.index)
    # Buy when short MA crosses above long MA
    buy = (df[f'ma{short_window}'] > df[f'ma{long_window}']) & (df[f'ma{short_window}'].shift(1) <= df[f'ma{long_window}'].shift(1))
    # Sell when short MA crosses below long MA
    sell = (df[f'ma{short_window}'] < df[f'ma{long_window}']) & (df[f'ma{short_window}'].shift(1) >= df[f'ma{long_window}'].shift(1))
    signal[buy] = 1
    signal[sell] = -1
    return signal

def backtest(df, signal, initial_capital=100000.0):
    """Simple backtest: buy at close when signal==1, sell at close when signal==-1."""
    capital = initial_capital
    position = 0  # number of shares
    entry_price = 0.0
    trades = []  # list of dicts
    
    for date, row in df.iterrows():
        sig = signal.loc[date]
        close = row['close']
        
        if sig == 1 and position == 0:
            # Buy
            position = capital / close
            entry_price = close
            entry_date = date
            capital = 0.0
        elif sig == -1 and position > 0:
            # Sell
            exit_price = close
            exit_date = date
            pnl = position * (exit_price - entry_price)
            capital = position * exit_price
            trades.append({
                'entry_date': entry_date,
                'exit_date': exit_date,
                'entry_price': entry_price,
                'exit_price': exit_price,
                'shares': position,
                'pnl': pnl,
                'return_pct': (exit_price - entry_price) / entry_price * 100.0
            })
            position = 0.0
            entry_price = 0.0
    # If still holding at end, close at last close
    if position > 0:
        exit_price = df.iloc[-1]['close']
        exit_date = df.index[-1]
        pnl = position * (exit_price - entry_price)
        capital = position * exit_price
        trades.append({
            'entry_date': entry_date,
            'exit_date': exit_date,
            'entry_price': entry_price,
            'exit_price': exit_price,
            'shares': position,
            'pnl': pnl,
            'return_pct': (exit_price - entry_price) / entry_price * 100.0
        })
    
    if not trades:
        return {
            'initial_capital': initial_capital,
            'final_capital': capital,
            'total_return_pct': 0.0,
            'num_trades': 0,
            'win_rate': 0.0,
            'avg_return_per_trade': 0.0,
            'trades': []
        }
    
    returns = [t['return_pct'] for t in trades]
    winning_trades = [r for r in returns if r > 0]
    win_rate = len(winning_trades) / len(returns) if returns else 0.0
    total_return = (capital - initial_capital) / initial_capital * 100.0
    
    return {
        'initial_capital': initial_capital,
        'final_capital': capital,
        'total_return_pct': total_return,
        'num_trades': len(trades),
        'win_rate': win_rate,
        'avg_return_per_trade': np.mean(returns) if returns else 0.0,
        'trades': trades
    }

def main():
    ma_list = [13, 30, 45, 90, 150, 240]
    symbols = ['301330', 'sh600398']
    results = []
    
    for symbol in symbols:
        print(f"\n=== Processing {symbol} ===")
        data = get_multi_timeframe_data(symbol, None, adjustment='none')
        if not data['data_status']['daily_available']:
            print(f"No daily data for {symbol}")
            continue
        df = data['daily_data'].copy()
        print(f"Loaded {len(df)} rows from {df.index.min()} to {df.index.max()}")
        
        for short in ma_list:
            for long in ma_list:
                if short >= long:
                    continue
                signal = compute_signals(df, short, long)
                # Only proceed if there are any signals
                if signal.abs().sum() == 0:
                    continue
                result = backtest(df, signal, initial_capital=100000.0)
                result['symbol'] = symbol
                result['short_ma'] = short
                result['long_ma'] = long
                results.append(result)
                print(f"MA{short}-MA{long}: Trades={result['num_trades']}, Return={result['total_return_pct']:.2f}%, WinRate={result['win_rate']*100:.2f}%")
    
    # Summary
    print("\n\n=== SUMMARY ===")
    print("Symbol, MA Short, MA Long, Trades, Total Return %, Win Rate %, Avg Return per Trade %")
    for r in results:
        print(f"{r['symbol']}, MA{r['short_ma']}-MA{r['long_ma']}, {r['num_trades']}, {r['total_return_pct']:.2f}, {r['win_rate']*100:.2f}, {r['avg_return_per_trade']:.2f}")
    
    # Save detailed results to CSV
    results_df = pd.DataFrame([{
        'symbol': r['symbol'],
        'short_ma': r['short_ma'],
        'long_ma': r['long_ma'],
        'trades': r['num_trades'],
        'total_return_pct': r['total_return_pct'],
        'win_rate': r['win_rate'],
        'avg_return_per_trade': r['avg_return_per_trade']
    } for r in results])
    results_df.to_csv('ma_pair_backtest_summary.csv', index=False)
    print("\nSaved summary to ma_pair_backtest_summary.csv")

if __name__ == '__main__':
    main()
