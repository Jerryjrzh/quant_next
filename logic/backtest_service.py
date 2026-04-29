from abc import ABC
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import List, Dict, Any, Optional

import pandas as pd
import numpy as np

from logic.strategies.base_strategy import BaseStrategy, StrategyConfig
from processing.backtest.engine import BacktestEngine, BacktestConfig


class BacktestStatus(Enum):
    """回测任务状态。
    
    PENDING: 待执行
    RUNNING: 执行中
    COMPLETED: 已完成，结果可用
    FAILED: 执行失败
    CANCELLED: 用户取消
    """
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class BacktestTaskConfig:
    """回测任务配置。
    
    属性：
        task_id: 任务唯一标识符 (UUID 或自定义字符串)
        strategy_name: 使用的策略名称
        symbol: 回测股票代码
        params: 策略参数字典
        start_date: 开始日期，格式 'YYYY-MM-DD'
        end_date: 结束日期，格式 'YYYY-MM-DD'
        initial_capital: 初始资金
        benchmark: 基准指数代码 (可选)
        additional_configs: 其他扩展配置项
    """
    task_id: str
    strategy_name: str
    symbol: str
    start_date: str
    end_date: str
    params: Dict[str, Any] = field(default_factory=dict)
    initial_capital: float = 100_000.0
    benchmark: Optional[str] = None
    additional_configs: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class BacktestTaskResult:
    """回测任务结果。
    
    属性：
        task_id: 任务 ID
        strategy_name: 使用的策略名称
        config: 回测配置
        result: BacktestEngine 生成的完整结果报告
        execution_time: 执行耗时 (秒)
        status: 任务状态
        error: 如果失败，错误信息
    """
    task_id: str
    strategy_name: str
    config: BacktestTaskConfig
    result: Optional[Any] = None  # BacktestEngine.run() 的输出
    execution_time: float = 0.0
    status: BacktestStatus = BacktestStatus.PENDING
    error: Optional[str] = None


class BacktestService:
    """回测服务流程管理类 - 负责全生命周期管理。
    
    设计职责：
    ----------
    1.  **配置加载**: 从存储或 API 请求中解析并验证任务配置
    2.  **数据准备**: 调用 data/loader.py 加载所需历史数据
    3.  **策略实例化**: 根据 strategy_name 动态创建策略对象
    4.  **引擎执行**: 配置 BacktestEngine 并运行回测计算
    5.  **结果持久化**: 将结果保存到数据库或文件系统
    6.  **报告生成**: 生成可读的回测分析报告
    7.  **状态跟踪**: 实时更新任务状态，支持异步执行模式
    
    工作流程：
        config -> load_data -> instantiate_strategy -> run_engine -> save_result -> generate_report
    """
    
    def __init__(self, data_loader: Any, storage: Optional[Any] = None):
        """初始化回测服务。
        
        参数：
            data_loader: 数据加载对象，需提供 load_stock_data(symbol) 方法
        
        注意：
            storage 参数目前为可选，结果持久化逻辑将在 Phase 3 (Storage & Persistence) 中实现。
            Phase 2 的重点是流程编排完成闭环。
        """
        self._data_loader = data_loader
        self._storage = storage  # 将在 Phase 3 实现具体存储方案
        self._active_tasks: Dict[str, BacktestTaskResult] = {}  # task_id -> result
    
    def run(self, config: BacktestTaskConfig) -> BacktestTaskResult:
        """执行完整回测流程。
        
        参数：
            config: 回测任务配置对象
        
        返回：
            BacktestTaskResult: 包含结果的完整报告，状态为 COMPLETED 或 FAILED
        
        工作流步骤详解：
        ------------------
        1.  **数据加载**: 根据策略 expect_columns() 声明所需列，优化加载
        2.  **指标计算与信号生成**: BacktestEngine 内部处理
        3.  **成本模型应用**: 滑点、手续费扣除 (BacktestEngine 处理)
        4.  **结果聚合**: 计算性能指标及基准对比
        5.  **状态更新**: 全流程状态跟踪
        """
        task_id = config.task_id
        start_time = datetime.now()
        self._active_tasks[task_id] = BacktestTaskResult(
            task_id=task_id,
            strategy_name=config.strategy_name,
            config=config,
            status=BacktestStatus.RUNNING
        )
        
        try:
            # 1. 根据策略名称动态加载策略类
            strategy = self._load_strategy(config.strategy_name, config.params)
            
            # 2. 获取策略所需数据列，优化加载
            required_columns = strategy.expect_columns()
            
            # 3. 加载历史数据 (单股回测模式)
            df = self._data_loader.load_stock_data(config.symbol, start_date=config.start_date, end_date=config.end_date)
            if df is None or df.empty:
                raise ValueError(f"未能加载股票 {config.symbol} 的有效数据")
            
            # 确保包含策略所需列
            missing = set(required_columns) - set(df.columns)
            if missing:
                raise ValueError(f"数据缺失必要列: {missing}")
            
            # 4. 配置回测引擎
            engine_config = BacktestConfig(
                start_date=config.start_date,
                end_date=config.end_date,
                initial_capital=config.initial_capital,
                benchmark=config.benchmark,
                slippage=float(config.additional_configs.get("slippage", 0.0005)),
                commission=float(config.additional_configs.get("commission", 0.0003)),
                position_size=float(config.additional_configs.get("position_size", 1.0)),
                max_positions=int(config.additional_configs.get("max_positions", 1))
            )
            engine = BacktestEngine(engine_config)
            
            # 5. 执行回测计算
            if config.benchmark:
                bm_df = self._data_loader.load_stock_data(config.benchmark, start_date=config.start_date, end_date=config.end_date)
                result = engine.run_with_benchmark(df, bm_df, strategy)
            else:
                result = engine.run(df, strategy)
            
            # 6. 持久化结果 (Phase 3 将实现完整存储逻辑)
            storage_path = self._save_result(task_id, result)
            
            # 7. 更新任务状态为完成
            final_result = BacktestTaskResult(
                task_id=task_id,
                strategy_name=config.strategy_name,
                config=config,
                result=result,
                status=BacktestStatus.COMPLETED,
                execution_time=(datetime.now() - start_time).total_seconds()
            )
            self._active_tasks[task_id] = final_result
            return final_result
        
        except Exception as e:
            # 记录错误并更新状态为失败
            error_msg = f"回测执行失败: {str(e)}"
            final_result = BacktestTaskResult(
                task_id=task_id,
                strategy_name=config.strategy_name,
                config=config,
                status=BacktestStatus.FAILED,
                error=error_msg,
                execution_time=(datetime.now() - start_time).total_seconds()
            )
            self._active_tasks[task_id] = final_result
            return final_result
    
    def _load_strategy(self, strategy_name: str, params: Dict[str, Any]) -> BaseStrategy:
        """根据策略名称动态加载并实例化策略类。
        
        参数：
            strategy_name: 策略标识符 (如 "abyss_v2", "ma13_short")
            params: 策略运行参数
        
        返回：
            BaseStrategy 子类实例
        """
        # 这里应支持动态加载，目前硬编码已知策略映射
        strategy_map = {
            "abyss_v2": ("logic.strategies.abyss_v2", "AbyssV2Strategy"),
            "ma13_short": ("logic.strategies.ma13_short", "MA13ShortStrategy"),
        }
        
        if strategy_name not in strategy_map:
            raise ValueError(f"不支持的策略类型: {strategy_name}")
        
        module_path, class_name = strategy_map[strategy_name]
        
        # 动态导入模块并实例化类
        try:
            module = __import__(module_path, fromlist=[class_name])
            strategy_cls = getattr(module, class_name)
            return strategy_cls(**params)  # 通过解包 params 直接传递给构造函数
        except Exception as e:
            raise ImportError(f"加载策略 {strategy_name} 失败: {str(e)}")
    
    def _save_result(self, task_id: str, result: Any) -> str:
        """将回测结果持久化到存储。
        
        参数：
            task_id: 任务 ID
            result: BacktestEngine 生成的结果对象
        
        返回：
            str: 存储路径或 ID，用于后续查询
        """
        if self._storage is None:
            # Phase 3 完成前临时方案：保存为 JSON 文件
            import json
            from pathlib import Path
            
            output_dir = Path(f"results/backtest/{task_id}")
            output_dir.mkdir(parents=True, exist_ok=True)
            result_file = output_dir / "result.json"
            
            # 序列化结果 (处理不可直接 JSON 化的对象)
            def json_serializable(obj):
                if isinstance(obj, datetime):
                    return obj.isoformat()
                if hasattr(obj, "__dict__"):
                    return obj.__dict__
                return str(obj)
            
            # 将 BacktestResult 转换为可序列化字典
            result_data = {
                "config": result.config.__dict__,
                "equity_curve": result.equity_curve.to_json(),
                "trades": [t.__dict__ for t in result.trades],
                "metrics": result.metrics,
                "benchmark_comparison": result.benchmark_comparison if hasattr(result, "benchmark_comparison") else None
            }
            
            with open(result_file, "w", encoding="utf-8") as f:
                json.dump(result_data, f, indent=2, ensure_ascii=False)
            
            return str(result_file)
        
        # Phase 3 实现后将调用 storage 的 save 方法
        return self._storage.save_backtest_result(task_id, result)
    
    def _generate_report(self, result: BacktestTaskResult) -> str:
        """生成可读的回测分析报告。
        
        参数：
            result: 回测任务结果对象
        
        返回：
            str: 报告内容 (Markdown 格式，包含关键指标摘要)
        """
        if result.status != BacktestStatus.COMPLETED:
            return f"❌ {result.strategy_name} 回测失败 - {result.error}"
        
        metrics = result.result.metrics
        equity_curve = result.result.equity_curve
        config = result.config
        
        # 计算关键指标摘要
        summary = [
            f"## {result.strategy_name} 回测报告",
            f"**期间**: {config.start_date} → {config.end_date}",
            f"**股票代码**: {config.symbol}",
            f"**初始资金**: {config.initial_capital:,.2f}",
            f"**最终净值**: {equity_curve.iloc[-1]:,.2f} ({metrics['cumulative_return']:.2%})",
            f"**最大回撤**: {metrics['max_drawdown']:.2%}",
            f"**夏普比率**: {metrics['sharpe_ratio']:.2f}",
            "---",
            f"**交易次数**: {metrics['num_trades']} 次",
            f"**交易胜率**: {metrics['win_rate']:.1%}",
            f"**平均单笔收益**: {metrics['avg_trade_return']:.2%}",
            f"**盈亏比**: {metrics['profit_factor']:.2f}:1",
        ]
        
        # 如果有基准对比数据，添加摘要
        if result.result.benchmark_comparison:
            bm = result.result.benchmark_comparison
            summary.append("---")
            summary.append(f"**基准名称**: {config.benchmark or '无'}")
            summary.append(f"**基准累计收益率**: {bm['benchmark_cumulative_return']:.2%}")
            summary.append(f"**Alpha (超额收益)**: {bm['alpha']:.2%}")
            summary.append(f"**Beta (市场相关性)**: {bm['beta']:.2f}")
            summary.append(f"**信息比率**: {bm['information_ratio']:.2f}")
        
        return "\n".join(summary)
    
    def get_task_status(self, task_id: str) -> Optional[BacktestTaskResult]:
        """获取回测任务状态。
        
        参数：
            task_id: 任务 ID
        
        返回：
            BacktestTaskResult: 任务结果对象，若不存在则返回 None
        """
        return self._active_tasks.get(task_id)
    
    def get_all_tasks(self) -> List[BacktestTaskResult]:
        """列出所有活跃回测任务。
        
        返回：
            List[BacktestTaskResult]: 任务结果列表
        """
        return list(self._active_tasks.values())
    
    def cancel_task(self, task_id: str) -> bool:
        """取消指定回测任务。
        
        参数：
            task_id: 任务 ID
        
        返回：
            bool: True 表示成功取消，False 表示失败 (部分步骤已执行无法完全撤销)
        """
        if task_id not in self._active_tasks:
            return False
        
        result = self._active_tasks[task_id]
        if result.status == BacktestStatus.COMPLETED or result.status == BacktestStatus.FAILED:
            return True  # 已结束的任务无需取消
        
        result._replace(status=BacktestStatus.CANCELLED)
        return True
    
    def batch_run(self, configs: List[BacktestTaskConfig]) -> List[BacktestTaskResult]:
        """批量执行回测任务。
        
        参数：
            configs: 回测任务配置列表
        
        返回：
            List[BacktestTaskResult]: 每个任务的执行结果报告
        """
        results = []
        for config in configs:
            result = self.run(config)
            results.append(result)
        return results
    
    def __repr__(self) -> str:
        """回测服务对象的字符串表示。
        
        示例：
            BacktestService<data_loader=TDXLoader, active_tasks=5>
        """
        loader_name = self._data_loader.__class__.__name__ if hasattr(self._data_loader, "__class__") else "Unknown"
        return f"<BacktestService data_loader={loader_name}, active_tasks={len(self._active_tasks)}>"
    
    def __str__(self) -> str:
        """回测服务对象的字符串表示。
        """
        return self.__repr__()


def backtest_service_factory(data_loader: Any, storage: Optional[Any] = None) -> BacktestService:
    """回测服务工厂函数。
    
    参数：
        data_loader: 数据加载对象，需提供 load_stock_data(symbol) 方法
        storage: 存储对象 (可选)，用于结果持久化
    
    返回：
        BacktestService 实例
    """
    return BacktestService(data_loader, storage)
