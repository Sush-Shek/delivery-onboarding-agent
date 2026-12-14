"""Public API of the library. Inputs are validated; outputs are typed."""

from __future__ import annotations

from pydantic import BaseModel, Field


class Window(BaseModel):
    """A bounded numeric window."""

    low: float
    high: float = Field(gt=float("-inf"))

    def clamp(self, value: float) -> float:
        """Clamp ``value`` into the window."""
        if self.low > self.high:
            msg = "low must not exceed high"
            raise ValueError(msg)
        return min(max(value, self.low), self.high)
