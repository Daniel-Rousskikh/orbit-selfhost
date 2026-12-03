# Working on Orbit together

Unpack the source or clone your team's copy, then create a branch for your change. Start with the component you want to modify. The host installer needs Python 3.9 or newer. The workspace CLI and upstream fetch helper use Node.js 22.13 or newer. Each native client guide lists its toolchain. The core workspace CLI has no npm installation step. Only its optional MCP adapter needs npm dependencies.

## Run checks locally

```sh
python3 -m unittest discover -s tests
python3 -m unittest discover -s personal/tests
(cd clients/workspace && npm ci --ignore-scripts && npm test)
```

The host tests cover pinned package checks, private host defaults and cleanup when a host or its supervisor stops. Guest tests cover the local approval prompts, independent invitations, TLS peer identity, expiry, revocation and integrity-checked download. Personal tests exercise a real TLS endpoint, folder limits, device revocation, clipboard and large-file transfers. The workspace suite covers permissions, SSH address validation, transfer boundaries and MCP, including revocation. The [desktop UI test](clients/moonlight/README.md) and [iOS simulator test](clients/ios/README.md) exercise the production controls with synthetic files and disposable pairings. GitHub Actions runs these checks on Linux using a read-only token. Changes to pairing or streaming also need a native build and a connection check with a host you control. Follow the [desktop](clients/moonlight/README.md), [Android](clients/android/README.md) or [iOS](clients/ios/README.md) guide.

## Keep your copy shareable

Commit your code, tests, notices, and dependency pins. Keep pairing identities, private keys, credentials, device logs, SSH configuration and signing profiles on your own machine. Use test accounts and synthetic hostnames in fixtures. Review the staged filenames and diff before sharing. Use the [security reporting guide](SECURITY.md) for issues involving access or private data.

For a source release, export a reviewed commit. This includes only tracked files and leaves Git history and local state out of the archive.

```sh
git archive --format=zip --prefix=orbit/ -o ../Orbit-source.zip HEAD
(cd .. && shasum -a 256 Orbit-source.zip > Orbit-source.zip.sha256)
```

Send collaborators the ZIP and give them its SHA-256 over a channel where they can recognize you. Before extracting it, they can run `shasum -a 256 Orbit-source.zip` on macOS, `sha256sum Orbit-source.zip` on Linux, or `Get-FileHash Orbit-source.zip -Algorithm SHA256` in PowerShell, then compare the full digest with yours.

Give contributors a new repository made from this source tree. Older Orbit workspaces contain deployment files, private development records and account-era release artifacts. Preserve attribution and update build guides when changing an upstream pin. If you distribute a binary, also supply matching corresponding source and dependency notices. For downloadable macOS binaries, sign the release build with your own Developer ID and submit that build for notarization. [Third-party notices](THIRD_PARTY_NOTICES.md) · [Apple's notarization guide](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution)

## Checks for the December 2, 2026 source snapshot

| Environment | Verified |
| --- | --- |
| Apple Silicon Mac | Built and launched the relocated desktop app. The installed Sunshine package passed SHA-256, signature and Gatekeeper checks. Orbit 0.12.0 paired by PIN over loopback and listed Desktop using the saved identity. The Qt personal panel browsed a 20 GiB sparse file, opened and saved selected files, resumed a transfer and exchanged text with the iPhone simulator. |
| Guest access on Mac | Ran the desktop and file grants at the same time for one test device. Each had a distinct confirmation and host fingerprint. Revoking one left the other usable. Tested a single-file download, scoped folder listing, one-minute desktop expiry and refusal of a different guest device. |
| Android | Built the non-root debug APK, verified its signature, installed it on an API 36 emulator and opened manual host entry. The personal panel browsed the 20 GiB fixture, saved a byte-identical file through the system picker, resumed a transfer, exchanged Unicode clipboard text, and reported a wrong certificate, a revoked grant and an offline host. |
| iPhone/iPad | Built the unsigned arm64 target with Xcode. iPhone and iPad simulators enrolled, browsed the 20 GiB fixture, previewed the selected note in Quick Look, and offered Save only for HTML. The iPhone simulator reopened its saved device and exchanged text in both directions with the Mac app. |
| Workspace | Ran the workspace suite with optional dependencies installed, including stdio MCP, permission revocation, scoped transfer and stream-status socket checks. The locked npm tree reported zero known advisories at the time of testing. |
| Linux host fork | Applied the patch set twice against the pinned source and ran the C++ transport policy test. |

Physical-device video, audio and input across two machines, remote VPN streaming, production code signing, and full Linux and Windows client builds are outstanding. The Mac client in the local installation is an ad-hoc-signed development build. The archive for collaborators contains source.
