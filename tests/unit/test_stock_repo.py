import pytest
from datetime import datetime, timedelta
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from storage.models import Base, Stock, DailyKLine, TradeRecord, BacktestResult, BenchmarkComparison
from storage.repository.stock_repo import StockRepository, stock_repository_factory
import pandas as pd

# SQLite RETURNING 兼容性问题修复（SQLAlchemy 2.0 + Python 3.14）
# 禁用 RETURNING 以避免 NOT NULL constraint 错误
SQLITE_ECHO = False


@pytest.fixture(scope="function")
def db_session():
    """Create in-memory SQLite database for testing.
    
    使用 function scope 确保每个测试都有独立的数据库会话，
    避免 UNIQUE constraint 冲突。
    
    注意：禁用 echo 以避免 RETURNING 语句在 SQLite 中的兼容性问题。
    """
    # 禁用 echo 以减少输出并避免 RETURNING 问题
    engine = create_engine("sqlite:///:memory:", echo=SQLITE_ECHO)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    # 清理所有数据并关闭会话
    try:
        session.rollback()
    except Exception:
        pass
    session.close()


@pytest.fixture
def repo(db_session):
    """StockRepository instance with test session."""
    return StockRepository(db_session)


@pytest.fixture
def sample_stock(repo, db_session):
    """Insert a sample stock for testing."""
    stock = Stock(symbol="sh600519", name="贵州茅台", market="sh", sector="食品饮料")
    db_session.add(stock)
    db_session.commit()
    return stock


@pytest.fixture
def sample_klines(repo, db_session):
    """Insert sample K-line data."""
    data = [
        {"symbol": "sh600519", "date": datetime(2024, 1, 1), "open": 1700.0, "high": 1720.0, "low": 1680.0, "close": 1710.0, "volume": 50000.0},
        {"symbol": "sh600519", "date": datetime(2024, 1, 2), "open": 1710.0, "high": 1730.0, "low": 1700.0, "close": 1725.0, "volume": 60000.0},
        {"symbol": "sh600519", "date": datetime(2024, 1, 3), "open": 1725.0, "high": 1740.0, "low": 1715.0, "close": 1735.0, "volume": 55000.0},
    ]
    df = pd.DataFrame(data).set_index("date")
    repo.bulk_insert_klines("sh600519", df)
    return data


class TestStockRepository:
    """Unit tests for StockRepository class."""

    def test_get_stock_exists(self, repo, sample_stock):
        """Test getting an existing stock by symbol."""
        stock = repo.get_stock("sh600519")
        assert stock is not None
        assert stock.symbol == "sh600519"
        assert stock.name == "贵州茅台"

    def test_get_stock_not_exists(self, repo):
        """Test getting a non-existent stock returns None."""
        stock = repo.get_stock("nonexistent")
        assert stock is None

    def test_get_stocks_by_market(self, repo, sample_stock):
        """Test filtering stocks by market."""
        sh_stocks = repo.get_stocks_by_market("sh")
        assert len(sh_stocks) == 1
        assert sh_stocks[0].symbol == "sh600519"

    def test_get_stocks_by_market_and_sector(self, repo, sample_stock):
        """Test filtering stocks by market and sector."""
        stocks = repo.get_stocks_by_market("sh", sector="食品饮料")
        assert len(stocks) == 1
        assert stocks[0].symbol == "sh600519"

    def test_upsert_stocks(self, repo):
        """Test bulk upsert of stock data."""
        stocks_data = [
            {"symbol": "sz000001", "name": "平安银行", "market": "sz", "sector": "银行"},
            {"symbol": "sh600519", "name": "贵州茅台(更新)", "market": "sh", "sector": "食品饮料"},
        ]
        rows = repo.upsert_stocks(stocks_data)
        assert rows == 2

        # Verify insert
        pingan = repo.get_stock("sz000001")
        assert pingan is not None
        assert pingan.name == "平安银行"

        # Verify update
        maotai = repo.get_stock("sh600519")
        assert maotai.name == "贵州茅台(更新)"

    def test_get_klines(self, repo, sample_klines):
        """Test retrieving K-line data by date range."""
        start = datetime(2024, 1, 1)
        end = datetime(2024, 1, 3)
        klines = repo.get_klines("sh600519", start, end)
        assert len(klines) == 3
        assert klines[0].date == start
        assert klines[-1].date == end

    def test_get_klines_as_df(self, repo, sample_klines):
        """Test retrieving K-line data as DataFrame."""
        start = datetime(2024, 1, 1)
        end = datetime(2024, 1, 3)
        df = repo.get_klines_as_df("sh600519", start, end)
        assert len(df) == 3
        assert "open" in df.columns
        assert "close" in df.columns

    def test_bulk_insert_klines(self, repo):
        """Test bulk insertion of K-line data."""
        data = {
            "date": pd.to_datetime(["2024-01-04", "2024-01-05"]),
            "open": [1735.0, 1740.0],
            "high": [1750.0, 1760.0],
            "low": [1730.0, 1735.0],
            "close": [1745.0, 1755.0],
            "volume": [60000.0, 65000.0],
        }
        df = pd.DataFrame(data).set_index("date")
        inserted = repo.bulk_insert_klines("sh600519", df)
        assert inserted == 2

    def test_delete_klines_before(self, repo, sample_klines):
        """Test deleting K-line data before a certain date."""
        cutoff = datetime(2024, 1, 3)
        deleted = repo.delete_klines_before("sh600519", cutoff)
        assert deleted == 2

        remaining = repo.get_klines("sh600519", datetime(2024, 1, 1))
        assert len(remaining) == 1
        assert remaining[0].date == datetime(2024, 1, 3)

    def test_save_trades(self, repo):
        """Test saving trade records."""
        trades = [
            TradeRecord(task_id="test-1", strategy_name="MA13", symbol="sh600519", entry_date=datetime(2024, 1, 1), exit_date=datetime(2024, 1, 5), entry_price=1700.0, exit_price=1800.0, quantity=100, pnl=10000.0, return_pct=5.88),
            TradeRecord(task_id="test-1", strategy_name="MA13", symbol="sz000001", entry_date=datetime(2024, 1, 2), exit_date=datetime(2024, 1, 6), entry_price=15.0, exit_price=16.5, quantity=1000, pnl=1500.0, return_pct=10.0),
        ]
        saved = repo.save_trades(trades)
        assert saved == 2

    def test_get_trades_by_task(self, repo):
        """Test retrieving trades by task ID."""
        # Setup: insert trades via direct session to verify retrieval
        session = repo._session
        trades = [
            TradeRecord(task_id="test-1", strategy_name="MA13", symbol="sh600519", entry_date=datetime(2024, 1, 1), exit_price=1800.0, entry_price=1700.0, quantity=100, pnl=10000.0, return_pct=5.88),
            TradeRecord(task_id="test-1", strategy_name="MA13", symbol="sz000001", entry_date=datetime(2024, 1, 2), exit_price=16.5, entry_price=15.0, quantity=1000, pnl=1500.0, return_pct=10.0),
            TradeRecord(task_id="test-2", strategy_name="MA13", symbol="sh600519", entry_date=datetime(2024, 1, 3), exit_price=1750.0, entry_price=1700.0, quantity=100, pnl=5000.0, return_pct=2.94),
        ]
        session.add_all(trades)
        session.commit()

        task1_trades = repo.get_trades_by_task("test-1")
        assert len(task1_trades) == 2
        assert task1_trades[0].symbol == "sh600519"
        assert task1_trades[1].symbol == "sz000001"

    def test_get_trades_by_symbol(self, repo):
        """Test retrieving trades by symbol with date filtering."""
        session = repo._session
        trades = [
            TradeRecord(task_id="test-1", strategy_name="MA13", symbol="sh600519", entry_date=datetime(2024, 1, 1), exit_price=1800.0, entry_price=1700.0, quantity=100, pnl=10000.0, return_pct=5.88),
            TradeRecord(task_id="test-2", strategy_name="MA13", symbol="sh600519", entry_date=datetime(2024, 1, 10), exit_price=1750.0, entry_price=1700.0, quantity=100, pnl=5000.0, return_pct=2.94),
            TradeRecord(task_id="test-3", strategy_name="MA13", symbol="sz000001", entry_date=datetime(2024, 1, 5), exit_price=16.5, entry_price=15.0, quantity=1000, pnl=1500.0, return_pct=10.0),
        ]
        session.add_all(trades)
        session.commit()

        # All trades for symbol
        symbol_trades = repo.get_trades_by_symbol("sh600519")
        assert len(symbol_trades) == 2

        # With date filtering
        filtered_trades = repo.get_trades_by_symbol("sh600519", start_date=datetime(2024, 1, 5))
        assert len(filtered_trades) == 1
        assert filtered_trades[0].entry_date == datetime(2024, 1, 10)

    def test_save_backtest_result(self, repo):
        """Test saving a backtest result."""
        result = BacktestResult(
            task_id="test-task-1",
            strategy_name="MA13_Short",
            symbol=None,
            start_date=datetime(2024, 1, 1),
            end_date=datetime(2024, 6, 1),
            initial_capital=100000.0,
            final_equity=125000.0,
            cumulative_return=0.25,
            annualized_return=0.35,
            max_drawdown=0.12,
            sharpe_ratio=1.8,
            volatility=0.15,
            win_rate=0.65,
            num_trades=45,
            avg_trade_return=0.03,
            profit_factor=1.8,
            total_days=152,
            equity_curve_json="[]",
        )
        result_id = repo.save_backtest_result(result)
        assert result_id == 1

    def test_get_backtest_result(self, repo):
        """Test retrieving a backtest result by task ID."""
        # Setup: insert via direct session
        session = repo._session
        result = BacktestResult(
            task_id="test-task-2",
            strategy_name="MA13_Short",
            symbol=None,
            start_date=datetime(2024, 1, 1),
            end_date=datetime(2024, 6, 1),
            initial_capital=100000.0,
            final_equity=95000.0,
            cumulative_return=-0.05,
            annualized_return=-0.08,
            max_drawdown=0.20,
            sharpe_ratio=0.4,
            volatility=0.18,
            win_rate=0.45,
            num_trades=38,
            avg_trade_return=-0.01,
            profit_factor=0.9,
            total_days=152,
            equity_curve_json="[]",
        )
        session.add(result)
        session.commit()

        retrieved = repo.get_backtest_result("test-task-2")
        assert retrieved is not None
        assert retrieved.strategy_name == "MA13_Short"
        assert retrieved.cumulative_return == -0.05

    def test_get_results_by_strategy(self, repo):
        """Test retrieving backtest results by strategy name with pagination."""
        session = repo._session
        for i in range(15):
            result = BacktestResult(
                task_id=f"task-{i}",
                strategy_name="MA13_Short" if i < 10 else "AbyssV2",
                symbol=None,
                start_date=datetime(2024, 1, 1),
                end_date=datetime(2024, 6, 1),
                initial_capital=100000.0,
                final_equity=100000.0 + i * 1000,
                cumulative_return=i / 100,
                annualized_return=i / 80,
                max_drawdown=0.2 - i / 500,
                sharpe_ratio=0.5 + i / 20,
                volatility=0.15,
                win_rate=0.5 + i / 200,
                num_trades=30 + i,
                avg_trade_return=0.01 + i / 1000,
                profit_factor=1.0 + i / 50,
                total_days=152,
                equity_curve_json="[]",
            )
            session.add(result)
        session.commit()

        # Get first page (limit=10)
        results = repo.get_results_by_strategy("MA13_Short", limit=10)
        assert len(results) == 10
        assert results[0].cumulative_return > results[-1].cumulative_return  # Desc order by created_at

        # Get second page (offset=5, limit=10)
        results = repo.get_results_by_strategy("MA13_Short", limit=10, offset=5)
        assert len(results) == 5

    def test_delete_backtest_result(self, repo):
        """Test deleting a backtest result and its associated trades."""
        session = repo._session
        result = BacktestResult(
            task_id="test-del",
            strategy_name="MA13_Short",
            symbol=None,
            start_date=datetime(2024, 1, 1),
            end_date=datetime(2024, 6, 1),
            initial_capital=100000.0,
            final_equity=125000.0,
            cumulative_return=0.25,
            annualized_return=0.35,
            max_drawdown=0.12,
            sharpe_ratio=1.8,
            volatility=0.15,
            win_rate=0.65,
            num_trades=45,
            avg_trade_return=0.03,
            profit_factor=1.8,
            total_days=152,
            equity_curve_json="[]",
        )
        session.add(result)
        session.commit()

        # Add associated trades
        trades = [
            TradeRecord(task_id="test-del", strategy_name="MA13_Short", symbol="sh600519", entry_date=datetime(2024, 1, 1), exit_price=1800.0, entry_price=1700.0, quantity=100, pnl=10000.0, return_pct=5.88),
            TradeRecord(task_id="test-del", strategy_name="MA13_Short", symbol="sz000001", entry_date=datetime(2024, 1, 2), exit_price=16.5, entry_price=15.0, quantity=1000, pnl=1500.0, return_pct=10.0),
        ]
        session.add_all(trades)
        session.commit()

        # Delete and verify cascade delete
        deleted = repo.delete_backtest_result("test-del")
        assert deleted is True

        # Verify result is gone
        retrieved = repo.get_backtest_result("test-del")
        assert retrieved is None

        # Verify trades are also gone (cascade delete)
        trades_count = session.query(TradeRecord).filter(TradeRecord.task_id == "test-del").count()
        assert trades_count == 0

    def test_save_benchmark_comparison(self, repo):
        """Test saving a benchmark comparison."""
        result = BacktestResult(
            task_id="bench-1",
            strategy_name="MA13_Short",
            symbol=None,
            start_date=datetime(2024, 1, 1),
            end_date=datetime(2024, 6, 1),
            initial_capital=100000.0,
            final_equity=125000.0,
            cumulative_return=0.25,
            annualized_return=0.35,
            max_drawdown=0.12,
            sharpe_ratio=1.8,
            volatility=0.15,
            win_rate=0.65,
            num_trades=45,
            avg_trade_return=0.03,
            profit_factor=1.8,
            total_days=152,
            equity_curve_json="[]",
        )
        repo._session.add(result)
        repo._session.commit()

        comparison = BenchmarkComparison(
            backtest_result_id=result.id,
            benchmark_symbol="sh000300",
            benchmark_cumulative_return=0.15,
            alpha=0.10,
            beta=0.85,
            tracking_error=0.04,
            information_ratio=2.5,
            relative_drawdown=-0.03,
        )
        comparison_id = repo.save_benchmark_comparison(comparison)
        assert comparison_id == 1

    def test_get_benchmark_by_result_id(self, repo):
        """Test retrieving benchmark data by result ID."""
        # Setup: insert via direct session
        session = repo._session
        result = BacktestResult(
            task_id="bench-2",
            strategy_name="MA13_Short",
            symbol=None,
            start_date=datetime(2024, 1, 1),
            end_date=datetime(2024, 6, 1),
            initial_capital=100000.0,
            final_equity=125000.0,
            cumulative_return=0.25,
            annualized_return=0.35,
            max_drawdown=0.12,
            sharpe_ratio=1.8,
            volatility=0.15,
            win_rate=0.65,
            num_trades=45,
            avg_trade_return=0.03,
            profit_factor=1.8,
            total_days=152,
            equity_curve_json="[]",
        )
        session.add(result)
        session.commit()

        comparison = BenchmarkComparison(
            backtest_result_id=result.id,
            benchmark_symbol="sh000300",
            benchmark_cumulative_return=0.15,
            alpha=0.10,
            beta=0.85,
            tracking_error=0.04,
            information_ratio=2.5,
            relative_drawdown=-0.03,
        )
        session.add(comparison)
        session.commit()

        retrieved = repo.get_benchmark_by_result_id(result.id)
        assert retrieved is not None
        assert retrieved.benchmark_symbol == "sh000300"
        assert retrieved.alpha == 0.10

    def test_delete_benchmark_by_result_id(self, repo):
        """Test deleting benchmark data by result ID."""
        session = repo._session
        result = BacktestResult(
            task_id="bench-del",
            strategy_name="MA13_Short",
            symbol=None,
            start_date=datetime(2024, 1, 1),
            end_date=datetime(2024, 6, 1),
            initial_capital=100000.0,
            final_equity=125000.0,
            cumulative_return=0.25,
            annualized_return=0.35,
            max_drawdown=0.12,
            sharpe_ratio=1.8,
            volatility=0.15,
            win_rate=0.65,
            num_trades=45,
            avg_trade_return=0.03,
            profit_factor=1.8,
            total_days=152,
            equity_curve_json="[]",
        )
        session.add(result)
        session.commit()

        comparison = BenchmarkComparison(
            backtest_result_id=result.id,
            benchmark_symbol="sh000300",
            benchmark_cumulative_return=0.15,
            alpha=0.10,
            beta=0.85,
            tracking_error=0.04,
            information_ratio=2.5,
            relative_drawdown=-0.03,
        )
        session.add(comparison)
        session.commit()

        # Delete and verify
        deleted = repo.delete_benchmark_by_result_id(result.id)
        assert deleted is True

        retrieved = repo.get_benchmark_by_result_id(result.id)
        assert retrieved is None

    def test_count_stocks(self, repo):
        """Test counting stocks with market and sector filtering."""
        session = repo._session
        stocks = [
            Stock(symbol="sh600519", name="贵州茅台", market="sh", sector="食品饮料"),
            Stock(symbol="sh600036", name="招商银行", market="sh", sector="银行"),
            Stock(symbol="sz000001", name="平安银行", market="sz", sector="银行"),
            Stock(symbol="sz000002", name="万科A", market="sz", sector="房地产"),
        ]
        session.add_all(stocks)
        session.commit()

        # Total count
        assert repo.count_stocks() == 4

        # By market
        assert repo.count_stocks(market="sh") == 2
        assert repo.count_stocks(market="sz") == 2

        # By sector
        assert repo.count_stocks(sector="银行") == 2
        assert repo.count_stocks(sector="食品饮料") == 1

        # By market and sector
        assert repo.count_stocks(market="sh", sector="银行") == 1
        assert repo.count_stocks(market="sz", sector="房地产") == 1

    def test_get_recent_klines_count(self, repo):
        """Test counting stocks with recent K-line data."""
        session = repo._session
        now = datetime.now()
        data = [
            {"symbol": "sh600519", "date": now - timedelta(days=1), "open": 1700.0, "high": 1720.0, "low": 1680.0, "close": 1710.0, "volume": 50000.0},
            {"symbol": "sh600519", "date": now - timedelta(days=2), "open": 1690.0, "high": 1710.0, "low": 1670.0, "close": 1700.0, "volume": 48000.0},
            {"symbol": "sz000001", "date": now - timedelta(days=3), "open": 15.0, "high": 15.5, "low": 14.8, "close": 15.2, "volume": 600000.0},
            {"symbol": "sz000002", "date": now - timedelta(days=370), "open": 10.0, "high": 10.5, "low": 9.8, "close": 10.2, "volume": 400000.0},
        ]
        df = pd.DataFrame(data).set_index("date")
        repo.bulk_insert_klines("sh600519", df[df.index != now - timedelta(days=3)])  # Insert only relevant rows for each symbol separately in real usage but here we need to handle per-symbol

        # Correct way: insert per symbol
        session.rollback()
        repo._session.query(DailyKLine).delete()
        repo._session.commit()

        df_maotai = pd.DataFrame({
            "open": [1700.0, 1690.0], "high": [1720.0, 1710.0], "low": [1680.0, 1670.0], "close": [1710.0, 1700.0], "volume": [50000.0, 48000.0]
        }, index=[now - timedelta(days=1), now - timedelta(days=2)])
        repo.bulk_insert_klines("sh600519", df_maotai)

        df_pingan = pd.DataFrame({
            "open": [15.0], "high": [15.5], "low": [14.8], "close": [15.2], "volume": [600000.0]
        }, index=[now - timedelta(days=3)])
        repo.bulk_insert_klines("sz000001", df_pingan)

        df_vanke = pd.DataFrame({
            "open": [10.0], "high": [10.5], "low": [9.8], "close": [10.2], "volume": [400000.0]
        }, index=[now - timedelta(days=370)])
        repo.bulk_insert_klines("sz000002", df_vanke)

        # Within 365 days: maotai, pingan (2 stocks)
        assert repo.get_recent_klines_count(days=365)["total"] == 2

    def test_get_backtest_summary_stats(self, repo):
        """Test backtest summary statistics."""
        session = repo._session
        results = [
            BacktestResult(task_id="t1", strategy_name="S1", symbol=None, start_date=datetime(2024, 1, 1), end_date=datetime(2024, 6, 1), initial_capital=100000.0, final_equity=130000.0, cumulative_return=0.30, annualized_return=0.50, max_drawdown=0.10, sharpe_ratio=2.0, volatility=0.12, win_rate=0.60, num_trades=40, avg_trade_return=0.04, profit_factor=1.8, total_days=152, equity_curve_json="[]", status="completed"),
            BacktestResult(task_id="t2", strategy_name="S1", symbol=None, start_date=datetime(2024, 1, 1), end_date=datetime(2024, 6, 1), initial_capital=100000.0, final_equity=115000.0, cumulative_return=0.15, annualized_return=0.25, max_drawdown=0.15, sharpe_ratio=1.2, volatility=0.14, win_rate=0.55, num_trades=35, avg_trade_return=0.02, profit_factor=1.4, total_days=152, equity_curve_json="[]", status="completed"),
            BacktestResult(task_id="t3", strategy_name="S2", symbol=None, start_date=datetime(2024, 1, 1), end_date=datetime(2024, 6, 1), initial_capital=100000.0, final_equity=95000.0, cumulative_return=-0.05, annualized_return=-0.08, max_drawdown=0.20, sharpe_ratio=0.4, volatility=0.18, win_rate=0.45, num_trades=38, avg_trade_return=-0.01, profit_factor=0.9, total_days=152, equity_curve_json="[]", status="completed"),
            BacktestResult(task_id="t4", strategy_name="S2", symbol=None, start_date=datetime(2024, 1, 1), end_date=datetime(2024, 6, 1), initial_capital=100000.0, final_equity=85000.0, cumulative_return=-0.15, annualized_return=-0.25, max_drawdown=0.30, sharpe_ratio=-0.4, volatility=0.22, win_rate=0.40, num_trades="nan", avg_trade_return=-0.02, profit_factor=0.7, total_days=152, equity_curve_json="[]", status="failed"),
            BacktestResult(task_id="t5", strategy_name="S3", symbol=None, start_date=datetime(2024, 1, 1), end_date=datetime(2024, 6, 1), initial_capital=100000.0, final_equity=105000.0, cumulative_return=0.05, annualized_return=0.10, max_drawdown=0.18, sharpe_ratio=0.6, volatility=0.16, win_rate=0.52, num_trades=32, avg_trade_return=0.01, profit_factor=1.2, total_days=152, equity_curve_json="[]", status="cancelled"),
        ]
        session.add_all(results)
        session.commit()

        stats = repo.get_backtest_summary_stats()
        assert stats["total_tasks"] == 5
        assert stats["completed"] == 3
        assert stats["failed"] == 1
        assert stats["cancelled"] == 1
        assert pytest.approx(stats["success_rate"], abs=0.01) == 0.6
        assert pytest.approx(stats["avg_cumulative_return"], abs=0.01) == 0.07  # (0.3+0.15-0.05-0.15+0.05)/5 = 0.07
        assert stats["max_cumulative_return"] == 0.30
        assert stats["min_cumulative_return"] == -0.15
        assert pytest.approx(stats["avg_sharpe_ratio"], abs=0.01) == 0.96  # (2.0+1.2+0.4-0.4+0.6)/5 = 0.96

    def test_stock_repository_factory(self, db_session):
        """Test the factory function."""
        repo = stock_repository_factory(db_session)
        assert isinstance(repo, StockRepository)


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
