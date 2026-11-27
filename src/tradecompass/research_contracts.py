# SPDX-License-Identifier: MIT
"""Non-executable contracts for external multi-asset research layers.

This module defines data shapes only. It contains no strategy rules, no
parameters, no signal formulas and no default weights. Concrete research code
belongs to a separate private project; the public tool consumes its output
through the frozen CSV interface.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from .domain import Target


@dataclass(frozen=True, slots=True)
class FactorScore:
    """A single standardized factor observation available at a known time."""

    as_of_date: str
    available_at: str
    symbol: str
    factor_family: str
    value: float
    source_id: str


@dataclass(frozen=True, slots=True)
class StrategicBaseline:
    """Long-horizon allocation reference supplied by an external program."""

    version_id: str
    weights: Mapping[str, float]


@dataclass(frozen=True, slots=True)
class TacticalOffset:
    """Bounded deviation from a strategic baseline."""

    version_id: str
    offsets: Mapping[str, float]


@dataclass(frozen=True, slots=True)
class RiskLimits:
    """Opaque risk-limit description; numeric values stay in the private layer."""

    version_id: str
    constraints: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class ValidationSplit:
    """Time-ordered research split, never randomized across future dates."""

    train_start: str
    train_end: str
    validation_start: str
    validation_end: str
    test_start: str
    test_end: str
    walk_forward: bool


class SignalLayer(Protocol):
    """External factor computation contract."""

    def compute(self, as_of_date: str, inputs: Mapping[str, object]) -> Sequence[FactorScore]:
        """Return only observations available on or before as_of_date."""


class WeightPolicy(Protocol):
    """External target-generation contract."""

    def targets(
        self,
        as_of_date: str,
        baseline: StrategicBaseline,
        scores: Sequence[FactorScore],
        limits: RiskLimits,
    ) -> Sequence[Target]:
        """Return absolute target weights or target shares for the next session."""


def target_weight_sum(targets: Sequence[Target]) -> float:
    """Validate that supplied absolute weights do not imply leverage."""

    return sum(target.target_weight or 0.0 for target in targets)
