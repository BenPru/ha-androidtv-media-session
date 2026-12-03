package com.benpru.androidtv.epgreader;

import android.content.BroadcastReceiver;
import android.content.ContentUris;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.media.tv.TvContract;
import android.util.Log;
import org.json.JSONObject;

public final class QueryReceiver extends BroadcastReceiver {
    private static int currentChannel(Context context) throws ReflectiveOperationException {
        Class<?> type = Class.forName("com.tcl.dtv.channel.TChannelManager");
        Object manager = type.getMethod("getInstance", Context.class).invoke(null, context);
        return (Integer) type.getMethod("getCurrentChannelId").invoke(manager);
    }

    @Override
    public void onReceive(Context context, Intent intent) {
        if (!"com.benpru.androidtv.epgreader.QUERY".equals(intent.getAction())) {
            setResultCode(1);
            setResultData("{\"error\":\"Unsupported action\"}");
            return;
        }
        try {
            JSONObject result = query(context);
            setResultCode(0);
            setResultData(result.toString());
        } catch (Exception exception) {
            Log.e("LocalTvEpgReader", "EPG query failed", exception);
            JSONObject error = new JSONObject();
            try {
                error.put("error", exception.toString());
            } catch (org.json.JSONException serializationError) {
                throw new IllegalStateException(serializationError);
            }
            setResultCode(1);
            setResultData(error.toString());
        }
    }

    private static JSONObject query(Context context) throws Exception {
        JSONObject result = new JSONObject();
        result.put("app_id", "com.tcl.tv");
        Class<?> inputType = Class.forName("com.tcl.tvinput.TTvInputMgr");
        Object inputs = inputType.getMethod("getInstance", Context.class).invoke(null, context);
        int inputId = (Integer) inputType.getMethod("getCurrentInputID").invoke(inputs);
        String inputName = (String) inputType.getMethod("getTvInputID", int.class)
            .invoke(inputs, inputId);
        result.put("input_id", inputName);
        if (inputName == null || !inputName.contains(".TunerInputService/")) {
            result.put("state", "idle");
            result.put("epg_status", "not_tuner");
            return result;
        }
        boolean signal = (Boolean) inputType.getMethod("getTvInputSignalStatus", int.class)
            .invoke(inputs, inputId);
        result.put("signal_available", signal);
        if (!signal) {
            result.put("state", "idle");
            result.put("epg_status", "no_signal");
            return result;
        }
        int channelId = currentChannel(context);
        result.put("channel_id", channelId);
        if (channelId < 0) {
            result.put("state", "idle");
            result.put("epg_status", "no_channel");
            return result;
        }
        String channelName;
        try (Cursor cursor = context.getContentResolver().query(
                ContentUris.withAppendedId(TvContract.Channels.CONTENT_URI, channelId),
                new String[] {"display_name", "display_number", "type"},
                null, null, null)) {
            if (cursor == null || !cursor.moveToFirst()) {
                throw new IllegalStateException("Current channel is not readable: " + channelId);
            }
            channelName = cursor.getString(0);
            result.put("channel_name", channelName);
            result.put("channel_number", cursor.getString(1));
            result.put("delivery_type", cursor.getString(2));
        }
        result.put("state", "playing");
        result.put("title", channelName);
        result.put("subtitle", channelName);
        result.put("playback_speed", 1);
        result.put("metadata_source", "Android TV EPG");
        long now = System.currentTimeMillis();
        try (Cursor cursor = context.getContentResolver().query(
                TvContract.buildProgramsUriForChannel(channelId, now, now + 1),
                new String[] {"_id", "title", "episode_title", "short_description",
                    "start_time_utc_millis", "end_time_utc_millis",
                    "poster_art_uri", "thumbnail_uri"},
                null, null, null)) {
            JSONObject program = null;
            long selectedStart = -1;
            long selectedId = -1;
            int currentPrograms = 0;
            if (cursor == null) {
                throw new IllegalStateException("Programme query returned no cursor");
            }
            while (cursor.moveToNext()) {
                long start = cursor.getLong(4);
                long end = cursor.getLong(5);
                if (start > now || end <= now || end <= start) {
                    continue;
                }
                currentPrograms++;
                long programId = cursor.getLong(0);
                // Updated broadcast schedules can leave overlapping entries behind.
                if (start < selectedStart
                        || (start == selectedStart && programId < selectedId)) {
                    continue;
                }
                selectedStart = start;
                selectedId = programId;
                program = new JSONObject();
                String title = cursor.getString(1);
                program.put("title", title == null || title.trim().isEmpty() ? channelName : title);
                program.put("episode_title", cursor.getString(2));
                program.put("description", cursor.getString(3));
                program.put("program_start", start / 1000);
                program.put("program_end", end / 1000);
                program.put("duration", (end - start) / 1000);
                program.put("position", (now - start) / 1000);
                program.put("content_id", "dvb:" + channelId + ":" + programId);
                program.put("poster_uri", cursor.getString(6));
                program.put("thumbnail_uri", cursor.getString(7));
            }
            result.put("epg_current_entries", currentPrograms);
            if (program == null) {
                result.put("epg_status", "no_program");
                result.put("content_id", "dvb:" + channelId);
            } else {
                result.put("epg_status", "matched");
                java.util.Iterator<String> keys = program.keys();
                while (keys.hasNext()) {
                    String key = keys.next();
                    result.put(key, program.get(key));
                }
            }
        }
        if (currentChannel(context) != channelId
                || (Integer) inputType.getMethod("getCurrentInputID").invoke(inputs) != inputId) {
            throw new IllegalStateException("Channel or input changed during EPG query; retry");
        }
        return result;
    }
}
