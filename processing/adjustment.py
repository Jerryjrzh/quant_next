"""
股票复权处理模块

参考 quant_base 的实现，提供前复权、后复权和不复权的处理。
"""

import os
import pandas as pd
import numpy as np
from typing import Optional, Literal
from dataclasses import dataclass
from pathlib import Path


@dataclass
class AdjustmentConfig:
    """复权配置"""
    adjustment_type: Literal['none', 'forward', 'backward', 'auto', 'precise'] = 'forward'
    include_dividends: bool = True   # 是否包含现金分红
    include_splits: bool = True      # 是否包含送股/配股
    cache_enabled: bool = True
    gbbq_path: Optional[str] = None  # 自定义 gbbq 路径


class AdjustmentProcessor:
    """复权处理器"""

    def __init__(self, config: Optional[AdjustmentConfig] = None):
        self.config = config or AdjustmentConfig()
        self._cache: dict = {}
        self._gbbq_df: Optional[pd.DataFrame] = None

    # ── 公开接口 ──────────────────────────────────────────────────────────────
    def process_data(self, df: pd.DataFrame, stock_code: str = None) -> pd.DataFrame:
        """
        对日线 DataFrame 进行复权处理。

        Args:
            df        : 日线数据（原始不复权价格），index 为 DatetimeIndex
            stock_code: 股票代码（如 '600519' 或 'sh600519’）

        Returns:
            按 adjustment_type 处理后的 DataFrame，包含 adj_factor 和 is_adjusted 列
        """
        if df is None or df.empty:
            return df

        # 不复权：直接返回原始数据，adj_factor=1.0, is_adjusted=False
        if self.config.adjustment_type == 'none':
            df = df.copy()
            df['adj_factor'] = 1.0
            df['is_adjusted'] = False
            return df

        if not stock_code:
            df = df.copy()
            df['adj_factor'] = 1.0
            df['is_adjusted'] = False
            return df

        # Determine effective adjustment type for auto/precise modes
        effective_type = self.config.adjustment_type
        if self.config.adjustment_type == 'auto':
            xdxr = self._get_xdxr(stock_code)
            if xdxr.empty:
                effective_type = 'none'
            else:
                effective_type = 'forward'  # default to forward when data present
        elif self.config.adjustment_type == 'precise':
            effective_type = 'forward'  # precise uses the exact formula (forward)

        # If after mapping we have none, return raw data
        if effective_type == 'none':
            df = df.copy()
            df['adj_factor'] = 1.0
            df['is_adjusted'] = False
            return df

        cache_key = f"{stock_code}_{effective_type}_{len(df)}"
        if self.config.cache_enabled and cache_key in self._cache:
            return self._cache[cache_key].copy()

        # Temporarily set adjustment type for internal logic
        original_type = self.config.adjustment_type
        self.config.adjustment_type = effective_type
        try:
            result = self._apply_adjustment(df.copy(), stock_code)
        finally:
            self.config.adjustment_type = original_type

        if self.config.cache_enabled:
            self._cache[cache_key] = result.copy()
        return result

    def clear_cache(self):
        self._cache.clear()
        self._gbbq_df = None

    # ── 内部实现 ──────────────────────────────────────────────────────────────
    def _get_xdxr(self, stock_code: str) -> pd.DataFrame:
        """获取单只股票的除权除息记录"""
        try:
            from .gbbq_reader import get_xdxr_for_stock
            xdxr = get_xdxr_for_stock(stock_code, self.config.gbbq_path)
            if not self.config.include_dividends:
                xdxr = xdxr[xdxr['hongli'] == 0]
            if not self.config.include_splits:
                xdxr = xdxr[(xdxr['songgu'] == 0) & (xdxr['peigu'] == 0)]
            return xdxr
        except Exception as e:
            # 如果 gbbq_reader 不可用或文件不存在，返回空 DataFrame
            return pd.DataFrame(columns=['date', 'hongli', 'songgu', 'peigu', 'peigujia'])

    def _apply_adjustment(self, df: pd.DataFrame, stock_code: str) -> pd.DataFrame:
        """核心复权逻辑"""
        xdxr = self._get_xdxr(stock_code)
        if xdxr.empty:
            # 没有除权数据，返回原始数据并标记为未复权
            df = df.copy()
            df['adj_factor'] = 1.0
            df['is_adjusted'] = False
            return df

        if not isinstance(df.index, pd.DatetimeIndex):
            df.index = pd.to_datetime(df.index)

        from .gbbq_reader import calc_adjust_factors
        factors = calc_adjust_factors(xdxr, df['close'])
        if not isinstance(factors.index, pd.DatetimeIndex):
            factors.index = pd.to_datetime(factors.index)

        # 只保留数据范围内的除权日
        factors = factors[
            (factors.index >= df.index.min()) &
            (factors.index <= df.index.max())
        ]
        if factors.empty:
            df = df.copy()
            df['adj_factor'] = 1.0
            df['is_adjusted'] = False
            return df

        price_cols = [c for c in ['open', 'high', 'low', 'close'] if c in df.columns]

        if self.config.adjustment_type == 'forward':
            # 前复权：以最新价格为基准，历史数据乘以累积因子向下调整
            df = self._forward_adjust(df, factors, price_cols)
        elif self.config.adjustment_type == 'backward':
            # 后复权：以最早价格为基准，除权日之后的数据除以因子向上调整
            df = self._backward_adjust(df, factors, price_cols)

        # 添加 adj_factor 和 is_adjusted 列
        df = df.copy()
        # 计算累积因子以得到 adj_factor（相对于原始价格）
        # 这里我们简单地将 adj_factor 设置为累积因子（前复权情况下 >1，后复权 <1）
        # 实际应用中，adj_factor 可能是除权价/前收盘的累积产品
        # 为了简化，我们直接使用因子序列重新索引到 df 上
        adj_factor_series = pd.Series(1.0, index=df.index)
        for ex_date, factor in factors.items():
            mask = df.index < ex_date if self.config.adjustment_type == 'forward' else df.index >= ex_date
            adj_factor_series.loc[mask] *= factor
        df['adj_factor'] = adj_factor_series.values
        df['is_adjusted'] = True
        return df

    def _forward_adjust(self, df: pd.DataFrame, factors: pd.Series,
                        price_cols: list) -> pd.DataFrame:
        """
        前复权（向量化）：计算每行的累积因子，一次性乘到价格列上。
        对每个除权日之前的所有行，累积乘以该因子。
        """
        adj = df.copy()
        n = len(adj)
        cum_factor = np.ones(n, dtype=np.float64)

        for ex_date in sorted(factors.index, reverse=True):
            factor = factors[ex_date]
            if factor <= 0 or factor == 1.0:
                continue
            mask = (adj.index < ex_date)
            cum_factor[mask] *= factor

        for col in price_cols:
            adj[col] = adj[col].values * cum_factor
        if 'volume' in adj.columns:
            # 成交量反向调整：价格缩小则量放大
            with np.errstate(divide='ignore', invalid='ignore'):
                vol_factor = np.where(cum_factor != 0, 1.0 / cum_factor, 1.0)
            adj['volume'] = adj['volume'].astype(np.float64).values * vol_factor
        return adj

    def _backward_adjust(self, df: pd.DataFrame, factors: pd.Series,
                         price_cols: list) -> pd.DataFrame:
        """
        后复权（向量化）：计算每行的累积因子，一次性除到价格列上。
        """
        adj = df.copy()
        n = len(adj)
        cum_factor = np.ones(n, dtype=np.float64)

        for ex_date in sorted(factors.index):
            factor = factors[ex_date]
            if factor <= 0 or factor == 1.0:
                continue
            mask = (adj.index >= ex_date)
            cum_factor[mask] /= factor

        for col in price_cols:
            adj[col] = adj[col].values * cum_factor
        if 'volume' in adj.columns:
            with np.errstate(divide='ignore', invalid='ignore'):
                vol_factor = np.where(cum_factor != 0, 1.0 / cum_factor, 1.0)
            adj['volume'] = adj['volume'].astype(np.float64).values * vol_factor
        return adj

    def get_adjustment_info(self, stock_code: str, df: pd.DataFrame) -> dict:
        """返回复权信息摘要"""
        xdxr = self._get_xdxr(stock_code)
        if not isinstance(df.index, pd.DatetimeIndex):
            df = df.copy()
            df.index = pd.to_datetime(df.index)
        in_range = xdxr[
            (xdxr['date'] >= df.index.min()) &
            (xdxr['date'] <= df.index.max())
        ] if not xdxr.empty else pd.DataFrame()
        return {
            'adjustment_type': self.config.adjustment_type,
            'note': 'TDX .day files store forward-adjusted prices natively',
            'xdxr_count': len(in_range),
            'xdxr_dates': in_range['date'].dt.strftime('%Y-%m-%d').tolist() if not in_range.empty else []
        }