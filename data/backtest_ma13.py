#!/usr/bin/env python3
"""
Simple backtest for MA13 strategy.
"""
import sys
sys.path.insert(0, '/home/hypnosis/data/quant_next')

import pandas as pd
import numpy as np
from data.loader import get_multi_timeframe_data
from logic.strategies.ma13_short import ma13_short_factory

def backtest(df, initial_capital=100000.0):
    """
    Simple backtest: buy at close when signal==1, sell at close when signal==-1.
    Assumes we can only hold one position at a time.
    """
    capital = initial_capital
    position = 0  # number of shares
    entry_price = 0.0
    trades = []  # list of (entry_date, exit_date, entry_price, exit_price, shares, pnl)
    
    # We'll iterate through the dataframe in order
    for date, row in df.iterrows():
        signal = row['signal']
        close = row['close']
        
        if signal == 1 and position == 0:
            # Buy
            position = capital / close  # buy as many shares as possible
            entry_price = close
            entry_date = date
            capital = 0  # all capital invested
        elif signal == -1 and position > 0:
            # Sell
            exit_price = close
            exit_date = date
            pnl = position * (exit_price - entry_price)
            capital = position * exit_price  # capital after selling
            trades.append({
                'symbol': row.get('symbol', 'UNKNOWN'),
                'entry_date': entry_date,
                'exit_date': exit_date,
                'entry_price': entry_price,
                'exit_price': exit_price,
                'shares': position,
                'pnl': pnl,
                'return_pct': (exit_price - entry_price) / entry_price * 100
            })
            position = 0
            entry_price = 0.0
        # else: hold or do nothing
    
    # If still holding at the end, close at last close
    if position > 0:
        exit_price = df.iloc[-1]['close']
        exit_date = df.index[-1]
        pnl = position * (exit_price - entry_price)
        capital = position * exit_price
        trades.append({
            'symbol': df.iloc[-1].get('symbol', 'UNKNOWN'),
            'entry_date': entry_date,
            'exit_date': exit_date,
            'entry_price': entry_price,
            'exit_price': exit_price,
            'shares': position,
            'pnl': pnl,
            'return_pct': (exit_price - entry_price) / entry_price * 100
        })
    
    # Compute statistics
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
    total_return = (capital - initial_capital) / initial_capital * 100
    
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
    symbols = ['301330', 'sh600398']
    strategy = ma13_short_factory()
    
    for symbol in symbols:
        print(f"\n=== Backtesting {symbol} ===")
        data = get_multi_timeframe_data(symbol, None, adjustment='none')
        if not data['data_status']['daily_available']:
            print(f"No daily data for {symbol}")
            continue
        df = data['daily_data'].copy()
        
        # Calculate indicators and signals
        df = strategy.calculate_indicators(df)
        signals = strategy._generate_signal_logic(df)
        df['signal'] = signals
        
        # Run backtest
        result = backtest(df, initial_capital=100000.0)
        
        print(f"Initial capital: {result['initial_capital']:.2f}")
        print(f"Final capital: {result['final_capital']:.2f}")
        print(f"Total return: {result['total_return_pct']:.2f}%")
        print(f"Number of trades: {result['num_trades']}")
        print(f"Win rate: {result['win_rate']*100:.2f}%")
        print(f"Average return per trade: {result['avg_return_per_trade']:.2f}%")
        
        if result['trades']:
            print("\nLast 3 trades:")
            for trade in result['trades'][-3:]:
                print(f"  {trade['entry_date'].date()} to {trade['exit_date'].date()}: "
                      f"Entry {trade['entry_price']:.2f}, Exit {trade['exit_price']:.2f}, "
                      f"Return {trade['return_pct']:.2f}%")
        
        # Save trades to CSV
        trades_df = pd.DataFrame(result['trades'])
        if not trades_df.empty:
            trades_df.to_csv(f"{symbol}_ma13_trades.csv", index=False)
            print(f"Saved trades to {symbol}_ma13_trades.csv")

if __name__ == '__main__':
    main()
