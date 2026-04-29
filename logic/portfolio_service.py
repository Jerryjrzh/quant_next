"""Portfolio Service Module

Manages portfolio operations: creating portfolios, adding/removing positions,
calculating portfolio value and performance.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Any
import pandas as pd
import numpy as np
from uuid import uuid4


@dataclass
class Position:
    """Represents a position in a portfolio."""
    symbol: str
    quantity: float  # number of shares
    avg_price: float  # average price paid per share
    # Optional: we could add timestamp, but for simplicity we keep it simple


@dataclass
class Portfolio:
    """A portfolio of positions and cash."""
    portfolio_id: str
    cash: float
    positions: Dict[str, Position] = field(default_factory=dict)
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)

    def total_cost(self) -> float:
        """Total cost of positions (quantity * avg_price)."""
        return sum(pos.quantity * pos.avg_price for pos in self.positions.values())

    def market_value(self, price_func) -> float:
        """Current market value of positions using a price function.
        
        Args:
            price_func: Callable that takes symbol and returns current price.
        """
        return sum(pos.quantity * price_func(pos.symbol) for pos in self.positions.values())

    def total_value(self, price_func) -> float:
        """Total portfolio value (cash + market value of positions)."""
        return self.cash + self.market_value(price_func)


class PortfolioService:
    """Service for managing portfolio operations.

    This service manages multiple portfolios (identified by portfolio_id).
    It depends on a data loader to fetch current and historical prices for valuation.
    """

    def __init__(self, data_loader: Any):
        """Initialize portfolio service.

        Args:
            data_loader: Data loader instance with method load_stock_data(symbol, start_date, end_date)
                         that returns a DataFrame with at least 'close' column.
        """
        self._data_loader = data_loader
        self._portfolios: Dict[str, Portfolio] = {}  # portfolio_id -> Portfolio

    def create_portfolio(self, initial_cash: float = 100000.0) -> str:
        """Create a new portfolio with initial cash.

        Args:
            initial_cash: Starting cash amount.

        Returns:
            portfolio_id: Unique identifier for the new portfolio.
        """
        portfolio_id = str(uuid4())
        portfolio = Portfolio(
            portfolio_id=portfolio_id,
            cash=initial_cash
        )
        self._portfolios[portfolio_id] = portfolio
        return portfolio_id

    def get_portfolio(self, portfolio_id: str) -> Optional[Portfolio]:
        """Get a portfolio by ID.

        Args:
            portfolio_id: Portfolio identifier.

        Returns:
            Portfolio object if found, else None.
        """
        return self._portfolios.get(portfolio_id)

    def add_position(self, portfolio_id: str, symbol: str, quantity: float,
                     price: Optional[float] = None) -> bool:
        """Add a position to a portfolio.

        If price is not provided, fetch the latest price for the symbol.

        Args:
            portfolio_id: Target portfolio.
            symbol: Stock symbol.
            quantity: Number of shares to add (positive for buy, negative for sell).
            price: Price per share. If None, fetch latest close price.

        Returns:
            True if successful, False if portfolio not found or insufficient cash for buy.
        """
        portfolio = self._get_portfolio(portfolio_id)
        if not portfolio:
            return False

        # Determine price
        if price is None:
            # Try to get latest price from data loader
            try:
                # Load recent data (e.g., last 1 day) to get close price
                df = self._data_loader.load_stock_data(symbol)
                if df is None or df.empty:
                    return False
                price = float(df['close'].iloc[-1])
            except Exception:
                return False

        cost = quantity * price
        if quantity > 0 and cost > portfolio.cash:
            # Not enough cash to buy
            return False

        # Update or create position
        if symbol in portfolio.positions:
            pos = portfolio.positions[symbol]
            # Weighted average price
            total_quantity = pos.quantity + quantity
            if total_quantity == 0:
                # Position closed
                del portfolio.positions[symbol]
            else:
                pos.avg_price = (pos.quantity * pos.avg_price + cost) / total_quantity
                pos.quantity = total_quantity
        else:
            if quantity == 0:
                return False  # No position to add
            portfolio.positions[symbol] = Position(
                symbol=symbol,
                quantity=quantity,
                avg_price=price
            )

        # Update cash
        portfolio.cash -= cost
        portfolio.updated_at = datetime.now()
        return True

    def remove_position(self, portfolio_id: str, symbol: str, quantity: float) -> bool:
        """Remove (sell) a quantity of a position.

        Args:
            portfolio_id: Target portfolio.
            symbol: Stock symbol.
            quantity: Number of shares to sell (positive).

        Returns:
            True if successful, False if portfolio not found, insufficient position, or quantity <= 0.
        """
        if quantity <= 0:
            return False
        return self.add_position(portfolio_id, symbol, -quantity)  # sell is negative quantity

    def get_portfolio_summary(self, portfolio_id: str) -> Optional[Dict[str, Any]]:
        """Get a summary of the portfolio.

        Args:
            portfolio_id: Portfolio identifier.

        Returns:
            Dictionary with portfolio summary, or None if not found.
        """
        portfolio = self._get_portfolio(portfolio_id)
        if not portfolio:
            return None

        # Define a price function that fetches latest close price
        def get_latest_price(sym: str) -> float:
            try:
                df = self._data_loader.load_stock_data(sym)
                if df is None or df.empty:
                    return 0.0
                return float(df['close'].iloc[-1])
            except Exception:
                return 0.0

        market_value = portfolio.market_value(get_latest_price)
        total_value = portfolio.total_value(get_latest_price)
        total_cost = portfolio.total_cost()
        pnl = total_value - (portfolio.cash + total_cost)  # Actually, total_cost is already subtracted from cash? Let's compute properly.
        # Actually, initial cash = current cash + total_cost of positions (at average price)
        # So total invested = initial_cash - portfolio.cash
        # But we don't store initial cash separately. We'll compute PNL as market_value - total_cost
        pnl = market_value - total_cost
        pnl_pct = (pnl / total_cost * 100) if total_cost != 0 else 0.0

        positions_summary = []
        for sym, pos in portfolio.positions.items():
            price = get_latest_price(sym)
            market_val = pos.quantity * price
            cost = pos.quantity * pos.avg_price
            pos_pnl = market_val - cost
            pos_pnl_pct = (pos_pnl / cost * 100) if cost != 0 else 0.0
            positions_summary.append({
                "symbol": sym,
                "quantity": pos.quantity,
                "avg_price": round(pos.avg_price, 4),
                "current_price": round(price, 2),
                "market_value": round(market_val, 2),
                "cost": round(cost, 2),
                "pnl": round(pos_pnl, 2),
                "pnl_pct": round(pos_pnl_pct, 2)
            })

        return {
            "portfolio_id": portfolio.portfolio_id,
            "cash": round(portfolio.cash, 2),
            "total_cost": round(total_cost, 2),
            "market_value": round(market_value, 2),
            "total_value": round(total_value, 2),
            "pnl": round(pnl, 2),
            "pnl_pct": round(pnl_pct, 2),
            "positions": positions_summary,
            "created_at": portfolio.created_at.isoformat(),
            "updated_at": portfolio.updated_at.isoformat()
        }

    def get_portfolio_performance(self, portfolio_id: str,
                                  start_date: str,
                                  end_date: str) -> Optional[Dict[str, Any]]:
        """Get portfolio performance over a date range.

        Calculates the total portfolio value (cash + positions) for each day in the range,
        assuming positions remain constant (no trading) and using historical close prices.

        Args:
            portfolio_id: Portfolio identifier.
            start_date: Start date in YYYY-MM-DD format.
            end_date: End date in YYYY-MM-DD format.

        Returns:
            Dictionary with dates and total values, or error.
        """
        portfolio = self._get_portfolio(portfolio_id)
        if not portfolio:
            return None

        # Get unique symbols in portfolio
        symbols = list(portfolio.positions.keys())
        if not symbols:
            # Only cash, value is constant
            date_range = pd.date_range(start=start_date, end=end_date, freq='D')
            values = [portfolio.cash] * len(date_range)
            return {
                "portfolio_id": portfolio.portfolio_id,
                "start_date": start_date,
                "end_date": end_date,
                "dates": [d.strftime("%Y-%m-%d") for d in date_range],
                "total_values": [round(v, 2) for v in values],
                "note": "No positions, only cash"
            }

        # Load historical data for all symbols
        # We'll load data for each symbol and align on dates
        all_data = {}
        for sym in symbols:
            try:
                df = self._data_loader.load_stock_data(sym, start_date=start_date, end_date=end_date)
                if df is None or df.empty:
                    # If no data, we cannot compute; return error
                    return {"error": f"No data available for symbol {sym} in the specified date range"}
                # We need a DataFrame with date index and close column
                df = df.set_index('date') if 'date' in df.columns else df
                all_data[sym] = df['close']
            except Exception as e:
                return {"error": f"Failed to load data for {sym}: {str(e)}"}

        # Combine into a single DataFrame with close prices for each symbol
        price_df = pd.DataFrame(all_data)
        # Fill forward missing values (if a symbol has missing days)
        price_df = price_df.fillna(method='ffill').fillna(method='bfill')

        # Ensure we have a date index
        if price_df.empty:
            return {"error": "No price data available for the given date range"}

        # Calculate portfolio value for each date: cash + sum(quantity * close_price)
        # Note: cash changes over time if we assume no trading, cash remains constant (no interest)
        # For simplicity, we assume cash does not earn interest and remains constant.
        # Positions value fluctuates with prices.
        portfolio_values = []
        for date in price_df.index:
            row = price_df.loc[date]
            positions_value = sum(
                portfolio.positions[sym].quantity * row[sym]
                for sym in symbols if sym in row and not pd.isna(row[sym])
            )
            total_value = portfolio.cash + positions_value
            portfolio_values.append(total_value)

        # Convert to list of dates and values
        dates = [d.strftime("%Y-%m-%d") for d in price_df.index]
        values = [round(v, 2) for v in portfolio_values]

        return {
            "portfolio_id": portfolio.portfolio_id,
            "start_date": start_date,
            "end_date": end_date,
            "dates": dates,
            "total_values": values
        }

    def list_portfolios(self) -> List[Dict[str, Any]]:
        """List all portfolios with basic info.

        Returns:
            List of dictionaries, each containing portfolio_id, cash, and number of positions.
        """
        return [
            {
                "portfolio_id": pid,
                "cash": round(portfolio.cash, 2),
                "num_positions": len(portfolio.positions),
                "created_at": portfolio.created_at.isoformat(),
                "updated_at": portfolio.updated_at.isoformat()
            }
            for pid, portfolio in self._portfolios.items()
        ]


def portfolio_service_factory(data_loader: Any) -> PortfolioService:
    """Factory function to create a PortfolioService instance.

    Args:
        data_loader: Data loader instance.

    Returns:
        PortfolioService instance.
    """
    return PortfolioService(data_loader)