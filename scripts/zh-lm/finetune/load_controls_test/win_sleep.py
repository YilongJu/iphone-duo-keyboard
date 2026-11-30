"""Dummy Windows job for the governor test: a sleep loop that writes one heartbeat line per second.
Usage: python win_sleep.py HEARTBEAT_FILE SECONDS
A gap in the heartbeat times shows that the governor suspended the process."""
import datetime
import sys
import time

path, seconds = sys.argv[1], int(sys.argv[2])
end = time.time() + seconds
while time.time() < end:
    with open(path, "a", encoding="ascii") as file:
        file.write(datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3] + "\n")
    time.sleep(1)
