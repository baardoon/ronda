"""Optional connections with other platforms. The rest of the application only
knows the interface in app.snapshots: each platform stays in its own module."""
import json
from pathlib import Path

from .proxmox import Proxmox

PROVIDERS = {"proxmox": Proxmox}

# Products on top of a distribution, only to show which one it is. With `package`, they are
# recognised on their own; the rest can be chosen by hand. Icons: Simple Icons (CC0), or drawn here.
PLATFORMS = json.loads((Path(__file__).parent / "platforms.json").read_text())
