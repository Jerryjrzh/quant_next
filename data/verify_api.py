import sys
sys.path.insert(0, '/home/hypnosis/data/quant_next')
from app import create_app
import json

app = create_app()
client = app.test_client()

# Test health endpoint
resp = client.get('/api/v1/data/health')
print("Health endpoint:", resp.status_code, resp.json)

# Test stocks list (should return empty list or paginated)
resp = client.get('/api/v1/data/stocks?page=1&per_page=5')
print("Stocks endpoint:", resp.status_code)
if resp.status_code == 200:
    data = resp.get_json()
    print("  total:", data.get('total'))
    print("  count:", data.get('count'))
    print("  first item:", data.get('data')[0] if data.get('data') else "None")
else:
    print("  error:", resp.get_json())

# Test stock info for a known symbol (maybe 301330) - expect not found
resp = client.get('/api/v1/data/stocks/301330')
print("Stock info 301330:", resp.status_code)
if resp.status_code != 200:
    print("  error:", resp.get_json())

# Test bars endpoint for a symbol (expect no data)
resp = client.get('/api/v1/data/stocks/301330/bars?period=daily&limit=5')
print("Bars endpoint 301330:", resp.status_code)
if resp.status_code == 200:
    data = resp.get_json()
    print("  count:", data.get('meta', {}).get('count'))
    print("  data length:", len(data.get('data', [])))
else:
    print("  error:", resp.get_json())

print("API verification completed.")
