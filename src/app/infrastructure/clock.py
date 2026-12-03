"""System clock adapter."""

import time


class SystemClock:
    """Production clock returning wall-clock UNIX seconds."""

    def unix_timestamp(self) -> int:
        return int(time.time())
