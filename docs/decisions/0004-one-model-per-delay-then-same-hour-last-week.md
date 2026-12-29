# One model per delay, then the same hour of last week

- Status: accepted
- Date: 2026-12-29

## Problem

The three latest readings are the most useful inputs, and also the first to be missing. The ESP32 publishes an hour late, and the network can fail. A model that learned with punctual readings is worse than no model at all when they are late.

## Decision

- One model version holds a separate model for each delay from 0 to `scoring.max_delay_hours`.
- Each forecast uses the model for the delay at that moment.
- When readings are even later, the forecast repeats the same hour of last week and is marked as `fallback`.
- During training a share of the older inputs is hidden at random, so that a single missing reading does little harm.

## Proof

- [What happens when readings arrive late](../evidence.md#what-happens-when-readings-arrive-late) compares both approaches for delays of 0 to 6 hours. A model for the right delay is clearly better than last week up to 2 hours. After that the gain is too small to rely on.
- [Why training hides some older readings](../evidence.md#why-training-hides-some-older-readings) shows the effect of one missing reading. The exact share matters little.

## Consequences

The ESP32 feed can use a real model although it is always an hour late. Training makes three models instead of one, which takes a few seconds. The gates judge the model for the usual delay of the source.
