# 0006 — Model output: JSON schema plus Python checks

- **Date:** 2026-12-01
- **Status:** accepted

## Context
The local model's output becomes drafts, so it must have a fixed, reliable shape (design §8).

## Options
1. Pass a JSON schema in Ollama's `format`, then check values in Python — right shape every time, plus value checks.
2. Ask for JSON in the prompt, then check in Python — works with any model; malformed replies more often.

## Decision
Every model call passes a JSON schema; Python checks the values (units, prices ≥ 0, states, dates). On failure, retry once, then tell the user it couldn't be read.

## Why
The schema stops malformed replies; the Python check catches well-formed but wrong values.
