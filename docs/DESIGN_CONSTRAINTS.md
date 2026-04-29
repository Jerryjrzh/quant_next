# 🏗️ quant_next 设计约束规范 (Design Constraints)

## 1. 分层依赖原则 (Layer Dependency Rules)

```
┌─────────────────┐
│   App 层       │  → 可调用所有下层
└────────┬────────┘
         ▼
┌─────────────────┐
│    逻辑层      │  → 可调用处理层、存储层、配置层
└────────┬────────┘
         ▼
┌─────────────────┐
│   数据处理层   │  → 仅依赖数据层，禁止反向依赖
└────────┬────────┘
         ▼
┌─────────────────┐
│    数据层      │  → 最底层，不依赖任何上层模块
└─────────────────┘
```

### ❌ 禁止行为:
- **循环导入**: A → B → A 是绝对禁止的
- **跨层访问**: App 层直接调用 Data Layer (必须经过 Logic/Processing)
- **逻辑下沉**: 数据处理层包含业务决策逻辑
- **配置硬编码**: 任何模块不得硬编码策略参数

---

## 2. 接口契约规范 (Interface Contracts)

### 2.1 函数签名要求
```python
def function_name(param: Type = default) -> ReturnType:
    """
    功能描述 (必须包含):
    - 输入参数含义及约束
    - 返回值结构说明
    - 可能抛出的异常
    - 时间/空间复杂度 (可选)
    """
```

### 2.2 API 返回格式统一
```json
{
  "success": true,
  "data": { ... },
  "error": null,
  "meta": { "timestamp": "...", "version": "..." }
}
```

---

## 3. 模块独立性要求 (Module Independence)

### 每个模块必须满足:
- ✅ **可单独导入**: `import module` 不会触发不相关的副作用
- ✅ **可单元测试**: 提供 Mock 数据即可完成全功能测试
- ✅ **配置驱动**: 所有参数通过 config 层注入，无硬编码
- ✅ **单一职责**: 一个文件只负责一个层级的功能

---

## 4. 命名规范 (Naming Conventions)

| 类型 | 模式 | 示例 |
|------|------|-------|
| 类名 | PascalCase | `ScreeningEngine`, `DataProvider` |
| 函数/变量 | snake_case | `calculate_ma()`, `stock_data` |
| 常量 | UPPER_SNAKE | `MAX_CONCURRENT_STRATEGIES` |
| 文件名 | 模块功能描述 | `moving_averages.py`, `abyss_v2.py` |

---

## 5. 错误处理规范 (Error Handling)

```python
# 定义分层异常体系
class QuantBaseError(Exception): pass  # 基类
class DataError(QuantBaseError): pass    # 数据层异常
class ProcessingError(QuantBaseError): pass # 处理层异常
class StrategyError(QuantBaseError): pass   # 策略逻辑异常

# App 层统一捕获并转换为标准API响应
```

---

## 6. 配置管理原则 (Configuration)

- **所有可调参数必须在 `config/` 中定义**
- 禁止在代码中硬编码任何数值阈值、周期、权重
- 支持运行时热更新，无需重启服务
- 提供默认配置 + 用户覆盖机制

---

## 7. 测试要求 (Testing Requirements)

| 层级 | 最低覆盖率 | 测试类型 | Mock范围 |
|------|-----------|----------|---------|
| 数据层 | 95% | 单元测试 | 文件系统, 网络请求 |
| 处理层 | 100% | 参数化单元测试 | 无外部依赖 |
| 逻辑层 | 85% | 集成测试 + Mock数据层 | Data Layer |
| App 层 | 70% | API端到端测试 | 全链路 (使用TestDB) |

---

## 8. 文档要求 (Documentation)

- 每个模块必须包含 `__doc__` 字符串描述功能
- 新策略必须编写对应的 `.md` 使用指南
- API变更必须记录在 `CHANGELOG.md`
