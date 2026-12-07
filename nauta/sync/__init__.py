"""Playing on another device and listening together through Nauta's
sync service (docs/connect.md): the link to the service, the clock, the
follower that ties a group's state to the player, and their widgets."""
import sys
from pathlib import Path

try:
    # The service's package: its queue rules (nauta_sync.state) are the
    # protocol's, and the demo runs the service itself. Installed next
    # to nauta; from the source tree it is in server/.
    import nauta_sync  # noqa: F401
except ImportError:
    sys.path.append(str(Path(__file__).resolve().parents[2] / "server"))
