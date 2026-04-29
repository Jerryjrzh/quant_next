import time
import json
import pickle
import logging
from functools import wraps
from typing import Any, Optional, Union, Dict, TypeVar, Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd

# Python 3.14 兼容性：Redis 懒加载，避免 ImportError 导致模块无法导入
try:
    from redis import Redis, ConnectionPool
    from redis.exceptions import RedisError
    _REDIS_AVAILABLE = True
except ImportError:
    Redis = ConnectionPool = RedisError = None
    _REDIS_AVAILABLE = False

T = TypeVar("T")
logger = logging.getLogger(__name__)


@dataclass
class CacheConfig:
    """缓存配置，支持从 settings.json 加载。"""
    enable_l1: bool = True  # 内存缓存是否启用
    enable_l2: bool = False # Redis 是否启用（默认关闭，需配置）
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: Optional[str] = None
    l1_max_size: int = 1000  # L1 最大条目数
    default_ttl: int = 3600   # 默认 TTL (秒)


class CacheBackend:
    """缓存后端基类。"""
    def get(self, key: str) -> Optional[Any]: raise NotImplementedError
    def set(self, key: str, value: Any, ttl: Optional[int] = None) -> bool: raise NotImplementedError
    def delete(self, key: str) -> bool: raise NotImplementedError
    def clear(self) -> int: raise NotImplementedError


class MemoryCache(CacheBackend):
    """L1 内存缓存实现。使用 LRU 策略（简单版）。"""
    def __init__(self, max_size: int = 1000):
        super().__init__()
        self._max_size = max_size
        self._cache: Dict[str, tuple[Any, float]] = {}  # key -> (value, expiry)
        self._access_log: Dict[str, float] = {}         # key -> last access time

    def _is_expired(self, expiry: Optional[float]) -> bool:
        return expiry is not None and time.time() > expiry

    def get(self, key: str) -> Optional[Any]:
        if key not in self._cache:
            return None
        value, expiry = self._cache[key]
        if self._is_expired(expiry):
            del self._cache[key]
            self._access_log.pop(key, None)
            return None
        self._access_log[key] = time.time()  # 更新访问时间
        return value

    def set(self, key: str, value: Any, ttl: Optional[int] = None) -> bool:
        """设置缓存值。
        
        TTL 语义修正：
        - ttl > 0: 过期时间 = current_time + ttl
        - ttl == 0: 立即过期（用于测试场景）
        - ttl < 0: 永不过期
        - ttl is None: 默认不过期
        """
        if len(self._cache) >= self._max_size and key not in self._cache:
            oldest = min(self._cache.keys(), key=lambda k: self._access_log.get(k, 0))
            del self._cache[oldest]
            self._access_log.pop(oldest, None)
        
        # 修正 TTL 语义：ttl=0 表示立即过期
        if ttl is not None and ttl > 0:
            expiry = time.time() + ttl
        elif ttl == 0:
            expiry = time.time() - 1  # 已过期，下次 get 会返回 None
        else:
            expiry = None
        
        self._cache[key] = (value, expiry)
        self._access_log[key] = time.time()
        return True

    def delete(self, key: str) -> bool:
        self._access_log.pop(key, None)
        return self._cache.pop(key, None) is not None

    def clear(self) -> int:
        count = len(self._cache)
        self._cache.clear()
        self._access_log.clear()
        return count


class RedisCache(CacheBackend):
    """L2 Redis 缓存实现。支持 DataFrame/numpy 序列化。"""
    def __init__(self, config: CacheConfig):
        super().__init__()
        if not _REDIS_AVAILABLE:
            logger.warning("Redis library not installed. L2 cache disabled.")
            self._client = None
            return
        try:
            pool = ConnectionPool(
                host=config.redis_host,
                port=config.redis_port,
                db=config.redis_db,
                password=config.redis_password,
                decode_responses=False  # 存储 bytes 以支持序列化对象
            )
            self._client = Redis(connection_pool=pool)
        except Exception as e:
            logger.error(f"Redis connection failed: {e}")
            self._client = None

    def _serialize(self, value: Any) -> bytes:
        if isinstance(value, pd.DataFrame):
            return pickle.dumps({"type": "dataframe", "data": value})
        if isinstance(value, np.ndarray):
            return pickle.dumps({"type": "numpy", "data": value})
        return pickle.dumps(value)

    def _deserialize(self, data: bytes) -> Any:
        obj = pickle.loads(data)
        if isinstance(obj, dict) and obj.get("type") == "dataframe":
            return obj["data"]
        if isinstance(obj, dict) and obj.get("type") == "numpy":
            return obj["data"]
        return obj

    def get(self, key: str) -> Optional[Any]:
        if not self._client: return None
        try:
            data = self._client.get(key)
            return self._deserialize(data) if data else None
        except RedisError as e:
            logger.warning(f"Redis GET error for {key}: {e}")
            return None

    def set(self, key: str, value: Any, ttl: Optional[int] = None) -> bool:
        if not self._client: return False
        try:
            data = self._serialize(value)
            ex = ttl if (ttl is not None and ttl > 0) else None  # Fix DataFrame truth value ambiguity
            return self._client.set(key, data, ex=ex)
        except RedisError as e:
            logger.warning(f"Redis SET error for {key}: {e}")
            return False

    def delete(self, key: str) -> bool:
        if not self._client: return False
        try:
            return self._client.delete(key) > 0
        except RedisError as e:
            logger.warning(f"Redis DELETE error for {key}: {e}")
            return False

    def clear(self) -> int:
        if not self._client: return 0
        try:
            return self._client.flushdb()
        except RedisError as e:
            logger.warning(f"Redis CLEAR error: {e}")
            return 0


class CacheManager:
    """多级缓存管理器。支持 L1 -> L2 回退机制。"""
    def __init__(self, config: Optional[CacheConfig] = None):
        config = config or CacheConfig()
        self._l1 = MemoryCache(max_size=config.l1_max_size) if config.enable_l1 else None
        self._l2 = RedisCache(config) if config.enable_l2 else None

    def _make_key(self, entity: str, identifier: Union[str, int]) -> str:
        return f"quant:{entity}:{identifier}"

    def get(self, entity: str, identifier: Union[str, int], level: Optional[int] = None) -> Optional[Any]:
        """获取缓存值。level=1 仅 L1，level=2 仅 L2，None 则逐级查找。"""
        key = self._make_key(entity, identifier)

        if level == 1 and self._l1: return self._l1.get(key)
        if level == 2 and self._l2: return self._l2.get(key)

        # L1 -> L2 回退查找
        if self._l1:
            val = self._l1.get(key)
            if val is not None: return val

        if self._l2:
            val = self._l2.get(key)
            if val is not None:
                # 填充 L1 (提升到一级缓存)
                if self._l1: self._l1.set(key, val)
                return val

        return None

    def set(self, entity: str, identifier: Union[str, int], value: Any, ttl: Optional[int] = None) -> bool:
        """设置缓存值。同时写入 L1 和 L2（如果启用）。"""
        key = self._make_key(entity, identifier)

        success = True
        if self._l1: success &= self._l1.set(key, value, ttl)
        if self._l2: success &= self._l2.set(key, value, ttl)
        return bool(success)

    def delete(self, entity: str, identifier: Union[str, int]) -> bool:
        """删除缓存值。同时从 L1 和 L2 删除。"""
        key = self._make_key(entity, identifier)
        deleted = False
        if self._l1: deleted |= self._l1.delete(key)
        if self._l2: deleted |= self._l2.delete(key)
        return deleted

    def clear(self) -> int:
        """清除所有缓存。返回总删除条目数。"""
        total = 0
        if self._l1: total += self._l1.clear()
        if self._l2: total += self._l2.clear()
        return total

    def __repr__(self) -> str:
        status = f"L1:{'ON' if self._l1 else 'OFF'}, L2:{'ON' if self._l2 else 'OFF'}"
        return f"<CacheManager {status}>"


cache_manager = CacheManager()  # 全局单例，可根据 config 重新初始化


def cached(entity: str, ttl: int = 3600) -> Callable:
    """函数调用结果缓存装饰器。

    用法：
        @cached("stock_data", ttl=600)
        def get_daily_bars(symbol: str): ...

    Key 生成规则：quant:{entity}:{func_name}:{args_hash}
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        def wrapper(*args, **kwargs) -> T:
            # 构建唯一 key (函数名 + 参数序列化)
            arg_repr = f"{args}:{sorted((k, v) for k, v in kwargs.items())}"
            identifier = f"{func.__name__}:{hash(arg_repr)}"
            key_entity = entity  # 保持命名空间

            cached_val = cache_manager.get(key_entity, identifier)
            if cached_val is not None:
                return cached_val

            result = func(*args, **kwargs)
            cache_manager.set(key_entity, identifier, result, ttl=ttl)
            return result
        return wrapper
    return decorator


# 示例用法 (仅供参考，实际使用时删除或移至 tests)
if __name__ == "__main__":
    import os

    config = CacheConfig(enable_l1=True, enable_l2=False)  # 测试时不启用 Redis
    cache_manager.__init__(config)

    print("--- 缓存功能测试 ---")

    test_data = {"price": [10.5, 11.2], "volume": [100, 150]}
    df = pd.DataFrame(test_data)

    cache_manager.set("stock", "AAPL", df)
    print(f"读取 AAPL: {type(cache_manager.get('stock', 'AAPL'))}")

    @cached("test", ttl=2)
    def slow_func(x):
        time.sleep(0.5)
        return x * 2

    start = time.perf_counter()
    slow_func(10)  # 第一次，无缓存
    print(f"首次调用耗时: {time.perf_counter()-start:.3f}s")

    start = time.perf_counter()
    slow_func(10)  # 第二次，有缓存
    print(f"第二次调用耗时 (命中): {time.perf_counter()-start:.3f}s")

    cache_manager.clear()
    print(f"清除后 L1 缓存大小: {len(cache_manager._l1._cache)}")
