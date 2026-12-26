"""Constants for the Ocstat integration."""

from datetime import timedelta

DOMAIN = "ocstat"

CONF_ADDRESS = "address"
CONF_AUTO_REPAIR = "auto_repair"
CONF_KEEP_CLOUD = "keep_cloud"
CONF_RECEIVERS = "receivers"

CLOUD_SOCKET = "TCP,8804,www.ocstat-thermostat.com"

CHECK_INTERVAL = timedelta(minutes=5)
# First repair after a start: the broker app may still be starting
FIRST_REPAIR_DELAY = 60
# A wrong configuration must be read twice, this many seconds apart, before it is repaired
CONFIRM_DELAY = 5
# The module needs about 25 s to reboot and connect
REBOOT_WAIT = 30
VERIFY_TRIES = 4
VERIFY_INTERVAL = 10
# Correct configuration but no link to a working broker, on this many checks in a row
LINK_DOWN_CHECKS = 3
# Never reboot a receiver in a loop
MAX_REPAIRS = 3
REPAIR_WINDOW = timedelta(hours=6)
