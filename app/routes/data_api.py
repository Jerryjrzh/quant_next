from flask import Blueprint, request, jsonify
from typing import List, Optional
import pandas as pd

from storage.database import db
from storage.repository.stock_repo import StockRepository
from storage.cache import cache_manager


data_api = Blueprint("data", __name__)
repo = StockRepository(db)


@data_api.route("/stocks")
def get_stocks() -> dict:
    """获取股票列表，支持分页和过滤。

    Query 参数：
        page (int): 页码，默认 1
        per_page (int): 每页数量，默认 50
        market (str): 市场 ('sh' | 'sz')
        min_cap (float): 最小市值 (亿元)
        max_cap (float): 最大市值 (亿元)

    示例：
        GET /api/data/stocks?page=1&per_page=20&market=sh&min_cap=500
    """
    params = request.args
    page = max(1, int(params.get("page", 1)))
    per_page = min(100, max(1, int(params.get("per_page", 50))))

    market = params.get("market")  # 'sh' or 'sz'
    min_cap = float(params.get("min_cap")) if params.get("min_cap") else None
    max_cap = float(params.get("max_cap")) if params.get("max_cap") else None

    stocks, total = repo.list_stocks(page=page, per_page=per_page, market=market)

    # 市值过滤在内存中完成（repo 不支持范围查询）
    filtered = []
    for s in stocks:
        if min_cap is not None and (s["market_cap"] or 0) < min_cap * 1e8:
            continue
        if max_cap is not None and (s["market_cap"] or 0) > max_cap * 1e8:
            continue
        filtered.append(s)

    return jsonify({
        "page": page,
        "per_page": per_page,
        "total": total,
        "count": len(filtered),
        "data": filtered
    })


@data_api.route("/stocks/<symbol>")
def get_stock_info(symbol: str) -> dict:
    """获取单只股票详情。

    示例：GET /api/data/stocks/600519
    """
    cached = cache_manager.get("stock", symbol, level=1)  # 仅查 L1
    if cached:
        return jsonify(cached)

    stock = repo.get_by_symbol(symbol)
    if not stock:
        return jsonify({"error": "Not Found", "message": f"Stock {symbol} not found"}), 404

    # 缓存结果 (TTL 1小时)
    cache_manager.set("stock", symbol, stock, ttl=3600)
    return jsonify(stock)


@data_api.route("/stocks/<symbol>/bars")
def get_stock_bars(symbol: str) -> dict:
    """获取 K 线数据。

    Query 参数：
        start (str): 开始日期 YYYY-MM-DD
        end (str): 结束日期 YYYY-MM-DD（不传则到最新）
        period (str): 'daily' | 'weekly' | 'monthly'，默认 daily
        limit (int): 最大返回条数

    示例：GET /api/data/stocks/600519/bars?start=2024-01-01&end=2024-03-31
    """
    period = request.args.get("period", "daily")
    start_date = request.args.get("start")
    end_date = request.args.get("end")
    limit = int(request.args.get("limit", 500))

    # 构建缓存 key (symbol + period + 日期范围)
    cache_key = f"{symbol}:{period}:{start_date or 'earliest'}:{end_date or 'latest'}"
    cached = cache_manager.get("bars", cache_key, level=2)  # 查 L1->L2
    if cached is not None:
        return jsonify(cached)

    df = repo.get_bars(symbol, period, start_date, end_date, limit)
    if df is None or df.empty:
        return jsonify({"error": "No Data", "message": f"No bars found for {symbol}"}), 404

    # DataFrame 序列化为 JSON-compatible dict
    result = df.to_dict(orient="records")
    meta = {
        "symbol": symbol,
        "period": period,
        "start": str(df.index[0].date()) if not df.empty else None,
        "end": str(df.index[-1].date()) if not df.empty else None,
        "count": len(df),
    }

    # 缓存结果 (TTL 30分钟，K 线数据更新快)
    cache_manager.set("bars", cache_key, {"meta": meta, "data": result}, ttl=1800)

    return jsonify({"meta": meta, "data": result})


@data_api.route("/stocks/<symbol>/ohlcv")
def get_stock_ohlcv(symbol: str) -> dict:
    """获取 OHLCV 摘要数据。

    示例：GET /api/data/stocks/600519/ohlcv?days=30
    """
    days = int(request.args.get("days", 30))
    df = repo.get_bars(symbol, "daily", None, None, limit=days)

    if df is None or df.empty:
        return jsonify({"error": "No Data"}), 404

    last = df.iloc[-1]
    stats = {
        "open": float(last["open"]),
        "high": float(df["high"].max()),
        "low": float(df["low"].min()),
        "close": float(last["close"]),
        "volume": int(last["volume"]),
        "change_pct": float((last["close"] / df.iloc[-2]["close"] - 1) * 100) if len(df) > 1 else 0,
    }

    return jsonify({"symbol": symbol, "stats": stats})


@data_api.route("/health")
def health() -> dict:
    """API 健康检查。"""
    import psutil
    mem = psutil.virtual_memory()
    return jsonify({
        "status": "ok",
        "uptime": db._pool_created_at if hasattr(db, "_pool_created_at") else None,
        "connections": len(db._pool) if hasattr(db, "_pool") else 0,
        "memory": {
            "used_mb": mem.used // (1024 * 1024),
            "total_mb": mem.total // (1024 * 1024),
            "percent": mem.percent,
        },
    })
