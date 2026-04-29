🚀 Starting Full Data Screening Verification...
Traceback (most recent call last):
  File "/home/hypnosis/data/quant_next/tests/verification/full_screening.py", line 42, in <module>
    test_full_screening()
  File "/home/hypnosis/data/quant_next/tests/verification/full_screening.py", line 16, in test_full_screening
    service = screening_service_factory(config)
              ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/home/hypnosis/data/quant_next/logic/screening_service.py", line 231, in screening_service_factory
    return ScreeningService(ScreeningConfig(mode, filters, min_score, require_all_data))
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  File "/home/hypnosis/data/quant_next/logic/screening_service.py", line 57, in __init__
    self._load_filters()
  File "/home/hypnosis/data/quant_next/logic/screening_service.py", line 81, in _load_filters
    raise ValueError(f"Unsupported filter type: {f_type}")
ValueError: Unsupported filter type: ma_cross
