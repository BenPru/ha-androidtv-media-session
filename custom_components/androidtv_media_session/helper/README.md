# Android helper

`MediaSessionMetadata.java` and `classes.dex` are the source and bundled binary of
the same standalone helper. They contain no TV address, credentials or user data.
The helper only reads Android media-session Binder interfaces and writes JSON.
It does not implement a server, install a package or send playback commands.

The bundled DEX was compiled using JDK 21 (`--release 8`) and Android R8/D8 8.3.37
with minimum Android API 26. The API 26 DEX target does **not** imply that hidden
Binder methods are compatible with every Android version; live validation so far
is Android 12 only.

To rebuild, with a JDK and the matching R8 jar available:

```sh
mkdir -p build/classes build/dex
javac --release 8 -Xlint:all,-options -d build/classes \
  custom_components/androidtv_media_session/helper/MediaSessionMetadata.java
java -cp /path/to/r8.jar com.android.tools.r8.D8 --min-api 26 \
  --output build/dex build/classes/MediaSessionMetadata.class
cp build/dex/classes.dex custom_components/androidtv_media_session/helper/classes.dex
```

R8 8.3.37 is available from the Android project's build storage:
`https://storage.googleapis.com/r8-releases/raw/8.3.37/r8.jar`.

The runtime command uses the DEX's SHA-256 digest in its filename. Rebuilding
therefore deploys a new helper automatically; a stale TV copy cannot mask updates.
