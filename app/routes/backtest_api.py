from flask import Blueprint, request, jsonify
import uuid
from datetime import datetime
from typing import Dict, Any, Optional

from storage.database import db
from processing.backtest.engine import BacktestEngine


backtest_api = Blueprint("backtest", __name__)


# In-memory job store (should be replaced with Redis/DB in production)
BACKTEST_JOBS: Dict[str, Dict[str, Any]] = {}


def _get_job(job_id: str) -> Optional[Dict[str, Any]]:
    """Get backtest job by ID."""
    return BACKTEST_JOBS.get(job_id)


@backtest_api.route("/submit", methods=["POST"])
def submit_backtest() -> dict:
    """提交回测任务。

    Request Body:
        strategy (str): 策略名称，必须在 strategies.json 中定义
        params (dict, optional): 策略参数覆盖
        start_date (str): 开始日期 YYYY-MM-DD
        end_date (str, optional): 结束日期 YYYY-MM-DD（不传则到最新）
        universe (list[str], optional): 指定股票列表。不传则使用全量市场股票

    示例：
        POST /api/backtest/submit
        {
            "strategy": "ma13_short",
            "params": {"fast_period": 10, "slow_period": 25},
            "start_date": "2024-01-01",
            "end_date": "2024-06-30",
            "universe": ["sh600519", "sz000001"]
        }

    Returns:
        job_id 用于查询结果
    """
    data = request.json or {}

    strategy = data.get("strategy")
    if not strategy:
        return jsonify({"error": "Strategy required"}), 400

    params = data.get("params", {})
    start_date = data.get("start_date")
    end_date = data.get("end_date")
    universe = data.get("universe")  # None 表示全量

    if not start_date:
        return jsonify({"error": "start_date required"}), 400

    job_id = str(uuid.uuid4())[:12]

    # 创建任务记录
    BACKTEST_JOBS[job_id] = {
        "status": "pending",
        "submitted_at": datetime.now().isoformat(),
        "config": {
            "strategy": strategy,
            "params": params,
            "start_date": start_date,
            "end_date": end_date,
            "universe": universe,
        },
        "result": None,
    }

    # 异步执行回测 (此处为简单演示，实际应使用 Celery/RQ)
    import threading
    thread = threading.Thread(target=_run_backtest, args=(job_id,))
    thread.start()

    return jsonify({"job_id": job_id, "status": "submitted"})


def _run_backtest(job_id: str) -> None:
    """后台执行回测任务。"""
    job = BACKTEST_JOBS.get(job_id)
    if not job:
        return

    try:
        job["status"] = "running"
        config = job["config"]

        # 1. 初始化 BacktestEngine
        engine = BacktestEngine()

        # 2. 执行回测
        result = engine.run(
            strategy_name=config["strategy"],
            params=config["params"],
            start_date=config["start_date"],
            end_date=config["end_date"],
            universe=config["universe"]
        )

        # 3. 保存结果到数据库 (如果 engine 还没保存)
        if result and "id" not in result:
            db.execute(
                """INSERT INTO backtest_results
                   (strategy_name, params, start_date, end_date, total_return, annualized_return, max_drawdown, sharpe_ratio, win_rate, metadata)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    config["strategy"],
                    str(config["params"]),
                    config["start_date"],
                    config["end_date"] or None,
                    result.get("total_return"),
                    result.get("annualized_return"),
                    result.get("max_drawdown"),
                    result.get("sharpe_ratio"),
                    result.get("win_rate"),
                    str(result.get("metadata", {})),
                )
            )

        job["result"] = result
        job["status"] = "completed"
        job["completed_at"] = datetime.now().isoformat()

    except Exception as e:
        job["status"] = "failed"
        job["error"] = str(e)


@backtest_api.route("/status/<job_id>")
def get_status(job_id: str) -> dict:
    """查询回测任务状态。

    示例：GET /api/backtest/status/abc123xyz
    """
    job = _get_job(job_id)
    if not job:
        return jsonify({"error": "Job not found"}), 404

    return jsonify({
        "job_id": job_id,
        "status": job["status"],
        "submitted_at": job["submitted_at"],
        "completed_at": job.get("completed_at"),
        "error": job.get("error"),
    })


@backtest_api.route("/results/<job_id>")
def get_results(job_id: str) -> dict:
    """获取回测结果。

    示例：GET /api/backtest/results/abc123xyz
    """
    job = _get_job(job_id)
    if not job:
        return jsonify({"error": "Job not found"}), 404

    if job["status"] != "completed":
        return jsonify({
            "error": "Result not ready",
            "status": job["status"],
            "message": "Backtest still in progress or failed"
        }), 400

    result = job["result"]
    equity_curve = result.get("equity_curve", [])  # List of (date, value) tuples

    return jsonify({
        "job_id": job_id,
        "config": job["config"],
        "metrics": {
            "total_return": f"{result['total_return']:.2%}" if result.get("total_return") is not None else "N/A",
            "annualized_return": f"{result['annualized_return']:.2%}" if result.get("annualized_return") is not None else "N/A",
            "max_drawdown": f"{result['max_drawdown']:.2%}" if result.get("max_drawdown") is not None else "N/A",
            "sharpe_ratio": f"{result['sharpe_ratio']:.2f}" if result.get("sharpe_ratio") is not None else "N/A",
            "win_rate": f"{result['win_rate']:.2%}" if result.get("win_rate") is not None else "N/A",
        },
        "equity_curve": equity_curve,
        "trades": result.get("trades", []),  # List of trade dicts
        "metadata": result.get("metadata", {}),
    })


@backtest_api.route("/results")
def list_all_results() -> dict:
    """列出所有历史回测结果。

    Query 参数：
        strategy (str): 按策略过滤
        min_return (float): 最小总收益率 (%)
        limit (int): 分页数量，默认 20

    示例：GET /api/backtest/results?strategy=ma13_short&min_return=5.0
    """
    params = request.args
    strategy = params.get("strategy")
    min_return = float(params.get("min_return")) if params.get("min_return") else None
    limit = min(100, max(1, int(params.get("limit", 20))))

    query = "SELECT * FROM backtest_results"
    sql_params = []

    if strategy:
        query += " WHERE strategy_name = ?"
        sql_params.append(strategy)

    if min_return is not None:
        prefix = " AND" if strategy else " WHERE"
        query += f"{prefix} total_return >= ?"
        sql_params.append(min_return / 100.0)

    query += " ORDER BY created_at DESC LIMIT ?"
    sql_params.append(limit)

    results = db.query(query, tuple(sql_params)).all()

    formatted = []
    for r in results:
        formatted.append({
            "id": r["id"],
            "strategy": r["strategy_name"],
            "params": r["params"],
            "start_date": r["start_date"],
            "end_date": r["end_date"],
            "total_return": f"{r['total_return']:.2%}" if r["total_return"] is not None else "N/A",
            "max_drawdown": f"{r['max_drawdown']:.2%}" if r["max_drawdown"] is not None else "N/A",
            "sharpe_ratio": round(r["sharpe_ratio"], 2) if r["sharpe_ratio"] is not None else None,
            "win_rate": f"{r['win_rate']:.2%}" if r["win_rate"] is not None else "N/A",
            "created_at": r["created_at"],
        })

    return jsonify({"results": formatted})


@backtest_api.route("/jobs")
def list_jobs() -> dict:
    """列出所有回测任务。"""
    jobs = [
        {"job_id": jid, "status": info["status"], "submitted_at": info["submitted_at"]}
        for jid, info in BACKTEST_JOBS.items()
    ]
    return jsonify({"jobs": jobs})


@backtest_api.route("/jobs/<job_id>", methods=["DELETE"])
def delete_job(job_id: str) -> dict:
    """删除回测任务记录。"""
    if job_id in BACKTEST_JOBS:
        del BACKTEST_JOBS[job_id]
        return jsonify({"status": "deleted", "job_id": job_id})
    return jsonify({"error": "Job not found"}), 404


@backtest_api.route("/health")
def health() -> dict:
    """回测 API 健康检查。"""
    return jsonify({
        "status": "ok",
        "active_jobs": len([j for j in BACKTEST_JOBS.values() if j["status"] == "running"]),
        "total_jobs": len(BACKTEST_JOBS),
    })
