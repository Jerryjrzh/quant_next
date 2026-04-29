# 🏗️ quant_next 分层架构完整设计方案

## 一、整体分层模型

```
┌─────────────────────────────────────────────────────────┐
│ App 层 (Flask API)                                      │
│ - REST Endpoints, WebSocket, Middleware, Routes         │
└──────────────┬──────────────────────────────────────────┘
               ▼ 调用
┌─────────────────────────────────────────────────────────┐
│ 逻辑层 (Logic Layer)                                    │
│ - 策略编排, 回测流程, 持仓管理业务, 服务集成            │
└──────────────┬──────────────────────────────────────────┘
               ▼ 调用
┌─────────────────────────────────────────────────────────┐
│ 数据处理层 (Processing)                                 │
│ - 指标计算, 数据清洗, 特征构建, 筛选条件判断             │
└──────────────┬──────────────────────────────────────────┘
               ▼ 调用
┌─────────────────────────────────────────────────────────┐
│ 存储层 (Storage)                                        │
│ - SQLite/DB访问, 缓存管理, 持仓持久化                    │
└──────────────┬──────────────────────────────────────────┘
               ▼ 调用
┌─────────────────────────────────────────────────────────┐
│ 数据层 (Data Layer)                                     │
│ - 通达信文件解析, CSV加载, 数据格式统一                   │
└─────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────┐
│ 配置层 (Config - 横切关注点)                            │
│ - 全局设置, 策略参数, 市场过滤器, 输出设置               │
└─────────────────────────────────────────────────────────┘
```

---

## 二、各层详细设计与 API 契约

### 2.1 数据层 (Data Layer)

**目标**: 提供统一的股票数据访问接口，屏蔽底层存储格式差异。

#### 模块结构:
```
data/
├── loader.py              # 单例加载器，入口类
├── providers/             # 不同来源的数据提供者实现
│   ├── base_provider.py    # Provider 基类 (Interface)
│   ├── tdx_provider.py     # 通达信格式解析 (.dat/.bin)
│   └── csv_provider.py     # CSV 文件加载支持
└── schema.py              # 数据模型定义 (DataFrame 结构规范)
```

#### 核心 API 接口:

**`data/loader.py` - `DataLoader` 类:**
```python
class DataLoader:
    """单例模式：统一数据加载入口"""

    def __init__(self, base_path: str = None):
        """初始化，自动检测并注册可用 Provider"""
        pass

    @classmethod
    def get_instance(cls) -> 'DataLoader':
        """获取单例实例"""
        pass

    def load_stock_data(
        self,
        symbol: str,              # 股票代码 (sz000001格式)
        period: str = 'daily',     # daily|weekly|5min|15min|30min|60min
        start_date: str = None,    # 开始日期 YYYY-MM-DD
        end_date: str = None,      # 结束日期 YYYY-MM-DD
        adjustment: str = 'forward', # forward|backward|none
        columns: List[str] = None  # 需要加载的列 (open,high,low,close,volume,amount)
    ) -> pd.DataFrame:
        """
        核心方法：根据参数自动选择 Provider 并返回统一格式的 DataFrame

        返回 DataFrame 结构保证:
        - Index: DatetimeIndex
        - Columns: open, high, low, close, volume, amount (float64)
        - 无 NaN 值 (由 loader 内部处理或抛出 DataError)
        """
        pass

    def load_stock_list(self, market: str = 'all') -> List[str]:
        """加载股票代码列表 ('sh'|'sz'|'all')"""
        pass

    def get_provider_info(self) -> Dict[str, Any]:
        """返回当前可用 Provider 状态信息"""
        pass
```

**`data/providers/base_provider.py` - `BaseDataProvider` 类:**
```python
class BaseDataProvider:
    """所有数据提供者的基类，定义统一接口契约"""

    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self._validate_provider()

    def _validate_provider(self):
        """校验 Provider 配置是否完整有效"""
        pass

    def can_handle(self, symbol: str, period: str) -> bool:
        """判断该 Provider 是否能处理指定股票和周期的数据"""
        raise NotImplementedError

    def load(self, symbol: str, period: str, **kwargs) -> pd.DataFrame:
        """加载数据，返回统一格式的 DataFrame"""
        raise NotImplementedError

    def get_available_periods(self) -> List[str]:
        """返回支持的数据周期列表"""
        pass
```

---

### 2.2 数据处理层 (Processing Layer)

#### 2.2.1 预处理模块 (Preprocessing)

**目标**: 将原始数据转换为分析就绪的特征数据集，确保下游逻辑无需关心清洗细节。

**模块结构:**
```
processing/preprocessing/
├── cleaner.py          # 数据清洗与质量保证
├── feature_builder.py  # 技术指标计算管线
└── validator.py        # 处理结果校验
```

**核心 API 接口:**

**`processing/preprocessing/cleaner.py` - `DataCleaner` 类:**
```python
class DataCleaner:
    """数据清洗模块：处理缺失值、异常值和格式统一化"""

    def __init__(self, config: Dict[str, Any] = None):
        self.config = config or {
            "fill_method": "ffill",      # ffill|bfill|interpolate|drop
            "handle_outliers": True,     # 是否处理异常值
            "outlier_std": 3             # 异常值判定标准差倍数
        }

    def clean(self, df: pd.DataFrame) -> pd.DataFrame:
        """执行完整清洗流程，返回干净的 DataFrame"""
        pass

    def handle_missing_values(self, df: pd.DataFrame) -> pd.DataFrame:
        """处理缺失值 (NaN 填充或删除)"""
        pass

    def detect_outliers(self, df: pd.DataFrame, column: str = 'close') -> pd.Series:
        """检测异常值，返回布尔掩码"""
        pass

    def remove_duplicates(self, df: pd.DataFrame) -> pd.DataFrame:
        """删除重复行"""
        pass
```

**`processing/preprocessing/feature_builder.py` - `FeatureBuilder` 类:**
```python
class FeatureBuilder:
    """特征构建模块：计算技术指标并附加到 DataFrame"""

    def __init__(self, config: Dict[str, Any] = None):
        self.config = config or {
            "ma_periods": [5, 10, 20, 60, 120],  # 计算 MA 的周期列表
            "include_volume_indicators": True,    # 是否包含成交量指标
            "calculate_volatility": True          # 是否计算波动率特征
        }

    def build_all(self, df: pd.DataFrame) -> pd.DataFrame:
        """执行完整特征构建管线，返回增强后的 DataFrame"""
        pass

    def add_moving_averages(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算并添加 MA 系列指标 (调用 indicators 模块)"""
        pass

    def add_trend_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """添加趋势类指标 (ADX, Aroon 等)"""
        pass

    def add_volatility_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算波动率特征 (ATR, Bollinger Bands 宽度等)"""
        pass
```

---

#### 2.2.2 指标库模块 (Indicators)

**目标**: 提供纯函数式、无状态的技术指标计算，可独立测试且不依赖外部数据。

**模块结构:**
```
processing/indicators/
├── moving_averages.py  # MA, EMA, WMA 等均线类指标
├── oscillators.py      # MACD, RSI, KDJ, CCI 等震荡指标
├── trend.py            # ADX, DMI, Supertrend 等趋势指标
└── volume.py           # OBV, VWAP, 成交量相关指标
```

**核心 API 接口规范 (以 `moving_averages.py` 为例):**
```python
def calculate_ma(series: pd.Series, period: int = 20) -> pd.Series:
    """计算简单移动平均线 (SMA)

    Args:
        series: 输入价格序列 (通常是 close 列)
        period: 计算周期，默认为 20

    Returns:
        包含 MA 值的 pd.Series，长度与输入一致，前(period-1)个值为 NaN
    """
    return series.rolling(window=period).mean()


def calculate_ema(series: pd.Series, period: int = 20) -> pd.Series:
    """计算指数移动平均线 (EMA)"""
    return series.ewm(span=period, adjust=False).mean()


def calculate_ma_crossings(fast_ma: pd.Series, slow_ma: pd.Series) -> Dict[str, pd.Series]:
    """检测金叉/死叉信号

    Returns:
        Dict 包含 'golden_cross' 和 'death_cross' 的布尔掩码
    """
    pass
```

---

#### 2.2.3 筛选模块 (Screening)

**目标**: 提供可组合的原子级筛选条件，支持动态构建复杂筛选逻辑。

**模块结构:**
```
processing/screening/
├── base_filter.py      # 所有筛选条件的基类 (Interface)
├── momentum_filters.py # 动量相关筛选条件
├── volume_filters.py   # 成交量相关筛选条件
└── trend_filters.py    # 趋势状态筛选条件
```

**核心 API 接口:**

**`processing/screening/base_filter.py` - `BaseFilter` 类:**
```python
class BaseFilter:
    """所有筛选条件的基类，确保一致的 API 接口"""

    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self._validate_config()

    def _validate_config(self):
        """校验配置参数是否有效 (必须由子类实现)"""
        raise NotImplementedError("必须实现配置校验")

    def apply(self, df: pd.DataFrame) -> pd.Series:
        """执行筛选逻辑，返回布尔掩码 (True 表示通过)

        Args:
            df: 包含必要指标的 DataFrame (由 FeatureBuilder 构建)

        Returns:
            与输入长度相同的布尔 Series
        """
        raise NotImplementedError("必须实现 apply 方法")

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(config={self.config})"
```

**`processing/screening/momentum_filters.py` - 示例筛选条件:**
```python
class PriceAboveMAFilter(BaseFilter):
    """价格高于指定周期 MA 的股票筛选"""

    def _validate_config(self):
        required = ['ma_period', 'offset']  # offset: 允许的价格偏移百分比
        for field in required:
            if field not in self.config:
                raise ValueError(f"Missing config: {field}")

    def apply(self, df: pd.DataFrame) -> pd.Series:
        ma_col = f'MA{self.config["ma_period"]}'
        offset = self.config['offset'] / 100  # 百分比转小数
        return df['close'] > df[ma_col] * (1 + offset)


class RSIOversoldFilter(BaseFilter):
    """RSI 超卖区筛选"""

    def _validate_config(self):
        required = ['period', 'threshold']  # threshold: 通常为 30 或 25
        for field in required:
            if field not in self.config:
                raise ValueError(f"Missing config: {field}")

    def apply(self, df: pd.DataFrame) -> pd.Series:
        rsi = indicators.oscillators.calculate_rsi(df['close'], self.config['period'])
        return rsi < self.config['threshold']
```

---

#### 2.2.4 回测计算模块 (Backtest)

**目标**: 提供纯粹的绩效指标计算，不包含任何业务逻辑。

**模块结构:**
```
processing/backtest/
├── engine.py           # 计算核心：遍历信号并模拟交易
├── metrics.py          # 绩效指标库 (Sharpe, Drawdown 等)
└── evaluator.py        # 回测结果综合评估
```

**核心 API 接口:**

**`processing/backtest/engine.py` - `BacktestEngine` 类:**
```python
class BacktestEngine:
    """回测计算引擎：执行模拟交易并记录绩效数据"""

    def __init__(self, config: Dict[str, Any] = None):
        self.config = config or {
            "initial_capital": 100000,  # 初始资金
            "position_size": "all-in",   # all-in|fixed|percentage
            "fixed_amount": 10000,       # 固定仓位金额
            "slippage": 0.002,           # 滑点 (0.2%)
            "commission": 0.0003,        # 手续费率 (万三)
            "stop_loss": None,           # 止损百分比，None 表示不设
            "take_profit": None          # 止盈百分比
        }

    def run(self, df: pd.DataFrame, signals: Dict[str, pd.Series]) -> BacktestResult:
        """执行回测计算

        Args:
            df: 包含价格数据的 DataFrame (必须经过 FeatureBuilder 处理)
            signals: 信号字典 {'buy': buy_mask, 'sell': sell_mask}

        Returns:
            BacktestResult 对象，包含所有绩效指标和交易记录
        """
        pass

    def _simulate_trades(self, df: pd.DataFrame, signals: Dict[str, pd.Series]) -> List[Trade]:
        """模拟单次完整回测的交易流程 (内部方法)"""
        pass
```

**`processing/backtest/metrics.py` - 指标计算函数:**
```python
def calculate_sharpe_ratio(returns: pd.Series, risk_free_rate: float = 0.02) -> float:
    """计算年化夏普比率"""
    pass


def calculate_max_drawdown(equity_curve: pd.Series) -> Dict[str, Any]:
    """计算最大回撤及其详细信息 (幅度、持续时间、恢复天数)"""
    pass


def calculate_win_rate(trades: List[Trade]) -> float:
    """计算胜率"""
    pass


def calculate_profit_factor(trades: List[Trade]) -> float:
    """计算盈亏比 (总盈利/总亏损)"""
    pass
```

---

### 2.3 逻辑层 (Logic Layer)

#### 服务编排模块

**目标**: 将处理层的原子功能组合成完整的业务流程，对外提供服务接口。

**模块结构:**
```
logic/
├── screening_service.py   # 筛选全流程服务
├── backtest_service.py    # 回测全流程服务
├── portfolio_logic.py     # 持仓分析逻辑
└── strategies/            # 具体策略实现 (组合 Processing 模块)
    ├── base_strategy.py   # 策略基类
    ├── abyss_v2.py        # 深渊筑底 V2
    └── ma13_short.py      # MA13 短线
```

**核心 API 接口:**

**`logic/screening_service.py` - `ScreeningService` 类:**
```python
class ScreeningService:
    """筛选服务：编排数据加载、预处理、指标计算和条件过滤的完整流程"""

    def __init__(self, config_manager):
        self._config = config_manager  # 注入配置管理器单例
        self._data_loader = DataLoader.get_instance()
        self._feature_builder = FeatureBuilder(self._config.get_global('features'))

    def run_screening(self, strategy_id: str, market: str = 'all', period: str = 'daily') -> ScreeningResult:
        """执行完整筛选流程

        步骤:
        1. 加载股票列表 (Data Layer)
        2. 遍历每只股票，加载数据并预处理 (Processing - Preprocessing)
        3. 计算所需指标 (Processing - Indicators)
        4. 应用策略筛选条件 (Processing - Screening)
        5. 汇总结果并打分
        6. 返回结构化结果
        """
        pass

    def run_batch_screening(self, strategy_ids: List[str], **kwargs) -> Dict[str, ScreeningResult]:
        """批量运行多个策略的筛选流程 (支持多进程并行)"""
        pass
```

**`logic/strategies/base_strategy.py` - `BaseStrategy` 类:**
```python
class BaseStrategy:
    """所有具体策略的基类，定义统一接口契约"""

    def __init__(self, config: Dict[str, Any]):
        self._config = config  # 策略参数配置
        self._validate_config()

    def _validate_config(self):
        """校验策略配置有效性 (必须由子类实现)"""
        raise NotImplementedError("必须实现配置校验")

    @abstractmethod
    def generate_signals(self, df: pd.DataFrame) -> Dict[str, pd.Series]:
        """生成买入/卖出信号掩码

        Args:
            df: 包含必要指标的 DataFrame (由 FeatureBuilder 构建)

        Returns:
            Dict 格式: {'buy': buy_mask, 'sell': sell_mask}
        """
        pass

    @abstractmethod
    def get_strategy_metadata(self) -> Dict[str, Any]:
        """返回策略元数据 (名称, 版本, 风险等级等)"""
        pass

    def evaluate_signal_quality(self, df: pd.DataFrame, signals: Dict[str, pd.Series]) -> pd.Series:
        """对生成的信号进行质量打分 (可由子类重写)"""
        return pd.Series()  # 默认不评分，由具体策略实现
```

---

### 2.4 App 层 (Flask API Layer)

#### 接口定义与路由映射

**目标**: 将逻辑层服务暴露为 REST API 端点，处理 HTTP 请求/响应。

**Blueprint 结构设计:**

| Blueprint | 对应 Logic 服务 | 主要端点示例 |
|-----------|-----------------|---------------|
| `screening_bp` | `ScreeningService` | `/api/screening/[strategy]/run`, `/api/screening/results` |
| `backtest_bp`  | `BacktestService`  | `/api/backtest/run`, `/api/backtest/report/[id]` |
| `portfolio_bp` | `PortfolioLogic`   | `/api/portfolio/analyze`, `/api/portfolio/holdings` |
| `data_bp`      | `DataLoader`       | `/api/data/stocks`, `/api/data/candles/[symbol]` |

**API 响应格式规范:**
```json
{
    "success": true,
    "data": {
        ...
    },
    "error": null,
    "meta": {
        "timestamp": "2026-04-09T15:30:00Z",
        "version": "v2.0.0",
        "processing_time": 0.85
    }
}
```

---

## 三、分层测试用例设计规范

### 层级测试矩阵

| 测试类型 | 覆盖范围 | Mock 对象 | 通过标准 | 运行速度 |
|----------|----------|-----------|-----------|-----------|
| **数据层单元测试** | `data/*.py` 每个函数 | 文件系统, 网络请求 | 返回值结构正确，处理边界情况 | 秒级 |
| **预处理单元测试** | `processing/preprocessing/*` | 无外部依赖 (纯 DataFrame) | 计算结果与预期一致 | 毫秒级 |
| **指标计算单元测试** | `processing/indicators/*` 每个函数 | 无外部依赖 | 指标数值准确，边缘情况正确 | 毫秒级 |
| **筛选条件单元测试** | `processing/screening/*` 每个 Filter | Mock DataFrame | 布尔掩码逻辑正确 | 毫秒级 |
| **回测引擎单元测试** | `processing/backtest/engine.py` | Mock 信号数据 | 计算结果可验证，无副作用 | 秒级 |
| **策略集成测试** | `logic/strategies/*` + 处理层全流程 | 使用真实历史小样本数据 | 信号生成时间点正确 | 分钟级 |
| **服务层集成测试** | `ScreeningService`, `BacktestService` 全流程 | Mock Data Layer, Storage Layer | 完整业务流通过，结果符合预期 | 分钟级 |
| **存储层单元测试** | `storage/*.py` CRUD 操作 | SQLite in-memory DB | 数据读写一致，无副作用 | 秒级 |
| **API 端到端测试** | 所有 Blueprint 路由 | 使用 TestDB + Mock 外部服务 | HTTP 响应格式正确，业务逻辑通过 | 分钟级 |

### 测试用例示例 (以 `MA13GoldenCrossFilter` 为例)
```python
# tests/unit/test_processing/test_screening.py
import pytest
import pandas as pd
from processing.screening.momentum_filters import MA13GoldenCrossFilter


@pytest.fixture
def sample_data():
    """构建测试用 MA 数据，包含金叉、死叉及各种边界情况"""
    dates = pd.date_range('2026-01-01', periods=50)
    df = pd.DataFrame(index=dates, columns=['close'])
    # 构建模拟价格曲线：先跌后涨形成金叉
    prices = [100 - i for i in range(20)] + [80 + i*2 for i in range(30)]
    df['close'] = prices
    return df


def test_ma13_golden_cross_detection():
    """验证金叉检测逻辑正确性"""
    filter = MA13GoldenCrossFilter({'ma_period': 13, 'offset': 0})
    result = filter.apply(sample_data)
    # 金叉应在价格突破 MA13 的那一刻产生 (约第 25-30 行)
    assert result.sum() == 1  # 应检测到一个金叉点
    assert result.iloc[-1] == False  # 最新一行不应是金叉


def test_ma13_golden_cross_with_offset():
    """验证带偏移量的金叉检测"""
    filter = MA13GoldenCrossFilter({'ma_period': 13, 'offset': 2})
    # 要求突破 MA13 的 2%
    result = filter.apply(sample_data)
    # ... 验证逻辑 ...


@pytest.mark.parametrize("config", [
    {},  # 缺少所有参数
    {'ma_period': None},  # 参数为 None
    {'offset': -5},  # 非法负值偏移
])
def test_ma13_golden_cross_invalid_config(config):
    """验证配置校验功能"""
    with pytest.raises(ValueError):
        MA13GoldenCrossFilter(config)
```

---

## 四、分层验证清单 (Layered Validation Checklist)

### 🟢 数据层验证
- [ ] `DataLoader` 能正确识别并加载通达信格式文件
- [ ] 不同周期数据加载后 DataFrame 结构一致
- [ ] 复权处理结果在前后复权模式下数值正确
- [ ] 空值填充策略按配置执行，无意外 NaN 流向处理层

### 🟢 数据处理层验证
- [ ] 所有技术指标计算函数通过单元测试 (覆盖率 ≥ 95%)
- [ ] 特征构建管线输出 DataFrame 列名符合预期规范
- [ ] 每个筛选条件在边界情况（数据不足、全空值等）下行为可预测
- [ ] 回测引擎计算结果与手动验算一致

### 🟢 逻辑层验证
- [ ] `ScreeningService` 能正确编排完整流程并返回结构化结果
- [ ] 所有注册策略能通过信号生成测试
- [ ] Backtest 计算的绩效指标 (Sharpe, MDD 等) 数值准确
- [ ] 多进程筛选时无资源竞争问题

### 🟢 App 层验证
- [ ] 所有 API 端点符合契约规范，返回统一格式响应
- [ ] 输入参数校验完整，错误处理不暴露内部细节
- [ ] 并发请求下系统行为正常 (使用压力测试工具)
- [ ] 前端调用全路径通畅

---

## 五、分层架构设计原则总结

```markdown
1. 依赖单向流动: App → Logic → Processing → Data → Storage
2. 层间通信通过接口契约，禁止直接访问内部实现
3. 每个模块单一职责，可独立测试且无副作用导入
4. 配置驱动所有行为，代码中不含硬编码参数
5. 测试覆盖率分层要求: 处理层(100%) > 数据层(95%) > 逻辑层(85%) > App 层(70%)
6. 新功能扩展只需在对应层增加模块，无需修改其他层代码
```

---

## 六、立即执行建议 (MVP 路径)

### 第一阶段：基础搭建 (Week 1-2)
```markdown
□ 创建完整目录结构
□ 实现 config/settings.py 配置加载机制
□ 实现 data/loader.py 统一接口及基类
□ 完成 app/__init__.py 应用工厂模式
□ 编写 DESIGN_CONSTRAINTS.md 并团队同步
```

### 第二阶段：核心处理层 (Week 3-4)
```markdown
□ indicators/*.py 全部实现并单元测试覆盖
□ preprocessing/*.py 数据清洗管线
□ screening/base_filter.py 及前 5 个核心筛选条件
```
