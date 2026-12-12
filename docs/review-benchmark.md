# Synthetic review comparison for JobMailGate 0.4.0

Run `python scripts/benchmark_review.py` in the development environment. Two
synthetic jobs each have one application message. Both workflows identify the
same saved dates and sources and complete both analyses. Each run starts with a
fresh workbook and local state.

| Workflow | Tool calls | Request and business response JSON bytes | Elapsed ms |
| --- | ---: | ---: | ---: |
| Individual review and preparation | 12 | 6,520 | 1,697.8 |
| Batch review and preparation | 6 | 5,259 | 1,364.1 |

The byte count uses one response representation and excludes tracing. This
local test measures coordination and payload size. It uses synthetic provider
responses and reports no model usage.
