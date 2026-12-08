# Synthetic discovery comparison for JobMailGate 0.3.0

Run `python scripts/benchmark_discovery.py` from the development environment.
The synthetic mailbox contains 240 completed messages and one new message.
Each measured scan selects the same single new message for analysis. Cold and
warm refer to the local Gmail metadata cache. The baseline checkpoint and
completion receipts are retained in both cases.

| Metadata cache | Scan | Gmail API calls | Metadata fetches | Headers considered | Decoded response bytes | Elapsed ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Cold | Full | 256 | 241 | 241 | 64,773 | 7,735.6 |
| Cold | Incremental | 6 | 1 | 1 | 313 | 305.1 |
| Warm | Full | 16 | 1 | 241 | 23,493 | 4,446.1 |
| Warm | Incremental | 6 | 1 | 1 | 313 | 315.2 |

These measurements use fake Gmail responses and real local persistence. Time
varies with the machine. Decoded bytes describe provider response JSON. Tool
payload token estimates and provider billing are separate measures.
