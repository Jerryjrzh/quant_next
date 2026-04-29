from logic.screening_service import ScreeningService, ScreeningConfig, ScreeningMode
from data.loader import loader
import os

# Create a screening config that uses the ReversedShortFilter
config = ScreeningConfig(
    mode=ScreeningMode.WEIGHTED,
    min_score=0.5,
    filters=[
        {"type": "reversed_short", "weight": 1.0}
    ]
)

# Create the screening service
service = ScreeningService(config)

# Get the list of symbols from the sample data directory
sample_data_dir = os.path.join(os.path.dirname(__file__), "data", "sample_data")
symbols = []
for f in os.listdir(sample_data_dir):
    if f.endswith(".csv") and not f.startswith("^"):
        symbol = f.replace(".csv", "")
        symbols.append(symbol)

print(f"Screening {len(symbols)} symbols: {symbols}")

# Run the screening
result = service.screen(symbols)

# Print the result
print("\nScreening Result:")
print(f"Total scanned: {result['total_scanned']}")
print(f"Passed count: {result['passed_count']}")
print(f"Pass rate: {result['pass_rate']:.2%}")
print(f"Duration: {result['duration_sec']:.2f} seconds")

if result['passed_count'] > 0:
    print("\nPassed symbols:")
    for symbol in result['passed_symbols']:
        score = result['scores'].get(symbol, 0)
        print(f"  {symbol}: score={score:.3f}")
else:
    print("\nNo symbols passed the screening.")

# Print details for each symbol (optional)
print("\nDetails:")
for symbol, details in result['details'].items():
    print(f"  {symbol}:")
    for i, res in enumerate(details):
        print(f"    Filter {i}: {res}")
