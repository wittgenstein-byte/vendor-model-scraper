# Synthetic Phase 0 fixture

| Model | Output | 5m cache write | Base input | 1h cache write | Cache hits |
|---|---|---|---|---|---|
| `claude-opus-5-5` | $20.00 | $5.00 | $4.00 | $8.00 | $0.40 |
| `claude-haiku-5-5` | $5.00 <=100K; $10.00 >100K | $1.25 <=100K; $2.50 >100K | $1.00 <=100K; $2.00 >100K | $2.00 <=100K; $4.00 >100K | $0.10 <=100K; $0.20 >100K |

| Model ID | Tool | Price | Free allowance |
|---|---|---|---|
| `claude-opus-5-5` | Web search | $10 per 1,000 calls |  |
| `claude-opus-5-5` | Code execution | $0.05 per hour per container | 50 free hours per day |
