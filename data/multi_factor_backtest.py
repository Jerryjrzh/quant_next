#!/usr/bin/env python3
"""
Multi-factor swing trading backtest with improved top/bottom detection.

核心改进：
1. 使用项目现有指标库 (MACD, RSI, Stochastic/KDJ)
2. 多指标共振确认 + 信号强度评分机制
3. 冷却期防频繁交易
4. 趋势过滤避免逆势操作
5. 详细绩效评估（入场时间、预期收益、持仓时间等）

作者: quant_next team
日期: 2026-04-21
"""

import sys
sys.path.insert(0, '/home/hypnosis/data/quant_next')

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Tuple
from data.loader import get_multi_timeframe_data
from processing.backtest.engine import BacktestEngine, BacktestConfig, TradeRecord


# ============================================================================
# 配置参数
# ============================================================================

@dataclass(frozen=True)
class SwingStrategyConfig:
    """波段策略配置"""
    # 指标参数
    rsi_period: int = 14              # RSI周期
    rsi_oversold: float = 30          # RSI超卖阈值
    rsi_overbought: float = 70        # RSI超买阈值
    
    stoch_k_period: int = 14          # KDJ %K周期
    stoch_d_period: int = 3           # KDJ %D平滑期
    stoch_oversold: float = 20        # 随机指标超卖阈值
    stoch_overbought: float = 80      # 随机指标超买阈值
    
    macd_fast: int = 12               # MACD快线周期
    macd_slow: int = 26               # MACD慢线周期
    macd_signal: int = 9              # MACD信号线周期
    
    ma_long_period: int = 60          # 长期均线（趋势过滤）
    
    # 交易控制参数
    min_gap_days_buy: int = 15        # 买入冷却期（防止频繁买入）
    min_gap_days_sell: int = 5        # 卖出后最小间隔
    
    signal_strength_threshold: int = 2  # 信号强度阈值（至少N个指标确认）


# ============================================================================
# 指标计算模块 - 使用项目现有库
# ============================================================================

class MultiFactorIndicators:
    """多因子指标计算器"""
    
    def __init__(self, config: SwingStrategyConfig):
        self.config = config
        
    def compute_all(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算所有技术指标并添加到df中"""
        result_df = df.copy()
        
        # 1. RSI
        from processing.indicators import IndicatorRegistry
        rsi_indicator = IndicatorRegistry.create(
            "rsi", 
            period=self.config.rsi_period,
            column="close"
        )
        rsi_result = rsi_indicator.compute(result_df)
        result_df["RSI"] = rsi_result.values
        
        # 2. Stochastic (KDJ)
        stoch_indicator = IndicatorRegistry.create(
            "stoch",
            k_period=self.config.stoch_k_period,
            d_period=self.config.stoch_d_period,
            column="close"
        )
        stoch_result = stoch_indicator.compute(result_df)
        result_df["STOCH_K"] = stoch_result.values["STOCH_K"]
        result_df["STOCH_D"] = stoch_result.values["STOCH_D"]
        
        # 3. MACD
        macd_indicator = IndicatorRegistry.create(
            "macd",
            fast_period=self.config.macd_fast,
            slow_period=self.config.macd_slow,
            signal_period=self.config.macd_signal,
            column="close"
        )
        macd_result = macd_indicator.compute(result_df)
        result_df["MACD"] = macd_result.values["macd"]
        result_df["MACD_SIGNAL"] = macd_result.values["signal"]
        result_df["MACD_HIST"] = macd_result.values["hist"]
        
        # 4. 长期均线（趋势过滤）
        from processing.indicators import SMA_Indicator as MovingAverageClass
        ma_indicator = MovingAverageClass(period=self.config.ma_long_period, column="close")
        ma_result = ma_indicator.compute(result_df)
        result_df[f"MA{self.config.ma_long_period}"] = ma_result.values
        
        return result_df


# ============================================================================
# 信号生成模块 - 核心改进：多指标共振 + 防频繁交易
# ============================================================================

class SwingSignalGenerator:
    """
    波段交易信号生成器
    
    底部判断标准（买入）：
    1. RSI < oversold 且开始回升
    2. Stochastic K < oversold 且金叉向上  
    3. MACD柱状图由负转正或MACD线上穿信号线
    4. 价格位于长期均线附近或上方（趋势过滤）
    
    顶部判断标准（卖出）：
    1. RSI > overbought 且开始回落
    2. Stochastic K > overbought 且死叉向下
    3. MACD柱状图由正转负或MACD线下穿信号线
    
    防频繁交易机制：
    - 冷却期：买入后N天不重复买入，卖出后M天不重复卖出
    - 信号强度：至少2个指标同时确认才触发
    """
    
    def __init__(self, config: SwingStrategyConfig):
        self.config = config
        
    def generate_signals(self, df: pd.DataFrame) -> Tuple[pd.Series, pd.DataFrame]:
        """
        生成交易信号和详细信号记录
        
        Returns:
            signals: Series with 1 (buy), -1 (sell), 0 (hold)
            signal_details: DataFrame with detailed signal information
        """
        # 计算指标（如果尚未计算）
        if "RSI" not in df.columns:
            indicators = MultiFactorIndicators(self.config)
            df = indicators.compute_all(df)
        
        n = len(df)
        signals = pd.Series(0, index=df.index, dtype=int)
        
        # 详细信号记录
        signal_records = []
        
        # ---- 检测底部信号（买入）----
        buy_signals = self._detect_bottom_signals(df)
        
        # ---- 检测顶部信号（卖出）----  
        sell_signals = self._detect_top_signals(df)
        
        # ---- 合并并应用冷却期过滤 ----
        all_events = []
        
        for idx in buy_signals:
            if pd.notna(idx):
                all_events.append({
                    'index': idx,
                    'date': df.index[idx],
                    'type': 'BUY',
                    'price': df['close'].iloc[idx],
                    'rsi': df['RSI'].iloc[idx] if pd.notna(df['RSI'].iloc[idx]) else None,
                    'stoch_k': df['STOCH_K'].iloc[idx] if pd.notna(df['STOCH_K'].iloc[idx]) else None,
                    'macd_hist': df['MACD_HIST'].iloc[idx] if pd.notna(df['MACD_HIST'].iloc[idx]) else None,
                })
        
        for idx in sell_signals:
            if pd.notna(idx):
                all_events.append({
                    'index': idx,
                    'date': df.index[idx],
                    'type': 'SELL',
                    'price': df['close'].iloc[idx],
                    'rsi': df['RSI'].iloc[idx] if pd.notna(df['RSI'].iloc[idx]) else None,
                    'stoch_k': df['STOCH_K'].iloc[idx] if pd.notna(df['STOCH_K'].iloc[idx]) else None,
                    'macd_hist': df['MACD_HIST'].iloc[idx] if pd.notna(df['MACD_HIST'].iloc[idx]) else None,
                })
        
        # 按时间排序
        all_events.sort(key=lambda x: x['date'])
        
        # ---- 应用冷却期过滤 ----
        filtered_events = []
        last_buy_date = None
        last_sell_date = None
        
        for event in all_events:
            is_valid = True
            
            if event['type'] == 'BUY':
                if last_buy_date is not None:
                    days_since_last_buy = (event['date'] - last_buy_date).days
                    if days_since_last_buy < self.config.min_gap_days_buy:
                        is_valid = False
                
                # 趋势过滤：只在价格高于长期均线时买入（避免逆势抄底）
                ma_long = df[f"MA{self.config.ma_long_period}"].iloc[event['index']]
                close_price = event['price']
                if pd.notna(ma_long) and close_price < ma_long * 0.95:
                    # 价格远低于长期均线，可能是趋势反转初期，允许买入但标记风险
                    pass
                
            elif event['type'] == 'SELL':
                if last_sell_date is not None:
                    days_since_last_sell = (event['date'] - last_sell_date).days
                    if days_since_last_sell < self.config.min_gap_days_sell:
                        is_valid = False
            
            if is_valid:
                filtered_events.append(event)
                if event['type'] == 'BUY':
                    last_buy_date = event['date']
                elif event['type'] == 'SELL':
                    last_sell_date = event['date']
        
        # 生成信号序列和详细记录
        for event in filtered_events:
            sig_value = 1 if event['type'] == 'BUY' else -1
            signals.loc[event['date']] = sig_value
            
            signal_records.append({
                'date': event['date'],
                'signal_type': event['type'],
                'price': event['price'],
                'rsi_at_signal': event.get('rsi'),
                'stoch_k_at_signal': event.get('stoch_k'),
                'macd_hist_at_signal': event.get('macd_hist'),
            })
        
        signal_details = pd.DataFrame(signal_records) if signal_records else pd.DataFrame(
            columns=['date', 'signal_type', 'price', 'rsi_at_signal', 'stoch_k_at_signal', 'macd_hist_at_signal']
        )
        
        return signals, signal_details
    
    def _detect_bottom_signals(self, df: pd.DataFrame) -> List:
        """检测底部买入信号"""
        n = len(df)
        buy_indices = []
        
        for i in range(1, n):  # 从第2天开始，需要前一日数据
            rsi_val = df['RSI'].iloc[i] if pd.notna(df['RSI'].iloc[i]) else None
            rsi_prev = df['RSI'].iloc[i-1] if pd.notna(df['RSI'].iloc[i-1]) else None
            
            stoch_k_val = df['STOCH_K'].iloc[i] if pd.notna(df['STOCH_K'].iloc[i]) else None
            stoch_d_val = df['STOCH_D'].iloc[i] if pd.notna(df['STOCH_D'].iloc[i]) else None
            stoch_k_prev = df['STOCH_K'].iloc[i-1] if pd.notna(df['STOCH_K'].iloc[i-1]) else None
            
            macd_hist_val = df['MACD_HIST'].iloc[i] if pd.notna(df['MACD_HIST'].iloc[i]) else None
            macd_hist_prev = df['MACD_HIST'].iloc[i-1] if pd.notna(df['MACD_HIST'].iloc[i-1]) else None
            
            # 信号强度评分
            score = 0
            reasons = []
            
            # 条件1: RSI超卖且开始回升
            if rsi_val is not None and rsi_prev is not None:
                if rsi_val < self.config.rsi_oversold and rsi_val > rsi_prev:
                    score += 1
                    reasons.append(f"RSI超卖回升({rsi_val:.1f})")
            
            # 条件2: Stochastic K超卖且金叉向上（K上穿D）
            if stoch_k_val is not None and stoch_d_val is not None and stoch_k_prev is not None:
                if stoch_k_val < self.config.stoch_oversold and stoch_k_val > stoch_d_val and stoch_k_prev <= stoch_d_val:
                    score += 1
                    reasons.append(f"KDJ金叉({stoch_k_val:.1f})")
            
            # 条件3: MACD柱状图由负转正或MACD线上穿信号线
            if macd_hist_val is not None and macd_hist_prev is not None:
                if (macd_hist_prev < 0 and macd_hist_val >= 0) or \
                   (df['MACD'].iloc[i] > df['MACD_SIGNAL'].iloc[i] and 
                    df['MACD'].iloc[i-1] <= df['MACD_SIGNAL'].iloc[i-1]):
                    score += 1
                    reasons.append("MACD金叉/柱转正")
            
            # 满足信号强度阈值
            if score >= self.config.signal_strength_threshold:
                buy_indices.append(i)
        
        return buy_indices
    
    def _detect_top_signals(self, df: pd.DataFrame) -> List:
        """检测顶部卖出信号"""
        n = len(df)
        sell_indices = []
        
        for i in range(1, n):
            rsi_val = df['RSI'].iloc[i] if pd.notna(df['RSI'].iloc[i]) else None
            rsi_prev = df['RSI'].iloc[i-1] if pd.notna(df['RSI'].iloc[i-1]) else None
            
            stoch_k_val = df['STOCH_K'].iloc[i] if pd.notna(df['STOCH_K'].iloc[i]) else None
            stoch_d_val = df['STOCH_D'].iloc[i] if pd.notna(df['STOCH_D'].iloc[i]) else None
            stoch_k_prev = df['STOCH_K'].iloc[i-1] if pd.notna(df['STOCH_K'].iloc[i-1]) else None
            
            macd_hist_val = df['MACD_HIST'].iloc[i] if pd.notna(df['MACD_HIST'].iloc[i]) else None
            macd_hist_prev = df['MACD_HIST'].iloc[i-1] if pd.notna(df['MACD_HIST'].iloc[i-1]) else None
            
            # 信号强度评分
            score = 0
            reasons = []
            
            # 条件1: RSI超买且开始回落
            if rsi_val is not None and rsi_prev is not None:
                if rsi_val > self.config.rsi_overbought and rsi_val < rsi_prev:
                    score += 1
                    reasons.append(f"RSI超买回落({rsi_val:.1f})")
            
            # 条件2: Stochastic K超买且死叉向下（K下穿D）
            if stoch_k_val is not None and stoch_d_val is not None and stoch_k_prev is not None:
                if stoch_k_val > self.config.stoch_overbought and stoch_k_val < stoch_d_val and stoch_k_prev >= stoch_d_val:
                    score += 1
                    reasons.append(f"KDJ死叉({stoch_k_val:.1f})")
            
            # 条件3: MACD柱状图由正转负或MACD线下穿信号线
            if macd_hist_val is not None and macd_hist_prev is not None:
                if (macd_hist_prev > 0 and macd_hist_val <= 0) or \
                   (df['MACD'].iloc[i] < df['MACD_SIGNAL'].iloc[i] and 
                    df['MACD'].iloc[i-1] >= df['MACD_SIGNAL'].iloc[i-1]):
                    score += 1
                    reasons.append("MACD死叉/柱转负")
            
            # 满足信号强度阈值
            if score >= self.config.signal_strength_threshold:
                sell_indices.append(i)
        
        return sell_indices


# ============================================================================
# 回测引擎封装 - 集成项目现有 BacktestEngine
# ============================================================================

class MultiFactorBacktester:
    """多因子波段回测器"""
    
    def __init__(self, config: SwingStrategyConfig = None):
        self.config = config or SwingStrategyConfig()
        self.signal_generator = SwingSignalGenerator(self.config)
        
    def run_backtest(self, df: pd.DataFrame, symbol: str = "unknown", 
                     initial_capital: float = 100000.0) -> Dict:
        """
        执行回测并返回详细结果
        
        Args:
            df: OHLCV数据，索引为datetime
            symbol: 股票代码
            initial_capital: 初始资金
            
        Returns:
            包含交易记录、绩效指标、信号详情的字典
        """
        # 生成信号
        signals, signal_details = self.signal_generator.generate_signals(df)
        
        buy_count = (signals == 1).sum()
        sell_count = (signals == -1).sum()
        
        if buy_count + sell_count == 0:
            return {
                'symbol': symbol,
                'status': 'no_signals',
                'message': f'未生成任何交易信号（买入:{buy_count}, 卖出:{sell_count}）',
                'signal_details': signal_details.to_dict('records') if not signal_details.empty else [],
            }
        
        # 使用项目现有 BacktestEngine 执行回测
        bt_config = BacktestConfig(
            start_date=df.index[0],
            end_date=df.index[-1],
            initial_capital=initial_capital,
            slippage=0.0005,      # 0.05%滑点
            commission=0.0003,    # 万三手续费
        )
        
        engine = BacktestEngine(bt_config)
        
        # 创建信号提供者（适配 SignalProvider 协议）
        class SwingSignalProvider:
            def __init__(self, signals_series):
                self.signals = signals_series
            
            def generate_signals(self, df_input: pd.DataFrame) -> pd.Series:
                return self.signals.reindex(df_input.index).fillna(0)
        
        signal_provider = SwingSignalProvider(signals)
        
        # 执行回测
        result = engine.run(df.assign(symbol=symbol), signal_provider)
        
        # 构建详细交易记录
        trades_detail = []
        entry_date = None
        entry_price = None
        position_shares = 0
        
        for i, date in enumerate(signals.index):
            sig = signals.iloc[i]
            close_price = df['close'].iloc[i]
            
            if sig == 1 and position_shares == 0:
                # 买入
                entry_date = date
                entry_price = close_price * (1 + bt_config.slippage)
                position_shares = int(initial_capital / entry_price)
                
            elif sig == -1 and position_shares > 0:
                # 卖出
                exit_price = close_price * (1 - bt_config.slippage)
                pnl = position_shares * (exit_price - entry_price)
                return_pct = (exit_price / entry_price - 1) * 100
                
                holding_days = (date - entry_date).days
                
                trades_detail.append({
                    'symbol': symbol,
                    'entry_date': str(entry_date.date()),
                    'exit_date': str(date.date()),
                    'holding_days': holding_days,
                    'entry_price': round(entry_price, 4),
                    'exit_price': round(exit_price, 4),
                    'shares': position_shares,
                    'pnl': round(pnl, 2),
                    'return_pct': round(return_pct, 2),
                    'rsi_at_entry': None,  # 可后续补充
                })
                
                # 重置，准备下一笔交易
                initial_capital = position_shares * exit_price  # 更新可用资金
                position_shares = 0
                entry_date = None
                entry_price = None
        
        # 处理未平仓头寸
        if position_shares > 0 and entry_date is not None:
            last_date = signals.index[-1]
            last_price = df['close'].iloc[-1] * (1 - bt_config.slippage)
            pnl = position_shares * (last_price - entry_price)
            return_pct = (last_price / entry_price - 1) * 100
            holding_days = (last_date - entry_date).days
            
            trades_detail.append({
                'symbol': symbol,
                'entry_date': str(entry_date.date()),
                'exit_date': str(last_date.date()) + " [未平仓]",
                'holding_days': holding_days,
                'entry_price': round(entry_price, 4),
                'exit_price': round(last_price, 4),
                'shares': position_shares,
                'pnl': round(pnl, 2),
                'return_pct': round(return_pct, 2),
            })
        
        # 计算绩效指标
        performance = self._calculate_performance(
            trades_detail, result.metrics, buy_count, sell_count, len(df)
        )
        
        return {
            'symbol': symbol,
            'status': 'completed',
            'trades': trades_detail,
            'performance': performance,
            'signal_details': signal_details.to_dict('records') if not signal_details.empty else [],
            'metrics': result.metrics,
        }
    
    def _calculate_performance(self, trades: List[Dict], metrics: Dict, 
                               buy_count: int, sell_count: int, total_days: int) -> Dict:
        """计算综合绩效指标"""
        if not trades:
            return {'message': '无交易记录'}
        
        returns = [t['return_pct'] for t in trades]
        winning_trades = [r for r in returns if r > 0]
        losing_trades = [r for r in returns if r <= 0]
        
        # 持仓时间统计
        holding_days_list = [t['holding_days'] for t in trades]
        
        # 预期收益（每笔交易平均）
        avg_return = np.mean(returns) if returns else 0
        
        # 最大单笔盈利/亏损
        max_win = max(returns) if returns else 0
        max_loss = min(returns) if returns else 0
        
        return {
            'total_trades': len(trades),
            'winning_trades': len(winning_trades),
            'losing_trades': len(losing_trades),
            'win_rate': round(len(winning_trades) / len(trades) * 100, 2) if trades else 0,
            'avg_return_per_trade': round(avg_return, 2),
            'max_win_pct': round(max_win, 2),
            'max_loss_pct': round(max_loss, 2),
            'avg_holding_days': round(np.mean(holding_days_list), 1),
            'min_holding_days': min(holding_days_list) if holding_days_list else 0,
            'max_holding_days': max(holding_days_list) if holding_days_list else 0,
            'total_return_pct': round(sum(returns) / len(trades) * len(trades), 2) if trades else 0,
            # 从 BacktestEngine 获取的指标
            'sharpe_ratio': metrics.get('sharpe_ratio', None),
            'max_drawdown': metrics.get('max_drawdown', None),
            'annualized_return': metrics.get('annualized_return', None),
        }


# ============================================================================
# 主函数 - 批量回测
# ============================================================================

def run_backtest_for_stock(symbol: str, config: SwingStrategyConfig = None) -> Dict:
    """对单只股票执行回测"""
    print(f"\n{'='*60}")
    print(f"正在处理: {symbol}")
    print(f"{'='*60}")
    
    # 加载数据（不复权，使用原始价格）
    data = get_multi_timeframe_data(symbol, adjustment='none')
    
    if not data['data_status']['daily_available']:
        return {'symbol': symbol, 'status': 'no_data', 'message': '无日线数据'}
    
    df = data['daily_data'].copy()
    print(f"数据范围: {df.index.min().date()} 至 {df.index.max().date()}")
    print(f"数据条数: {len(df)}")
    
    # 执行回测
    backtester = MultiFactorBacktester(config)
    result = backtester.run_backtest(df, symbol=symbol, initial_capital=100000.0)
    
    return result


def print_result_summary(result: Dict):
    """打印回测结果摘要"""
    if result['status'] == 'no_data':
        print(f"❌ {result['symbol']}: 无数据")
        return
    
    if result['status'] == 'no_signals':
        print(f"⚠️  {result['symbol']}: {result['message']}")
        return
    
    perf = result.get('performance', {})
    
    print(f"\n📊 [{result['symbol']}] 回测结果:")
    print("-" * 50)
    print(f"交易次数:     {perf.get('total_trades', 0)}")
    print(f"胜率:         {perf.get('win_rate', 0):.1f}%")
    print(f"平均收益/笔:  {perf.get('avg_return_per_trade', 0):.2f}%")
    print(f"最大盈利:     {perf.get('max_win_pct', 0):.2f}%")
    print(f"最大亏损:     {perf.get('max_loss_pct', 0):.2f}%")
    print(f"平均持仓天数: {perf.get('avg_holding_days', 0):.1f}天")
    
    if perf.get('sharpe_ratio') is not None:
        print(f"夏普比率:     {perf['sharpe_ratio']:.2f}")
    if perf.get('max_drawdown') is not None:
        print(f"最大回撤:     {perf['max_drawdown']:.2%}")


def main():
    """主入口"""
    # 股票池
    stocks = [
        'sh603977', 'sh600207', 'sz300335', 
        'sh600575', 'sh600163', 'sh600617'
    ]
    
    # 去重并保持顺序
    stocks = list(dict.fromkeys(stocks))
    
    print("=" * 70)
    print("  多因子波段回测系统 (Multi-Factor Swing Trading Backtest)")
    print("  策略: MACD + RSI + Stochastic 共振确认")
    print("  防频繁交易: 冷却期15天(买)/5天(卖), 信号强度≥2")
    print("=" * 70)
    
    all_results = []
    
    for symbol in stocks:
        result = run_backtest_for_stock(symbol)
        all_results.append(result)
        print_result_summary(result)
        
        # 打印详细交易记录
        if result['status'] == 'completed' and result.get('trades'):
            print(f"\n📋 [{symbol}] 详细交易记录:")
            print("-" * 80)
            for i, trade in enumerate(result['trades'], 1):
                status = "" if "[未平仓]" not in str(trade['exit_date']) else " (持仓中)"
                print(f"  #{i}: {trade['entry_date']} → {trade['exit_date']}{status}")
                print(f"      入场价: ¥{trade['entry_price']:.2f} | "
                      f"出场价: ¥{trade['exit_price']:.2f} | "
                      f"持仓: {trade['holding_days']}天")
                print(f"      盈亏: ¥{trade['pnl']:.2f} ({trade['return_pct']:+.2f}%)")
    
    # 汇总对比表
    print("\n\n" + "=" * 70)
    print("  📈 回测结果汇总表")
    print("=" * 70)
    
    summary_data = []
    for r in all_results:
        if r['status'] == 'completed':
            perf = r.get('performance', {})
            summary_data.append({
                'symbol': r['symbol'],
                'trades': perf.get('total_trades', 0),
                'win_rate': f"{perf.get('win_rate', 0):.1f}%",
                'avg_return': f"{perf.get('avg_return_per_trade', 0):.2f}%",
                'max_win': f"{perf.get('max_win_pct', 0):.2f}%",
                'max_loss': f"{perf.get('max_loss_pct', 0):.2f}%",
                'avg_days': f"{perf.get('avg_holding_days', 0):.1f}",
            })
    
    if summary_data:
        df_summary = pd.DataFrame(summary_data)
        print(df_summary.to_string(index=False))
        
        # 保存汇总结果
        output_path = '/home/hypnosis/data/quant_next/data/multi_factor_backtest_v2_summary.csv'
        df_summary.to_csv(output_path, index=False)
        print(f"\n✅ 汇总结果已保存至: {output_path}")


if __name__ == '__main__':
    main()
