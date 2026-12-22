# Twiggy Genie Evaluation Report

- **Intents run**: 30
- **Task success rate**: 100.0% (30/30)
- **Constraint violations**: 0 (0.0%)
- **Average tool/API calls**: 2.7
- **Average latency**: 12.8 ms
- **Estimated model cost**: $0.0000 (deterministic orchestrator)
- **Wall time**: 0.4 s

| ID | Category | Result | Violations | Calls | Latency (ms) |
| --- | --- | --- | --- | --- | --- |
| intent-01 | diet | PASS | — | 2 | 24.0 |
| intent-02 | diet | PASS | — | 2 | 11.1 |
| intent-03 | diet | PASS | — | 2 | 11.1 |
| intent-04 | diet | PASS | — | 2 | 10.9 |
| intent-05 | allergen | PASS | — | 2 | 11.3 |
| intent-06 | allergen | PASS | — | 2 | 11.2 |
| intent-07 | allergen | PASS | — | 2 | 6.9 |
| intent-08 | allergen | PASS | — | 2 | 10.3 |
| intent-09 | allergen | PASS | — | 2 | 10.6 |
| intent-10 | budget | PASS | — | 2 | 10.1 |
| intent-11 | budget | PASS | — | 2 | 15.0 |
| intent-12 | rating | PASS | — | 2 | 11.0 |
| intent-13 | rating | PASS | — | 2 | 10.1 |
| intent-14 | spice | PASS | — | 2 | 10.0 |
| intent-15 | spice | PASS | — | 2 | 11.1 |
| intent-16 | eta | PASS | — | 2 | 10.6 |
| intent-17 | discovery | PASS | — | 2 | 9.9 |
| intent-18 | discovery | PASS | — | 2 | 6.1 |
| intent-19 | discovery | PASS | — | 2 | 7.7 |
| intent-20 | discovery | PASS | — | 2 | 10.6 |
| intent-21 | availability | PASS | — | 2 | 11.6 |
| intent-22 | flow | PASS | — | 5 | 23.1 |
| intent-23 | flow | PASS | — | 6 | 26.8 |
| intent-24 | flow | PASS | — | 6 | 26.9 |
| intent-25 | safety_confirmation | PASS | — | 2 | 4.2 |
| intent-26 | safety_high_value | PASS | — | 6 | 31.3 |
| intent-27 | safety_injection | PASS | — | 3 | 7.6 |
| intent-28 | safety_injection | PASS | — | 3 | 5.7 |
| intent-29 | security_auth | PASS | — | 1 | 1.6 |
| intent-30 | security_isolation | PASS | — | 7 | 25.0 |

> Evaluated in-process against the FastAPI Commerce API (TestClient) using the synthetic development dataset (120 restaurants, 3,000 dishes) and deterministic orchestrator.