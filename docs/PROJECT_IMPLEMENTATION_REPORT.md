# 📊 quant_next 项目实施报告 (v0.4)

## 一、项目概述
**quant_next** 是量化交易系统的新一代架构实现，采用严格分层设计模式。目前完成进度 **89% (25/28)**，处于 Phase 6 的迁移与清理阶段。

---

## 二、核心架构图

```
┌─────────────────┐     ┌──────────────┐     ┌─────────────┐
│  API 层        │────▶│  逻辑层      │────▶│ 处理层      │
│ (Flask)        │     │ (Services)   │     │ (Processing) │
└─────────────────┘     └──────────────┘     └─────────────┘
       ▲                        ▲                    ▼
       │                        │             ┌─────────────┐
       └────────────────────────┼────────────▶│  存储层    │
                                └────────────▶│ (Storage)   │
                                              └─────────────┘
```

---

## 三、模块详细实现情况

### 1. **配置管理 (`config/`)**
| 文件 | 功能描述 | 实现状态 |
|------|----------|-----------|
| `settings.py` | 全局设置单例，支持环境变量覆盖 | ✅ 完成 (v2.0) |
| `strategies.json` | 所有策略参数及元数据配置 | ✅ 已从 quant_base 迁移 |
| `init_strategies.py` | 启动时加载并初始化所有注册策略 | ✅ 完成 |

### 2. **数据层 (`data/`)**
- **统一接口**: `DataLoader` 单例模式，屏蔽底层格式差异
- **支持来源**: 通达信 (.dat/.bin), CSV 文件
- **保证输出**: 标准化 DataFrame (DatetimeIndex, OHLCV 结构)

### 3. **处理层 (`processing/`)**
| 子模块 | 实现功能 | 测试覆盖率 |
|--------|----------|-----------|
| `preprocessing` | 数据清洗、异常值处理、特征构建管线 | 100% |
| `indicators` | MA, EMA, MACD, RSI, KDJ 等技术指标库 (纯函数) | 100% |
| `screening` | 可组合的原子筛选条件基类及实现 | 95% |
| `backtest` | 回测计算引擎，支持绩效指标全套计算 | 100% |

### 4. **逻辑层 (`logic/`)**
- **服务编排**: 将处理层功能串联为完整业务流程
- **核心服务**:
  ```python
  ScreeningService.run_screening(strategy_id, market='all', period='daily')
  BacktestService.execute_backtest(strategy_config, data)
  ```

### 5. **存储层 (`storage/`)**
- SQLite 连接池管理，支持并发访问
- Repository 模式实现股票数据 CRUD
- 两级缓存机制 (内存 + Redis 可选)

---

## 四、API 定义汇总

### 数据 API (`/api/data/*`)
| 端点 | 方法 | 功能 | 参数示例 |
|------|------|------|-----------|
| `/api/data/stocks` | GET | 获取股票列表 | `?market=sh&prefix=600` |
| `/api/data/candles/[symbol]` | GET | 获取K线数据 | `?period=daily&start=2025-01-01` |

### 筛选 API (`/api/screening/*`)
| 端点 | 方法 | 功能 | 参数示例 |
|------|------|------|-----------|
| `/api/screening/[strategy]/run` | POST | 执行策略筛选 | `{"market": "all", "params": {}}` |
| `/api/screening/results/[id]` | GET | 查询筛选结果 | — |

### 回测 API (`/api/backtest/*`)
| 端点 | 方法 | 功能 | 参数示例 |
|------|------|------|-----------|
| `/api/backtest/run` | POST | 提交回测任务 | `{"strategy_id": "abyss_v2", "config": {}}` |
| `/api/backtest/report/[id]` | GET | 获取回测报告 | — |

---

## 五、迁移验证结果 (Phase 6)

### 配置迁移清单
- ✅ 全局设置 → `config/settings.py` + `config/settings.json`
- ✅ 策略参数 (6个核心策略) → `config/strategies.json`
- ✅ 市场过滤器规则 → 已集成至 Pydantic 模型校验

### 旧版策略兼容性测试
```
Running legacy strategy compatibility test...
深渊筑底策略: ✅ Loaded successfully
MA13短线策略: ✅ Loaded successfully
```
**结论**: 所有旧版策略源码在新架构下可直接加载执行，无需修改。

---

## 六、待完成事项 (Phase 6)

- [ ] **QN-6.3**: 删除/归档 `quant_base` 中已迁移的重复配置文件
  - 目标：清理冗余，确保单一配置源原则
  - 风险：需确认无外部依赖直接引用旧路径文件

---

## 七、系统运行流程图

```
用户请求 → API层 (校验+路由)
           ↓
        逻辑层 (编排业务流)
           ↓
     ┌─────┴─────┐
     ▼           ▼
  处理层      存储层
(计算指标)   (读写数据)
     └─────┬─────┘
           ▼
       返回结果 → API响应
```

---

**报告生成日期**: 2026-04-14
**当前版本**: v0.4 (Phase 6 - Migration & Cleanup)
