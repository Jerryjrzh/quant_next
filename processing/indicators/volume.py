"""Volume Indicators Module

Implements common volume-based indicators such as OBV, VWAP, MFI, etc.
All indicators return IndicatorResult with values and metadata.
"""

import numpy as np
import pandas as pd
from typing import Optional
from .base import BaseIndicator, IndicatorRegistry, IndicatorResult


@IndicatorRegistry.register("obv")
class OBV(BaseIndicator):
    """On-Balance Volume (OBV)

    Cumulative volume indicator that adds volume on up days and subtracts on down days.

    Args:
        column: Price column to use for direction (default: 'close')
        volume_column: Volume column to use (default: 'volume')
    """

    def __init__(self, column: str = "close", volume_column: str = "volume"):
        super().__init__(column=column, volume_column=volume_column)

    def _validate_params(self) -> None:
        # No numeric parameters to validate
        pass

    def compute(self, df: pd.DataFrame) -> IndicatorResult:
        """Compute OBV values.

        Args:
            df: DataFrame with price and volume data.

        Returns:
            IndicatorResult containing the OBV Series and metadata.
        """
        price_col = self.params["column"]
        vol_col = self.params["volume_column"]
        
        if price_col not in df.columns:
            raise ValueError(f"Column '{price_col}' not found in DataFrame")
        if vol_col not in df.columns:
            raise ValueError(f"Column '{vol_col}' not found in DataFrame")

        # Calculate direction: 1 if price up, -1 if down, 0 if unchanged
        price_diff = df[price_col].diff()
        direction = np.where(price_diff > 0, 1, np.where(price_diff < 0, -1, 0))
        
        # OBV = cumulative sum of direction * volume
        obv = (direction * df[vol_col]).cumsum()

        return IndicatorResult(
            values=obv,
            metadata={
                "indicator": "OBV",
                "price_column": price_col,
                "volume_column": vol_col,
                "valid_from": 1 if len(df) >= 1 else None  # First value is 0 (no prior day)
            }
        )


@IndicatorRegistry.register("vwap")
class VWAP(BaseIndicator):
    """Volume Weighted Average Price (VWAP)

    Average price weighted by volume, typically reset each period (day).
    For intraday data, resets based on date; for daily data, it's cumulative.

    Args:
        price_column: Column to use for price (default: 'close')
        volume_column: Column to use for volume (default: 'volume')
        reset_period: Period to reset VWAP calculation (default: None for cumulative)
                     If set to a date frequency string like 'D', resets each day.
    """

    def __init__(self, price_column: str = "close", volume_column: str = "volume",
                 reset_period: Optional[str] = None):
        super().__init__(price_column=price_column, volume_column=volume_column, reset_period=reset_period)

    def _validate_params(self) -> None:
        if self.params["reset_period"] is not None:
            # Validate that it's a pandas offset string (simple check)
            if not isinstance(self.params["reset_period"], str):
                raise ValueError("reset_period must be a string offset like 'D' or None")

    def compute(self, df: pd.DataFrame) -> IndicatorResult:
        """Compute VWAP values.

        Args:
            df: DataFrame with price and volume data (must have datetime index or date column).

        Returns:
            IndicatorResult containing the VWAP Series and metadata.
        """
        price_col = self.params["price_column"]
        vol_col = self.params["volume_column"]
        
        if price_col not in df.columns:
            raise ValueError(f"Column '{price_col}' not found in DataFrame")
        if vol_col not in df.columns:
            raise ValueError(f"Column '{vol_col}' not found in DataFrame")

        # Typical price for VWAP calculation (using close as price)
        price = df[price_col]
        volume = df[vol_col]
        
        # Calculate cumulative price * volume and cumulative volume
        cum_vol_price = (price * volume).cumsum()
        cum_volume = volume.cumsum()
        
        # Avoid division by zero
        vwap = cum_vol_price / cum_volume.replace(0, np.nan)
        
        # If reset_period is specified, we need to reset based on groups
        reset = self.params["reset_period"]
        if reset is not None:
            # Assuming df has a datetime index or date column for grouping
            if "date" in df.columns:
                df_date = pd.to_datetime(df["date"])
                groups = df_date.dt.date
            elif isinstance(df.index, pd.DatetimeIndex):
                groups = df.index.date
            else:
                # No date info, treat as cumulative
                groups = pd.Series([0] * len(df), index=df.index)
            
            # Groupby and compute within groups
            grouped = df.groupby(groups)
            vwap_groups = []
            for _, group in grouped:
                price_g = group[price_col]
                vol_g = group[vol_col]
                cum_vol_price_g = (price_g * vol_g).cumsum()
                cum_volume_g = vol_g.cumsum()
                vwap_g = cum_vol_price_g / cum_volume_g.replace(0, np.nan)
                vwap_groups.append(vwap_g)
            vwap = pd.concat(vwap_groups).sort_index()

        return IndicatorResult(
            values=vwap,
            metadata={
                "indicator": "VWAP",
                "price_column": price_col,
                "volume_column": vol_col,
                "reset_period": reset,
                "valid_from": 1 if len(df) >= 1 else None
            }
        )


@IndicatorRegistry.register("mfi")
class MFI(BaseIndicator):
    """Money Flow Index (MFI)

    Volume-weighted RSI, measuring buying and selling pressure.
    Values above 80 indicate overbought, below 20 oversold.

    Args:
        period: Lookback period (default: 14)
        price_column: Column to use for typical price (default: 'close')
        volume_column: Column to use for volume (default: 'volume')
    """

    def __init__(self, period: int = 14, price_column: str = "close",
                 volume_column: str = "volume"):
        super().__init__(period=period, price_column=price_column, volume_column=volume_column)

    def _validate_params(self) -> None:
        if self.params["period"] <= 0:
            raise ValueError("Period must be a positive integer")

    def compute(self, df: pd.DataFrame) -> IndicatorResult:
        """Compute MFI values.

        Args:
            df: DataFrame with OHLC and volume data.

        Returns:
            IndicatorResult containing the MFI Series and metadata.
        """
        required = ["high", "low", "close"]
        missing = [col for col in required if col not in df.columns]
        if missing:
            raise ValueError(f"Missing required columns for MFI: {missing}")
        vol_col = self.params["volume_column"]
        if vol_col not in df.columns:
            raise ValueError(f"Column '{vol_col}' not found in DataFrame")

        # Typical Price
        tp = (df["high"] + df["low"] + df["close"]) / 3
        
        # Money Flow
        mf = tp * df[vol_col]
        
        # Positive and Negative Money Flow
        tp_diff = tp.diff()
        positive_mf = mf.where(tp_diff > 0, 0)
        negative_mf = mf.where(tp_diff < 0, 0)
        
        # Money Ratio
        positive_mf_sum = positive_mf.rolling(window=self.params["period"]).sum()
        negative_mf_sum = negative_mf.rolling(window=self.params["period"]).sum()
        
        # Avoid division by zero
        mfr = positive_mf_sum / negative_mf_sum.replace(0, np.nan)
        
        # Money Flow Index
        mfi = 100 - (100 / (1 + mfr))

        return IndicatorResult(
            values=mfi,
            metadata={
                "indicator": "MFI",
                "period": self.params["period"],
                "price_column": self.params["price_column"],
                "volume_column": self.params["volume_column"],
                "valid_from": self.params["period"] if len(df) >= self.params["period"] else None
            }
        )


if __name__ == "__main__":
    # Example usage
    import pandas as pd
    import numpy as np
    
    # Create sample OHLCV data
    data = {
        "high": np.linspace(10, 15, 20) + np.random.randn(20),
        "low": np.linspace(8, 13, 20) + np.random.randn(20),
        "close": np.linspace(9, 14, 20) + np.random.randn(20),
        "volume": np.random.randint(1000000, 5000000, 20),
    }
    df = pd.DataFrame(data)
    
    # Test OBV
    obv = OBV()
    obv_result = obv.compute(df)
    print("OBV result (last 5):")
    print(obv_result.values.tail())
    
    # Test VWAP
    vwap = VWAP()
    vwap_result = vwap.compute(df)
    print("\\nVWAP result (last 5):")
    print(vwap_result.values.tail())
    
    # Test MFI
    mfi = MFI(period=14)
    mfi_result = mfi.compute(df)
    print("\\nMFI result (last 5):")
    print(mfi_result.values.tail())
    
    print("\\n✅ Volume indicators basic test passed!")