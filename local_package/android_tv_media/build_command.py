import base64
import hashlib
from pathlib import Path

import yaml

directory = Path(__file__).parent
dex = (directory / "classes.dex").read_bytes()
digest = hashlib.sha256(dex).hexdigest()[:16]
remote = f"/data/local/tmp/ha_media_session_{digest}.dex"
payload = base64.b64encode(dex).decode("ascii")
foreground = (
    "{{ state_attr('remote.android_tv', 'current_activity') "
    "if (state_attr('remote.android_tv', 'current_activity') or '') "
    "is match('^[A-Za-z0-9_.]+$') else '' }}"
)
media_command = (
    f"if [ ! -f {remote} ]; then "
    f"printf '%s' '{payload}' | base64 -d > {remote} || exit 1; fi; "
    f'CLASSPATH={remote} app_process /system/bin MediaSessionMetadata "{foreground}"'
)
epg_command = (
    'response="$(am broadcast --user 0 --receiver-foreground -f 0x20 '
    "-a com.benpru.androidtv.epgreader.QUERY "
    '-n com.benpru.androidtv.epgreader/.QueryReceiver)" || exit 1; '
    'payload="$(printf \'%s\\n\' "$response" | '
    'sed -n \'s/^Broadcast completed: result=[0-9-]*, data="\\(.*\\)"$/\\1/p\')"; '
    'if [ -z "$payload" ]; then '
    "printf '%s\\n' '{\"error\":\"Local TV EPG reader returned no response\"}'; "
    "exit 1; fi; "
    "printf '%s\\n' \"$payload\""
)
command = (
    f'if [ "{foreground}" = "com.tcl.tv" ]; then {epg_command}; '
    f"else {media_command}; fi"
)
(directory / "command.yaml").write_text(
    yaml.safe_dump(command, width=100000, allow_unicode=False)
)
