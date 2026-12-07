"""
Ends the process when a background loop stalls, so that Docker's restart policy
starts it again. Docker itself does nothing about an unhealthy container.

Runs in its own thread, because a blocked event loop could not notice itself.
"""

import os
import threading
import time
from collections.abc import Callable

EXIT_CODE = 70


def _exit(reason: str) -> None:
    # Not logging and sys.exit: the stuck main thread could hold the logging lock,
    # and sys.exit only ends the thread that calls it.
    os.write(2, f"CRITICAL modbot.watchdog {reason}. Exiting so Docker restarts the bot\n".encode())
    os._exit(EXIT_CODE)


class Watchdog:
    def __init__(self, limits: dict[str, float], clock: Callable[[], float] = time.monotonic,
                 on_stall: Callable[[str], None] = _exit):
        """`limits`: for each loop, the number of seconds it may go without a beat()."""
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
