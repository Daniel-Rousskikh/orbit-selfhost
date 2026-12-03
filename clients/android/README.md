# Orbit for Android

Orbit is an independent fork of Moonlight Android. Open the app on the same network as your Sunshine host, select the discovered computer or add its LAN address, and enter the displayed PIN in Sunshine's web interface on the host. The paired host supplies the application list. The same pairing enables streaming, touch, gamepad input and hardware decoding. Pair each of your devices separately. Revoke streaming access for a device in Sunshine.

The app has its own Android identity and stores its pairing data locally. It excludes this state from Android backup and checks the paired host's TLS certificate. LAN discovery and connection failures do not contact a public address-lookup or port-test service. Selecting **Test network with Moonlight** runs the optional upstream Internet diagnostic. For off-LAN access, establish your own private network route and enter the host's address.

## Files and clipboard outside a stream

On **Computers**, tap the folder button labeled **Files and clipboard**. Choose **Enroll device** and paste the private setup code that your personal endpoint issued for this Android device. Obtain that code directly from your own host. The app checks the configured certificate fingerprint before transmitting a token, paths, or clipboard text. Choose a saved endpoint with the device selector. An endpoint requires a reachable LAN or owner-managed VPN route. [Personal device setup](../../personal/README.md)

- **Files.** A `files` grant and individually approved roots expose the folder list. Tap a root or directory to see names, types and sizes. Listings read metadata only, including for large videos. For plain text, PDF, supported raster images, audio, or video, choose **Open** to download the selected item into the private app cache, verify its SHA-256, and open it in an Android viewer with read-only access to that item. HTML, SVG, packages, executables, and other file types have **Save as…** only. **Save as…** verifies the download first and then opens Android’s document picker. The display reports host preparation, byte progress, verification, access or network errors. **Stop** or leaving the app pauses a download. Select the same file again to resume while the private partial and matching host version still exist. The Android cache can be reclaimed by the OS. Open or export requires enough local space to stage the whole file. Save also needs space at the chosen destination.
- **Plain text.** With a `clipboard` grant, **Send clipboard** reads plain text from the foreground Android clipboard and puts it in the selected endpoint’s mailbox. **Copy on this device** gets the mailbox text and writes it to the Android clipboard. On each other device, select the same endpoint and use the corresponding action. The limit is 64 KiB of UTF-8. Images, formatted text, file clipboard items, background synchronization and mouse/keyboard control are outside this workflow. Use the file browser for files.
- **Device access.** The endpoint owner can revoke an enrollment. **Choose device → Forget current** removes its local credential. API 23 and newer encrypt saved enrollments using Android Keystore AES-GCM. On Android 5, they last for the app process only. Streaming approval and personal endpoint grants are separate. Android acts as a client of the endpoint. Opening a verified file grants a chosen local Android viewer access only to that file. It creates no network share or public file URL.

## Build and install

From the Orbit repository root, use Git, Node, Python 3, JDK 17, Android SDK platform 37, build-tools 36.0.0 and NDK 29.0.14206865. Set `JAVA_HOME` and `ANDROID_HOME` to the installed tools. On a fresh checkout, run the following commands.

~~~sh
node scripts/fetch-upstreams.mjs moonlight-android
git -C external/moonlight-android submodule update --init --recursive
python3 scripts/build-orbit-android.py
~~~

The script builds the non-root debug flavor, verifies its APK signature and places it at `.native-local/releases/Orbit-Android-debug.apk`. To install on your connected development device, enable USB debugging, approve your computer on the device, and run `adb -d install -r .native-local/releases/Orbit-Android-debug.apk`. The debug app uses your local Android development signing identity.

For a production build, `python3 scripts/build-orbit-android.py --release` produces `.native-local/releases/Orbit-Android-unsigned.apk`. Use Android's release-signing tools and your own private signing key before distribution. Keep that key outside the repository.

## Verification

The non-root debug APK built and passed signature verification. On a clean Android API 36 emulator, the Computers screen opened the personal tools, enrolled an endpoint, listed a 20 GiB sparse video by metadata, and exported only the selected file. The saved bytes matched the source. Stopping a 16 MiB transfer left a partial that resumed to the original SHA-256. A verified PNG opened in Android Gallery, and HTML offered Save only. A Unicode plain-text copy/send round trip preserved the text. The app rejected a wrong certificate, showed denial after revocation, and reported an offline endpoint. These checks used an actual local personal endpoint and a disposable emulator profile. Physical Android clipboard prompts, hardware decoding, touch and gamepad input during a live stream still need a device test.

## Source and attribution

Based on [Moonlight Android](https://github.com/moonlight-stream/moonlight-android/tree/b48494cb96bff23d8886c4775cc4f39a1075495d), including its pinned native submodules. Orbit's December 2, 2026 changes are in [the streaming patch](self-hosted.patch), [the Computers screen integration](personal-tools.patch), [the personal tools](personal/) and the preparation script. They include the Orbit identity and icons, local networking defaults, paired certificate checks, backup and artwork handling, and the arm64 emulator compatibility change. Moonlight and its contributors retain their copyright and license notices. [Upstream GPLv3 license](https://github.com/moonlight-stream/moonlight-android/blob/b48494cb96bff23d8886c4775cc4f39a1075495d/LICENSE.txt)

When distributing a compiled client, provide its matching corresponding source, including submodules, patches, dependency source as required by its licenses, and build scripts. Keep notices with the distributed build.
