"""Waiting for the server to find uploaded files (docs/uploads.md):
Navidrome's folder watcher normally scans by itself; when nothing
happens the app asks for a scan, which only an admin may. Blocking, for a
thread of its own. No GTK."""
import logging

from phosh_toolkit.http import HttpError

log = logging.getLogger("nauta.uploads")

# Seconds between two looks at the scan status.
POLL = 3
# Seconds the server's own watcher has to start a scan. Navidrome waits 5
# seconds after the last change (Scanner.WatcherWait), and 15 more when
# another scan runs then.
GRACE = 24
# Seconds a scan may take before the app stops asking.
LONGEST = 15 * 60


def wait(api, pause):
    """True once a scan that began after this call is over, False when
    none came or it took too long. `pause(seconds)` waits and answers
    whether to stop. Raises HttpError when the server can't be asked."""
    status = api.scan_status()
    waited = 0
    # A scan that runs already may have passed the new file's folder.
    while status.get("scanning"):
        if waited >= LONGEST or pause(POLL):
            return False
        waited += POLL
        status = api.scan_status()
    before, idle, asked = status.get("lastScan"), 0, False
    while waited < LONGEST:
        if not status.get("scanning"):
            if status.get("lastScan") != before:
                return True
            if idle >= GRACE:
                if asked:
                    return False
                try:
                    status = api.start_scan()
                except HttpError as error:
                    # Not an admin (error 50): the next scan finds them.
                    log.info("uploads: no scan started: %s", error)
                    return False
                idle, asked = 0, True
                continue
        if pause(POLL):
            return False
        waited += POLL
        idle += POLL
        status = api.scan_status()
    return False
