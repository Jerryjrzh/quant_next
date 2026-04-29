"""
Python 3.14 兼容性测试套件

验证所有核心模块在 Python 3.14 下的兼容性。
"""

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

class TestCoreModulesImport:
    """测试核心模块在 Python 3.14 下的导入"""
    
    def test_cache_module_import(self):
        """测试 cache.py 模块导入"""
        from storage.cache import (
            CacheManager, MemoryCache, RedisCache, 
            CacheConfig, cache_manager, _REDIS_AVAILABLE
        )
        
        # 验证基本功能
        config = CacheConfig(enable_l1=True, enable_l2=False)
        manager = CacheManager(config)
        
        assert manager._l1 is not None
        assert manager._l2 is None or manager._l2._client is None
    
    def test_loader_module_import(self):
        """测试 loader.py 模块导入"""
        from data.loader import (
            DataLoader, DEFAULT_VIPDOC, get_daily_data, 
            get_5min_data, get_multi_timeframe_data, loader
        )
        
        # 验证单例实例存在
        assert loader is not None
        assert isinstance(loader, DataLoader)
    
    def test_job_store_module_import(self):
        """测试 job_store.py 模块导入"""
        from app.routes.job_store import JobStore, job_store
        
        # 验证单例实例存在
        assert job_store is not None
        assert isinstance(job_store, JobStore)

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
