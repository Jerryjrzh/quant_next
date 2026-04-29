#!/usr/bin/env python3
"""
Multi-factor backtest using MACD, RSI, KDJ with forward adjustment.
"""
import sys
sys.path.insert(0, '/home/hypnosis/data/quant_next')

import pandas as pd
import numpy as np
from data.loader import get_multi_timeframe_data

def compute_macd(df, fast=8, slow=21, signal=6):
    close = df['close']
    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()
    macd = ema_fast - ema_slow
    macd_signal = macd.ewm(span=signal, adjust=False).mean()
    return macd, macd_signal

def compute_rsi(df, period=6):
    close = df['close']
    delta = close.diff()
    up = delta.clip(lower=0)
    down = -delta.clip(upper=0)
    ma_up = up.ewm(com=period-1, adjust=False).mean()
    ma_down = down.ewm(com=period-1, adjust=False).mean()
    rs = ma_up / ma_down
    rsi = 100 - (100 / (1 + rs))
    return rsi

def compute_kdj(df, n=27, m1=3, m2=3):
    low_min = df['low'].rolling(window=n, min_periods=1).min()
    high_max = df['high'].rolling(window=n, min_periods=1).max()
    rsv = (df['close'] - low_min) / (high_max - low_min) * 100
    rsv = rsv.fillna(50)  # if division by zero
    k = rsv.ewm(com=m1-1, adjust=False).mean()
    d = k.ewm(com=m2-1, adjust=False).mean()
    # j = 3*k - 2*d  # not needed
    return k, d

def generate_signals(df):
    """Return signal series: 1 for buy, -1 for sell, 0 for hold."""
    macd, macd_signal = compute_macd(df)
    rsi = compute_rsi(df)
    k, d = compute_kdj(df)
    
    # Bullish conditions
    macd_bull = (macd > macd_signal) & (macd.shift(1) <= macd_signal.shift(1))
    rsi_bull = (rsi > 50) & (rsi.shift(1) <= 50)
    kdj_bull = (k > d) & (k.shift(1) <= d.shift(1))
    
    # Bearish conditions
    macd_bear = (macd < macd_signal) & (macd.shift(1) >= macd_signal.shift(1))
    rsi_bear = (rsi < 50) & (rsi.shift(1) >= 50)
    kdj_bear = (k < d) & (k.shift(1) >= d.shift(1))
    
    # Combined: buy when all bullish, sell when all bearish
    buy = macd_bull & rsi_bull & kdj_bull
    sell = macd_bear & rsi_bear & kdj_bear
    
    signal = pd.Series(0, index=df.index)
    signal[buy] = 1
    signal[sell] = -1
    return signal

def backtest(df, signal, initial_capital=100000.0):
    capital = initial_capital
    position = 0.0
    entry_price = 0.0
    trades = []
    
    for date, row in df.iterrows():
        sig = signal.loc[date]
        close = row['close']
        
        if sig == 1 and position == 0:
            position = capital / close
            entry_price = close
            entry_date = date
            capital = 0.0
        elif sig == -1 and position > 0:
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
    stocks = ['sh603977', 'sh600207', 'sz300335', 'sh600575', 'sh600163', 'sh600617']
    # Remove duplicates
    stocks = list(dict.fromkeys(stocks))
    results = []
    
    for symbol in stocks:
        print(f"\n=== Processing {symbol} (forward adjusted) ===")
        data = get_multi_timeframe_data(symbol, None, adjustment='forward')
        if not data['data_status']['daily_available']:
            print(f"No daily data for {symbol}")
            continue
        df = data['daily_data'].copy()
        print(f"Loaded {len(df)} rows from {df.index.min()} to {df.index.max()}")
        
        # Ensure we have required columns
        required = ['open', 'high', 'low', 'close', 'volume']
        if not all(col in df.columns for col in required):
            print(f"Missing required columns for {symbol}")
            continue
        
        signal = generate_signals(df)
        # Count signals
        buy_count = (signal == 1).sum()
        sell_count = (signal == -1).sum()
        print(f"Buy signals: {buy_count}, Sell signals: {sell_count}")
        if buy_count + sell_count == 0:
            print("No signals generated.")
            continue
        
        result = backtest(df, signal, initial_capital=100000.0)
        result['symbol'] = symbol
        results.append(result)
        print(f"Trades: {result['num_trades']}, Return: {result['total_return_pct']:.2f}%, Win Rate: {result['win_rate']*100:.2f}%")
    
    # Summary
    print("\n\n=== SUMMARY (Forward Adjusted) ===")
    print("Symbol, Trades, Total Return %, Win Rate %, Avg Return per Trade %")
    for r in results:
        print(f"{r['symbol']}, {r['num_trades']}, {r['total_return_pct']:.2f}, {r['win_rate']*100:.2f}, {r['avg_return_per_trade']:.2f}")
    
    # Save summary
    summary_df = pd.DataFrame([{
        'symbol': r['symbol'],
        'trades': r['num_trades'],
        'total_return_pct': r['total_return_pct'],
        'win_rate': r['win_rate'],
        'avg_return_per_trade': r['avg_return_per_trade']
    } for r in results])
    summary_df.to_csv('multi_factor_backtest_adjusted_summary.csv', index=False)
    print("\nSaved summary to multi_factor_backtest_adjusted_summary.csv")

if __name__ == '__main__':
    main()
