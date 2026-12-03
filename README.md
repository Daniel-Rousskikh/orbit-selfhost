# Orbit

Orbit is a free, self-hosted remote desktop project for computers you control. Its native streaming clients are forks of Moonlight Qt, Moonlight Android and Moonlight iOS. The host installer verifies an official Sunshine release. Orbit also maintains an experimental Linux Sunshine fork for headless displays and PipeWire capture. Orbit is independent of the Sunshine and Moonlight teams. [Sunshine](https://github.com/SunshineStream/Sunshine) · [Moonlight](https://moonlight-stream.org/)

**Start with two devices.** The host shares its desktop. A client discovers it on the same LAN or connects to its private address. The host owner approves the client's PIN. You can use Orbit's client or an installed Moonlight client. For access from another network, connect the devices through a private VPN you administer. Orbit uses direct connections and has no account service, billing system, subscription tiers, or relay.

## Install and pair

1. Get Python 3.9 or newer on the **host**. Unpack this source or clone a copy you trust. Open a terminal in its root and run `python3 orbit.py install-host` (`py -3 orbit.py install-host` on Windows). It verifies the package length and SHA-256 against `packaging/host/upstream.json`. On macOS it also checks the bundle signature, signing team and Gatekeeper assessment. The installer writes to `.orbit-install/` inside the checkout by default. Use `--dest PATH` to choose a separate directory.
2. On **macOS or Linux**, run `python3 orbit.py host`. For a custom install location, add `--sunshine PATH` pointing to the `.app`, AppImage or Sunshine executable. Choose a password for the local admin user `orbit`. Open `https://localhost:47990` on the host. The local web interface presents the host's own certificate. Orbit's new profile restricts admin access to the host, requires streaming encryption and disables UPnP. macOS will ask for Screen Recording and Accessibility permissions for capture and input. On Linux, capture and input depend on the graphics session, drivers and OS device permissions. [Sunshine documentation](https://docs.lizardbyte.dev/projects/sunshine/latest/)
3. On **Windows**, open the verified MSI. The upstream installer handles the Windows service and prompts for system changes. On first launch, set an admin password locally. In Sunshine's Network settings, restrict Web UI access to localhost, turn UPnP off, and require LAN and WAN encryption before pairing. The Windows service uses its own configuration.
4. On the **client**, open Orbit, select the host from the Computers screen or enter its LAN/VPN address manually. On the host's local web page, approve the request that matches the client and enter its displayed PIN. Select **Desktop** on the client. Review or revoke paired devices in Sunshine. The source guides cover [desktop](clients/moonlight/README.md), [Android](clients/android/README.md) and [iPhone/iPad](clients/ios/README.md).

The macOS/Linux personal host runs in the foreground. Ctrl-C stops it. Its admin credentials, keys, pairings, apps and logs live in `~/.local/share/orbit-host` by default. Set `--state` to an empty, private directory to create another profile. Existing Orbit account credentials and former subscription grants are never needed. Keep personal state outside source you give to friends.

## Give a friend temporary access

On a macOS or Linux host, run `python3 orbit.py share --minutes 15`. The guest connects to `HOST:57989`. Approve their PIN at `https://localhost:57990` using the separate admin password you chose at startup. The guest controls your **current desktop**, including whatever your logged-in user can open. Ending the stream leaves any changes they made on the computer in place. Use a separate OS login when you need a separate workspace. A private network path between the devices is still required.

The guest host uses a fresh certificate, a separate pairing list and a desktop-only app list. The supervisor stops that instance when the time expires, you press Ctrl-C, or the foreground process exits. Its temporary profile is removed on cleanup. The personal host and its existing pairings use a different port. To join another temporary session on the same address, remove the expired guest host from the client's saved computers and add it again. On Windows, Sunshine's paired-device administration provides manual revocation. The timed guest launcher currently supports macOS and Linux.

## Use the workspace tools

With Node.js 22.13 or newer, run `python3 orbit.py workspace init`, then `python3 orbit.py workspace devices`. Terminal access, scoped file transfers, per-device audio, Smart Mute, speaker handoff and optional local MCP are available without a plan. Workspace uses local commands or an SSH connection you configure. Streaming approval and workspace grants are independent. The workspace guide includes the permission commands, audio hardware requirements and stdio MCP setup. [Workspace guide](clients/workspace/README.md)

## Develop a fork

| Component | Build and test |
| --- | --- |
| Desktop client | Moonlight Qt with Orbit's computer browser, stream controls and timing diagnostics. [Desktop build](clients/moonlight/README.md) |
| Android client | Non-root Moonlight Android fork with manual pairing and LAN discovery. [Android build](clients/android/README.md) |
| iPhone and iPad | Moonlight iOS fork with a separate app identity. Installing on a device requires your own signing setup. [iOS build](clients/ios/README.md) |
| Linux host | Pinned Sunshine source plus the optional Orbit headless X11 and PipeWire changes. [Linux host fork](platform/linux/README.md) |

This repository is the source distribution. It includes Orbit's build scripts and patches. Developers fetch pinned upstream sources and build the components they use. Orbit-owned contributions are licensed under GPL-3.0-only. Upstream components retain their own copyright and license notices. [License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md) · [Contributing and release checks](CONTRIBUTING.md)
