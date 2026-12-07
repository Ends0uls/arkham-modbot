import subprocess
import sys

from modbot.watchdog import EXIT_CODE, Watchdog


def test_each_loop_has_its_own_limit():
    now, stalls = [0.0], []
    dog = Watchdog({"heartbeat": 10, "refresh": 100}, clock=lambda: now[0], on_stall=stalls.append)
    now[0] = 10
    dog.check()
    assert stalls == []
    now[0] = 11
    dog.check()
    assert "heartbeat" in stalls.pop()
    now[0] = 101
    dog.beat("heartbeat")
    dog.check()
    assert "refresh" in stalls.pop()
    dog.beat("refresh")
    dog.check()
    assert stalls == []


def test_ends_a_process_whose_event_loop_is_blocked():
    code = """
import asyncio, time
from modbot.watchdog import Watchdog
async def main():
    Watchdog({"heartbeat": 0.3}).start(interval=0.1)
    time.sleep(30)  # blocks the event loop
asyncio.run(main())
"""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=15)
    assert result.returncode == EXIT_CODE != 0
    assert "No sign of life from the heartbeat loop" in result.stderr
