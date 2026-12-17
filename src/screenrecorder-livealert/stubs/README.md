# Compile-Only Stubs (`OplusScreenRecorder` Live-Alerts Fix)

These 16 minimal Java stubs expose the exact obfuscated method and field signatures already
present in `classes.dex` / `classes2.dex` / `classes3.dex` of ColorOS 17 `OplusScreenRecorder`
(`v17.6.6`, `PLZ110 17.0.1.200`).

They are passed only on the compile classpath (`javac -cp` and `d8 --classpath`) when compiling
`../src/com/oplus/screenrecorder/liveupdate/*.java` into `classes4.dex`, and are **never**
packaged into the output DEX or APK. At runtime, ART resolves all references against the stock
classes inside `OplusScreenRecorder.apk`.
