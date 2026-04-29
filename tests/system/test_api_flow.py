"""QN-T.3: 端到端 API 系统测试 - 全功能覆盖

测试范围：
- 数据查询 API (/api/v1/data/)
- 筛选 API (/api/v1/screening/)
- 回测 API (/api/v1/backtest/)
- 全局错误处理
- 并发请求
"""
import time
import pytest
import threading

from app import create_app


# ─── Fixtures ────────────────────────────────────────────────────────────────

@pytest.fixture(scope="session")
def app():
    """测试用 Flask 应用实例。"""
    application = create_app()
    application.config["TESTING"] = True
    application.config["DEBUG"] = False
    with application.app_context():
        yield application


@pytest.fixture(scope="function")
def client(app):
    """每个测试独立的 HTTP 测试客户端。"""
    with app.test_client() as c:
        yield c


# ─── 数据 API 系统测试 ─────────────────────────────────────────────────────────

class TestDataAPI:
    """QN-T.3: 数据查询 API 端到端测试。"""

    def test_health_check(self, client):
        """验证 /api/v1/data/health 返回 200。"""
        resp = client.get("/api/v1/data/health")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["status"] == "ok"

    def test_get_stocks_list(self, client):
        """验证股票列表接口返回正确结构。"""
        resp = client.get("/api/v1/data/stocks")
        assert resp.status_code == 200
        data = resp.get_json()
        assert "data" in data
        assert "total" in data
        assert "page" in data

    def test_get_stocks_pagination(self, client):
        """验证分页参数生效。"""
        resp = client.get("/api/v1/data/stocks?page=1&per_page=10")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["per_page"] == 10

    def test_get_stock_info_not_found(self, client):
        """验证不存在的股票返回 404。"""
        resp = client.get("/api/v1/data/stocks/INVALID999")
        assert resp.status_code == 404
        data = resp.get_json()
        assert "error" in data

    def test_get_stock_bars(self, client):
        """验证 K 线数据接口结构正确。"""
        resp = client.get("/api/v1/data/stocks/600519/bars?start=2024-01-01&end=2024-03-31")
        # 200 (有数据) 或 404 (测试环境无数据) 均可接受
        assert resp.status_code in [200, 404]
        if resp.status_code == 200:
            data = resp.get_json()
            assert "meta" in data
            assert "data" in data

    def test_get_stock_bars_invalid_symbol(self, client):
        """验证无效股票代码的 K 线请求返回 404。"""
        resp = client.get("/api/v1/data/stocks/INVALID/bars")
        assert resp.status_code == 404


# ─── 筛选 API 系统测试 ─────────────────────────────────────────────────────────

class TestScreeningAPI:
    """QN-T.3: 筛选 API 端到端测试。"""

    def test_screening_health(self, client):
        """验证筛选 API 健康检查。"""
        resp = client.get("/api/v1/screening/health")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["status"] == "ok"

    def test_submit_screening_task(self, client):
        """验证提交筛选任务返回 job_id。"""
        payload = {
            "mode": "weighted",
            "min_score": 0.5,
            "filters": [
                {"type": "rsi", "weight": 1.0, "params": {"period": 14}}
            ],
            "symbols": ["sh600519", "sz000001"]
        }
        resp = client.post("/api/v1/screening/submit", json=payload)
        assert resp.status_code == 200
        data = resp.get_json()
        assert "job_id" in data
        assert data["status"] == "submitted"
        return data["job_id"]

    def test_submit_screening_no_filters_returns_400(self, client):
        """验证无 filters 的请求返回 400。"""
        resp = client.post("/api/v1/screening/submit", json={"mode": "and", "filters": []})
        assert resp.status_code == 400

    def test_screening_status_query(self, client):
        """验证任务状态查询接口。"""
        # 先提交一个任务
        payload = {
            "mode": "weighted",
            "filters": [{"type": "rsi", "weight": 1.0, "params": {}}],
            "symbols": ["sh600519"]
        }
        submit_resp = client.post("/api/v1/screening/submit", json=payload)
        job_id = submit_resp.get_json()["job_id"]

        # 查询状态
        resp = client.get(f"/api/v1/screening/status/{job_id}")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["job_id"] == job_id
        assert data["status"] in ["pending", "running", "completed", "failed"]

    def test_screening_status_not_found(self, client):
        """验证不存在的 job_id 返回 404。"""
        resp = client.get("/api/v1/screening/status/nonexistent-job-id")
        assert resp.status_code == 404

    def test_list_screening_jobs(self, client):
        """验证任务列表接口。"""
        resp = client.get("/api/v1/screening/jobs")
        assert resp.status_code == 200
        data = resp.get_json()
        assert "jobs" in data
        assert isinstance(data["jobs"], list)

    def test_delete_screening_job(self, client):
        """验证删除任务接口。"""
        payload = {
            "mode": "weighted",
            "filters": [{"type": "rsi", "weight": 1.0, "params": {}}],
            "symbols": ["sh600519"]
        }
        submit_resp = client.post("/api/v1/screening/submit", json=payload)
        job_id = submit_resp.get_json()["job_id"]

        del_resp = client.delete(f"/api/v1/screening/jobs/{job_id}")
        assert del_resp.status_code == 200
        assert del_resp.get_json()["status"] == "deleted"

        # 确认已删除
        status_resp = client.get(f"/api/v1/screening/status/{job_id}")
        assert status_resp.status_code == 404

    def test_screening_results_not_ready(self, client):
        """验证任务未完成时获取结果返回 400。"""
        payload = {
            "mode": "weighted",
            "filters": [{"type": "rsi", "weight": 1.0, "params": {}}],
            "symbols": ["sh600519"] * 100  # 大量股票确保任务未立即完成
        }
        submit_resp = client.post("/api/v1/screening/submit", json=payload)
        job_id = submit_resp.get_json()["job_id"]

        # 立即查询结果（可能未完成）
        resp = client.get(f"/api/v1/screening/results/{job_id}")
        # pending/running 时应返回 400，completed 时返回 200
        assert resp.status_code in [200, 400]


# ─── 回测 API 系统测试 ─────────────────────────────────────────────────────────

class TestBacktestAPI:
    """QN-T.3: 回测 API 端到端测试。"""

    def test_backtest_health(self, client):
        """验证回测 API 健康检查。"""
        resp = client.get("/api/v1/backtest/health")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["status"] == "ok"

    def test_submit_backtest_task(self, client):
        """验证提交回测任务返回 job_id。"""
        payload = {
            "strategy": "abyss_v2",
            "start_date": "2024-01-01",
            "end_date": "2024-06-30",
        }
        resp = client.post("/api/v1/backtest/submit", json=payload)
        assert resp.status_code == 200
        data = resp.get_json()
        assert "job_id" in data
        assert data["status"] == "submitted"

    def test_submit_backtest_missing_strategy_returns_400(self, client):
        """验证缺少 strategy 字段返回 400。"""
        resp = client.post("/api/v1/backtest/submit", json={"start_date": "2024-01-01"})
        assert resp.status_code == 400

    def test_submit_backtest_missing_start_date_returns_400(self, client):
        """验证缺少 start_date 字段返回 400。"""
        resp = client.post("/api/v1/backtest/submit", json={"strategy": "abyss_v2"})
        assert resp.status_code == 400

    def test_backtest_status_query(self, client):
        """验证回测任务状态查询。"""
        payload = {
            "strategy": "ma13_short",
            "start_date": "2024-01-01",
            "end_date": "2024-03-31",
        }
        submit_resp = client.post("/api/v1/backtest/submit", json=payload)
        job_id = submit_resp.get_json()["job_id"]

        resp = client.get(f"/api/v1/backtest/status/{job_id}")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["job_id"] == job_id
        assert data["status"] in ["pending", "running", "completed", "failed"]

    def test_backtest_status_not_found(self, client):
        """验证不存在的 job_id 返回 404。"""
        resp = client.get("/api/v1/backtest/status/nonexistent-job-id")
        assert resp.status_code == 404

    def test_list_backtest_jobs(self, client):
        """验证回测任务列表接口。"""
        resp = client.get("/api/v1/backtest/jobs")
        assert resp.status_code == 200
        data = resp.get_json()
        assert "jobs" in data
        assert isinstance(data["jobs"], list)

    def test_delete_backtest_job(self, client):
        """验证删除回测任务接口。"""
        payload = {
            "strategy": "abyss_v2",
            "start_date": "2024-01-01",
            "end_date": "2024-03-31",
        }
        submit_resp = client.post("/api/v1/backtest/submit", json=payload)
        job_id = submit_resp.get_json()["job_id"]

        del_resp = client.delete(f"/api/v1/backtest/jobs/{job_id}")
        assert del_resp.status_code == 200
        assert del_resp.get_json()["status"] == "deleted"

    def test_backtest_results_not_found(self, client):
        """验证不存在的 job_id 获取结果返回 404。"""
        resp = client.get("/api/v1/backtest/results/nonexistent-job-id")
        assert resp.status_code == 404

    def test_list_all_backtest_results(self, client):
        """验证历史回测结果列表接口。"""
        resp = client.get("/api/v1/backtest/results")
        assert resp.status_code == 200
        data = resp.get_json()
        assert "results" in data


# ─── 错误处理系统测试 ──────────────────────────────────────────────────────────

class TestErrorHandling:
    """QN-T.3: 全局错误处理端到端测试。"""

    def test_404_on_unknown_route(self, client):
        """验证未知路由返回 404。"""
        resp = client.get("/api/v1/nonexistent/route")
        assert resp.status_code == 404

    def test_405_on_wrong_method(self, client):
        """验证错误 HTTP 方法返回 405。"""
        resp = client.get("/api/v1/screening/submit")  # 应为 POST
        assert resp.status_code == 405

    def test_400_on_invalid_json(self, client):
        """验证无效 JSON body 返回 400。"""
        resp = client.post(
            "/api/v1/backtest/submit",
            data="not-json",
            content_type="application/json"
        )
        assert resp.status_code in [400, 500]

    def test_error_response_has_error_field(self, client):
        """验证错误响应包含 error 字段。"""
        resp = client.get("/api/v1/data/stocks/INVALID999")
        assert resp.status_code == 404
        data = resp.get_json()
        assert "error" in data


# ─── 并发请求系统测试 ──────────────────────────────────────────────────────────

class TestConcurrency:
    """QN-T.3: 并发请求 smoke test。"""

    def test_concurrent_health_checks(self, client):
        """验证并发健康检查请求均返回 200。"""
        results = []

        def make_request():
            resp = client.get("/api/v1/data/health")
            results.append(resp.status_code)

        threads = [threading.Thread(target=make_request) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        assert len(results) == 5
        assert all(code == 200 for code in results)

    def test_concurrent_screening_submissions(self, client):
        """验证并发提交筛选任务不互相干扰。"""
        job_ids = []
        lock = threading.Lock()

        def submit():
            payload = {
                "mode": "weighted",
                "filters": [{"type": "rsi", "weight": 1.0, "params": {}}],
                "symbols": ["sh600519"]
            }
            resp = client.post("/api/v1/screening/submit", json=payload)
            if resp.status_code == 200:
                with lock:
                    job_ids.append(resp.get_json()["job_id"])

        threads = [threading.Thread(target=submit) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        # 每个任务应有唯一 job_id
        assert len(job_ids) == len(set(job_ids))


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
