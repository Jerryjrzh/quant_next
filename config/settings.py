"""
Settings Module - Global Configuration Management

This module handles loading and validating all system configurations.
It supports environment variable overrides and provides type-safe access to settings.
"""

import os
from pathlib import Path
from typing import Any, Dict, Optional
import json
from pydantic import BaseModel, Field, ValidationError


class MarketFiltersConfig(BaseModel):
    valid_prefixes: Dict[str, list[str]] = {
        "sh": ["600", "601", "603", "605", "688"],
        "sz": ["000", "001", "002", "003", "300"]
    }
    exclude_st: bool = True
    exclude_delisted: bool = True
    min_market_cap: int = 500_000_000  # 5亿
    min_daily_volume: int = 10_000_000 # 1000万


class OutputSettingsConfig(BaseModel):
    save_detailed_analysis: bool = True
    generate_charts: bool = False
    export_formats: list[str] = ["json", "txt", "csv"]
    max_signals_per_strategy: int = 50


class FrontendSettingsConfig(BaseModel):
    default_timeframe: str = "daily"
    default_adjustment: str = "forward"
    chart_data_points: int = 60
    auto_refresh_interval: int = 300_000  # ms (5 minutes)
    enable_real_time: bool = False


class Settings(BaseModel):
    """Global System Settings

    Loaded from config.json with environment variable overrides.
    All fields have defaults for zero-config startup.
    """
    version: str = "2.0.0"
    env: str = Field("development", pattern="^(development|staging|production)$")
    debug: bool = True
    log_level: str = "INFO"

    app: Dict[str, Any] = {
        "host": "127.0.0.1",
        "port": 5000,
        "max_concurrent_requests": 10,
        "request_timeout": 30,
    }

    data: Dict[str, Any] = {
        "base_path": os.environ.get("QUANT_DATA_PATH", "/home/hypnosis/.local/share/tdxcfv/drive_c/tc/vipdoc"),
        "cache_dir": "analysis_cache",
        "default_data_length": 500,
        "enable_parallel_loading": True,
    }

    strategies: Dict[str, Any] = {}  # Loaded from strategies.json separately

    market_filters: MarketFiltersConfig = Field(default_factory=MarketFiltersConfig)
    output: OutputSettingsConfig = Field(default_factory=OutputSettingsConfig)
    frontend: FrontendSettingsConfig = Field(default_factory=FrontendSettingsConfig)


class SettingsManager:
    """Singleton Configuration Manager

    Handles loading, validation, and access to all system settings.
    Supports environment variable overrides for deployment flexibility.
    """
    _instance: Optional["SettingsManager"] = None
    CONFIG_FILE: Path = Path(__file__).parent / "settings.json"

    def __new__(cls) -> "SettingsManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self.settings: Settings = Settings()
        self.load_from_file()
        self._apply_env_overrides()
        self._initialized = True

    def load_from_file(self) -> None:
        """Load settings from JSON file with validation."""
        if not self.CONFIG_FILE.exists():
            return

        try:
            with open(self.CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.settings = Settings(**data)
        except Exception as e:
            raise ConfigError(f"Failed to load config from {self.CONFIG_FILE}: {e}")

    def _apply_env_overrides(self) -> None:
        """Override settings with environment variables where available.

        Environment variables starting with QUANT_ will override corresponding settings.
        Example: QUANT_DEBUG=false overrides settings.debug = False

        For nested settings, use dot notation in the env var name (converted to underscores):
        QUANT_APP__PORT=8080  -> app['port'] = 8080
        """
        prefix = "QUANT_"
        for key, value in os.environ.items():
            if not key.startswith(prefix):
                continue

            setting_key = key[len(prefix):].lower()

            # Handle nested settings (double underscore convention)
            if "__" in setting_key:
                section, field = setting_key.split("__", 1)
                try:
                    current_val = getattr(self.settings, section)
                    if isinstance(current_val, dict):
                        # Convert type based on existing value
                        existing = current_val.get(field)
                        typed_value = self._convert_type(existing, value)
                        current_val[field] = typed_value
                    elif hasattr(current_val, "model_copy"):
                        # Pydantic model - use model_copy with update
                        updated = current_val.model_copy(update={field: self._convert_type(getattr(current_val, field), value)})
                        setattr(self.settings, section, updated)
                except (AttributeError, ValueError):
                    pass
            else:
                # Top-level setting
                try:
                    if hasattr(self.settings, setting_key):
                        current_val = getattr(self.settings, setting_key)
                        typed_value = self._convert_type(current_val, value)
                        setattr(self.settings, setting_key, typed_value)
                except (AttributeError, ValueError):
                    pass

    def _convert_type(self, original: Any, value: str) -> Any:
        """Convert string environment variable to match original type."""
        if isinstance(original, bool):
            return value.lower() in ("true", "1", "yes", "on")
        elif isinstance(original, int):
            try:
                return int(value)
            except ValueError:
                return original
        elif isinstance(original, float):
            try:
                return float(value)
            except ValueError:
                return original
        elif isinstance(original, list):
            return [item.strip() for item in value.split(",")]
        return value

    def get(self, key: str, default: Any = None) -> Any:
        """Get a setting value by dot notation."""
        parts = key.split(".")
        current = self.settings
        try:
            for part in parts:
                if isinstance(current, dict):
                    current = current[part]
                else:
                    current = getattr(current, part)
            return current
        except (KeyError, AttributeError):
            return default

    def __getattr__(self, name: str) -> Any:
        """Delegate attribute access to the underlying settings object."""
        try:
            return getattr(self.settings, name)
        except AttributeError:
            raise AttributeError(f"'SettingsManager' has no attribute '{name}'") from None

    def set(self, key: str, value: Any) -> None:
        """Set a setting value and persist to file."""
        parts = key.split(".")
        if len(parts) == 1:
            setattr(self.settings, parts[0], value)
        elif len(parts) == 2:
            section = getattr(self.settings, parts[0])
            if isinstance(section, dict):
                section[parts[1]] = value
        else:
            raise ConfigError("Only single-level setting updates supported")
        self.save()

    def save(self) -> None:
        """Persist current settings to file."""
        with open(self.CONFIG_FILE, "w", encoding="utf-8") as f:
            f.write(self.settings.model_dump_json(indent=2))


class ConfigError(Exception):
    """Configuration related errors."""
    pass


settings = SettingsManager()  # Singleton instance
