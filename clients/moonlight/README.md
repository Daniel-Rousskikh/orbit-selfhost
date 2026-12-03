# Orbit desktop

Orbit forks Moonlight Qt 6.2.0 at commit `de2467e433821664cdd2224aad8c89a625be1ad9`. It streams from a Sunshine host you operate. The December 2, 2026 changes restore account-free LAN discovery and manual pairing, add the Orbit globe and Wi-Fi preset, and retain Orbit's frame-presentation diagnostics. The client uses packaged controller mappings. Paired requests check the saved host certificate and reject redirects. Start with a fresh PIN pairing for each operating-system user. Forget a host and pair it again if you replace its identity.

On macOS and Linux, an active native stream exposes its host name and address to the same OS user on a private Unix socket for the optional workspace speaker handoff. A private SSH or VPN route can reach a host on another network.

## Prepare the source

Use Git, Node.js, Python 3 and a Qt 6 development kit with Qt Quick, Controls and SVG. Starting from the Orbit repository root, run the following commands.

```sh
node scripts/fetch-upstreams.mjs moonlight-qt
git -C external/moonlight-qt submodule update --init --recursive
python3 scripts/prepare-orbit-fork.py
```

The source pin, submodule commits, readable patch, icons and license are in this repository or the pinned upstream tree. The preparation script refuses incompatible revisions and conflicting local edits.

## macOS

Install Xcode with the macOS SDK and put the Qt kit's `bin` directory on PATH. The local Apple Silicon development build was tested with Qt 6.11.2 and the macOS 27.2 SDK. Qt reports that this kit was tested upstream with SDK 26. Run the following commands from the Orbit root.

```sh
python3 scripts/desktop-deps.py mac
mkdir -p build/desktop
(cd build/desktop && qmake ../../external/moonlight-qt/moonlight-qt.pro CONFIG+=release QMAKE_MACOSX_DEPLOYMENT_TARGET=14.0 && make -j4 release)
python3 scripts/stage-desktop-macos.py build/desktop/app/Orbit.app build/local/Orbit.app
open build/local/Orbit.app
```

The staging script creates a local ad-hoc-signed app with its own Qt runtime. For collaboration, share this source tree. A public macOS binary release needs its matching source and dependency notices, and Developer ID signing and notarization for a normal downloaded-app experience. Deleting the development app removes the executable. The current user's pairing identity, settings, private logs and caches are separate from the app.

## Linux and Windows

On Linux, install the Qt 6 and distribution-specific native build dependencies documented in the pinned Moonlight README. Build locally with the commands below.

```sh
mkdir -p build/desktop
(cd build/desktop && qmake6 ../../external/moonlight-qt/moonlight-qt.pro CONFIG+=release && make -j4 release)
build/desktop/app/orbit
```

For Windows x64 or ARM64, prepare the source as above, then run `python scripts/desktop-deps.py windows-x64` or `windows-arm64` for your Qt and MSVC kit. Use the Qt 6.11+ MSVC kit for your architecture with Visual Studio 2026. Open `external/moonlight-qt/moonlight-qt.pro` in Qt Creator and select a Release build. For a development launch, add the absolute path to `external/moonlight-qt/libs/windows/lib/x64` (or `arm64`) and the build's `AntiHooking/release` directory to the **Run Environment** PATH for Orbit. These directories supply the native DLLs used by the client. The macOS and Windows helper verifies the SHA-256 of Moonlight's v22 dependency archive before extracting it. Linux builds use the system libraries. Windows and Linux builds have not been run for this version.

## Pair and stream

Start Sunshine on the host and configure its applications. Open Orbit on the client, select the discovered computer or choose **Add computer** and enter its LAN or private VPN address. Enter Orbit's displayed PIN in the Sunshine administration interface on the host. Select a published app or desktop after pairing. Hosts control which applications are available. Use Orbit's settings for resolution, bitrate, decoder, input and audio. The Wi-Fi preset saves 1440p, 60 FPS and 40 Mbps for your next stream.

Desktop tests on macOS and Linux can set `ORBIT_PROFILE_DIR` to an existing absolute directory owned by the current user with mode 0700. Settings, pairing credentials, caches and logs then live beneath that directory. Treat the directory as private.

## Provenance

Moonlight Qt and its dependencies retain their copyrights and license notices. See [the pinned upstream source](https://github.com/moonlight-stream/moonlight-qt/tree/de2467e433821664cdd2224aad8c89a625be1ad9), [Moonlight dependency sources and build recipes](https://github.com/moonlight-stream/moonlight-qt-deps/tree/v22), [Moonlight's H.264 security advisory and fixed release](https://github.com/moonlight-stream/moonlight-qt/security/advisories/GHSA-5rvh-v25g-vrgv), [the Qt 6.11.2 sources](https://download.qt.io/archive/qt/6.11/6.11.2/), [Sunshine](https://github.com/SunshineStream/Sunshine), and [the GPL](COPYING).
