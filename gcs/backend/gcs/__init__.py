import os

# pymavlink reads these at import time: use MAVLink 2 and the ArduPilot dialect.
os.environ.setdefault("MAVLINK20", "1")
os.environ.setdefault("MAVLINK_DIALECT", "ardupilotmega")
