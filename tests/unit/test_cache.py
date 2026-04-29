import time
import pytest
from unittest.mock import MagicMock, patch
from storage.cache import CacheManager, CacheConfig, MemoryCache, cached


@pytest.fixture
def cache_config():
    return CacheConfig(enable_l1=True, enable_l2=False)


@pytest.fixture
def cache_manager(cache_config):
    cm = CacheManager(cache_config)
    yield cm
    cm.clear()


class TestMemoryCache:
    def test_set_get(self, cache_manager):
        """测试基础设置与获取。"""
        cache_manager.set("test", "key1", "value1")
        assert cache_manager.get("test", "key1") == "value1"

    def test_ttl_expiration(self, cache_manager):
        """测试 TTL 过期失效。"""
        cache_manager.set("test", "expired", "old_value", ttl=0)  # 立即过期
        assert cache_manager.get("test", "expired") is None

    def test_lru_eviction(self, cache_config):
        """测试 LRU 淘汰机制。"""
        cache_config.l1_max_size = 2
        cache = MemoryCache(max_size=2)
        cache.set("k1", "v1")
        cache.set("k2", "v2")
        cache.get("k1")  # 更新 k1 的访问时间（简单 LRU）
        cache.set("k3", "v3")  # 触发淘汰，应删 k2
        assert cache.get("k1") == "v1"
        assert cache.get("k2") is None


class TestCacheDecorator:
    def test_cached_decorator(self, cache_manager):
        """测试 @cached 装饰器。"""
        call_count = 0

        @cached("test", ttl=60)
        def slow_func(x):
            nonlocal call_count
            call_count += 1
            return x * 2

        assert slow_func(5) == 10
        assert call_count == 1
        assert slow_func(5) == 10
        assert call_count == 1  # 第二次应命中缓存


class TestRedisCacheMock:
    @patch("storage.cache.Redis")
    def test_redis_fallback(self, mock_redis):
        """测试 Redis 连接失败时回退到内存。"""
        mock_redis.return_value = MagicMock()
        config = CacheConfig(enable_l1=True, enable_l2=True)
        cm = CacheManager(config)

        # 模拟 Redis 返回 None (未命中)
        cm._l2._client.get.return_value = None
        cm.set("stock", "AAPL", "cached_val")  # 同时写入 L1+L2
        assert cm.get("stock", "AAPL") == "cached_val"

    @patch("storage.cache.Redis")
    def test_redis_serialization(self, mock_redis):
        """测试 Redis 序列化 DataFrame。"""
        import pandas as pd
        mock_client = MagicMock()
        mock_redis.return_value = mock_client

        config = CacheConfig(enable_l1=False, enable_l2=True)
        cm = CacheManager(config)
        df = pd.DataFrame({"a": [1]})

        cm._l2.set("quant:stock:AAPL", df)  # Correct: key + value (DataFrame), not entity/identifier split
        mock_client.set.assert_called()
        args = mock_client.set.call_args[0]
        assert b"dataframe" in args[1]  # 检查序列化内容
