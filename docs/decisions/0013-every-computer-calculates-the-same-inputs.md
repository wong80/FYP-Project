# Every computer calculates the same inputs

- Status: accepted
- Date: 2026-12-29

## Problem

Sines and running averages differ in their last digits between processors, operating systems and library versions. A running average even depends on how much history was loaded, so a live forecast saw slightly other inputs than the training. That is enough for LightGBM to choose other splits. When a trial changed only the last digits, most numbers of the evidence moved, many of them by more than the check allows. A model could not be rebuilt on another computer.

## Decision

- Each rolling window is calculated on its own, only from the readings inside it.
- Calculated inputs are rounded to six decimals, which is a milliwatt. Readings themselves are used as they were stored.

## Proof

`service/tests/unit/test_features.py` shifts the results of the mathematics library by one bit and expects identical inputs. It also compares hours calculated from all readings with the same hours calculated from the short history that a live forecast loads. CI repeats the evidence on Linux and Windows.

## Consequences

Don't replace the windows by the running averages of pandas, although they are shorter to write. A single result still contains luck: a slightly different set of readings can make a model a few percent better or worse in one period. That is why the evidence uses six periods, and why the roadmap plans [gates over several windows](../roadmap.md#later).
