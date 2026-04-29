from flask import Blueprint, request, jsonify
import uuid
from datetime import datetime
from typing import Dict, Any, Optional

from storage.database import db
from logic.screening_service import ScreeningService, screening_service_factory
from app.routes.job_store import job_store


screening_api = Blueprint("screening", __name__)


def _get_job(job_id: str) -> Optional[Dict[str, Any]]:
    """Get screening job by ID from persistent store."""
    return job_store.get_job(job_id)


@screening_api.route("/submit", methods=["POST"])
def submit_screening() -> dict:
    """提交股票筛选任务。

    Request Body:
        mode (str): "and" | "or" | "weighted" | "vote"，默认 "weighted"
        min_score (float): WEIGHTED 模式下的最低通过分数，默认 0.5
        filters (list): Filter 配置列表
            [{"type": "rsi", "weight": 0.6, "params": {"period": 14}}, ...]
        symbols (list, optional): 指定筛选股票列表。不传则使用全量市场股票

    示例：
        POST /api/screening/submit
        {
            "mode": "weighted",
            "min_score": 0.7,
            "filters": [
                {"type": "rsi", "weight": 0.6, "params": {"period": 14}},
                {"type": "roc", "weight": 0.4, "params": {"period": 20}}
            ],
            "symbols": ["sh600519", "sz000001"]
        }

    Returns:
        job_id 用于查询结果
    """
    data = request.json or {}

    # 参数提取与默认值
    mode = data.get("mode", "weighted").lower()
    min_score = float(data.get("min_score", 0.5))
    filters = data.get("filters", [])
    symbols = data.get("symbols")  # None 表示全量

    if not filters:
        return jsonify({"error": "No filters provided"}), 400

    job_id = str(uuid.uuid4())[:12]

    # 创建任务记录（持久化到 SQLite）
    config = {
        "mode": mode,
        "min_score": min_score,
        "filters": filters,
        "symbols": symbols,
    }
    
    if not job_store.create_job(job_id, config):
        return jsonify({"error": "Job creation failed (duplicate ID)"}), 409

    # 异步执行筛选 (使用线程锁保护并发访问)
    import threading
    thread = threading.Thread(target=_run_screening, args=(job_id,), daemon=True)
    thread.start()

    return jsonify({"job_id": job_id, "status": "submitted"})


def _run_screening(job_id: str) -> None:
    """后台执行筛选任务（使用 JobStore 持久化）。"""
    try:
        # 更新状态为 running
        job_store.update_job(job_id, {"status": "running"})
        
        # 获取任务配置
        job = _get_job(job_id)
        if not job:
            return
        
        config = job["config"]

        # 1. 初始化 ScreeningService
        service = screening_service_factory({
            "mode": config["mode"],
            "min_score": config["min_score"],
            "filters": config["filters"],
        })

        # 2. 获取待筛选股票列表
        if config["symbols"]:
            symbol_list = config["symbols"]
        else:
            # 从数据库获取所有有效股票
            stocks, _ = db.query("SELECT symbol FROM stocks WHERE is_st=0 AND is_delisted=0 ORDER BY symbol")
            symbol_list = [s["symbol"] for s in stocks]

        if not symbol_list:
            job_store.update_job(job_id, {"status": "failed", "error": "No symbols found to screen"})
            return

        # 3. 执行筛选 (需要 data_loader，此处使用 mock 或真实 loader)
        from data.loader import DataLoader
        loader = DataLoader()  # 假设已实现并能加载数据

        result = service.screen(symbol_list, loader)
        
        # 4. 保存结果
        job_store.update_job(job_id, {
            "status": "completed",
            "result": result,
            "completed_at": datetime.now().isoformat(),
        })

    except Exception as e:
        import traceback
        error_msg = f"{str(e)}\n{traceback.format_exc()}"
        job_store.update_job(job_id, {
            "status": "failed", 
            "error": error_msg
        })


@screening_api.route("/status/<job_id>")
def get_status(job_id: str) -> dict:
    """查询筛选任务状态。

    示例：GET /api/screening/status/abc123xyz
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


@screening_api.route("/results/<job_id>")
def get_results(job_id: str) -> dict:
    """获取筛选结果。

    示例：GET /api/screening/results/abc123xyz
    """
    job = _get_job(job_id)
    if not job:
        return jsonify({"error": "Job not found"}), 404

    if job["status"] != "completed":
        return jsonify({
            "error": "Result not ready",
            "status": job["status"],
            "message": "Screening still in progress or failed"
        }), 400

    result = job["result"]
    passed_symbols = result["passed_symbols"]  # List[str]

    return jsonify({
        "job_id": job_id,
        "config": job["config"],
        "summary": {
            "total_scanned": result["total_scanned"],
            "passed_count": result["passed_count"],
            "pass_rate": f"{result['pass_rate']:.2%}",
            "duration_sec": round(result["duration_sec"], 2),
        },
        "passed_symbols": passed_symbols,
        "scores": result["scores"],  # symbol -> score
    })


@screening_api.route("/results/<job_id>/details")
def get_details(job_id: str) -> dict:
    """获取筛选结果详情（每只股票每个 Filter 的得分）。

    示例：GET /api/screening/results/abc123xyz/details
    """
    job = _get_job(job_id)
    if not job or job["status"] != "completed":
        return jsonify({"error": "Result not available"}), 404

    result = job["result"]
    details = result["details"]  # symbol -> List[FilterResult]

    formatted_details = {}
    for symbol, filter_results in details.items():
        stock_detail = []
        for res in filter_results:
            stock_detail.append({
                "filter": res.filter_name,
                "passed": res.passed,
                "score": round(res.score, 3),
                "value": res.value,
                "threshold": res.threshold,
                "direction": res.direction,
            })
        formatted_details[symbol] = stock_detail

    return jsonify({
        "job_id": job_id,
        "details": formatted_details,
    })


@screening_api.route("/jobs")
def list_jobs() -> dict:
    """列出所有筛选任务（从持久化存储）。"""
    jobs = job_store.list_jobs(limit=100)
    return jsonify({"jobs": jobs})


@screening_api.route("/jobs/<job_id>", methods=["DELETE"])
def delete_job(job_id: str) -> dict:
    """删除筛选任务记录。"""
    if job_store.delete_job(job_id):
        return jsonify({"status": "deleted", "job_id": job_id})
    return jsonify({"error": "Job not found"}), 404


@screening_api.route("/health")
def health() -> dict:
    """筛选 API 健康检查。"""
    stats = job_store.get_stats()
    return jsonify({
        "status": "ok",
        "active_jobs": stats["active_jobs"],
        "total_jobs": stats["total"],
        "by_status": stats["by_status"],
    })
