"""Portfolio API Blueprint

Provides endpoints for portfolio management: creating portfolios,
adding/removing positions, getting summary and performance.
"""

from flask import Blueprint, request, jsonify
from typing import Dict, Any, Optional
import uuid
from datetime import datetime

from storage.database import db
from logic.portfolio_service import PortfolioService, portfolio_service_factory
from data.loader import loader  # Singleton data loader


# Create portfolio service instance
portfolio_service = portfolio_service_factory(loader)

# Blueprint
portfolio_api = Blueprint("portfolio", __name__, url_prefix="/api/portfolio")


@portfolio_api.route("/create", methods=["POST"])
def create_portfolio() -> dict:
    """Create a new portfolio.

    Request Body:
        initial_cash (float, optional): Initial cash amount. Default: 100000.0

    Returns:
        portfolio_id: Unique identifier for the new portfolio.
    """
    data = request.json or {}
    initial_cash = float(data.get("initial_cash", 100000.0))

    portfolio_id = portfolio_service.create_portfolio(initial_cash)
    return jsonify({
        "portfolio_id": portfolio_id,
        "initial_cash": initial_cash,
        "created_at": datetime.now().isoformat()
    })


@portfolio_api.route("/<portfolio_id>/position", methods=["POST"])
def add_position(portfolio_id: str) -> dict:
    """Add a position to a portfolio.

    Request Body:
        symbol (str): Stock symbol (e.g., "sh600519")
        quantity (float): Number of shares to add (positive for buy)
        price (float, optional): Price per share. If not provided, fetches latest close price.

    Returns:
        Success status and updated portfolio summary.
    """
    data = request.json or {}
    symbol = data.get("symbol")
    if not symbol:
        return jsonify({"error": "Symbol is required"}), 400

    try:
        quantity = float(data.get("quantity", 0))
    except (ValueError, TypeError):
        return jsonify({"error": "Quantity must be a number"}), 400

    price = data.get("price")
    if price is not None:
        try:
            price = float(price)
        except (ValueError, TypeError):
            return jsonify({"error": "Price must be a number"}), 400

    success = portfolio_service.add_position(portfolio_id, symbol, quantity, price)
    if not success:
        return jsonify({
            "error": "Failed to add position. Check portfolio existence, quantity, and cash availability."
        }), 400

    summary = portfolio_service.get_portfolio_summary(portfolio_id)
    return jsonify({
        "message": "Position added successfully",
        "portfolio_id": portfolio_id,
        "summary": summary
    })


@portfolio_api.route("/<portfolio_id>/position/<symbol>", methods=["DELETE"])
def remove_position(portfolio_id: str, symbol: str) -> dict:
    """Remove a position from a portfolio (sell all or specified quantity).

    Query Parameters:
        quantity (float, optional): Number of shares to sell. If not provided, sell entire position.

    Returns:
        Success status and updated portfolio summary.
    """
    try:
        quantity = request.args.get("quantity")
        if quantity is not None:
            quantity = float(quantity)
    except (ValueError, TypeError):
        return jsonify({"error": "Quantity must be a number"}), 400

    success = portfolio_service.remove_position(portfolio_id, symbol, quantity) if quantity is not None else \
              portfolio_service.remove_position(portfolio_id, symbol, portfolio_service.get_portfolio(portfolio_id).positions[symbol].quantity) \
              if portfolio_service.get_portfolio(portfolio_id) and symbol in portfolio_service.get_portfolio(portfolio_id).positions else False

    if not success:
        return jsonify({
            "error": "Failed to remove position. Check portfolio existence, symbol, and quantity."
        }), 400

    summary = portfolio_service.get_portfolio_summary(portfolio_id)
    return jsonify({
        "message": "Position removed successfully",
        "portfolio_id": portfolio_id,
        "summary": summary
    })


@portfolio_api.route("/<portfolio_id>/summary")
def get_summary(portfolio_id: str) -> dict:
    """Get portfolio summary.

    Returns:
        Portfolio summary including cash, positions, total value, and P&L.
    """
    summary = portfolio_service.get_portfolio_summary(portfolio_id)
    if not summary:
        return jsonify({"error": "Portfolio not found"}), 404
    return jsonify(summary)


@portfolio_api.route("/<portfolio_id>/performance")
def get_performance(portfolio_id: str) -> dict:
    """Get portfolio performance over a date range.

    Query Parameters:
        start_date (str): Start date in YYYY-MM-DD format (required)
        end_date (str): End date in YYYY-MM-DD format (required)

    Returns:
        Time series of total portfolio value.
    """
    start_date = request.args.get("start_date")
    end_date = request.args.get("end_date")
    if not start_date or not end_date:
        return jsonify({"error": "start_date and end_date are required"}), 400

    # Validate date format (basic)
    try:
        datetime.strptime(start_date, "%Y-%m-%d")
        datetime.strptime(end_date, "%Y-%m-%d")
    except ValueError:
        return jsonify({"error": "Dates must be in YYYY-MM-DD format"}), 400

    result = portfolio_service.get_portfolio_performance(portfolio_id, start_date, end_date)
    if not result:
        return jsonify({"error": "Portfolio not found"}), 404
    if "error" in result:
        return jsonify(result), 400
    return jsonify(result)


@portfolio_api.route("/list")
def list_portfolios() -> dict:
    """List all portfolios.

    Returns:
        List of portfolio summaries.
    """
    portfolios = portfolio_service.list_portfolios()
    return jsonify({"portfolios": portfolios})


@portfolio_api.route("/health")
def health() -> dict:
    """Portfolio API health check.

    Returns:
        Basic health status.
    """
    return jsonify({
        "status": "ok",
        "service": "portfolio",
        "timestamp": datetime.now().isoformat(),
        "portfolio_count": len(portfolio_service.list_portfolios())
    })