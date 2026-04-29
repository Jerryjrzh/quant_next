# tests/verification/full_screening.py
from logic.screening_service import ScreeningService, screening_service_factory
from data.loader import DataLoader

def test_full_screening():
    print("🚀 Starting Full Data Screening Verification...")
    
    config = {
        "mode": "weighted",
        "min_score": 0.6,
        "filters": [
            {"type": "rsi", "weight": 0.5, "params": {"period": 14}},
            {"type": "roc", "weight": 0.5, "params": {"period": 20}}
        ]
    }
    service = screening_service_factory(config)
    loader = DataLoader()  # 使用真实加载器，读取 sample_data/ 下的 CSV

    symbols = ["000001", "000034", "600519"]
    result = service.screen(symbols)
    
    print("\n" + "="*60)
    print(f"📊 SCREENING RESULTS")
    print("="*60)
    print(f"Timestamp:     {result['timestamp']}")
    print(f"Duration:      {result['duration_sec']:.2f}s")
    print(f"Mode:          {result['mode']}")
    print(f"Min Score:     {result['min_score']}")
    print("-" * 60)
    print(f"Total Scanned: {result['total_scanned']}")
    print(f"Passed Count:  {result['passed_count']}")
    print(f"Pass Rate:     {result['pass_rate']:.2%}")
    print("-" * 60)
    print("\n✅ PASSED SYMBOLS:")
    for s in result['passed_symbols']:
        score = result['scores'][s]
        print(f"  - {s}: Score = {score:.3f}")
    
    return len(result['passed_symbols']) > 0

if __name__ == "__main__":
    test_full_screening()

