"""Thompson Sampling multi-armed bandit for safe price exploration."""

from __future__ import annotations

import numpy as np


class ThompsonPriceBandit:
    """Gaussian-posterior Thompson Sampling over bounded price-multiplier arms."""

    def __init__(self, multipliers: tuple[float, ...] = (0.90, 0.95, 1.00, 1.05, 1.10), seed: int = 42) -> None:
        self.multipliers = list(multipliers)
        self.rng = np.random.default_rng(seed)
        self.counts = np.ones(len(self.multipliers), dtype=float)
        self.means = np.zeros(len(self.multipliers), dtype=float)
        self.m2 = np.ones(len(self.multipliers), dtype=float) * 2500.0

    def select_price(self, base_price: float, min_price: float, max_price: float) -> tuple[int, float]:
        samples = []
        for i in range(len(self.multipliers)):
            std = np.sqrt(self.m2[i] / max(self.counts[i], 1.0)) / np.sqrt(self.counts[i])
            samples.append(self.rng.normal(self.means[i], max(std, 1.0)))
        arm = int(np.argmax(samples))
        price = round(float(np.clip(base_price * self.multipliers[arm], min_price, max_price)), 2)
        return arm, price

    def update(self, arm: int, reward_profit: float) -> None:
        self.counts[arm] += 1.0
        n = self.counts[arm]
        delta = reward_profit - self.means[arm]
        self.means[arm] += delta / n
        delta2 = reward_profit - self.means[arm]
        self.m2[arm] += delta * delta2
