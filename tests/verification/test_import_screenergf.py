import sys
sys.path.insert(0, '/home/hypnosis/data/quant_base/backend')
try:
    import screenergf
    print('Import succeeded')
except Exception as e:
    print(f'Import failed: {e}')