#!/usr/bin/env python3
"""
多因子全市场筛选系统 v2.1 (Multi-Factor Market Screening System)

基于 MACD + RSI + Stochastic 共振信号，对全市场股票进行扫描。
参考 screenergf.py 的多线程架构实现高效处理。

核心功能：
1. 全市场扫描 (TDX Data Directory) - multiprocessing.Pool 多线程
2. 多周期策略检测 (超短/波段/中线/中长线)
3. 预期收益估算 (基于历史回测统计 + 技术形态)
4. 智能排序与报告生成
5. 递归信号验证器：记录失败案例并动态优化过滤条件

作者: quant_next team
日期: 2026-04-23
"""

import os
import glob
import json
import pandas as pd
import numpy as np
from multiprocessing import Pool, cpu_count
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Tuple
import logging
import sys
import pickle

sys.path.insert(0, '/home/hypnosis/data/quant_next')

# 导入项目模块
from data.loader import get_multi_timeframe_data
from processing.indicators import IndicatorRegistry


# ============================================================================
# 1. 配置定义：多周期策略参数
# ============================================================================

@dataclass(frozen=True)
class ScreeningConfig:
    """筛选策略配置"""
    name: str                     # 策略名称 (如 "超短线")
    target_hold_days: int         # 目标持仓天数 (3, 21, 60, 125)
    
    # 指标参数
    rsi_period: int = 14          # RSI 周期
    rsi_oversold: float = 30      # RSI 超卖阈值
    
    stoch_k_period: int = 14      # KDJ %K 周期
    stoch_d_period: int = 3       # KDJ %D 平滑期
    
    macd_fast: int = 12           # MACD 快线
    macd_slow: int = 26           # MACD 慢线
    macd_signal: int = 9          # MACD 信号线
    
    # 交易控制
    min_gap_days: int = 5         # 最小交易间隔 (防止频繁)
    signal_strength_threshold: int = 2  # 信号强度阈值


# 预定义四种周期策略
STRATEGIES = {
    'ultra_short': ScreeningConfig(
        name="超短线 (3天)", 
        target_hold_days=3,
        rsi_period=6,
        stoch_k_period=9,
        min_gap_days=2,
        signal_strength_threshold=2
    ),
    'swing': ScreeningConfig(
        name="波段线 (3周)", 
        target_hold_days=21,
        rsi_period=14,
        stoch_k_period=14,
        min_gap_days=5,
        signal_strength_threshold=2
    ),
    'medium_term': ScreeningConfig(
        name="中线 (3月)", 
        target_hold_days=60,
        rsi_period=20,
        stoch_k_period=20,
        min_gap_days=15,
        signal_strength_threshold=2
    ),
    'long_term': ScreeningConfig(
        name="中长线 (6月)", 
        target_hold_days=125,
        rsi_period=24,
        stoch_k_period=27,
        min_gap_days=30,
        signal_strength_threshold=2
    ),
}


# ============================================================================
# 2. 递归信号验证器 (Recursive Signal Validator)
# ============================================================================

class RecursiveSignalValidator:
    """
    递归信号验证器：记录失败案例并动态优化过滤条件。
    
    工作流程：
    1. 每次回测后，分析亏损交易的原因（如：价格低于MA60、波动率过大等）
    2. 将高频失败原因转化为新的过滤规则
    3. 下次扫描时自动应用这些规则，提高信号可靠性
    """
    
    def __init__(self, persistence_file: str = None):
        self.failure_reasons = {}  # {reason: count}
        self.refined_conditions = []  # 动态添加的过滤条件列表
        self.persistence_file = persistence_file or os.path.expanduser("~/.local/share/quant_next/signal_validator.pkl")
        self._load()

    def _load(self):
        """加载历史学习数据"""
        if os.path.exists(self.persistence_file):
            try:
                with open(self.persistence_file, 'rb') as f:
                    data = pickle.load(f)
                    self.failure_reasons = data.get('failure_reasons', {})
                    self.refined_conditions = data.get('refined_conditions', [])
            except Exception:
                pass

    def _save(self):
        """保存学习数据"""
        os.makedirs(os.path.dirname(self.persistence_file), exist_ok=True)
        with open(self.persistence_file, 'wb') as f:
            pickle.dump({
                'failure_reasons': self.failure_reasons,
                'refined_conditions': self.refined_conditions
            }, f)

    def analyze_failure(self, df: pd.DataFrame, entry_idx: int, exit_price: float, entry_price: float):
        """分析一次失败的交易，提取失败原因"""
        if exit_price >= entry_price:
            return  # 盈利交易不记录
        
        reasons = []
        
        # 检查1：是否处于下降趋势（价格低于MA60）
        if len(df) > 60 and pd.notna(df['MA60'].iloc[entry_idx]):
            if df['close'].iloc[entry_idx] < df['MA60'].iloc[entry_idx]:
                reasons.append("below_ma60")
        
        # 检查2：是否波动率过高（ATR过大）
        if len(df) > 14:
            high = df['high'].iloc[entry_idx-14:entry_idx+1]
            low = df['low'].iloc[entry_idx-14:entry_idx+1]
            close_prev = df['close'].iloc[entry_idx-15:entry_idx].shift(1)
            tr = pd.concat([high - low, (high - close_prev).abs(), (low - close_prev).abs()], axis=1, sort=False).max(axis=1)
            atr = tr.mean()
            if atr > df['close'].iloc[entry_idx] * 0.05:  # ATR > 5% 视为高波动
                reasons.append("high_volatility")
        
        # 检查3：是否成交量异常放大（可能是出货）
        if len(df) > 20 and 'volume' in df.columns:
            vol_avg = df['volume'].iloc[entry_idx-20:entry_idx].mean()
            vol_current = df['volume'].iloc[entry_idx]
            if vol_avg > 0 and vol_current > vol_avg * 3.0:  # 成交量放大3倍以上
                reasons.append("abnormal_volume")
        
        # 记录失败原因
        for reason in reasons:
            self.failure_reasons[reason] = self.failure_reasons.get(reason, 0) + 1
        
        # 如果某个原因出现超过阈值，转化为过滤条件
        threshold = max(5, len(self.failure_reasons) * 0.1)
        if self.failure_reasons.get("below_ma60", 0) > threshold:
            if not any('ma60' in str(c) for c in self.refined_conditions):
                self.refined_conditions.append(lambda df, idx: pd.notna(df['MA60'].iloc[idx]) and df['close'].iloc[idx] >= df['MA60'].iloc[idx])
        
        if self.failure_reasons.get("high_volatility", 0) > threshold:
            if not any('atr' in str(c) for c in self.refined_conditions):
                self.refined_conditions.append(lambda df, idx: len(df) > 14 and (df['high'].iloc[idx-14:idx+1] - df['low'].iloc[idx-14:idx+1]).mean() / df['close'].iloc[idx] < 0.05)
        
        if self.failure_reasons.get("abnormal_volume", 0) > threshold:
            if not any('volume' in str(c) for c in self.refined_conditions):
                self.refined_conditions.append(lambda df, idx: len(df) > 20 and 'volume' in df.columns and (df['volume'].iloc[idx] / df['volume'].iloc[idx-20:idx].mean()) < 3.0 if df['volume'].iloc[idx-20:idx].mean() > 0 else True)
        
        # 定期保存
        self._save()

    def validate(self, df: pd.DataFrame, idx: int) -> Tuple[bool, str]:
        """验证信号是否通过所有动态过滤条件"""
        for condition in self.refined_conditions:
            try:
                if not condition(df, idx):
                    return False, "Failed refined condition"
            except Exception:
                continue
        return True, ""


# ============================================================================
# 3. 指标计算与信号检测 (复用 multi_factor_backtest.py 逻辑)
# ============================================================================

class MultiFactorScanner:
    """多因子扫描器"""
    
    def __init__(self, config: ScreeningConfig):
        self.config = config
        
    def compute_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算技术指标"""
        result_df = df.copy()
        
        # RSI
        rsi_ind = IndicatorRegistry.create("rsi", period=self.config.rsi_period, column="close")
        result_df["RSI"] = rsi_ind.compute(result_df).values
        
        # Stochastic (KDJ)
        stoch_ind = IndicatorRegistry.create(
            "stoch", 
            k_period=self.config.stoch_k_period, 
            d_period=self.config.stoch_d_period, 
            column="close"
        )
        stoch_res = stoch_ind.compute(result_df).values
        result_df["STOCH_K"] = stoch_res["STOCH_K"]
        result_df["STOCH_D"] = stoch_res["STOCH_D"]
        
        # MACD (固定参数用于共振)
        macd_ind = IndicatorRegistry.create("macd", 
                                           fast_period=self.config.macd_fast, 
                                           slow_period=self.config.macd_slow, 
                                           signal_period=self.config.macd_signal, 
                                           column="close")
        macd_res = macd_ind.compute(result_df).values
        result_df["MACD"] = macd_res["macd"]
        result_df["MACD_SIGNAL"] = macd_res["signal"]
        result_df["MACD_HIST"] = macd_res["hist"]
        
        # 长期均线 (趋势过滤)
        ma_ind = IndicatorRegistry.create("sma", period=60, column="close")
        result_df["MA60"] = ma_ind.compute(result_df).values
        
        return result_df

    def detect_buy_signal(self, df: pd.DataFrame) -> Optional[Dict]:
        """
        检测最新数据是否触发买入信号。
        
        Returns:
            Dict with signal details if buy signal detected, else None.
        """
        n = len(df)
        if n < 5: return None
        
        # 获取最新几行数据用于计算
        latest = df.iloc[-1]
        prev = df.iloc[-2]
        
        rsi_val = latest['RSI'] if pd.notna(latest.get('RSI')) else None
        rsi_prev = prev['RSI'] if pd.notna(prev.get('RSI')) else None
        
        k_val = latest['STOCH_K'] if pd.notna(latest.get('STOCH_K')) else None
        d_val = latest['STOCH_D'] if pd.notna(latest.get('STOCH_D')) else None
        k_prev = prev['STOCH_K'] if pd.notna(prev.get('STOCH_K')) else None
        
        hist_val = latest['MACD_HIST'] if pd.notna(latest.get('MACD_HIST')) else None
        hist_prev = prev['MACD_HIST'] if pd.notna(prev.get('MACD_HIST')) else None
        
        score = 0
        reasons = []
        
        # 条件1: RSI 超卖且回升
        if rsi_val is not None and rsi_prev is not None:
            if rsi_val < self.config.rsi_oversold and rsi_val > rsi_prev:
                score += 1
                reasons.append(f"RSI 超卖回升 ({rsi_val:.1f})")
        
        # 条件2: KDJ 金叉向上 (K上穿D)
        if k_val is not None and d_val is not None and k_prev is not None:
            if k_val < self.config.rsi_oversold + 10 and k_val > d_val and k_prev <= d_val:
                score += 1
                reasons.append(f"KDJ 金叉 ({k_val:.1f})")
        
        # 条件3: MACD 柱状图转正或金叉
        if hist_val is not None and hist_prev is not None:
            if (hist_prev < 0 and hist_val >= 0) or \
               (latest['MACD'] > latest['MACD_SIGNAL'] and prev['MACD'] <= prev['MACD_SIGNAL']):
                score += 1
                reasons.append("MACD 金叉/柱转正")
        
        # 条件4: 价格接近近期低点 (买入低点附近)
        lookback = min(20, n-1)
        if lookback > 0:
            recent_low = df['low'].iloc[-lookback:].min()
            current_price = latest['close']
            if recent_low > 0:
                # 价格低于最近低点的 105% 视为接近低点
                if current_price <= recent_low * 1.05:
                    score += 1
                    reasons.append(f"价格接近近期低点 (低点:{recent_low:.2f})")
        
        if score >= self.config.signal_strength_threshold:
            return {
                'date': latest.name,
                'price': latest['close'],
                'score': score,
                'reasons': reasons,
                'rsi': rsi_val,
                'stoch_k': k_val,
                'macd_hist': hist_val,
            }
        return None


# ============================================================================
# 4. 预期收益计算 (基于历史回测统计 + 递归验证)
# ============================================================================

class BacktestEstimator:
    """预期收益估算器"""
    
    def __init__(self):
        self.validator = RecursiveSignalValidator()
        
    def estimate_expected_return(self, df: pd.DataFrame, config: ScreeningConfig) -> Dict:
        """
        估算预期收益：基于过去 2 年历史回测统计
        
        Returns:
            Dict with expected_return, win_rate, avg_hold_days
        """
        try:
            scanner = MultiFactorScanner(config)
            
            # 模拟过去交易 (使用最近 500 天数据，避免计算过久)
            df_sim = df.tail(500).copy()
            if len(df_sim) < 60:
                return {
                    'expected_return': 0,
                    'win_rate': 0,
                    'avg_hold_days': config.target_hold_days,
                    'sample_size': 0
                }
            
            df_ind = scanner.compute_indicators(df_sim)
            
            trades = []
            in_position = False
            entry_price = 0
            entry_date = None
            entry_idx = -1
            
            for i in range(1, len(df_ind)):
                sig = scanner.detect_buy_signal(df_ind.iloc[:i+1])
                
                if sig and not in_position:
                    # 递归验证：检查是否通过动态过滤条件
                    is_valid, reason = self.validator.validate(df_ind, i)
                    
                    if is_valid:
                        # 买入
                        in_position = True
                        entry_price = sig['price']
                        entry_date = sig['date']
                        entry_idx = i
                        
                elif in_position:
                    # 检查是否达到目标持仓天数或触发卖出信号
                    days_held = (df_ind.index[i] - entry_date).days
                    
                    # 简单卖出逻辑：达到目标天数 OR 出现明显顶部信号
                    should_sell = False
                    if days_held >= config.target_hold_days:
                        should_sell = True
                    elif i > 1:
                        curr_rsi = df_ind['RSI'].iloc[i]
                        prev_rsi = df_ind['RSI'].iloc[i-1]
                        curr_k = df_ind['STOCH_K'].iloc[i]
                        prev_k = df_ind['STOCH_K'].iloc[i-1]
                        
                        # 卖出条件：RSI 超买回落 或 KDJ 死叉
                        if (curr_rsi > 70 and curr_rsi < prev_rsi) or \
                           (curr_k < df_ind['STOCH_D'].iloc[i] and prev_k >= df_ind['STOCH_D'].iloc[i-1]):
                            should_sell = True
                    
                    if should_sell:
                        exit_price = df_ind['close'].iloc[i]
                        pnl_pct = (exit_price / entry_price - 1) * 100
                        
                        # 记录失败案例用于递归学习
                        if pnl_pct < 0:
                            self.validator.analyze_failure(df_ind, entry_idx, exit_price, entry_price)
                        
                        trades.append({
                            'pnl': pnl_pct,
                            'days': days_held,
                        })
                        in_position = False
            
            if not trades:
                return {
                    'expected_return': 0,
                    'win_rate': 0,
                    'avg_hold_days': config.target_hold_days,
                    'sample_size': 0
                }
            
            returns = [t['pnl'] for t in trades]
            wins = sum(1 for r in returns if r > 0)
            avg_days = np.mean([t['days'] for t in trades])
            
            return {
                'expected_return': round(np.mean(returns), 2),
                'win_rate': round(wins / len(trades) * 100, 1),
                'avg_hold_days': round(avg_days, 1),
                'sample_size': len(trades),
            }
            
        except Exception as e:
            return {
                'expected_return': 0,
                'win_rate': 0,
                'avg_hold_days': config.target_hold_days,
                'error': str(e)
            }


# ============================================================================
# 5. 全市场扫描器 (参考 screenergf.py 多线程架构)
# ============================================================================

# === 全局配置 ===
BASE_PATH = os.path.expanduser("~/.local/share/tdxcfv/drive_c/tc/vipdoc")
MARKETS = ['sh', 'sz']
STRATEGY_TO_RUN = list(STRATEGIES.keys())  # 默认运行所有策略

# === 日志初始化 ===
DATE = datetime.now().strftime("%Y%m%d_%H%M")
OUTPUT_PATH = os.path.abspath(os.path.join('/home/hypnosis/data/quant_next', 'data', 'result'))
RESULT_DIR = os.path.join(OUTPUT_PATH, f'multi_factor_screen_{DATE}')
os.makedirs(RESULT_DIR, exist_ok=True)

LOG_FILE = os.path.join(RESULT_DIR, f'log_screener_{DATE}.txt')

file_handler = logging.FileHandler(LOG_FILE, 'a', encoding='utf-8')
file_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
logger = logging.getLogger('multi_factor_screen_logger')
logger.setLevel(logging.INFO)
if logger.hasHandlers():
    logger.handlers.clear()
logger.addHandler(file_handler)


def _worker_init():
    """多进程子进程初始化：预热指标注册表"""
    try:
        # 确保 IndicatorRegistry 已加载
        from processing.indicators import IndicatorRegistry
        IndicatorRegistry.list_indicators()
    except Exception as e:
        logger.error(f"Worker init failed: {e}")


def worker(args):
    """多进程工作函数 - 参考 screenergf.py 的 worker 模式"""
    file_path, market = args
    
    # 提取股票代码
    stock_code_full = os.path.basename(file_path).split('.')[0]
    stock_code_no_prefix = stock_code_full.replace(market, '')
    
    # 快速过滤无效股票代码 (只处理沪深 A 股)
    valid_prefixes = ('600', '601', '603', '688', '000', '001', '002', '003', '300')
    if not stock_code_no_prefix.startswith(valid_prefixes):
        return None
    
    try:
        # 加载数据 (使用前复权)
        data = get_multi_timeframe_data(stock_code_full, adjustment='forward')
        if not data['data_status']['daily_available']:
            return None
        
        df = data['daily_data'].copy()
        if len(df) < 150:  # 需要足够数据计算指标
            return None
        
        current_timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        latest_date = str(df.index[-1].date())
        
        results = []
        
        # 对每种策略进行检测
        for strategy_key in STRATEGY_TO_RUN:
            config = STRATEGIES[strategy_key]
            
            try:
                scanner = MultiFactorScanner(config)
                
                # 计算指标
                df_ind = scanner.compute_indicators(df)
                
                # 检测信号
                signal = scanner.detect_buy_signal(df_ind)
                
                if signal:
                    # 估算预期收益 (使用最近 500 天数据)
                    estimator = BacktestEstimator()
                    metrics = estimator.estimate_expected_return(df, config)
                    
                    result = {
                        'stock_code': stock_code_full,
                        'strategy_name': config.name,
                        'target_hold_days': config.target_hold_days,
                        'signal_date': latest_date,
                        'current_price': round(signal['price'], 2),
                        'signal_score': signal['score'],
                        'reasons': ', '.join(signal['reasons']),
                        'rsi': round(signal['rsi'], 1) if signal['rsi'] else None,
                        'stoch_k': round(signal['stoch_k'], 1) if signal['stoch_k'] else None,
                        'expected_return': metrics.get('expected_return', 0),
                        'win_rate': metrics.get('win_rate', 0),
                        'avg_hold_days': metrics.get('avg_hold_days', config.target_hold_days),
                        'sample_size': metrics.get('sample_size', 0),
                        'scan_timestamp': current_timestamp,
                    }
                    results.append(result)
                    
            except Exception as e:
                logger.error(f"Strategy {strategy_key} failed for {stock_code_full}: {e}")
        
        return results if results else None
        
    except Exception as e:
        logger.error(f"Processing {stock_code_full} failed: {e}")
        return None


# ============================================================================
# 6. 排序与报告生成
# ============================================================================

class ReportGenerator:
    """报告生成器"""
    
    @staticmethod
    def sort_signals(df: pd.DataFrame, top_n: int = 30) -> pd.DataFrame:
        """
        智能排序：综合评分 = (预期收益 * 0.4) + (胜率 * 0.3) - (持仓时间惩罚 * 0.1)
        
        Args:
            df: 信号 DataFrame
            top_n: 返回前 N 条
            
        Returns:
            Sorted DataFrame
        """
        if df.empty:
            return df
        
        # 计算综合评分
        # 预期收益越高越好，胜率越高越好，持仓时间越短越好
        df['score'] = (
            df['expected_return'].fillna(0) * 0.4 + 
            df['win_rate'].fillna(0) * 0.3 - 
            (df['avg_hold_days'].fillna(999) / 10) * 0.1  # 轻微惩罚长周期
        )
        
        # 过滤掉无历史数据的信号 (sample_size == 0)
        df_valid = df[df['sample_size'] > 5].copy()
        
        if df_valid.empty:
            logger.warning("没有足够历史数据的股票，返回所有原始信号")
            return df.sort_values('signal_score', ascending=False).head(top_n * 2)
        
        # 排序：先按策略分组，每组内按评分排序
        sorted_df = df_valid.sort_values(['strategy_name', 'score'], ascending=[True, False])
        
        # 取每个策略的前 N/4 条 (均衡分布)
        per_strategy = max(1, top_n // len(STRATEGIES))
        final_df = sorted_df.groupby('strategy_name').head(per_strategy)
        
        return final_df.sort_values(['strategy_name', 'score'], ascending=[True, False])

    @staticmethod
    def generate_markdown_report(df: pd.DataFrame, output_path: str = None) -> str:
        """生成 Markdown 格式报告"""
        if df.empty:
            report = "# 📊 多因子全市场筛选报告\n\n**无符合条件的信号。**\n"
            return report
        
        report_lines = [
            "# 📈 多因子全市场筛选报告",
            f"\n*生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}*",
            "\n## 🎯 核心逻辑",
            "- **策略**: MACD + RSI + Stochastic 共振确认 (至少 2 个指标同意)",
            "- **周期**: 超短线 (3天) / 波段线 (3周) / 中线 (3月) / 中长线 (6月)",
            "- **排序**: 综合评分 = 预期收益×40% + 胜率×30% - 持仓时间惩罚",
            "\n## 📋 推荐股票列表 (Top 30)",
            "",
            "| 策略周期 | 股票代码 | 当前价格 | 预期收益 (%) | 历史胜率 (%) | 平均持仓 (天) | 推荐理由 |",
            "|----------|----------|----------|-------------|-------------|--------------|----------|"
        ]
        
        for _, row in df.iterrows():
            report_lines.append(
                f"| {row['strategy_name']} | {row['stock_code']} "
                f"| ¥{row['current_price']:.2f} "
                f"| {row['expected_return']:+.2f}% "
                f"| {row['win_rate']:.1f}% "
                f"| {row['avg_hold_days']:.0f} "
                f"| {row['reasons']} |"
            )
        
        report_lines.append("\n## ⚠️ 风险提示")
        report_lines.append("- 本报告基于历史数据回测，**不构成投资建议**。")
        report_lines.append("- 预期收益为统计平均值，实际交易可能因市场波动产生较大偏差。")
        report_lines.append("- 建议结合基本面分析、大盘环境综合判断。")
        
        report = "\n".join(report_lines)
        
        if output_path:
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write(report)
            logger.info(f"✅ Markdown 报告已保存至: {output_path}")
            
        return report


# ============================================================================
# 7. 主函数 (参考 screenergf.py main)
# ============================================================================

def main():
    """主执行函数 - 多线程全市场扫描"""
    start_time = datetime.now()
    logger.info(f"===== 开始多因子全市场筛选 =====")
    
    # 使用 INFO 级别打印用户界面信息（控制台可见）
    logger.info("=" * 70)
    logger.info("  🚀 多因子全市场筛选系统 v2.1 (递归优化版)")
    logger.info("  策略: MACD + RSI + Stochastic 共振确认")
    logger.info("  周期: 超短 (3天) / 波段 (3周) / 中线 (3月) / 中长线 (6月)")
    logger.info("=" * 70)
    
    # 1. 扫描全市场文件
    all_files = []
    for market in MARKETS:
        path = os.path.join(BASE_PATH, market, 'lday', '*.day')
        files = glob.glob(path)
        if not files:
            logger.warning(f"⚠️ 警告：在路径 {path} 未找到任何文件。")
        all_files.extend([(f, market) for f in files])
    
    if not all_files:
        logger.error("❌ 错误：未能在任何市场目录下找到日线文件，请检查 BASE_PATH 配置。")
        return
    
    logger.info(f"📊 共找到 {len(all_files)} 个日线文件，开始多进程处理...")
    logger.info(f"扫描到 {len(all_files)} 个文件")
    
    # 2. 使用 multiprocessing.Pool 进行初步筛选 (参考 screenergf.py)
    with Pool(processes=cpu_count(), initializer=_worker_init) as pool:
        results = pool.map(worker, all_files)
    
    # 3. 收集结果
    passed_stocks = [r for r in results if r is not None]
    end_time = datetime.now()
    processing_time = (end_time - start_time).total_seconds()
    
    # 展平嵌套列表
    flat_results = []
    for item in passed_stocks:
        if isinstance(item, list):
            flat_results.extend(item)
    
    df_signals = pd.DataFrame(flat_results)
    
    logger.info(f"\n📈 初步筛选完成，共发现 {len(df_signals)} 个潜在买入信号")
    logger.info(f"发现 {len(df_signals)} 个信号，耗时 {processing_time:.2f} 秒")
    
    if df_signals.empty:
        logger.warning("\n⚠️ 未检测到任何买入信号，请检查数据或调整参数。")
        return
    
    # 4. 排序与筛选
    reporter = ReportGenerator()
    final_df = reporter.sort_signals(df_signals, top_n=30)
    
    if final_df.empty:
        logger.warning("\n⚠️ 没有足够历史数据的股票，返回所有原始信号。")
        final_df = df_signals.head(30)
    
    # 5. 保存结果
    csv_path = os.path.join(RESULT_DIR, 'screening_signals.csv')
    final_df.to_csv(csv_path, index=False, encoding='utf-8-sig')
    logger.info(f"✅ CSV 数据已保存至: {csv_path}")
    
    # 6. 生成报告
    report_md = reporter.generate_markdown_report(final_df, os.path.join(RESULT_DIR, 'screening_report.md'))
    
    # 7. 打印摘要（使用 INFO 级别，便于控制台查看）
    logger.info("\n\n📊 筛选结果摘要:")
    logger.info("-" * 80)
    for strategy_name in STRATEGIES.keys():
        config = STRATEGIES[strategy_name]
        subset = final_df[final_df['strategy_name'] == config.name]
        if not subset.empty:
            avg_ret = subset['expected_return'].mean()
            win_rate = subset['win_rate'].mean()
            logger.info(f"  {config.name}: {len(subset)} 只股票 | "
                       f"平均预期收益: {avg_ret:+.2f}% | "
                       f"平均胜率: {win_rate:.1f}%")
    
    # 8. 打印详细列表（使用 DEBUG 级别，避免日志过大）
    logger.debug("\n\n📋 推荐股票列表 (Top 30):")
    logger.debug("-" * 100)
    for _, row in final_df.iterrows():
        logger.debug(f"{row['stock_code']} | {row['strategy_name']:12s} | "
                    f"¥{row['current_price']:.2f} | "
                    f"预期收益: {row['expected_return']:+.2f}% | "
                    f"胜率: {row['win_rate']:.1f}% | "
                    f"持仓: {row['avg_hold_days']:.0f}天")
    
    total_time = (datetime.now() - start_time).total_seconds()
    logger.info(f"\n🎉 完整扫描流程结束！总耗时: {total_time:.2f} 秒")
    logger.info(f"===== 筛选完成！发现 {len(final_df)} 个信号，总耗时: {total_time:.2f} 秒 =====")


if __name__ == '__main__':
    main()
