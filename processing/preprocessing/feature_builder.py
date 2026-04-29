"""Feature Builder Module

Constructs common financial features from raw OHLCV data.
Provides methods to add moving averages, trend indicators, volatility features, etc.
"""

from typing import List, Dict, Any, Optional
import pandas as pd
import numpy as np
from processing.indicators.moving_averages import MovingAverage, ExponentialMovingAverage, WeightedMovingAverage
from processing.indicators.trend import MACD, ADX


class FeatureBuilder:
    """Builds features for financial time series data.

    Provides a convenient interface to add technical indicator features
    to OHLCV DataFrames.
    """

    def __init__(self):
        pass

    def build_all(self, df: pd.DataFrame,
                  ma_windows: List[int] = [5, 10, 20, 50],
                  ema_windows: List[int] = [5, 10, 20, 50],
                  macd_fast: int = 12,
                  macd_slow: int = 26,
                  macd_signal: int = 9,
                  adx_period: int = 14) -> pd.DataFrame:
        """Build a comprehensive set of features.

        Args:
            df: Input OHLCV DataFrame
            ma_windows: List of windows for SMA
            ema_windows: List of windows for EMA
            macd_fast: Fast EMA period for MACD
            macd_slow: Slow EMA period for MACD
            macd_signal: Signal period for MACD
            adx_period: Period for ADX

        Returns:
            DataFrame with added feature columns
        """
        # Make a copy to avoid modifying original
        featured = df.copy()
        
        # Add moving averages
        featured = self.add_moving_averages(featured, ma_windows, ema_windows)
        
        # Add trend indicators
        featured = self.add_trend_indicators(featured, macd_fast, macd_slow, macd_signal, adx_period)
        
        # Add volatility features (placeholder until we have volume/oscillators)
        featured = self.add_volatility_features(featured)
        
        return featured

    def add_moving_averages(self, df: pd.DataFrame,
                            ma_windows: List[int],
                            ema_windows: List[int]) -> pd.DataFrame:
        """Add Simple and Exponential Moving Average features.

        Args:
            df: Input DataFrame
            ma_windows: List of SMA periods
            ema_windows: List of EMA periods

        Returns:
            DataFrame with added SMA and EMA columns
        """
        featured = df.copy()
        
        # Add SMA columns
        for window in ma_windows:
            sma = MovingAverage(period=window, column='close')
            sma_result = sma.compute(featured)
            featured[f'SMA_{window}'] = sma_result.values
        
        # Add EMA columns
        for window in ema_windows:
            ema = ExponentialMovingAverage(period=window, column='close')
            ema_result = ema.compute(featured)
            featured[f'EMA_{window}'] = ema_result.values
            
        return featured

    def add_trend_indicators(self, df: pd.DataFrame,
                             macd_fast: int = 12,
                             macd_slow: int = 26,
                             macd_signal: int = 9,
                             adx_period: int = 14) -> pd.DataFrame:
        """Add trend following indicators: MACD and ADX.

        Args:
            df: Input DataFrame
            macd_fast: Fast EMA period for MACD
            macd_slow: Slow EMA period for MACD
            macd_signal: Signal period for MACD
            adx_period: Period for ADX

        Returns:
            DataFrame with added MACD and ADX columns
        """
        featured = df.copy()
        
        # MACD
        macd = MACD(fast_period=macd_fast, slow_period=macd_slow, signal_period=macd_signal, column='close')
        macd_result = macd.compute(featured)
        # macd_result.values is a DataFrame with macd, signal, hist
        featured['MACD'] = macd_result.values['macd']
        featured['MACD_signal'] = macd_result.values['signal']
        featured['MACD_hist'] = macd_result.values['hist']
        
        # ADX
        adx = ADX(period=adx_period)
        adx_result = adx.compute(featured)
        # adx_result.values is a DataFrame with adx, plus_di, minus_di
        featured['ADX'] = adx_result.values['adx']
        featured['ADX_plus_di'] = adx_result.values['plus_di']
        featured['ADX_minus_di'] = adx_result.values['minus_di']
        
        return featured

    def add_volatility_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """Add volatility-based features.

        Currently implements:
        - Bollinger Bands (20, 2)
        - Average True Range (ATR, 14)
        - Historical Volatility (rolling std of returns)

        Args:
            df: Input DataFrame

        Returns:
            DataFrame with added volatility columns
        """
        featured = df.copy()
        
        # Bollinger Bands (20, 2)
        window = 20
        num_std = 2
        sma = featured['close'].rolling(window=window).mean()
        std = featured['close'].rolling(window=window).std()
        featured['BBL'] = sma - (std * num_std)  # Lower band
        featured['BBM'] = sma                    # Middle band
        featured['BBU'] = sma + (std * num_std)  # Upper band
        featured['BBB'] = (featured['close'] - featured['BBL']) / (featured['BBU'] - featured['BBL'])  # Band width percent
        
        # Average True Range (ATR)
        high = featured['high']
        low = featured['low']
        close = featured['close']
        tr1 = high - low
        tr2 = (high - close.shift()).abs()
        tr3 = (low - close.shift()).abs()
        tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
        atr = tr.rolling(window=14).mean()
        featured['ATR_14'] = atr
        
        # Historical Volatility (annualized)
        returns = featured['close'].pct_change()
        vol = returns.rolling(window=20).std() * np.sqrt(252)  # Annualized
        featured['HV_20'] = vol
        
        return featured


if __name__ == "__main__":
    # Example usage
    import pandas as pd
    import numpy as np
    
    # Create sample OHLCV data
    data = {
        "date": pd.to_datetime([f"2024-01-{i:02d}" for i in range(1, 21)]),
        "open": np.linspace(10, 15, 20) + np.random.randn(20),
        "high": np.linspace(10.5, 15.5, 20) + np.random.randn(20),
        "low": np.linspace(9.5, 14.5, 20) + np.random.randn(20),
        "close": np.linspace(10.3, 15.3, 20) + np.random.randn(20),
        "volume": np.random.randint(1000000, 5000000, 20),
    }
    df = pd.DataFrame(data)
    
    builder = FeatureBuilder()
    featured_df = builder.build_all(df)
    
    print("Original columns:", df.columns.tolist())
    print("Featured columns:", featured_df.columns.tolist())
    print("\\nFirst few rows:")
    print(featured_df.head())
    
    # Verify some features exist
    assert 'SMA_5' in featured_df.columns
    assert 'EMA_10' in featured_df.columns
    assert 'MACD' in featured_df.columns
    assert 'ADX' in featured_df.columns
    assert 'BBL' in featured_df.columns
    assert 'ATR_14' in featured_df.columns
    assert 'HV_20' in featured_df.columns
    
    print("\\n✅ FeatureBuilder basic test passed!")