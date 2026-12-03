"""Constants for Android TV MediaSession."""

DOMAIN = "androidtv_media_session"
CONF_ADB_ENTITY = "adb_entity"
CONF_REMOTE_ENTITY = "remote_entity"
CONF_VOLUME_ENTITY = "volume_entity"
CONF_POLL_INTERVAL = "poll_interval"
CONF_COVER_LOOKUP = "cover_lookup"
CONF_PRIME_LOOKUP = "prime_lookup"
DEFAULT_POLL_INTERVAL = 5
FRONTEND_PATH = "/androidtv_media_session/more-info.js"
FRONTEND_URL = f"{FRONTEND_PATH}?v=0.2.0"
APP_NAMES = {
    "com.disney.disneyplus": "Disney+",
    "com.netflix.ninja": "Netflix",
    "com.amazon.amazonvideo.livingroom": "Prime Video",
    "com.google.android.youtube.tv": "YouTube",
}
