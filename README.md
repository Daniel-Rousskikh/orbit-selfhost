# ![Orbit](assets/readme-banner.jpg)

**Stream your computer to a laptop, phone or tablet over your own network.** Orbit installs a verified Sunshine host and builds on forks of Moonlight Qt, Android and iOS. Orbit adds a file browser, cross-device text clipboard, local tools for AI assistants and temporary guest access. Every feature is free. You run the host and decide which devices can connect.

[![Source checks](https://github.com/Daniel-Rousskikh/orbit-selfhost/actions/workflows/checks.yml/badge.svg?branch=main)](https://github.com/Daniel-Rousskikh/orbit-selfhost/actions/workflows/checks.yml) · [Quick start](#quick-start) · [Capabilities and test coverage](CAPABILITIES.md) · [Contributor guide](CONTRIBUTING.md) · [AI assistant guide](AGENTS.md)

## Quick start

You need two devices on the same LAN or a private VPN you administer. The **host** is the computer whose screen you want to see. The **client** can be another computer, an Android device, an iPhone or an iPad. Orbit connects directly, without an Orbit account, relay or router port forwarding.

**1. Get the source on the host.** Install Python 3.9 or newer, then clone the project. You can also download and unpack the repository ZIP and open a terminal in its directory.

```sh
git clone https://github.com/Daniel-Rousskikh/orbit-selfhost.git
cd orbit-selfhost
```

**2. Install and start Sunshine.** Follow the instructions for the host's operating system.

**macOS or Linux**

```sh
python3 orbit.py install-host
python3 orbit.py host
```

Choose a password for the local admin user `orbit`. Open `https://localhost:47990` **on the host**. Sunshine presents its own certificate. Orbit’s host profile restricts administration to localhost, requires encrypted streams and disables UPnP. On macOS, allow Screen Recording for capture and Accessibility for input. Linux capture and input depend on your graphics session, drivers and device permissions.

**Windows**

```powershell
py -3 orbit.py install-host
```

Open the verified MSI at the printed path to install the Sunshine service. Open `https://localhost:47990` on the host and set an admin password. **Before pairing**, restrict Web UI access to localhost, disable UPnP and require encryption on both LAN and WAN in Sunshine's Network settings.

**3. Pair your client.** Open Orbit or an existing Moonlight client. Select the host under **Computers**, or add its LAN/VPN address. Enter the PIN displayed by that client in the host's local Sunshine page, then select **Desktop** on the client. You can revoke the pairing in Sunshine. To build an Orbit client with the extra features below, use the guide for your device. [Desktop](clients/moonlight/README.md) · [Android](clients/android/README.md) · [iPhone and iPad](clients/ios/README.md)

<details>
<summary>What the installer verifies and where it stores data</summary>

The installer checks the upstream package size and SHA-256 against the [pinned release manifest](packaging/host/upstream.json). On macOS it also checks the app signature, signing team and Gatekeeper assessment. The default install directory is `.orbit-install/`. Choose another with `install-host --dest PATH` and pass the installed app or executable to `host --sunshine PATH` on macOS or Linux.

The macOS/Linux host runs in the foreground until you press Ctrl-C. Its credentials, keys, pairings and logs live in `~/.local/share/orbit-host`. Use `host --state PATH` with an empty, private directory for a second profile. Windows uses the upstream service configuration. Keep personal state and setup codes out of anything you share.

</details>

## Files and clipboard

In the Orbit app, open **Files & Clipboard** from the computer screen. Enroll each of your devices with its own credential from an Orbit Personal host on macOS or Linux. You choose which folders it can read and whether it can use the text clipboard. Both features work with the stream closed. [Set up a Personal host and enroll a device](personal/README.md)

| In the app | What happens |
| --- | --- |
| Browse an approved folder | You see names, types and sizes. A folder containing a 20 GiB video costs one directory listing. The video stays on its host until you select it. |
| Open or save a file | The app shows transfer progress, checks the finished file’s SHA-256 and reports connection errors. Select an interrupted transfer again to resume if the source version still matches. |
| Send text to another device | Choose **Send clipboard** on one device and **Copy on this device** on the other. Both use the same Personal host. The mailbox holds up to 64 KiB of plain text in memory and clears when the service stops. Mobile apps read your clipboard only when you ask. |

## Share with a guest

On macOS or Linux, run `python3 scripts/guest_menu.py`. On a Mac you can also open **Guest Sharing.command**. Confirm the guest device’s certificate fingerprint through a channel where you recognize each other. The host shows what will be shared and asks you to approve it. [Guest walkthrough](GUESTS.md)

| Approval | What the guest can do |
| --- | --- |
| **View my desktop** | Watch live video. The host disables guest audio and input. Close private windows and hide notifications before approving. |
| **Read one file or folder** | Download the selected file, or browse and download from the selected folder. The guest can keep downloaded copies. |

Each approval creates an invitation for that guest device. Choose 1–60 minutes, or accept the 10-minute default. Press Enter in the corresponding host terminal to end just that grant. If a guest needs both, approve each separately. Neither invitation grants clipboard, terminal or AI tool access.

## Workspace and AI assistants

With Node.js 22.13 or newer, initialize Workspace and list your computers from the project root.

```sh
python3 orbit.py workspace init
python3 orbit.py workspace devices
```

Workspace uses local commands or an SSH connection you configure. Grant files, terminal, audio or display access per computer. For a local MCP assistant, enable the stdio adapter, grant `agent` on the intended computer and start with `tools/list`, then `orbit_computers`. The inventory covers named commands and jobs, Smart Mute, speaker handoff, and virtual and external displays. [Workspace setup](clients/workspace/README.md) · [Capability and permission inventory](CAPABILITIES.md) · [Assistant entry point](AGENTS.md)

## Build and contribute

This repository distributes source, build scripts and patches against pinned upstream revisions. Friends can clone it, run their own hosts with their own keys, and contribute through pull requests. The contribution guide includes local test commands and a record of what ran on a Mac, Android emulator, and iPhone and iPad simulators. Live video, audio and input across two physical devices still need hardware testing. [Contributing and test results](CONTRIBUTING.md) · [Report a security issue privately](SECURITY.md)

Orbit is independent of the Sunshine and Moonlight teams. The installer uses an official Sunshine release. For developers working on headless X11 and PipeWire capture, Orbit also maintains an experimental Linux host patch set. Original Orbit contributions use GPL-3.0-only. Upstream projects retain their copyrights and license notices. [Sunshine](https://github.com/SunshineStream/Sunshine) · [Moonlight](https://moonlight-stream.org/) · [Linux host fork](platform/linux/README.md) · [License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
