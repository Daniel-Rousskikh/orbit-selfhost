# Orbit for iPhone and iPad

Orbit is an independent fork of Moonlight iOS. Allow Local Network access, select your Sunshine computer or add its LAN address, then enter the displayed PIN in the host's Sunshine web interface. Each friend pairs a separate device. Revoke pairing in Sunshine when access should end.

The app checks the certificate saved during pairing and keeps its local pairing key out of device backups. LAN discovery and failed connections avoid public address-lookup and port-test services. The optional **Test Network with Moonlight** command contacts Moonlight's public diagnostics. A private route that you manage can provide connectivity outside your LAN. In stream settings, **Video on external display** routes video to a connected screen while the phone or tablet handles input.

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

## Source and attribution

Based on [Moonlight iOS](https://github.com/moonlight-stream/moonlight-ios/tree/85af0f75622bb2636481afda8b0fc5cc33d5956e) and its pinned native dependencies. Orbit's December 2, 2026 changes are in [the patch](self-hosted.patch) and the preparation script. They include the iPhone/iPad identity and icon, external-display settings, local networking defaults, certificate checks, pairing-key storage and an updated OpenSSL package pin. Upstream notices and its GPLv3 license remain in the project. The iOS app bundle also includes the license. [Upstream license](https://github.com/moonlight-stream/moonlight-ios/blob/85af0f75622bb2636481afda8b0fc5cc33d5956e/LICENSE.txt)

When distributing a compiled client, supply its matching corresponding source, including submodules, patches, dependency source as required by its licenses, and build scripts. Keep notices with the distributed build.
