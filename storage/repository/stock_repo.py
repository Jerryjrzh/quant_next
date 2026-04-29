from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional

import pandas as pd
from sqlalchemy import select, insert, update, delete, and_, or_, desc, func
from sqlalchemy.orm import Session

from storage.models import Base, Stock, DailyKLine, TradeRecord, BacktestResult, BenchmarkComparison


class StockRepository:
    """股票数据仓储类 - 提供统一的数据库访问接口。
    
    设计原则：
    ----------
    1.  **职责单一**: 仅负责数据持久化，不包含业务逻辑
    2.  **批量优先**: 所有写入操作支持批量处理以提升性能
    3.  **类型安全**: 返回结果使用模型类而非原始字典
    4.  **可测试性**: 通过 Session 注入实现依赖反转，方便 Mock 测试
    """
    
    def __init__(self, session: Session):
        """初始化仓储。
        
        参数：
            session: SQLAlchemy 会话对象，由外部管理生命周期
        """
        self._session = session
    
    # --- Stock 基础信息操作 ---
    
    def get_stock(self, symbol: str) -> Optional[Stock]:
        """根据股票代码获取基础信息。
        
        参数：
            symbol: 股票代码 (如 'sh600519')
        
        返回：
            Stock 对象或 None（不存在时）
        """
        stmt = select(Stock).where(Stock.symbol == symbol)
        return self._session.execute(stmt).scalar_one_or_none()
    
    def get_stocks_by_market(self, market: str, sector: Optional[str] = None) -> List[Stock]:
        """按市场和行业筛选股票列表。
        
        参数：
            market: 市场代码 ('sh', 'sz', 'bj')
            sector: 可选，行业分类名称
        
        返回：
            符合条件的 Stock 对象列表
        """
        stmt = select(Stock).where(Stock.market == market)
        if sector:
            stmt = stmt.where(Stock.sector == sector)
        return list(self._session.execute(stmt).scalars().all())
    
    def upsert_stocks(self, stocks_data: List[Dict[str, Any]]) -> int:
        """批量更新或插入股票基础信息。
        
        参数：
            stocks_data: 包含 stock 字段的字典列表
        
        返回：
            受影响的行数
        """
        if not stocks_data:
            return 0
        
        # 使用 INSERT ... ON CONFLICT 实现 upsert (PostgreSQL/SQLite)
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        
        stmt = pg_insert(Stock).values(stocks_data)
        update_dict = {col: stmt.excluded[col] for col in stocks_data[0].keys() if col not in ["symbol", "id"]}
        upsert_stmt = stmt.on_conflict_do_update(index_elements=["symbol"], set_=update_dict)
        
        result = self._session.execute(upsert_stmt)
        self._session.commit()
        return result.rowcount
    
    # --- Stock 列表查询操作 ---
    
    def list_stocks(self, page: int = 1, per_page: int = 50, market: Optional[str] = None) -> tuple:
        """分页获取股票列表，支持市场过滤。
        
        参数：
            page: 页码 (默认 1)
            per_page: 每页数量 (默认 50)
            market: 市场代码 ('sh', 'sz', 'bj') - None表示全部
        
        返回：
            tuple: (stock_dicts, total_count)
                stock_dicts: 字典列表，包含 symbol, name, market, status, sector 等字段
                total_count: 总股票数量
        """
        # 构建SQL查询条件（适配现有schema）
        where_clause = ""
        if market:
            where_clause = f" WHERE market = '{market}'"
        
        # 获取总数
        count_sql = f"SELECT COUNT(*) FROM stocks{where_clause}"
        total = self._session.query(count_sql).scalar()
        
        # 分页查询（适配现有schema：无market_cap和status字段）
        offset = (page - 1) * per_page
        stock_sql = f"SELECT symbol, name, market, 0 AS market_cap, 'active' AS status, sector FROM stocks{where_clause} ORDER BY symbol LIMIT {per_page} OFFSET {offset}"
        
        result = self._session.query(stock_sql)
        rows = result.all()
        
        # 转换为字典格式（前端友好）
        stock_dicts = []
        for row in rows:
            stock_dict = {
                "symbol": row["symbol"],
                "name": row["name"] or "",
                "market": row["market"],
                "market_cap": row["market_cap"] or 0,
                "status": row["status"] or "active",
                "sector": row["sector"] or ""
            }
            stock_dicts.append(stock_dict)
        
        return (stock_dicts, total)
    
    # --- DailyKLine 行情数据操作 ---
    
    def get_daily_bars(self, symbol: str, start_date: Optional[datetime] = None, end_date: Optional[datetime] = None, use_cache: bool = True) -> List[DailyKLine]:
        """获取股票历史 K 线数据。
        
        参数：
            symbol: 股票代码
            start_date: 开始日期 (可选，默认为最早可用)
            end_date: 结束日期 (可选，默认为最新)
            use_cache: 是否使用缓存 (默认 True)
        
        返回：
            按日期升序排列的 DailyKLine 对象列表
        """
        if use_cache and hasattr(self, "_cache") and symbol in self._cache.get("daily", {}):
            cached = self._cache["daily"].get(symbol)
            if cached and (not start_date or cached["start"] <= start_date) and (not end_date or cached["end"] >= end_date):
                return cached["data"]

        stmt = select(DailyKLine).where(
            and_(
                DailyKLine.symbol == symbol,
                DailyKLine.date >= start_date if start_date else True
            )
        ).order_by(DailyKLine.date)
        if end_date:
            stmt = stmt.where(DailyKLine.date <= end_date)
        results = list(self._session.execute(stmt).scalars().all())

        if use_cache and hasattr(self, "_cache"):
            daily_cache = self._cache.setdefault("daily", {})
            daily_cache[symbol] = {"start": results[0].date if results else None, "end": results[-1].date if results else None, "data": results}

        return results
    
    def get_bars(self, symbol: str, period: str = "daily", start_date: Optional[datetime] = None, end_date: Optional[datetime] = None, limit: int = 500) -> pd.DataFrame:
        """获取 K 线数据并转换为 DataFrame。

        直接使用 pandas read_sql 优化性能，跳过 ORM 对象实例化开销。
        """
        # We only support daily for now
        if period != 'daily':
            # For simplicity, we ignore period and treat as daily.
            # In the future, we could aggregate to weekly/monthly.
            pass

        # Build the query
        query = """
            SELECT d.date, d.open, d.high, d.low, d.close, d.volume, d.amount
            FROM daily_data d
            JOIN stocks s ON d.stock_id = s.id
            WHERE s.symbol = ?
        """
        params = [symbol]
        if start_date:
            query += " AND d.date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND d.date <= ?"
            params.append(end_date)
        query += " ORDER BY d.date"
        if limit:
            query += " LIMIT ?"
            params.append(limit)

        # Use pandas to read the SQL
        df = pd.read_sql(query, self._session.bind, params=params)
        if df.empty:
            return df
        df.set_index("date", inplace=True)
        return df
    def bulk_insert_klines(self, symbol: str, df: pd.DataFrame) -> int:
        """批量插入 K 线数据。
        
        参数：
            symbol: 股票代码
            df: 包含行情数据的 DataFrame，索引应为 datetime 类型
        
        返回：
            成功插入的行数
        """
        if df.empty:
            return 0
        
        # 构建插入数据列表
        data = []
        for idx, row in df.iterrows():
            data.append({
                "symbol": symbol,
                "date": idx if isinstance(idx, datetime) else pd.to_datetime(idx),
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row["volume"]) if "volume" in row else 0.0,
                "amount": float(row["amount"]) if "amount" in row else 0.0,
                "turnover": float(row["turnover"]) if "turnover" in row and not pd.isna(row["turnover"]) else None,
                "adj_factor": float(row["adj_factor"]) if "adj_factor" in row else 1.0,
            })
        
        # 分批插入以避免内存问题 (每批 5000 行)
        # SQLite 兼容性修复：使用单条插入代替批量插入，避免 RETURNING 问题
        batch_size = 5000
        inserted = 0
        for i in range(0, len(data), batch_size):
            batch = data[i : i + batch_size]
            # 对 SQLite 使用逐行插入（避免 insertmanyvalues 的 RETURNING 问题）
            for row_data in batch:
                bar = DailyKLine(**row_data)
                self._session.add(bar)
                inserted += 1
            self._session.commit()
        
        return inserted
    
    def delete_klines_before(self, symbol: str, before_date: datetime) -> int:
        """删除指定日期之前的 K 线数据 (用于滚动清理)。
        
        参数：
            symbol: 股票代码
            before_date: 删除阈值日期
        
        返回：
            被删除的行数
        """
        stmt = delete(DailyKLine).where(and_(DailyKLine.symbol == symbol, DailyKLine.date < before_date))
        result = self._session.execute(stmt)
        self._session.commit()
        return result.rowcount
    
    # --- TradeRecord 交易记录操作 ---
    
    def save_trades(self, trades: List[TradeRecord]) -> int:
        """批量保存交易记录。
        
        参数：
            trades: TradeRecord 对象列表
        
        返回：
            成功插入的行数
        """
        if not trades:
            return 0
        
        self._session.add_all(trades)
        self._session.commit()
        return len(trades)
    
    def get_trades_by_task(self, task_id: str) -> List[TradeRecord]:
        """根据任务 ID 获取所有交易记录。
        
        参数：
            task_id: 回测任务唯一标识符
        
        返回：
            按入场日期升序排列的 TradeRecord 列表
        """
        stmt = select(TradeRecord).where(TradeRecord.task_id == task_id).order_by(TradeRecord.entry_date)
        return list(self._session.execute(stmt).scalars().all())
    
    def get_trades_by_symbol(self, symbol: str, start_date: Optional[datetime] = None, end_date: Optional[datetime] = None) -> List[TradeRecord]:
        """按股票代码查询交易记录。
        
        参数：
            symbol: 股票代码
            start_date: 入场日期下限 (可选)
            end_date: 出场日期上限 (可选)
        
        返回：
            符合条件的 TradeRecord 列表
        """
        stmt = select(TradeRecord).where(TradeRecord.symbol == symbol)
        if start_date:
            stmt = stmt.where(TradeRecord.entry_date >= start_date)
        if end_date:
            stmt = stmt.where(TradeRecord.exit_date <= end_date)
        return list(self._session.execute(stmt).scalars().all())
    
    # --- BacktestResult 回测结果操作 ---
    
    def save_backtest_result(self, result: BacktestResult) -> int:
        """保存回测结果汇总。
        
        参数：
            result: BacktestResult 模型实例
        
        返回：
            插入后的自增 ID
        """
        self._session.add(result)
        self._session.commit()
        return result.id
    
    def get_backtest_result(self, task_id: str) -> Optional[BacktestResult]:
        """根据任务 ID 获取回测结果。
        
        参数：
            task_id: 唯一任务标识符
        
        返回：
            BacktestResult 对象或 None（不存在时）
        """
        stmt = select(BacktestResult).where(BacktestResult.task_id == task_id)
        return self._session.execute(stmt).scalar_one_or_none()
    
    def get_results_by_strategy(self, strategy_name: str, limit: int = 10, offset: int = 0) -> List[BacktestResult]:
        """按策略名称查询回测结果（支持分页）。
        
        参数：
            strategy_name: 策略标识符
            limit: 最大返回数量 (默认 10)
            offset: 跳过行数 (默认 0)
        
        返回：
            BacktestResult 对象列表，按创建时间降序排列
        """
        stmt = select(BacktestResult).where(BacktestResult.strategy_name == strategy_name).order_by(desc(BacktestResult.created_at)).limit(limit).offset(offset)
        return list(self._session.execute(stmt).scalars().all())
    
    def delete_backtest_result(self, task_id: str) -> bool:
        """删除指定任务的回测结果及其关联数据。
        
        参数：
            task_id: 任务 ID
        
        返回：
            True 表示成功删除，False 表示未找到记录
        """
        stmt = select(BacktestResult).where(BacktestResult.task_id == task_id)
        result = self._session.execute(stmt).scalar_one_or_none()
        if not result:
            return False
        delete_stmt = delete(BacktestResult).where(BacktestResult.task_id == task_id)
        self._session.execute(delete_stmt)
        self._session.commit()
        return True
    
    # --- BenchmarkComparison 基准对比操作 ---
    
    def save_benchmark_comparison(self, comparison: BenchmarkComparison) -> int:
        """保存基准对比数据。
        
        参数：
            comparison: BenchmarkComparison 模型实例
        
        返回：
            插入后的自增 ID
        """
        self._session.add(comparison)
        self._session.commit()
        return comparison.id
    
    def get_benchmark_by_result_id(self, backtest_result_id: int) -> Optional[BenchmarkComparison]:
        """根据回测结果 ID 获取基准对比数据。
        
        参数：
            backtest_result_id: BacktestResult 的主键 ID
        
        返回：
            BenchmarkComparison 对象或 None（不存在时）
        """
        stmt = select(BenchmarkComparison).where(BenchmarkComparison.backtest_result_id == backtest_result_id)
        return self._session.execute(stmt).scalar_one_or_none()
    
    def delete_benchmark_by_result_id(self, backtest_result_id: int) -> bool:
        """删除与指定回测结果关联的基准对比数据。
        
        参数：
            backtest_result_id: BacktestResult 的主键 ID
        
        返回：
            True 表示成功删除，False 表示未找到记录
        """
        stmt = select(BenchmarkComparison).where(BenchmarkComparison.backtest_result_id == backtest_result_id)
        comparison = self._session.execute(stmt).scalar_one_or_none()
        if not comparison:
            return False
        delete_stmt = delete(BenchmarkComparison).where(BenchmarkComparison.backtest_result_id == backtest_result_id)
        self._session.execute(delete_stmt)
        self._session.commit()
        return True
    
    # --- 统计与分析操作 ---
    
    def count_stocks(self, market: Optional[str] = None, sector: Optional[str] = None) -> int:
        """统计股票数量。
        
        参数：
            market: 可选，按市场过滤
            sector: 可选，按行业过滤
        
        返回：
            符合条件的股票总数
        """
        stmt = select(Stock).with_only_columns(func.count(Stock.id))
        if market:
            stmt = stmt.where(Stock.market == market)
        if sector:
            stmt = stmt.where(Stock.sector == sector)
        return self._session.execute(stmt).scalar() or 0
    
    def get_recent_klines_count(self, days: int = 365) -> Dict[str, int]:
        """统计最近 N 天内有数据的股票数量。
        
        参数：
            days: 时间范围（天数）
        
        返回：
            Dict[market, count] 按市场分类的计数
        """
        cutoff = datetime.now() - timedelta(days=days)
        stmt = select(DailyKLine.symbol).where(DailyKLine.date >= cutoff).distinct()
        symbols = self._session.execute(stmt).scalars().all()
        return {"total": len(symbols)}
    
    def get_backtest_summary_stats(self) -> Dict[str, Any]:
        """获取回测结果汇总统计。
        
        返回：
            包含总任务数、成功率、平均收益等指标的字典
        """
        total = self._session.query(func.count(BacktestResult.id)).scalar() or 0
        completed = self._session.query(func.count(BacktestResult.id)).filter(BacktestResult.status == "completed").scalar() or 0
        failed = self._session.query(func.count(BacktestResult.id)).filter(BacktestResult.status == "failed").scalar() or 0
        cancelled = self._session.query(func.count(BacktestResult.id)).filter(BacktestResult.status == "cancelled").scalar() or 0
        avg_return = self._session.query(func.avg(BacktestResult.cumulative_return)).scalar() or 0.0
        max_return = self._session.query(func.max(BacktestResult.cumulative_return)).scalar() or 0.0
        min_return = self._session.query(func.min(BacktestResult.cumulative_return)).scalar() or 0.0
        avg_sharpe = self._session.query(func.avg(BacktestResult.sharpe_ratio)).scalar() or 0.0
        
        return {
            "total_tasks": total,
            "completed": completed,
            "failed": failed,
            "cancelled": cancelled,
            "success_rate": completed / max(1, total),
            "avg_cumulative_return": avg_return,
            "max_cumulative_return": max_return,
            "min_cumulative_return": min_return,
            "avg_sharpe_ratio": avg_sharpe,
        }


def stock_repository_factory(session: Session) -> StockRepository:
    """StockRepository 工厂函数。
    
    参数：
        session: SQLAlchemy 会话对象，由外部管理生命周期 (建议使用 sessionmaker 创建)
    
    返回：
        StockRepository 实例
    """
    return StockRepository(session)

