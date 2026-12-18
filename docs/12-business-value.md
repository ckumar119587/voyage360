# Business value and measurement

| KPI | Historical reported evidence | Interpretation / next action |
|---|---|---|
| Unit test count | 78 passed | Rerun at approved commit |
| Full comparison duration | 160.1186 s; 20,000 records per side | Processing-only interval; not end-to-end SLA |
| Earlier comparison benchmark | 160.2453 s; 2,515,951 application-body bytes | Separate historical run |
| Earlier selective comparison | 1.7857 s; 3,369 application-body bytes | Different request scope; not directly comparable with full run |
| Earlier full-run body reduction | 44.46% | Application-body bytes only; not billed network traffic |
| Outage recovery | 76.6605 s outage start to acknowledgment; retry on attempt two | Not source-change-to-durable-alert latency |
| Alert observations | Six; four critical and two high | Synthetic scenario, not customer incident reduction |

## Measurement design
Define timestamp origin, completion condition, fixture, sample size, image digests, commit and environment. Track end-to-end latency from known source change through durable alert creation, including queueing, outages, retries and rule processing. Report median and tail percentiles for repeated runs with comparable fixtures. Separate application-body bytes from actual transport bytes. Validate labor, cost and business impact with approved customer baseline before financial attribution.

**Publication rule:** historical evidence is not a current test result, target achievement or production business benefit.

Source: [Phase 5 operator and release guide](https://github.com/ckumar119587/voyage360/blob/main/docs/phase5-demonstrator.md), [repository source](https://github.com/ckumar119587/voyage360). Historical results are reported by the repository, not reproduced in this review.
