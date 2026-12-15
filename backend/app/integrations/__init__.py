"""Optional connections with other platforms. The rest of the application only
knows the interface in app.snapshots: each platform stays in its own module."""
from .proxmox import Proxmox

PROVIDERS = {"proxmox": Proxmox}
