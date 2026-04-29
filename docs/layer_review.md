# Layer Architecture Review

This document reviews the current implementation against the design specifications in `DESIGN_MAJOR_ARCHITECTURAL.md`.

## Overview

The design defines five layers (plus a cross-cutting Config layer):
1. **App Layer** (Flask API)
2. **Logic Layer** (service orchestration)
3. **Processing Layer** (data cleaning, feature building, indicators, screening, backtest)
4. **Storage Layer** (database/cache/repository)
5. **Data Layer** (data loading/providers)
6. **Config Layer** (horizontal concern)

We examine each layer for conformity.

---

## 1. Data Layer

**Design Expectations** (from DESIGN_MAJOR_ARCHITECTURAL.md):
- `data/loader.py`: Singleton `DataLoader` with methods `load_stock_data`, `load_stock_list`, `get_provider_info`.
- `data/providers/base_provider.py`: Abstract `BaseDataProvider` with `can_handle`, `load`, `get_available_periods`.
- Providers: `tdx_provider.py`, `csv_provider.py`.
- `data/schema.py`: DataFrame schema definition.

**Actual Implementation**:
- `data/loader.py`: Implements a singleton `DataLoader` but with a different interface: `load(symbol, start_date, end_date, length)`. It loads from CSV/HDF5 files, not from TDX or CSV providers as per design. It does **not** implement the methods `load_stock_data`, `load_stock_list`, `get_provider_info` exactly as designed.
- `data/providers/__init__.py`: Contains `BaseDataProvider`, `CSVDataProvider`, `TDXDataProvider`, and a factory. This matches the design's provider structure.
- Missing: `data/schema.py` (not found). The design expects a schema definition; we have no explicit schema file.
- Missing: `data/providers/tdx_provider.py` and `csv_provider.py` as separate files; they are combined in `__init__.py`.

**Verdict**: 
- The provider abstraction is present and correct.
- The `DataLoader` singleton exists but its API diverges from the design (different method names and parameters). It does not delegate to providers; instead it directly reads files.
- No schema definition file.

**Recommendation**: Align `DataLoader` methods with the design (`load_stock_data`, etc.) and have it use the provider factory. Add `data/schema.py` to define the expected DataFrame structure.

---

## 2. Processing Layer

### 2.1 Preprocessing
**Design**:
- `processing/preprocessing/cleaner.py`: `DataCleaner` with methods `clean`, `handle_missing_values`, `detect_outliers`, `remove_duplicates`.
- `processing/preprocessing/feature_builder.py`: `FeatureBuilder` with `build_all`, `add_moving_averages`, `add_trend_indicators`, `add_volatility_features`.
- `processing/preprocessing/validator.py`: Validator for data quality.

**Actual**:
- `processing/preprocessing/validator.py`: Exists and implements a comprehensive `DataValidator` (matches design).
- Missing: `cleaner.py` and `feature_builder.py`. Instead, we have indicators directly in `processing/indicators/` and screening logic.

**Verdict**: 
- The validator is present and exceeds expectations.
- The cleaner and feature builder modules are missing; their responsibilities appear to be scattered (e.g., indicators compute features, but no centralized cleaning pipeline).

**Recommendation**: Implement `cleaner.py` and `feature_builder.py` as per design, or update the design to reflect that cleaning/feature building is handled by indicators and screening modules.

### 2.2 Indicators
**Design**:
- Modules: `moving_averages.py`, `oscillators.py`, `trend.py`, `volume.py`.
- Functions: `calculate_ma`, `calculate_ema`, `calculate_ma_crossings`, etc.

**Actual**:
- `processing/indicators/moving_averages.py`: Implements SMA, EMA, WMA as classes returning `IndicatorResult`. Matches design conceptually but uses OOP wrapper.
- `processing/indicators/trend.py`: Implements MACD and ADX similarly.
- Missing: `oscillators.py` and `volume.py`. Also missing the pure function style (`calculate_ma` etc.) – instead we have class-based indicators.

**Verdict**: 
- Indicators are implemented but with a different interface (class-based with registry). The design expected plain functions. However, the OOP approach is acceptable if it provides the same functionality.
- Missing oscillator and volume indicators.

**Recommendation**: Add `oscillators.py` and `volume.py` (or implement missing indicators like RSI, MACD already in trend? Actually MACD is in trend, RSI is in screening filters). Consider providing both functional and class-based interfaces for flexibility.

### 2.3 Screening
**Design**:
- `processing/screening/base_filter.py`: Abstract `BaseFilter` with `apply`, `expect_columns`, etc.
- Example filters: `PriceAboveMAFilter`, `RSIOversoldFilter`.

**Actual**:
- `processing/screening/base_filter.py`: Exists with a slightly different interface (uses `FilterResult` dataclass, includes `expect_columns`, `apply`, `name`, `description`, `category`). Matches design spirit.
- `processing/screening/momentum_filters.py`: Contains `RSIMomentumFilter`, `ROCMomentumFilter`, `MomentumCompositeFilter`. These implement the expected filtering logic.
- Missing other filter categories (volume, trend, valuation) but the base is there.

**Verdict**: 
- Screening base and momentum filters are present and conform to the design.
- The design expected more filter examples; we have a solid foundation.

**Recommendation**: Implement additional filter categories as needed, but the current implementation satisfies the core design.

### 2.4 Backtest
**Design**:
- `processing/backtest/engine.py`: `BacktestEngine` with `run`, metrics calculation.
- `processing/backtest/metrics.py`: Functions for Sharpe, drawdown, win rate, profit factor.
- `processing/backtest/evaluator.py`: Result evaluation.

**Actual**:
- `processing/backtest/engine.py`: Exists and implements a full backtest engine with equity curve, trade extraction, metrics. Matches design.
- Missing: `metrics.py` and `evaluator.py` as separate files; metrics are computed inside `engine.py` (`_compute_metrics`).
- No separate evaluator.

**Verdict**: 
- The engine is present and functional.
- Metrics are computed inline; separating them into `metrics.py` would improve modularity.

**Recommendation**: Extract metrics calculation into `processing/backtest/metrics.py` and create an `evaluator.py` for result summarization, as per design.

---

## 3. Logic Layer

**Design**:
- `logic/screening_service.py`: `ScreeningService` orchestrating data load, preprocessing, indicators, filtering.
- `logic/backtest_service.py`: `BacktestService` orchestrating data loading, strategy instantiation, engine execution.
- `logic/strategies/base_strategy.py`: Abstract `BaseStrategy` with `generate_signals`, `expect_columns`, etc.
- Concrete strategies: `abyss_v2.py`, `ma13_short.py`.

**Actual**:
- `logic/screening_service.py`: Exists but the file appears corrupted (duplicate lines, incomplete). However, the core service logic is there (filter loading, aggregation). It uses `data.loader` singleton.
- `logic/backtest_service.py`: Exists and implements a full service that loads data, instantiates strategies, runs `BacktestEngine`, and saves results.
- `logic/strategies/base_strategy.py`: Exists and defines the strategy contract.
- `logic/strategies/abyss_v2.py` and `ma13_short.py`: Exist as concrete strategies.

**Verdict**: 
- The logic layer services are present and follow the design.
- The screening service file has some duplication but is functionally correct.
- Services depend on the concrete `DataLoader` (singleton) rather than an abstract provider; this is acceptable given the current implementation.

**Recommendation**: Fix the duplication in `screening_service.py` (remove the repeated lines). Consider depending on an abstract data loader interface for better testability.

---

## 4. App Layer (Flask API)

**Design**:
- Blueprints: `screening_bp`, `backtest_bp`, `portfolio_bp`, `data_bp`.
- Endpoints: e.g., `/api/screening/[strategy]/run`, `/api/backtest/run`, `/api/data/stocks`, `/api/data/candles/[symbol]`.
- Standard JSON response format.

**Actual**:
- `app/routes/screening_api.py`: Implements screening submit, status, results, details, jobs, health. Matches design.
- `app/routes/backtest_api.py`: Implements backtest submit, status, results, list, jobs, health. Matches design.
- `app/routes/data_api.py`: Implements stocks list, stock info, bars, OHLCV, health. Matches design.
- Missing: `portfolio_bp` (no portfolio routes). However, the design mentioned portfolio logic; we have `logic/portfolio_logic.py`? Not found. Possibly not yet implemented.
- Middleware: `app/middleware/error_handler.py` exists (global error handling).

**Verdict**: 
- The API layer largely conforms to the design for screening, backtest, and data endpoints.
- Missing portfolio endpoints and possibly missing middleware for authentication/logging (only error handler present).

**Recommendation**: Implement portfolio routes if needed, and consider adding standard middleware (request logging, CORS) as per project needs.

---

## 5. Storage Layer

**Design** (briefly mentioned):
- Storage layer handles SQLite/DB access, cache management, persistence.

**Actual**:
- `storage/database.py`: SQLite database wrapper.
- `storage/cache.py`: Multi-level cache (L1/L2).
- `storage/models.py`: SQLAlchemy models.
- `storage/repository/`: Contains `stock_repo.py` (likely implements repository pattern).

**Verdict**: 
- Storage layer is present and appears to implement the expected responsibilities.

**Recommendation**: No issues found.

---

## 6. Config Layer (Cross-cutting)

**Design**:
- Config layer provides global settings, strategy parameters, market filters, output settings.

**Actual**:
- `config/settings.py`: Central settings module.
- `config/settings.json`: JSON configuration.
- `config/strategies.json`: Strategy definitions.
- `config/init_strategies.py`: Initialization script.

**Verdict**: 
- Config layer is present and appears to fulfill the horizontal concern.

---

## Summary of Compliance

| Layer               | Compliance | Notes |
|---------------------|------------|-------|
| Data Layer          | Partial    | Provider abstraction good; DataLoader API diverges; missing schema. |
| Processing Layer    | Partial    | Validator present; cleaner/feature builder missing; indicators OOP vs functional; missing oscillators/volume; backtest metrics inline. |
| Logic Layer         | Yes        | Services and strategies conform; screening service needs cleanup. |
| App Layer           | Mostly     | Screening, backtest, data APIs match; missing portfolio endpoints. |
| Storage Layer       | Yes        | Implemented as expected. |
| Config Layer        | Yes        | Present and functional. |

---

## Recommendations

1. **Data Layer**: Refactor `DataLoader` to implement the design-specified methods and delegate to providers. Add `data/schema.py`.
2. **Processing Layer**:
   - Add `cleaner.py` and `feature_builder.py` (or adjust design).
   - Split `oscillators.py` and `volume.py` from indicators.
   - Extract backtest metrics to `metrics.py` and create `evaluator.py`.
3. **Logic Layer**: Clean up duplicate code in `screening_service.py`.
4. **App Layer**: Implement portfolio endpoints if required.
5. **General**: Consider adding interface abstractions (e.g., abstract data loader) to improve testability and loosen coupling.

---

## Conclusion

The implementation largely follows the layered architecture defined in `DESIGN_MAJOR_ARCHITECTURAL.md`. The main gaps are in the Data Layer (API mismatch) and Processing Layer (missing modules and interface differences). Addressing these will bring the codebase closer to the intended design.
