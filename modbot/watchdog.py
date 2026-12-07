# Docker won't restart an unhealthy container, so we kill ourselves and let the restart policy do it.
# Has to be a thread, a blocked event loop can't notice it's blocked.

import os
import threading
import time
from collections.abc import Callable

EXIT_CODE = 70


def _exit(reason: str) -> None:
    # no logging here, the stuck thread might be holding the lock. sys.exit would only end this thread
    os.write(2, f"CRITICAL modbot.watchdog {reason}. Exiting so Docker restarts the bot\n".encode())
    os._exit(EXIT_CODE)


class Watchdog:
    def __init__(self, limits: dict[str, float], clock: Callable[[], float] = time.monotonic,
                 on_stall: Callable[[str], None] = _exit):
        # limits: loop name -> max seconds between beats
        self.limits = limits
        self._clock = clock
        self._on_stall = on_stall
        self._last = dict.fromkeys(limits, clock())

    def beat(self, name: str) -> None:
        self._last[name] = self._clock()

    def check(self) -> None:
        for name, limit in self.limits.items():
            silent = self._clock() - self._last[name]
            if silent > limit:
                self._on_stall(f"No sign of life from the {name} loop for {silent:.0f} s")
                return

    def start(self, interval: float = 15) -> None:
        def run() -> None:
            while True:
                time.sleep(interval)
                self.check()

        threading.Thread(target=run, name="watchdog", daemon=True).start()
