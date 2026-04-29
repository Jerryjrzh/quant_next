from pathlib import Path
import os
from typing import List

def load_legacy_strategy(name: str) -> tuple[str, str] | tuple[None, None]:
    """Load strategy source code and path from quant_base.
  
    Args:
        name: Strategy name (e.g., 'abyss', 'ma13')
    Returns:
        (source_code, file_path) if found, else (None, None)
    """
    legacy_path = os.path.abspath(f"../quant_base/backend/strategies/{name}_strategy.py")
    if not os.path.exists(legacy_path):
        return None, None
    with open(legacy_path, "r", encoding="utf-8") as f:
        return f.read(), legacy_path

def test_strategy_compatibility():
    """Test legacy strategies against new architecture requirements."""
    strategies = [
        ("abyss_bottoming", "深渊筑底策略"),
        ("ma13_short_term", "MA13短线策略"),
    ]
    results = []
    for filename, name in strategies:
        code, path = load_legacy_strategy(filename)
        if not code:
            results.append((name, "❌ Not found"))
            continue
        try:
            globals = {
                "__name__": "__main__",
                "__file__": Path(path).absolute(),
                "os": os,
                "pd": __import__("pandas"),
                "np": __import__("numpy"),
            }
            exec(code, globals)
            results.append((name, "✅ Loaded successfully"))
        except Exception as e:
            results.append((name, f"❌ Load failed: {e}"))
    return results

if __name__ == "__main__":
    print("Running legacy strategy compatibility test...")
    results = test_strategy_compatibility()
    for name, result in results:
        print(f"{name}: {result}")
