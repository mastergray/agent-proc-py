"""Approximate token counting and the custom measurement hook."""

from __future__ import annotations

from typing import Self

from .errors import LLMTokenMetricError


class LLMTokenMetric:
    """Estimate one token per four UTF-16 code units."""

    @classmethod
    def init(cls) -> Self:
        return cls()

    async def count(self, text: str) -> int:
        """Measure text and validate the resulting token count."""
        return self._validate_count(await self._measure(text))

    async def _measure(self, text: str) -> object:
        # Match JavaScript's string length, including non-BMP characters.
        units = len(text.encode("utf-16-le", errors="surrogatepass")) // 2
        return (units + 3) // 4

    def _validate_count(self, measurement: object) -> int:
        if isinstance(measurement, bool) or not isinstance(measurement, int) or measurement < 0:
            raise LLMTokenMetricError(
                "INVALID_COUNT", "Token count must be a nonnegative integer", {"measurement": measurement}
            )
        return measurement
