"""Oscillator Indicators Module

Implements common oscillator indicators such as RSI, Stochastic, CCI, etc.
All indicators return IndicatorResult with values and metadata.
"""

import numpy as np
import pandas as pd
from typing import Optional
from .base import BaseIndicator, IndicatorRegistry, IndicatorResult


@IndicatorRegistry.register("rsi")
class RSI(BaseIndicator):
    """Relative Strength Index (RSI)

    Measures the speed and change of price movements on a scale of 0 to 100.
    Typically used to identify overbought (>70) and oversold (<30) conditions.

    Args:
        period: Lookback period for RSI calculation (default: 14)
        column: Column to use for calculation (default: 'close')
    """

    def __init__(self, period: int = 14, column: str = "close"):
        super().__init__(period=period, column=column)

    def _validate_params(self) -> None:
        if self.params["period"] <= 0:
            raise ValueError("Period must be a positive integer")

    def compute(self, df: pd.DataFrame) -> IndicatorResult:
        """Compute RSI values.

        Args:
            df: DataFrame with price data (must contain 'column' column).

        Returns:
            IndicatorResult containing the RSI Series and metadata.
        """
        column = self.params["column"]
        if column not in df.columns:
            raise ValueError(f"Column '{column}' not found in DataFrame")

        # Calculate price changes
        delta = df[column].diff()

        # Separate gains and losses
        gain = delta.clip(lower=0)
        loss = -delta.clip(upper=0)

        # Calculate average gain and loss over period
        avg_gain = gain.ewm(alpha=1/self.params["period"], adjust=False).mean()
        avg_loss = loss.ewm(alpha=1/self.params["period"], adjust=False).mean()

        # Calculate RS and RSI
        rs = avg_gain / avg_loss
        rsi = 100 - (100 / (1 + rs))

        return IndicatorResult(
            values=rsi,
            metadata={
                "indicator": "RSI",
                "period": self.params["period"],
                "column": column,
                "valid_from": self.params["period"] if len(df) >= self.params["period"] else None
            }
        )


@IndicatorRegistry.register("stoch")
class StochasticOscillator(BaseIndicator):
    """Stochastic Oscillator

    Compares a security's closing price to its price range over a given period.
    Consists of %K (fast) and %D (slow) lines.

    Args:
        k_period: Lookback period for %K (default: 14)
        d_period: Smoothing period for %D (default: 3)
        column: Column to use for calculation (default: 'close')
    """

    def __init__(self, k_period: int = 14, d_period: int = 3,
                 column: str = "close"):
        super().__init__(k_period=k_period, d_period=d_period, column=column)

    def _validate_params(self) -> None:
        if self.params["k_period"] <= 0 or self.params["d_period"] <= 0:
            raise ValueError("Periods must be positive integers")

    def compute(self, df: pd.DataFrame) -> IndicatorResult:
        """Compute Stochastic Oscillator values.

        Args:
            df: DataFrame with OHLC data (must contain 'high', 'low', 'close' columns).

        Returns:
            IndicatorResult containing a DataFrame with %K and %D columns.
        """
        required = ["high", "low", "close"]
        missing = [col for col in required if col not in df.columns]
        if missing:
            raise ValueError(f"Missing required columns for Stochastic: {missing}")

        low_min = df["low"].rolling(window=self.params["k_period"]).min()
        high_max = df["high"].rolling(window=self.params["k_period"]).max()

        # Avoid division by zero
        denominator = high_max - low_min
        denominator = denominator.replace(0, np.nan)

        k_percent = 100 * (df["close"] - low_min) / denominator
        d_percent = k_percent.rolling(window=self.params["d_period"]).mean()

        result_df = pd.DataFrame({
            "STOCH_K": k_percent,
            "STOCH_D": d_percent
        }, index=df.index)

        return IndicatorResult(
            values=result_df,
            metadata={
                "indicator": "STOCH",
                "k_period": self.params["k_period"],
                "d_period": self.params["d_period"],
                "valid_from": self.params["k_period"] + self.params["d_period"] - 2 if len(df) >= self.params["k_period"] + self.params["d_period"] - 1 else None
            }
        )


@IndicatorRegistry.register("cci")
class CCI(BaseIndicator):
    """Commodity Channel Index (CCI)

    Identifies cyclical trends in commodities, equities, and currencies.
    Typically values above +100 indicate strong uptrends, below -100 strong downtrends.

    Args:
        period: Lookback period (default: 20)
        column: Column to use for calculation (default: 'close')
        constant: Scaling constant (default: 0.015)
    """

    def __init__(self, period: int = 20, column: str = "close", constant: float = 0.015):
        super().__init__(period=period, column=column, constant=constant)

    def _validate_params(self) -> None:
        if self.params["period"] <= 0:
            raise ValueError("Period must be a positive integer")
        if self.params["constant"] <= 0:
            raise ValueError("Constant must be positive")

    def compute(self, df: pd.DataFrame) -> IndicatorResult:
        """Compute CCI values.

        Args:
            df: DataFrame with OHLC data (must contain 'high', 'low', 'close' columns).

        Returns:
            IndicatorResult containing the CCI Series and metadata.
        """
        required = ["high", "low", "close"]
        missing = [col for col in required if col not in df.columns]
        if missing:
            raise ValueError(f"Missing required columns for CCI: {missing}")

        # Typical Price
        tp = (df["high"] + df["low"] + df["close"]) / 3

        # Moving average of TP
        tp_ma = tp.rolling(window=self.params["period"]).mean()

        # Mean deviation
        md = tp.rolling(window=self.params["period"]).apply(
            lambda x: np.mean(np.abs(x - x.mean())), raw=True
        )

        # Avoid division by zero
        md = md.replace(0, np.nan)

        cci = (tp - tp_ma) / (self.params["constant"] * md)

        return IndicatorResult(
            values=cci,
            metadata={
                "indicator": "CCI",
                "period": self.params["period"],
                "column": column,
                "constant": self.params["constant"],
                "valid_from": self.params["period"] if len(df) >= self.params["period"] else None
            }
        )


@IndicatorRegistry.register("williams_r")
class WilliamsR(BaseIndicator):
    """Williams %R

    Momentum indicator measuring overbought/oversold levels.
    Similar to Stochastic but inverted scale (-100 to 0).

    Args:
        period: Lookback period (default: 14)
        column: Column to use for calculation (default: 'close')
    """

    def __init__(self, period: int = 14, column: str = "close"):
        super().__init__(period=period, column=column)

    def _validate_params(self) -> None:
        if self.params["period"] <= 0:
            raise ValueError("Period must be a positive integer")

    def compute(self, df: pd.DataFrame) -> IndicatorResult:
        """Compute Williams %R values.

        Args:
            df: DataFrame with OHLC data (must contain 'high', 'low', 'close' columns).

        Returns:
            IndicatorResult containing the Williams %R Series and metadata.
        """
        required = ["high", "low", "close"]
        missing = [col for col in required if col not in df.columns]
        if missing:
            raise ValueError(f"Missing required columns for Williams %R: {missing}")

        highest_high = df["high"].rolling(window=self.params["period"]).max()
        lowest_low = df["low"].rolling(window=self.params["period"]).min()

        # Avoid division by zero
        denominator = highest_high - lowest_low
        denominator = denominator.replace(0, np.nan)

        williams_r = -100 * (highest_high - df["close"]) / denominator

        return IndicatorResult(
            values=williams_r,
            metadata={
                "indicator": "WILLIAMS_R",
                "period": self.params["period"],
                "column": column,
                "valid_from": self.params["period"] if len(df) >= self.params["period"] else None
            }
        )


if __name__ == "__main__":
    # Example usage
    import pandas as pd
    import numpy as np
    
    # Create sample OHLC data
    data = {
        "high": np.linspace(10, 15, 20) + np.random.randn(20),
        "low": np.linspace(8, 13, 20) + np.random.randn(20),
        "close": np.linspace(9, 14, 20) + np.random.randn(20),
    }
    df = pd.DataFrame(data)
    
    # Test RSI
    rsi = RSI(period=14)
    rsi_result = rsi.compute(df)
    print("RSI result (last 5):")
    print(rsi_result.values.tail())
    
    # Test Stochastic
    stoch = StochasticOscillator(k_period=14, d_period=3)
    stoch_result = stoch.compute(df)
    print("\\nStochastic result (last 5):")
    print(stoch_result.values.tail())
    
    # Test CCI
    cci = CCI(period=20)
    cci_result = cci.compute(df)
    print("\\nCCI result (last 5):")
    print(cci_result.values.tail())
    
    # Test Williams %R
    willr = WilliamsR(period=14)
    willr_result = willr.compute(df)
    print("\\nWilliams %R result (last 5):")
    print(willr_result.values.tail())
    
    print("\\n✅ Oscillator indicators basic test passed!")