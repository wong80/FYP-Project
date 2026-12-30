# LightGBM is the default trainer, MLJAR is optional

- Status: accepted
- Date: 2026-12-29

## Problem

The first service trained with MLJAR, a tool that tries many algorithms and combines them (AutoML). It needed about ten minutes, installed many large packages, and lost against a single LightGBM model with standard settings.

## Decision

LightGBM trains the live models. MLJAR stays available as the optional extra `mljar` and is chosen with `training.trainer` in the settings.

## Proof

Both trainers got the same rows and inputs in six windows. The result is under [LightGBM and MLJAR](../evidence.md#lightgbm-and-mljar). Repeat it with:

```bash
uv run --extra mljar poe evidence --with-mljar
```

## Consequences

Training takes seconds instead of minutes, so tests can train real models, and the image is much smaller. Look at this again when there is more than one year of data or a new kind of input.

MLJAR loads a plotting package that warns about one of its own old modules. Tests normally fail on any warning, so the slow test ignores exactly this one.
