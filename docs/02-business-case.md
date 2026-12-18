# Business case

## Options assessment (proposed)
| Option | Advantage | Constraint |
|---|---|---|
| Manual reconciliation | Low initial change | Human effort and delayed evidence |
| Full record exchange | Simpler comparison model | Potential bandwidth cost |
| Selective comparison with durable retry | Potential efficiency and resilience | More engineering and operating complexity |

## Benefits model (illustrative, not measured)
- Annual labor benefit = reconciliations/year × minutes avoided ÷ 60 × loaded hourly cost.
- Annual network benefit = measured billable bytes avoided × applicable unit cost.
- Revenue protection = independently validated incidents prevented × expected loss per incident (avoid overlap with other benefits).
- Net benefit = validated benefits − incremental operating costs.
- ROI = (total validated benefits − total costs) ÷ total costs; use a defined time horizon and consistent cash-flow basis.

Do not publish customer pricing, internal commercial estimates or sales opportunities. Establish approved baselines, costs, attribution, constraints and risk assumptions privately. Prototype measurements are not monetized benefits.

## Investment gates
Approve synthetic pilot scope; demonstrate technical feasibility; validate end-to-end latency and security; establish operating cost and production business case; only then consider deployment.

Source: [Phase 5 operator and release guide](https://github.com/ckumar119587/voyage360/blob/main/docs/phase5-demonstrator.md), [repository source](https://github.com/ckumar119587/voyage360). Historical results are reported by the repository, not reproduced in this review.
