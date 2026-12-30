# A fixed training plan instead of a time limit

- Status: accepted
- Date: 2026-12-29

## Problem

MLJAR stops when its time is up. A slower or busier computer then trains fewer models, so the same data and settings give another result. Nobody can rebuild such a model, and a comparison of two models partly measures how busy the computer was.

## Decision

The settings say what to train, not for how long: the number of trees for LightGBM, and the list of algorithms with one model each for MLJAR. All random choices use a fixed seed, and LightGBM uses one thread.

## Proof

`service/tests/unit/test_trainers.py` trains twice and expects identical models from both trainers. `chiller reproduce` rebuilds the live model from the stored data and settings and compares every forecast of its holdout.

## Consequences

Two trainings can be compared. The duration can grow with the data, so `docker-compose.yml` limits CPU and memory, and a test measures how much memory a training needs.
