"""System clock adapter."""

import time


class SystemClock:
    """Production clock returning wall-clock UNIX seconds."""

    def unix_timestamp(self) -> int:
        return int(time.time())


class FixedClock:
    """Clock pinned to a timestamp, used when retrying a collection run."""

    def __init__(self, timestamp: int) -> None:
        self._timestamp = timestamp

    def unix_timestamp(self) -> int:
        return self._timestamp
