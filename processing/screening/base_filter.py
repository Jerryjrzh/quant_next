from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Dict, Any, Optional, Protocol

import pandas as pd


@dataclass(frozen=True)
class FilterResult:
    """筛选结果数据类。
    
    属性：
        symbol: 股票代码，格式为 'sh600519' 或 'sz000001'
        passed: 是否通过该筛选条件
        score: 通过分数 (0-1)，越高表示越符合条件
        metadata: 包含具体数值、阈值等详细信息
    """
    symbol: str
    passed: bool
    score: float = 1.0
    reason: Optional[str] = None
    timestamp: datetime = field(default_factory=datetime.now)


class BaseFilter(ABC):
    """股票筛选基类 - 所有具体筛选条件必须继承此类。
    
    设计契约：
    ------------------
    1. 状态无关性：filter() 方法应为纯函数，不修改输入数据
    2. 单一职责：每个 Filter 类仅负责一个维度的筛选逻辑
    3. 可组合性：FilterResult 的 score 属性支持加权评分机制
    4. 扩展规范：新增指标需在 __init__.py 中注册
    5. 输入契约：expect_columns() 应声明所需数据列，loader 将据此优化加载
    6. 输出契约：必须返回 FilterResult 或 List[FilterResult] (批量处理时)
    
    使用示例：
    ----------
    class PriceMAFilter(BaseFilter):
        def __init__(self, period: int = 20):
            self.period = period
        
        def expect_columns(self) -> List[str]:
            return ["close"]
        
        def apply(self, df: pd.DataFrame) -> FilterResult:
            last_row = df.iloc[-1]
            ma20 = df["close"].rolling(period=self.period).mean().iloc[-1]
            passed = last_row["close"] > ma20
            return FilterResult(symbol="sh600519, passed=passed, score=0.8 if passed else 0.2)
    """
    
    def __init__(self):
        pass
    
    @abstractmethod
    def expect_columns(self) -> List[str]:
        """声明该筛选条件所需的数据列。
    
        返回：
            List[str]: 必须包含的 DataFrame 列名（如 ["close", "volume", "high"]）
            loader 将根据此列表优化数据加载，仅加载必要列以提升性能。
        """
        return []
    
    @abstractmethod
    def apply(self, df: pd.DataFrame) -> FilterResult:
        """执行筛选逻辑。
    
        参数：
            df: 包含股票历史数据的 DataFrame。行索引应为 datetime，
               必须包含 expect_columns() 返回的所有列。
        
        返回：
            FilterResult: 单只股票的筛选结果。
        
        注意：
            - 不要修改输入 df
            - 计算过程中产生的中间指标应尽量缓存或传递给 next_stock
            - 性能敏感型计算可调用 self._calculate_indicators()
        """
    
    @abstractmethod
    def name(self) -> str:
        """筛选条件名称。
    
        返回：
            str: 用于日志、结果展示和配置文件的唯一标识符（如 "MA20_PriceAbove"）
        """
        pass
    
    @property
    def category(self) -> str:
        """筛选条件类别 (只读属性)。
    
        可选值：trend, momentum, volume, valuation, quality, sentiment, custom
        默认返回 "custom"。
        """
        return "custom"
    
    @abstractmethod
    def description(self) -> str:
        """筛选条件的详细描述。
    
        用于 UI 展示、日志记录和结果分析。
        """
        pass
