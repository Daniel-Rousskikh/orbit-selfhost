# Orbit for iPhone and iPad

Orbit is an independent fork of Moonlight iOS. Allow Local Network access, select your Sunshine computer or add its LAN address, then enter the displayed PIN in the host's Sunshine web interface. Pair each of your devices independently. Revoke pairing in Sunshine when access should end.

The app checks the certificate saved during pairing and keeps its local pairing key out of device backups. LAN discovery and failed connections avoid public address-lookup and port-test services. The optional **Test Network with Moonlight** command contacts Moonlight's public diagnostics. A private route that you manage can provide connectivity outside your LAN. In stream settings, **Video on external display** routes video to a connected screen while the phone or tablet handles input.

## Files & Clipboard

From the Computers screen, tap **Files & Clipboard** and **Add device**. Paste the setup code issued specifically for this iPhone or iPad by your own Mac or Linux Personal endpoint. Orbit checks its TLS certificate fingerprint and saves the credential in device-only Keychain storage. Select a saved computer to reconnect. **Forget device** removes its local enrollment and download cache. Revoke the credential on its host to withdraw permission. [Host setup and grants](../../personal/README.md)

Browse an approved folder without downloading its contents. Select a file and choose **Open file** for Quick Look or **Save to Files** for the system document picker. The file is streamed to protected local storage, verified with SHA-256 and handed off only after verification. Select an interrupted download again to resume. Open file is available for common images, audio, video, PDF and plain text. Other formats can be saved explicitly. Quick Look support depends on the iOS version and installed codecs.

**Send clipboard** reads one plain-text item while Orbit is in the foreground and may trigger the system's Paste permission prompt. **Copy on this device** retrieves the current text from the same endpoint and writes it to this device's clipboard. There is no background clipboard monitoring. A Sunshine stream is optional for both actions.

## Build on macOS

Install full Xcode with the iOS SDK, plus Git, Node and Python 3. From the Orbit repository root run the following commands.

~~~sh
node scripts/fetch-upstreams.mjs moonlight-ios
git -C external/moonlight-ios submodule update --init --recursive
python3 scripts/build-orbit-ios.py
~~~

This compiles an unsigned arm64 application for iOS 15 or later. To install your own development build, connect and trust the device and configure your Apple development team in Xcode. Use a bundle ID available to your team.

~~~sh
python3 scripts/build-orbit-ios.py --team YOURTEAMID --bundle-id org.example.my-orbit --device YOUR_DEVICE_ID
~~~

The device command asks Xcode to provision the app, verify its signature, install it and launch it. You can also run `python3 scripts/prepare-orbit-ios.py`, open `external/moonlight-ios/Moonlight.xcodeproj` and select the **Moonlight** scheme, your own bundle ID, development team and connected device in Xcode. Xcode handles signing outside the source tree.

## Repeat the Personal UI check

After fetching the upstream checkout and its submodules, run the test from the Orbit repository root. Use the identifiers for an installed iPhone or iPad model and iOS runtime from `xcrun simctl list devicetypes` and `xcrun simctl list runtimes`.

~~~sh
python3 clients/ios/tests/run.py --model DEVICE_TYPE_ID --runtime IOS_RUNTIME_ID
~~~

The runner creates its own simulator, temporary TLS identity, folder and device enrollment. It opens the actual Computers screen, enrolls, exchanges clipboard text, browses the sparse 20 GiB video, previews a small note and checks that HTML offers only Save. It compares the cached file with the original and deletes the simulator and test credentials on exit. Screen capture and streaming input still need a physical host.

## Source and attribution

Based on [Moonlight iOS](https://github.com/moonlight-stream/moonlight-ios/tree/85af0f75622bb2636481afda8b0fc5cc33d5956e) and its pinned native dependencies. Orbit's December 2, 2026 changes are in [the patch](self-hosted.patch) and the [personal device UI and transport](personal/), installed by the preparation script. They include the iPhone/iPad identity and icon, external-display settings, local networking defaults, certificate checks, pairing-key storage and an updated OpenSSL package pin. Upstream notices and its GPLv3 license remain in the project. The iOS app bundle also includes the license. [Upstream license](https://github.com/moonlight-stream/moonlight-ios/blob/85af0f75622bb2636481afda8b0fc5cc33d5956e/LICENSE.txt)

When distributing a compiled client, supply its matching corresponding source, including submodules, patches, dependency source as required by its licenses, and build scripts. Keep notices with the distributed build.
