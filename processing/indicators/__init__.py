"""Indicator Library - Package Entry Point

Re-exports all indicator classes and utilities from submodules.
All indicators are auto-registered via decorators when imported.

Usage:
    from processing.indicators import IndicatorRegistry, RSI, MACD
    
    # Create indicator by name (auto-registered)
    rsi = IndicatorRegistry.create("rsi", period=14)
    
    # Or import directly
    from processing.indicators import RSI
    rsi = RSI(period=14)
"""

# Import base classes and utilities for convenience
from .base import BaseIndicator, IndicatorResult, IndicatorRegistry

# Pre-register common indicator names as aliases
SMA = "sma"
EMA = "ema"  
WMA = "wma"
MACD = "macd"
RSI = "rsi"
KDJ = "kdj"  # Stochastic Oscillator (KDJ)
CCI = "cci"
ATR = "atr"
BBANDS = "bbands"

# Auto-register all indicators on import by loading submodules
from . import moving_averages, trend, oscillators, volume
from .moving_averages import MovingAverage as SMA_Indicator
from .trend import MACD as MACD_Indicator, ADX as ADX_Indicator
from .oscillators import RSI as RSI_Indicator, StochasticOscillator as STOCH_Indicator
from .volume import OBV as OBV_Indicator, VWAP as VWAP_Indicator, MFI as MFI_Indicator
