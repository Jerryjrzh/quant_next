import json

# 默认策略配置模板，用于初始化
DEFAULT_STRATEGIES = {
    "abyss_v2": {
        "name": "深渊筑底V2",
        "version": "2.0",
        "enabled": True,
        "risk_level": "medium",
        "config": {
            "long_term_days": 400,
            "min_drop_percent": 0.40,
            "price_low_percentile": 0.35,
            "volume_ma_period": 20,
            "signal_strength_threshold": 70
        },
        "tags": ["value", "reversal"],
        "suitable_market": ["main_board"]
    },
    "ma13_short": {
        "name": "MA13短线策略",
        "version": "2.0",
        "enabled": True,
        "risk_level": "high",
        "config": {
            "ma_period": 13,
            "signal_window": 5,
            "min_volume_ratio": 1.5,
            "trend_filter_ma": 60
        },
        "tags": ["momentum", "short-term"],
        "suitable_market": ["main_board", "chi-next"]
    }
}

if __name__ == "__main__":
    with open("strategies.json", "w", encoding="utf-8") as f:
        json.dump(DEFAULT_STRATEGIES, f, ensure_ascii=False, indent=2)
    print("✅ strategies.json 已初始化完成")
