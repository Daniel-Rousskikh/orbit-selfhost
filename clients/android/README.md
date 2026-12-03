# Orbit for Android

Orbit is an independent fork of Moonlight Android. Open the app on the same network as your Sunshine host, select the discovered computer or add its LAN address, and enter the displayed PIN in Sunshine's web interface on the host. The paired host supplies the application list. The same pairing enables streaming, touch, gamepad input and hardware decoding. Each friend's device pairs separately. Remove a device's authorization in Sunshine to revoke access.

The app has its own Android identity and stores its pairing data locally. It excludes this state from Android backup and checks the paired host's TLS certificate. LAN discovery and connection failures do not contact a public address-lookup or port-test service. Selecting **Test network with Moonlight** runs the optional upstream Internet diagnostic. For off-LAN access, establish your own private network route and enter the host's address.

## Build and install

From the Orbit repository root, use Git, Node, Python 3, JDK 17, Android SDK platform 37, build-tools 36.0.0 and NDK 29.0.14206865. Set `JAVA_HOME` and `ANDROID_HOME` to the installed tools. On a fresh checkout, run the following commands.

~~~sh
node scripts/fetch-upstreams.mjs moonlight-android
git -C external/moonlight-android submodule update --init --recursive
python3 scripts/build-orbit-android.py
~~~

The script builds the non-root debug flavor, verifies its APK signature and places it at `.native-local/releases/Orbit-Android-debug.apk`. To install on your connected development device, enable USB debugging, approve your computer on the device, and run `adb -d install -r .native-local/releases/Orbit-Android-debug.apk`. The debug app uses your local Android development signing identity.

For a production build, `python3 scripts/build-orbit-android.py --release` produces `.native-local/releases/Orbit-Android-unsigned.apk`. Use Android's release-signing tools and your own private signing key before distribution. Keep that key outside the repository.

## Source and attribution

Based on [Moonlight Android](https://github.com/moonlight-stream/moonlight-android/tree/b48494cb96bff23d8886c4775cc4f39a1075495d), including its pinned native submodules. Orbit's December 2, 2026 changes are in [the patch](self-hosted.patch) and the preparation script. They include the Orbit identity and icons, local networking defaults, paired certificate checks, backup and artwork handling, and the arm64 emulator compatibility change. Moonlight and its contributors retain their copyright and license notices. [Upstream GPLv3 license](https://github.com/moonlight-stream/moonlight-android/blob/b48494cb96bff23d8886c4775cc4f39a1075495d/LICENSE.txt)

When distributing a compiled client, provide its matching corresponding source, including submodules, patches, dependency source as required by its licenses, and build scripts. Keep notices with the distributed build.
