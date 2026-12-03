import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public final class MediaSessionMetadata {
    private static Object call(Class<?> type, Object target, String method) throws Exception {
        return type.getMethod(method).invoke(target);
    }

    private static String text(Class<?> type, Object metadata, String key) throws Exception {
        Object value = type.getMethod("getText", String.class)
            .invoke(metadata, "android.media.metadata." + key);
        return value == null ? null : value.toString();
    }

    private static void print(Map<String, Object> data) throws Exception {
        System.out.println(Class.forName("org.json.JSONObject")
            .getConstructor(Map.class).newInstance(data).toString());
        System.exit(0);
    }

    public static void main(String[] args) throws Exception {
        String foreground = args.length == 0 ? "" : args[0];
        Map<String, Object> data = new LinkedHashMap<>();
        data.put("state", "idle");
        data.put("app_id", foreground);

        Class<?> binderClass = Class.forName("android.os.IBinder");
        Object binder = Class.forName("android.os.ServiceManager")
            .getMethod("getService", String.class).invoke(null, "media_session");
        Class<?> managerClass = Class.forName("android.media.session.ISessionManager");
        Object manager = Class.forName("android.media.session.ISessionManager$Stub")
            .getMethod("asInterface", binderClass).invoke(null, binder);
        Class<?> componentClass = Class.forName("android.content.ComponentName");
        List<?> tokens = (List<?>) managerClass
            .getMethod("getSessions", componentClass, int.class).invoke(manager, null, 0);
        Class<?> tokenClass = Class.forName("android.media.session.MediaSession$Token");
        Class<?> controllerClass = Class.forName("android.media.session.ISessionController");
        Object preferred = foreground.isEmpty()
            ? call(managerClass, manager, "getMediaKeyEventSession") : null;
        Object selected = null;
        for (Object token : tokens) {
            Object controller = call(tokenClass, token, "getBinder");
            String packageName = (String) call(controllerClass, controller, "getPackageName");
            if (foreground.equals(packageName) || token.equals(preferred)) {
                selected = controller;
                data.put("app_id", packageName);
                break;
            }
        }
        if (selected == null) {
            print(data);
            return;
        }

        Object playback = call(controllerClass, selected, "getPlaybackState");
        if (playback == null) {
            print(data);
            return;
        }
        Class<?> stateClass = Class.forName("android.media.session.PlaybackState");
        int state = (Integer) call(stateClass, playback, "getState");
        String playerState;
        switch (state) {
            case 2: playerState = "paused"; break;
            case 3: case 4: case 5: playerState = "playing"; break;
            case 6: case 8: playerState = "buffering"; break;
            default: playerState = "idle";
        }
        data.put("state", playerState);
        if ("idle".equals(playerState)) {
            print(data);
            return;
        }

        long position = (Long) call(stateClass, playback, "getPosition");
        long updated = (Long) call(stateClass, playback, "getLastPositionUpdateTime");
        float speed = (Float) call(stateClass, playback, "getPlaybackSpeed");
        long elapsed = (Long) Class.forName("android.os.SystemClock")
            .getMethod("elapsedRealtime").invoke(null);
        if (position >= 0 && "playing".equals(playerState) && updated > 0) {
            position += (long) (Math.max(0, elapsed - updated) * speed);
        }
        data.put("playback_speed", speed);

        Object metadata = call(controllerClass, selected, "getMetadata");
        if (metadata != null) {
            Class<?> type = Class.forName("android.media.MediaMetadata");
            String title = text(type, metadata, "TITLE");
            if (title == null) {
                title = text(type, metadata, "DISPLAY_TITLE");
            }
            String subtitle = text(type, metadata, "DISPLAY_SUBTITLE");
            data.put("title", title);
            data.put("subtitle", subtitle);
            long duration = (Long) type.getMethod("getLong", String.class)
                .invoke(metadata, "android.media.metadata.DURATION");
            if (duration > 0) {
                data.put("duration", duration / 1000);
                if (position >= 0) {
                    position = Math.min(position, duration);
                }
            }
            if (subtitle != null) {
                Matcher episode = Pattern.compile(
                    "(?i)\\bS(?:taffel)?\\s*(\\d+)\\s*[:/,-]?\\s*(?:E(?:pisode)?|F(?:olge)?)\\s*(\\d+)"
                ).matcher(subtitle);
                if (episode.find()) {
                    data.put("series_title", title);
                    data.put("season", episode.group(1));
                    data.put("episode", episode.group(2));
                }
            }
            String mediaId = text(type, metadata, "MEDIA_ID");
            data.put("content_id", mediaId != null ? mediaId
                : data.get("app_id") + ":" + title + ":" + subtitle + ":" + duration);
        }
        if (position >= 0) {
            data.put("position", Math.max(0, position) / 1000);
        }
        print(data);
    }
}
