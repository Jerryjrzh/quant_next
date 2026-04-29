让我先看看当前 quant_next 的实际状态。

现在实际运行一下测试，看看真实状态：

现在情况很清楚了。以下是真实状态总结：

---

## quant_next 当前状态分析

### 核心问题：`redis` 包未安装

测试完全无法运行，根本原因是 `storage/cache.py` 在顶层无条件 `import redis`，但 `.venv` 里根本没有安装 `redis` 包。

```
ModuleNotFoundError: No module named 'redis'
```

这导致整个模块无法导入，测试 0 条通过，全部 collection error。

---

### 存在的问题清单

1. **依赖缺失（阻塞性）** — `redis` 未在 venv 中安装，且没有 `requirements.txt` 或 `pyproject.toml` 记录该依赖。

2. **硬依赖设计问题** — `cache.py` 顶层直接 `from redis import Redis, ConnectionPool`，即使 `enable_l2=False` 也会因 import 失败而崩溃。Redis 是可选依赖，应做懒加载或 try/except 保护。

3. **测试中 `test_redis_serialization` 调用方式错误** — 测试里调用的是 `cm._l2.set("stock", "AAPL", df)`，但 `RedisCache.set` 签名是 `set(key, value, ttl)`，这里把 `"AAPL"` 当成了 `value`，`df` 当成了 `ttl`，逻辑上是错的（虽然 mock 下不会报错，但断言 `b"dataframe" in args[1]` 会失败）。

4. **`ttl=0` 行为** — `MemoryCache.set` 中 `ttl > 0` 的判断使得 `ttl=0` 时 expiry 为 None（永不过期），但测试 `test_ttl_expiration` 期望 `ttl=0` 立即过期。逻辑与测试预期不符。

---

### 建议（按优先级）

**立即修复：**

```bash
# 1. 安装 redis
.venv/bin/pip install redis
```

**代码层面修复：**

把 `cache.py` 的 redis import 改为懒加载，避免没有 redis 时整个模块崩溃：

```python
# 顶层改为
try:
    from redis import Redis, ConnectionPool
    from redis.exceptions import RedisError
    _REDIS_AVAILABLE = True
except ImportError:
    _REDIS_AVAILABLE = False
```

`RedisCache.__init__` 里加判断：
```python
if not _REDIS_AVAILABLE:
    self._client = None
    return
```

**修复 `ttl=0` 语义**，让它真正立即过期：
```python
# 当前
expiry = time.time() + ttl if (ttl is not None and ttl > 0) else None
# 改为
expiry = time.time() + ttl if ttl is not None else None
```

**修复测试中的调用错误**（`test_redis_serialization`）：
```python
# 错误
cm._l2.set("stock", "AAPL", df)
# 正确（直接调用 RedisCache.set，key/value/ttl）
cm._l2.set("quant:stock:AAPL", df)
```

---

### 整体进度

PROGRESS.md 显示 QN-3.3 状态是 `⏳`（未完成），这是准确的。`cache.py` 代码框架已写好，但因为上述问题，目前处于**不可运行状态**。

要我现在把这几个问题一并修掉吗？
