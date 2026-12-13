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

## Updates scoped to a time window

The synthetic case in `tests/test_scoped_workload.py` selects 102 of 413
catalog rows. With no matching checkpoints, strict discovery reports 102
skipped jobs and makes zero Gmail requests. Another case records 81 candidates
before a simulated interruption and returns five unresolved messages from the
requested window. One of those five is available only from the earlier run.

| Candidate view | Items | Candidate JSON bytes | Local read time |
| --- | ---: | ---: | ---: |
| Detailed backlog | 81 | 28,756 | 41.42 ms |
| Compact window across two pages | 5 | 992 | 65.38 ms |

This run compares response size and includes the cost of two local page reads.
The measurements exclude MCP wrappers, model usage and network latency.

## Sheets preparation and verification

Four synthetic administrative decisions use one shared Sheets snapshot. In a
mixed group, four administrative and three evidence proposals use one Sheets
write request.

For a single status change, the same fake Sheets document includes 80 history
rows. Both paths write once and verify the result.

| Path | Prepare + apply reads | Apply reads | Apply response bytes | Local apply time |
| --- | ---: | ---: | ---: | ---: |
| Wide verification | 11 | 7 | 66,347 | 182.89 ms |
| Targeted verification | 5 | 3 | 4,807 | 135.84 ms |

Response bytes measure decoded provider replies. The timing reflects this
synthetic run, including local validation and journaling.
