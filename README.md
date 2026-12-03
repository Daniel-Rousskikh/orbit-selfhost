# Orbit

Orbit is a free, self-hosted project for one person to use their own computers, phones and tablets. Its native streaming clients are forks of Moonlight Qt, Moonlight Android and Moonlight iOS. The host installer verifies an official Sunshine release. Orbit also maintains an experimental Linux Sunshine fork for headless displays and PipeWire capture. Orbit is independent of the Sunshine and Moonlight teams. [Sunshine](https://github.com/SunshineStream/Sunshine) · [Moonlight](https://moonlight-stream.org/)

**Start with two of your devices.** One runs Sunshine to stream its desktop. A client discovers it on the same LAN or connects to its private address. The host owner approves the client's PIN. You can use Orbit's client or an installed Moonlight client. For access from another network, connect the devices through a private VPN you administer. Orbit uses direct connections and has no account service, billing system, subscription tiers, or relay.

[Guest sharing](GUESTS.md) · [Capability inventory](CAPABILITIES.md) · [AI assistant entry point](AGENTS.md) · [Contributor guide](CONTRIBUTING.md)

## Install and pair

1. Get Python 3.9 or newer on the **host**. Unpack this source or clone a copy you trust. Open a terminal in its root and run `python3 orbit.py install-host` (`py -3 orbit.py install-host` on Windows). It verifies the package length and SHA-256 against `packaging/host/upstream.json`. On macOS it also checks the bundle signature, signing team and Gatekeeper assessment. The installer writes to `.orbit-install/` inside the checkout by default. Use `--dest PATH` to choose a separate directory.
2. On **macOS or Linux**, run `python3 orbit.py host`. For a custom install location, add `--sunshine PATH` pointing to the `.app`, AppImage or Sunshine executable. Choose a password for the local admin user `orbit`. Open `https://localhost:47990` on the host. The local web interface presents the host's own certificate. Orbit's new profile restricts admin access to the host, requires streaming encryption and disables UPnP. macOS will ask for Screen Recording and Accessibility permissions for capture and input. On Linux, capture and input depend on the graphics session, drivers and OS device permissions. [Sunshine documentation](https://docs.lizardbyte.dev/projects/sunshine/latest/)
3. On **Windows**, open the verified MSI. The upstream installer handles the Windows service and prompts for system changes. On first launch, set an admin password locally. In Sunshine's Network settings, restrict Web UI access to localhost, turn UPnP off, and require LAN and WAN encryption before pairing. The Windows service uses its own configuration.
4. On the **client**, open Orbit, select the host from the Computers screen or enter its LAN/VPN address manually. On the host's local web page, approve the request that matches the client and enter its displayed PIN. Select **Desktop** on the client. Review or revoke paired devices in Sunshine. The source guides cover [desktop](clients/moonlight/README.md), [Android](clients/android/README.md) and [iPhone/iPad](clients/ios/README.md).

The macOS/Linux personal host runs in the foreground. Ctrl-C stops it. Its admin credentials, keys, pairings, apps and logs live in `~/.local/share/orbit-host` by default. Set `--state` to an empty, private directory to create another profile. Existing Orbit account credentials and former subscription grants are never needed. Keep personal state outside source you give to friends.

## Browse your files and exchange text

Open **Files & Clipboard** from the Orbit computer screen on desktop, Android, iPhone or iPad. It works while the streaming host is idle. On a Mac or Linux computer, enable Orbit Personal and choose exactly which folders each device may browse. The setup guide walks through creating a credential per device, binding to your LAN or VPN interface and revoking a credential. [Personal device setup](personal/README.md)

Select one of your enrolled computers and open an approved folder. Orbit requests names, sizes and types. A 20 GiB video stays on that computer until you select it. Choose a file to open or save a verified copy. Interrupted downloads can resume against the same file version. The apps show progress and report unreachable devices or failed transfers.

For copy and paste, enroll both clients on the same Personal endpoint with the clipboard grant. Tap **Send clipboard** in one app, then **Copy on this device** in the other. These actions transfer up to 64 KiB of plain text in either direction. The mailbox lives in host memory and clears when the service stops. File copying uses the browser. For a guest, create a separate read-only file or folder invitation. Rich text and image clipboard exchange are unavailable.

Orbit has three independent approvals. Sunshine PIN pairing lets one of your clients stream the desktop. An Orbit Personal device credential grants access to selected folders and/or the text mailbox. Workspace uses local OS or SSH permissions with separate grants for shell, files, audio, and MCP. Install the source independently for each owner. Give collaborators the source archive and keep device credentials private.

## Invite a guest

Run `python3 scripts/guest_menu.py` on macOS or Linux, or open **Guest Sharing.command** in the local Mac install. Verify the guest device certificate, choose **Share my desktop for viewing** or **Share one file or folder for reading**, and review the host prompt. Each grant has its own invitation, time limit and stop control. Desktop viewing disables guest input and audio. File access permits verified downloads of the selected scope. Both work on a reachable LAN or private VPN. [Guest setup and approvals](GUESTS.md)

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
