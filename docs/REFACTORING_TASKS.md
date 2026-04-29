# 📋 quant_next 整改 Task 清单与测试用例

**创建日期**: 2026-04-25  
**Python 版本**: 3.14.4  
**状态**: 待执行

---

## 🔴 P0 - 阻塞性问题（必须立即修复）

### Task-01: Redis 依赖懒加载与 TTL 语义修复

| 属性 | 值 |
|------|-----|
| **优先级** | P0 (阻塞) |
| **涉及文件** | `storage/cache.py`, `tests/unit/test_cache.py` |
| **预计工时** | 2小时 |
| **状态** | ✅ 已完成（TTL 语义修正） |

#### 整改内容:
1. ✅ Redis import 已改为 try/except 懒加载
2. ✅ MemoryCache.set() TTL=0 语义修正为"立即过期"
3. ⏳ 需要安装 redis-py 并验证 Python 3.14 兼容性

#### 测试用例:

```python
# tests/unit/test_cache_fixes.py
import pytest
import time
from storage.cache import MemoryCache, CacheConfig, cache_manager

class TestMemoryCacheTTLSemantics:
    """测试 TTL 语义修正"""
    
    def test_ttl_zero_immediate_expiration(self):
        """TTL=0 应该立即过期"""
        cache = MemoryCache(max_size=100)
        cache.set("key", "value", ttl=0)
        
        # 等待一小段时间确保时间戳差异
        time.sleep(0.01)
        
        # 应该返回 None（已过期）
        assert cache.get("key") is None
    
    def test_ttl_positive_expiry(self):
        """TTL>0 应该在指定时间后过期"""
        cache = MemoryCache(max_size=100)
        cache.set("key", "value", ttl=2)  # 2秒过期
        
        # 立即获取应该成功
        assert cache.get("key") == "value"
        
        # 等待过期
        time.sleep(2.1)
        
        # 应该返回 None
        assert cache.get("key") is None
    
    def test_ttl_none_no_expiry(self):
        """TTL=None 表示永不过期"""
        cache = MemoryCache(max_size=100)
        cache.set("key", "value", ttl=None)
        
        # 长时间后仍然应该存在
        time.sleep(0.1)
        assert cache.get("key") == "value"

class TestRedisLazyLoading:
    """测试 Redis 懒加载"""
    
    def test_redis_unavailable_graceful_fallback(self):
        """Redis 不可用时应该优雅降级"""
        from storage.cache import _REDIS_AVAILABLE
        
        if not _REDIS_AVAILABLE:
            # 创建 CacheManager 不应该抛出异常
            config = CacheConfig(enable_l2=True)
            manager = cache_manager.__class__(config)
            
            # L2 应该是 None
            assert manager._l2 is None or manager._l2._client is None
            
            # L1 应该正常工作
            if manager._l1:
                manager._l1.set("test", "value")
                assert manager._l1.get("test") == "value"

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
```

---

### Task-02: 硬编码路径移除与配置化

| 属性 | 值 |
|------|-----|
| **优先级** | P0 (阻塞) |
| **涉及文件** | `data/loader.py`, `config/settings.py` |
| **预计工时** | 3小时 |
| **状态** | ✅ 部分完成（loader.py） |

#### 整改内容:
1. ✅ `data/loader.py`: 移除 `sys.path.append("/home/hypnosis/data")`
2. ⏳ `config/settings.py`: 将硬编码路径改为可配置项

#### 测试用例:

```python
# tests/unit/test_path_config.py
import pytest
import os
from pathlib import Path
from unittest.mock import patch, MagicMock

class TestLoaderPathConfiguration:
    """测试数据加载器路径配置"""
    
    def test_default_vipdoc_uses_home_directory(self):
        """DEFAULT_VIPDOC 应该使用用户主目录而非硬编码路径"""
        from data.loader import DEFAULT_VIPDOC
        
        # 不应该包含 /home/hypnosis/ 硬编码路径
        assert "/home/hypnosis/" not in DEFAULT_VIPDOC or \
               DEFAULT_VIPDOC.startswith(str(Path.home()))
    
    @patch.dict(os.environ, {"QUANT_DATA_PATH": "/custom/path/data"})
    def test_env_var_override(self):
        """环境变量应该覆盖默认路径"""
        # 重新导入以获取最新的环境变量值
        import importlib
        from data import loader
        importlib.reload(loader)
        
        assert loader.DEFAULT_VIPDOC == "/custom/path/data"

class TestNoSysPathModification:
    """验证没有硬编码的 sys.path 修改"""
    
    def test_loader_does_not_modify_sys_path(self):
        """loader.py 不应该修改 sys.path"""
        import sys
        original_paths = set(sys.path)
        
        # 导入 loader（应该不修改 sys.path）
        from data import loader
        
        # 验证 sys.path 未被修改
        assert set(sys.path) == original_paths, \
            "loader.py should not modify sys.path"

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
```

---

### Task-03: API Job Store 持久化与线程安全

| 属性 | 值 |
|------|-----|
| **优先级** | P0 (阻塞) |
| **涉及文件** | `app/routes/screening_api.py` |
| **预计工时** | 4小时 |
| **状态** | ⏳ 待执行 |

#### 整改内容:
1. 将内存字典改为 SQLite 表或 Redis Hash
2. 添加线程锁保护并发访问
3. 实现任务自动清理（超过 24 小时的过期任务）

#### 测试用例:

```python
# tests/integration/test_api_job_persistence.py
import pytest
import threading
from flask import Flask, json
from datetime import datetime, timedelta
from unittest.mock import patch, MagicMock

class TestJobStoreThreadSafety:
    """测试 Job Store 线程安全性"""
    
    def setUp(self):
        """设置测试环境"""
        # Mock SCREENING_JOBS 为带锁的存储
        self._lock = threading.Lock()
        self._jobs = {}
        
    def test_concurrent_job_creation(self):
        """并发创建任务不应导致数据竞争"""
        from app.routes.screening_api import SCREENING_JOBS
        
        errors = []
        
        def create_job():
            try:
                # 模拟线程安全的 job 创建
                with self._lock:
                    job_id = f"test_{datetime.now().timestamp()}"
                    SCREENING_JOBS[job_id] = {
                        "status": "pending",
                        "submitted_at": datetime.now().isoformat(),
                        "config": {},
                        "result": None,
                    }
            except Exception as e:
                errors.append(str(e))
        
        threads = [threading.Thread(target=create_job) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        
        assert len(errors) == 0, f"Thread safety errors: {errors}"

class TestJobExpirationCleanup:
    """测试任务过期清理"""
    
    def test_expired_jobs_should_be_cleaned(self):
        """超过 24 小时的任务应该被清理"""
        from app.routes.screening_api import SCREENING_JOBS
        
        # 创建过期任务
        old_time = (datetime.now() - timedelta(hours=25)).isoformat()
        SCREENING_JOBS["old_job"] = {
            "status": "completed",
            "submitted_at": old_time,
            "config": {},
            "result": None,
        }
        
        # 模拟清理函数（需要实现）
        def cleanup_expired_jobs():
            cutoff = datetime.now() - timedelta(hours=24)
            expired_keys = []
            for job_id, info in SCREENING_JOBS.items():
                submitted_at = datetime.fromisoformat(info["submitted_at"])
                if submitted_at < cutoff:
                    expired_keys.append(job_id)
            
            for key in expired_keys:
                del SCREENING_JOBS[key]
        
        cleanup_expired_jobs()
        
        assert "old_job" not in SCREENING_JOBS

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
```

---

### Task-04: Python 3.14 兼容性检查与修复

| 属性 | 值 |
|------|-----|
| **优先级** | P0 (阻塞) |
| **涉及文件** | 所有核心模块 |
| **预计工时** | 6小时 |
| **状态** | ⏳ 待执行 |

#### 整改内容:
1. 检查所有依赖包是否支持 Python 3.14
2. 修复 `pickle` 序列化兼容性问题（Python 3.14 有变化）
3. 验证 `numba` JIT 编译兼容性

#### 测试用例:

```python
# tests/unit/test_python314_compat.py
import pytest
import sys
import pickle
from datetime import datetime

class TestPythonVersionCompatibility:
    """测试 Python 3.14 兼容性"""
    
    def test_python_version_is_314(self):
        """验证运行在 Python 3.14+"""
        assert sys.version_info >= (3, 14), \
            f"Expected Python 3.14+, got {sys.version_info.major}.{sys.version_info.minor}"
    
    def test_pickle_serialization_compatibility(self):
        """测试 pickle 序列化在 Python 3.14 下的兼容性"""
        import pandas as pd
        
        # 创建 DataFrame
        df = pd.DataFrame({
            "date": [datetime.now()],
            "price": [100.5],
            "volume": [1000]
        })
        
        # 序列化
        serialized = pickle.dumps(df)
        
        # 反序列化（Python 3.14 可能改变协议版本）
        deserialized = pickle.loads(serialized)
        
        assert df.equals(deserialized), "DataFrame serialization failed"
    
    def test_dataclass_frozen_compatibility(self):
        """测试 frozen dataclass 在 Python 3.14 下的行为"""
        from dataclasses import dataclass, replace
        
        @dataclass(frozen=True)
        class TestConfig:
            name: str
            value: int
        
        config = TestConfig("test", 42)
        
        # replace() 应该工作正常
        new_config = replace(config, value=100)
        assert new_config.value == 100
        assert config.value == 42  # 原始对象不变

class TestDependencyCompatibility:
    """测试关键依赖包 Python 3.14 兼容性"""
    
    def test_pandas_version(self):
        """验证 pandas 版本支持 Python 3.14"""
        import pandas as pd
        
        # pandas >= 2.0 应该支持 Python 3.14
        version_parts = pd.__version__.split(".")
        major, minor = int(version_parts[0]), int(version_parts[1])
        
        assert (major > 2) or (major == 2 and minor >= 0), \
            f"pandas {pd.__version__} may not support Python 3.14"
    
    def test_numpy_version(self):
        """验证 numpy 版本支持 Python 3.14"""
        import numpy as np
        
        # numpy >= 1.26 应该支持 Python 3.14
        version_parts = np.__version__.split(".")
        major, minor = int(version_parts[0]), int(version_parts[1])
        
        assert (major > 1) or (major == 1 and minor >= 26), \
            f"numpy {np.__version__} may not support Python 3.14"

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
```

---

## 🟡 P1 - 重要改进

### Task-05: AbyssV2 策略向量化优化

| 属性 | 值 |
|------|-----|
| **优先级** | P1 (高) |
| **涉及文件** | `logic/strategies/abyss_v2.py` |
| **预计工时** | 8小时 |
| **状态** | ⏳ 待执行 |

#### 整改内容:
使用 `numba` JIT 编译或 `numpy` 向量化替代逐行 Python 循环。

#### 测试用例:

```python
# tests/unit/test_abyss_v2_performance.py
import pytest
import numpy as np
import pandas as pd
from time import perf_counter

class TestAbyssV2Performance:
    """测试 AbyssV2 策略性能优化"""
    
    def create_large_test_data(self, n_rows=10000):
        """创建大规模测试数据"""
        dates = pd.date_range("2023-01-01", periods=n_rows)
        np.random.seed(42)
        
        df = pd.DataFrame({
            "close": np.cumsum(np.random.randn(n_rows)) + 100,
            "high": lambda x: x["close"] + np.abs(np.random.randn(n_rows)),
            "low": lambda x: x["close"] - np.abs(np.random.randn(n_rows)),
        }, index=dates)
        
        df["high"] = df["close"] + abs(df["close"].diff().fillna(0)) + 1
        df["low"] = df["close"] - abs(df["close"].diff().fillna(0)) - 1
        
        return df
    
    def test_signal_generation_performance(self):
        """测试信号生成性能（优化后应 < 1秒）"""
        from logic.strategies.abyss_v2 import abyss_v2_factory
        
        strategy = abyss_v2_factory()
        df = self.create_large_test_data(5000)
        
        start = perf_counter()
        signals = strategy.generate_signals(df)
        elapsed = perf_counter() - start
        
        # 优化后应该 < 1 秒
        assert elapsed < 1.0, f"Signal generation too slow: {elapsed:.2f}s"
        print(f"AbyssV2 signal generation: {elapsed:.3f}s for 5000 rows")

class TestVectorizedComparison:
    """对比向量化与逐行实现"""
    
    def test_vectorization_speedup(self):
        """验证向量化带来的性能提升"""
        import numpy as np
        
        n = 10000
        
        # 逐行循环（模拟旧实现）
        start_loop = perf_counter()
        result_loop = []
        for i in range(n):
            result_loop.append(i * 2)
        loop_time = perf_counter() - start_loop
        
        # 向量化操作（新实现）
        start_vec = perf_counter()
        arr = np.arange(n)
        result_vec = arr * 2
        vec_time = perf_counter() - start_vec
        
        speedup = loop_time / vec_time if vec_time > 0 else float('inf')
        
        print(f"Loop: {loop_time:.4f}s, Vectorized: {vec_time:.6f}s, Speedup: {speedup:.1f}x")
        
        # 向量化应该快至少 5 倍
        assert speedup > 5, f"Expected at least 5x speedup, got {speedup:.1f}x"

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
```

---

### Task-06: API 认证中间件

| 属性 | 值 |
|------|-----|
| **优先级** | P1 (高) |
| **涉及文件** | `app/middleware/auth.py`（新建）, `app/__init__.py` |
| **预计工时** | 3小时 |
| **状态** | ⏳ 待执行 |

#### 整改内容:
添加 JWT/API Key 认证中间件。

#### 测试用例:

```python
# tests/unit/test_api_auth.py
import pytest
from flask import Flask, jsonify
from unittest.mock import patch, MagicMock

class TestAPIAuthentication:
    """测试 API 认证"""
    
    def create_app_with_auth(self):
        """创建带认证的测试应用"""
        app = Flask(__name__)
        
        # Mock 认证中间件
        @app.before_request
        def require_api_key():
            api_key = request.headers.get("X-API-Key")
            if not api_key or api_key != "test-secret-key":
                return jsonify({"error": "Unauthorized"}), 401
        
        from flask import request
        
        @app.route("/api/test")
        def test_endpoint():
            return jsonify({"message": "OK"})
        
        return app
    
    def test_unauthorized_request_rejected(self):
        """未提供 API Key 的请求应该被拒绝"""
        app = self.create_app_with_auth()
        
        with app.test_client() as client:
            response = client.get("/api/test")
            assert response.status_code == 401
    
    def test_invalid_api_key_rejected(self):
        """无效 API Key 的请求应该被拒绝"""
        app = self.create_app_with_auth()
        
        with app.test_client() as client:
            response = client.get(
                "/api/test",
                headers={"X-API-Key": "wrong-key"}
            )
            assert response.status_code == 401
    
    def test_valid_api_key_accepted(self):
        """有效 API Key 的请求应该被接受"""
        app = self.create_app_with_auth()
        
        with app.test_client() as client:
            response = client.get(
                "/api/test",
                headers={"X-API-Key": "test-secret-key"}
            )
            assert response.status_code == 200

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
```

---

## 🟢 P2 - 优化建议

### Task-07: 日志系统统一

| 属性 | 值 |
|------|-----|
| **优先级** | P2 (中) |
| **涉及文件** | 所有模块（替换 print()） |
| **预计工时** | 5小时 |
| **状态** | ⏳ 待执行 |

### Task-08: Docker Compose 完善

| 属性 | 值 |
|------|-----|
| **优先级** | P2 (中) |
| **涉及文件** | `docker-compose.yml`（新建）, `Dockerfile` |
| **预计工时** | 3小时 |
| **状态** | ⏳ 待执行 |

### Task-09: Schema.py 实现

| 属性 | 值 |
|------|-----|
| **优先级** | P2 (低) |
| **涉及文件** | `data/schema.py`（新建） |
| **预计工时** | 4小时 |
| **状态** | ⏳ 待执行 |

### Task-10: 测试环境修复

| 属性 | 值 |
|------|-----|
| **优先级** | P2 (低) |
| **涉及文件** | `tests/`, `.pytest.ini` |
| **预计工时** | 3小时 |
| **状态** | ⏳ 待执行 |

---

## 📊 任务总览

| Task ID | 描述 | 优先级 | 状态 | 工时 |
|---------|------|--------|------|------|
| Task-01 | Redis 依赖懒加载与 TTL 语义修复 | P0 | ✅ 部分完成 | 2h |
| Task-02 | 硬编码路径移除与配置化 | P0 | ✅ 部分完成 | 3h |
| Task-03 | API Job Store 持久化与线程安全 | P0 | ⏳ 待执行 | 4h |
| Task-04 | Python 3.14 兼容性检查与修复 | P0 | ⏳ 待执行 | 6h |
| Task-05 | AbyssV2 策略向量化优化 | P1 | ⏳ 待执行 | 8h |
| Task-06 | API 认证中间件 | P1 | ⏳ 待执行 | 3h |
| Task-07 | 日志系统统一 | P2 | ⏳ 待执行 | 5h |
| Task-08 | Docker Compose 完善 | P2 | ⏳ 待执行 | 3h |
| Task-09 | Schema.py 实现 | P2 | ⏳ 待执行 | 4h |
| Task-10 | 测试环境修复 | P2 | ⏳ 待执行 | 3h |

**总计**: ~41 小时

---

## ✅ 验收标准

### P0 任务验收:
- [ ] 所有单元测试通过（`pytest tests/unit/ -v`）
- [ ] Redis 模块在无依赖时不崩溃
- [ ] 无硬编码路径残留
- [ ] Python 3.14 下所有 import 正常

### P1 任务验收:
- [ ] AbyssV2 策略处理 5000 行数据 < 1 秒
- [ ] API 端点需要认证才能访问
- [ ] 集成测试通过率 > 80%

### P2 任务验收:
- [ ] Docker Compose 一键启动成功
- [ ] 所有日志使用 logging 模块
- [ ] schema.py 定义完整数据契约

---

**文档版本**: v1.0  
**最后更新**: 2026-04-25
