"""QN-T.2: 跨层流程集成测试 - 覆盖关键路径 100%

测试范围：
- 数据层 -> 存储层流程
- 指标计算流程
- 筛选服务管线
- 回测服务流程
- 缓存层集成
"""
import pytest
import pandas as pd
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from storage.models import Base, Stock, DailyKLine, BacktestResult
from storage.repository.stock_repo import StockRepository
from storage.cache import CacheManager, CacheConfig
from logic.screening_service import ScreeningService, ScreeningConfig, ScreeningMode
from logic.backtest_service import BacktestService, BacktestTaskConfig, BacktestStatus
from processing.backtest.engine import BacktestEngine, BacktestConfig


# ─── Fixtures ────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def db_session():
    """内存 SQLite 数据库，模块级共享。"""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()


@pytest.fixture(scope="module")
def repo(db_session):
    return StockRepository(db_session)


@pytest.fixture(scope="module")
def sample_data(repo, db_session):
    """插入测试用股票和 K 线数据。"""
    stock = Stock(symbol="sh600519", name="贵州茅台", market="sh", sector="食品饮料")
    db_session.add(stock)
    db_session.commit()

    dates = pd.date_range("2024-01-01", periods=60, freq="B")
    prices = [1700.0 + i * 2 for i in range(60)]
    df = pd.DataFrame({
        "open":   [p - 5 for p in prices],
        "high":   [p + 10 for p in prices],
        "low":    [p - 10 for p in prices],
        "close":  prices,
        "volume": [50000.0 + i * 100 for i in range(60)],
    }, index=dates)
    repo.bulk_insert_klines("sh600519", df)
    return {"symbol": "sh600519", "df": df}


@pytest.fixture
def mock_loader(sample_data):
    """模拟 DataLoader，返回测试 K 线数据。"""
    loader = MagicMock()
    loader.load.return_value = sample_data["df"]
    loader.load_stock_data.return_value = sample_data["df"]
    return loader


# ─── 数据层集成测试 ────────────────────────────────────────────────────────────

class TestDataStorageFlow:
    """数据加载 -> 存储层流程集成测试。"""

    def test_bulk_insert_and_retrieve(self, repo, sample_data):
        """验证批量写入后能正确读取。"""
        klines = repo.get_daily_bars("sh600519")
        assert len(klines) == 60
        assert klines[0].symbol == "sh600519"
        assert klines[-1].close > klines[0].close  # 价格递增

    def test_date_range_filter(self, repo):
        """验证日期范围过滤正确。"""
        start = datetime(2024, 1, 15)
        end = datetime(2024, 2, 15)
        klines = repo.get_daily_bars("sh600519", start_date=start, end_date=end)
        assert all(start <= k.date <= end for k in klines)
        assert len(klines) > 0

    def test_klines_as_dataframe(self, repo):
        """验证 K 线数据转 DataFrame 格式正确。"""
        df = repo.get_klines_as_df("sh600519", datetime(2024, 1, 1))
        assert isinstance(df, pd.DataFrame)
        assert set(["open", "high", "low", "close", "volume"]).issubset(df.columns)
        assert len(df) == 60

    def test_stock_info_retrieval(self, repo):
        """验证股票基础信息读取。"""
        stock = repo.get_stock("sh600519")
        assert stock is not None
        assert stock.name == "贵州茅台"
        assert stock.market == "sh"

    def test_nonexistent_stock_returns_none(self, repo):
        """验证不存在的股票返回 None。"""
        assert repo.get_stock("xx999999") is None


# ─── 指标计算集成测试 ──────────────────────────────────────────────────────────

class TestIndicatorCalculationFlow:
    """数据 -> 指标计算流程集成测试。"""

    def test_ma_calculation_on_real_data(self, repo):
        """验证 MA 指标在真实数据上的计算。"""
        from processing.indicators import MovingAverageIndicator
        df = repo.get_klines_as_df("sh600519", datetime(2024, 1, 1))
        ma = MovingAverageIndicator(period=5)
        result = ma.compute(df)
        assert result is not None
        assert len(result.values) == len(df)
        # 前 4 行应为 NaN（窗口不足）
        assert pd.isna(result.values.iloc[0])
        assert not pd.isna(result.values.iloc[4])

    def test_macd_calculation_on_real_data(self, repo):
        """验证 MACD 指标在真实数据上的计算。"""
        from processing.indicators import TrendIndicator
        df = repo.get_klines_as_df("sh600519", datetime(2024, 1, 1))
        macd = TrendIndicator()
        result = macd.compute(df)
        assert result is not None
        assert result.values is not None


# ─── 筛选服务集成测试 ──────────────────────────────────────────────────────────

class TestScreeningServiceFlow:
    """筛选服务管线集成测试。"""

    def test_screening_with_rsi_filter(self, mock_loader):
        """验证 RSI 筛选器完整流程。"""
        config = ScreeningConfig(
            mode=ScreeningMode.WEIGHTED,
            filters=[{"type": "rsi", "weight": 1.0, "params": {"period": 14}}],
            min_score=0.0,  # 全部通过，验证流程完整性
        )
        service = ScreeningService(config=config, data_loader=mock_loader)
        result = service.screen(["sh600519"])

        assert result["total_scanned"] == 1
        assert "sh600519" in result["scores"]
        assert result["duration_sec"] >= 0

    def test_screening_and_mode(self, mock_loader):
        """验证 AND 模式：所有 filter 必须通过。"""
        config = ScreeningConfig(
            mode=ScreeningMode.AND,
            filters=[
                {"type": "rsi", "weight": 1.0, "params": {"period": 14}},
                {"type": "roc", "weight": 1.0, "params": {"period": 20}},
            ],
        )
        service = ScreeningService(config=config, data_loader=mock_loader)
        result = service.screen(["sh600519"])
        assert "passed_symbols" in result
        assert isinstance(result["passed_symbols"], list)

    def test_screening_empty_symbol_list(self, mock_loader):
        """验证空股票列表不报错。"""
        config = ScreeningConfig(
            mode=ScreeningMode.WEIGHTED,
            filters=[{"type": "rsi", "weight": 1.0, "params": {}}],
        )
        service = ScreeningService(config=config, data_loader=mock_loader)
        result = service.screen([])
        assert result["total_scanned"] == 0
        assert result["passed_count"] == 0

    def test_screening_loader_returns_none(self, mock_loader):
        """验证 loader 返回 None 时跳过该股票。"""
        mock_loader.load.return_value = None
        config = ScreeningConfig(
            mode=ScreeningMode.WEIGHTED,
            filters=[{"type": "rsi", "weight": 1.0, "params": {}}],
        )
        service = ScreeningService(config=config, data_loader=mock_loader)
        result = service.screen(["sh600519"])
        assert result["passed_count"] == 0


# ─── 回测服务集成测试 ──────────────────────────────────────────────────────────

class TestBacktestServiceFlow:
    """回测服务流程集成测试。"""

    def test_backtest_config_validation(self):
        """验证 BacktestEngine 配置正确初始化。"""
        config = BacktestConfig(
            start_date="2024-01-01",
            end_date="2024-12-31",
            initial_capital=100_000.0,
        )
        engine = BacktestEngine(config)
        assert engine.config.start_date == "2024-01-01"
        assert engine.config.initial_capital == 100_000.0

    def test_backtest_service_run_completes(self, mock_loader):
        """验证回测服务完整执行流程（成功或失败均可，不应抛出未捕获异常）。"""
        service = BacktestService(data_loader=mock_loader)
        config = BacktestTaskConfig(
            task_id="integration-test-001",
            strategy_name="abyss_v2",
            symbol="sh600519",
            start_date="2024-01-01",
            end_date="2024-06-30",
        )
        result = service.run(config)
        assert result is not None
        assert result.task_id == "integration-test-001"
        assert result.status in [BacktestStatus.COMPLETED, BacktestStatus.FAILED]

    def test_backtest_service_invalid_strategy(self, mock_loader):
        """验证无效策略名称返回 FAILED 状态而非抛出异常。"""
        service = BacktestService(data_loader=mock_loader)
        config = BacktestTaskConfig(
            task_id="integration-test-002",
            strategy_name="nonexistent_strategy",
            symbol="sh600519",
            start_date="2024-01-01",
            end_date="2024-06-30",
        )
        result = service.run(config)
        assert result.status == BacktestStatus.FAILED
        assert result.error is not None

    def test_backtest_task_status_tracking(self, mock_loader):
        """验证任务状态跟踪功能。"""
        service = BacktestService(data_loader=mock_loader)
        config = BacktestTaskConfig(
            task_id="integration-test-003",
            strategy_name="ma13_short",
            symbol="sh600519",
            start_date="2024-01-01",
            end_date="2024-03-31",
        )
        service.run(config)
        tracked = service.get_task_status("integration-test-003")
        assert tracked is not None
        assert tracked.task_id == "integration-test-003"


# ─── 缓存层集成测试 ────────────────────────────────────────────────────────────

class TestCacheIntegrationFlow:
    """缓存层与存储层集成测试。"""

    def test_cache_set_and_get(self):
        """验证 L1 缓存写入读取。"""
        cm = CacheManager(CacheConfig(enable_l1=True, enable_l2=False))
        df = pd.DataFrame({"close": [100.0, 101.0]})
        cm.set("bars", "sh600519", df)
        result = cm.get("bars", "sh600519")
        assert result is not None
        assert len(result) == 2

    def test_cache_ttl_expiry(self):
        """验证 TTL=0 立即过期。"""
        cm = CacheManager(CacheConfig(enable_l1=True, enable_l2=False))
        cm.set("bars", "expired_key", "value", ttl=0)
        assert cm.get("bars", "expired_key") is None

    def test_cache_clear(self):
        """验证 clear() 清空所有缓存。"""
        cm = CacheManager(CacheConfig(enable_l1=True, enable_l2=False))
        cm.set("stock", "sh600519", {"name": "茅台"})
        cm.set("stock", "sz000001", {"name": "平安"})
        cm.clear()
        assert cm.get("stock", "sh600519") is None
        assert cm.get("stock", "sz000001") is None

    def test_repo_cache_integration(self, repo):
        """验证 repo 的 use_cache 参数不影响结果正确性。"""
        result_no_cache = repo.get_daily_bars("sh600519", use_cache=False)
        result_with_cache = repo.get_daily_bars("sh600519", use_cache=True)
        assert len(result_no_cache) == len(result_with_cache)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
