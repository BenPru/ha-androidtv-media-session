"""Build the read-only, self-deploying Android shell command."""

import base64
import hashlib
import re

PACKAGE_PATTERN = re.compile(r"[A-Za-z0-9_.]+")


def build_command(dex: bytes, foreground: str) -> str:
    """Reuse the existing authorized ADB service, not a second connection."""
    if foreground and not PACKAGE_PATTERN.fullmatch(foreground):
        raise ValueError("Invalid foreground Android package")
    digest = hashlib.sha256(dex).hexdigest()[:16]
    remote = f"/data/local/tmp/ha_media_session_{digest}.dex"
    payload = base64.b64encode(dex).decode("ascii")
    return (
        f"if [ ! -f {remote} ]; then "
        f"printf '%s' '{payload}' | base64 -d > {remote} || exit 1; fi; "
        f"CLASSPATH={remote} app_process /system/bin "
        f'MediaSessionMetadata "{foreground}"'
    )
