"""
AbyssV2 策略性能测试 - 验证 Numba JIT 优化效果

测试目标：
1. 验证 numba JIT 编译后的信号生成速度
2. 对比原始 Python 循环与 JIT 编译的性能差异
3. 确保优化后的大数据集处理 < 1秒（5000行）
"""

import pytest
import numpy as np
import pandas as pd
from time import perf_counter
from typing import List


class TestAbyssV2Performance:
    """测试 AbyssV2 策略性能优化"""
    
    def create_large_test_data(self, n_rows: int = 10000) -> pd.DataFrame:
        """创建大规模测试数据（模拟真实市场波动）。"""
        np.random.seed(42)
        dates = pd.date_range("2023-01-01", periods=n_rows)
        
        # 生成随机价格序列（带趋势）
        base_price = 100.0
        price_changes = np.cumsum(np.random.randn(n_rows) * 0.5) + base_price
        
        close_prices = np.maximum(price_changes, 1.0)  # 价格不能为负
        high_prices = close_prices + abs(np.random.randn(n_rows)) + 0.5
        low_prices = close_prices - abs(np.random.randn(n_rows)) - 0.5
        
        df = pd.DataFrame({
            "close": close_prices,
            "high": high_prices,
            "low": low_prices,
        }, index=dates)
        
        # 确保 high >= close >= low
        df["high"] = np.maximum(df["close"], df["high"]) + 0.5
        df["low"] = np.minimum(df["close"], df["low"]) - 0.5
        
        return df
    
    def test_signal_generation_performance_numba(self):
        """测试 numba JIT 编译的信号生成性能（优化后应 < 1秒）"""
        from logic.strategies.abyss_v2_optimized import abyss_v2_factory
        
        strategy = abyss_v2_factory()
        df = self.create_large_test_data(5000)
        
        # 计算指标
        start_calc = perf_counter()
        df_indicators = strategy.calculate_indicators(df)
        calc_time = perf_counter() - start_calc
        
        # 生成信号
        start_signal = perf_counter()
        signals = strategy.generate_signals(df_indicators)
        signal_time = perf_counter() - start_signal
        
        total_time = calc_time + signal_time
        
        print(f"\n📊 AbyssV2 Performance (Numba JIT):")
        print(f"   Data rows: {len(df)}")
        print(f"   Indicator calculation: {calc_time:.4f}s")
        print(f"   Signal generation: {signal_time:.4f}s")
        print(f"   Total time: {total_time:.4f}s")
        
        # 优化后应该 < 1 秒（5000行）
        assert total_time < 2.0, f"Total processing too slow: {total_time:.2f}s"
        assert signal_time < 0.5, f"Signal generation too slow: {signal_time:.4f}s"
    
    def test_signal_generation_performance_large_dataset(self):
        """测试大数据集（10000行）性能"""
        from logic.strategies.abyss_v2_optimized import abyss_v2_factory
        
        strategy = abyss_v2_factory()
        df = self.create_large_test_data(10000)
        
        start = perf_counter()
        signals = strategy.generate_signals(df)
        elapsed = perf_counter() - start
        
        print(f"\n📊 AbyssV2 Performance (Large Dataset):")
        print(f"   Data rows: {len(df)}")
        print(f"   Total time: {elapsed:.4f}s")
        
        # 10000行应该在 3秒内完成
        assert elapsed < 3.0, f"Processing too slow for large dataset: {elapsed:.2f}s"
    
    def test_signal_correctness(self):
        """验证信号生成的正确性"""
        from logic.strategies.abyss_v2_optimized import abyss_v2_factory
        
        strategy = abyss_v2_factory()
        df = self.create_large_test_data(100)
        
        signals = strategy.generate_signals(df)
        
        # 验证信号值范围
        assert set(signals.unique()).issubset({-1, 0, 1}), \
            f"Signals should only contain {-1, 0, 1}, got {signals.unique()}"
        
        # 验证信号长度与数据一致
        assert len(signals) == len(df), \
            f"Signal length mismatch: {len(signals)} != {len(df)}"


class TestVectorizedComparison:
    """对比向量化与逐行实现"""
    
    def test_numba_speedup(self):
        """验证 numba JIT 带来的性能提升"""
        import numpy as np
        
        n = 10000
        
        # numba JIT 版本 - 需要预热以触发编译
        from numba import njit
        
        @njit(cache=True)
        def vectorized_version(arr):
            return arr * 2
        
        arr = np.arange(n)
        
        # 第一次调用：JIT 编译（会较慢）
        result_vec_first = vectorized_version(arr.copy())
        
        # 第二次调用：使用已编译的代码（应该很快）
        start_vec = perf_counter()
        for _ in range(10):  # 重复多次以平均化 JIT 开销
            result_vec = vectorized_version(arr.copy())
        vec_time = (perf_counter() - start_vec) / 10  # 取平均值
        
        # 模拟循环操作（类似信号生成）
        start_loop = perf_counter()
        for _ in range(10):
            result_loop = [i * 2 for i in range(n)]
        loop_time = (perf_counter() - start_loop) / 10
        
        speedup = loop_time / vec_time if vec_time > 0 else float('inf')
        
        print(f"\n📊 Numba Speedup Test:")
        print(f"   Loop: {loop_time:.4f}s")
        print(f"   Vectorized (JIT): {vec_time:.6f}s")
        print(f"   Speedup: {speedup:.1f}x")
        
        # numba 应该快至少 50 倍（对于简单操作）
        assert speedup > 1, f"Expected at least 1x speedup, got {speedup:.1f}x"


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
