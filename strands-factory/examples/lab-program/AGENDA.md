# Research agenda

Owner: @<pi-login>. Updated: <YYYY-MM-DD>.

The PI owns this file. Agents read it before they propose or triage a study, and every study links
the agenda item it serves.

This is an example program for testing a Strands Factory research lab. Its one study runs in
minutes on one CPU, with data the lab generates.

## Questions

| ID | Question | Priority | Why it matters |
|---|---|---|---|
| A1 | Does the 95% percentile bootstrap interval for the mean of an exponential distribution reach its nominal coverage at n = 30? | high | Analysts use this interval on small, skewed samples and read it as a 95% interval |

## Constraints

- Data: public, reproducible data whose licence allows the use, or data the lab generates. No
  personal data.
- Compute: at most 2 instance-hours on `ml.m5.large` per study.
- Time: one study per week.

## What could embarrass us

- Calling a coverage shortfall real when it is Monte Carlo noise. Every claim needs an interval.
- Generalizing from one distribution and one sample size to bootstrap intervals in general.

## Out of scope

- Other interval methods (BCa, studentized) until A1 is answered.
