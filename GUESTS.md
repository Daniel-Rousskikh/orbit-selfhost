# Invite one guest

Use guest sharing when you want someone you know to watch your screen or receive a file. Both people use Orbit on macOS or Linux, on the same LAN or on a private VPN they already use. On a Mac, open **Guest Sharing.command** in the source folder or beside the locally installed **Orbit.app**. You can also start the menu from a terminal in the source folder.

~~~sh
python3 scripts/guest_menu.py
~~~

### 1. Identify the guest device

On the guest's computer, choose **Export my guest device certificate**. Send the resulting public PEM file to the host. Read back its full SHA-256 fingerprint on a call or through another channel where you already know each other. The name you enter is a label. Possession of the device's private key proves which device is connecting.

The guest keeps the private identity under `~/.local/share/orbit-guest-client/identity`. Only the exported public certificate goes to the host. Keep personal Sunshine PINs, Orbit Personal setup codes and SSH keys to yourself.

### 2. Approve one scope on the host

| Choose | What the guest receives | What to review before approving |
| --- | --- | --- |
| **Share my desktop for viewing** | Live video of your desktop. Guest audio, keyboard, mouse, pen, touch and gamepad input are disabled on the host. | Hide private windows and notifications. A guest can see and record whatever appears on screen. Type **SHARE** in the host terminal to start. |
| **Share one file or folder for reading** | A read-only download of the selected file version, or listings and downloads within one selected folder and its subfolders. | Use a dedicated folder. Visible files added during a folder session become available to this guest. Previously downloaded copies can be kept or forwarded. Type **SHARE FILES** to start. |

Enter the guest's public certificate, the fingerprint you confirmed, this host's private network IPv4 address and a duration. The default is 10 minutes, with a maximum of 60. Review the terminal summary. Pressing Enter at the approval prompt cancels. Each approval starts its own temporary service with a new host certificate and produces one invitation JSON file. During that window the approved device can reconnect. The two grants can run concurrently and end independently.

Send the invitation to the approved guest and confirm the **host** fingerprint shown when the service starts through your trusted channel. The invitation contains a private network address, public certificate and scope information. Someone who obtains only that file cannot use the grant. Orbit's guest commands do not modify router ports, start at login, or grant a terminal, MCP or clipboard access.

### 3. Connect and end access

On the guest's computer choose **View an approved desktop** or **Browse or download an approved item**. Supply the invitation and the host fingerprint. For a folder, list its contents and enter a relative path to browse a subfolder or download one file. For a single file, leave the relative path empty. Choose a new filename to save the verified download. Listing a folder transfers metadata, even for large files. An interrupted guest download can be retried from the beginning while the approval is active.

Leave the host terminal open while sharing. **Press Enter or Ctrl-C in the corresponding host terminal to revoke that grant immediately.** Closing the host or reaching its time limit also ends access. A stale invitation cannot reopen a session. A new session requires a fresh host approval and invitation.

### Command-line equivalents

The guest can create or re-export their public certificate to a new file:

~~~sh
python3 scripts/guest_client.py identity --out guest-device.pem
~~~

On the host, use the guest fingerprint you confirmed and the LAN or VPN address assigned to this computer. For desktop hosting, first run `python3 orbit.py install-host`, or supply the pinned Sunshine package through `--sunshine PATH`. File hosting uses Python and OpenSSL. The examples show separate invocations in separate terminals.

~~~sh
python3 orbit.py guest --name Alex --certificate guest-device.pem \
  --fingerprint GUEST_SHA256 --bind HOST_PRIVATE_IPV4 --minutes 10 \
  --host-card desktop-invitation.json
~~~

~~~sh
python3 orbit.py guest-file "/path/to/selected item" --name Alex \
  --certificate guest-device.pem --fingerprint GUEST_SHA256 \
  --bind HOST_PRIVATE_IPV4 --minutes 10 --host-card files-invitation.json
~~~

The guest uses the corresponding host fingerprint for each invitation:

~~~sh
python3 scripts/guest_client.py view desktop-invitation.json --fingerprint DESKTOP_HOST_SHA256
python3 scripts/guest_client.py files files-invitation.json --fingerprint FILE_HOST_SHA256
python3 scripts/guest_client.py files files-invitation.json --fingerprint FILE_HOST_SHA256 \
  --path "subfolder/note.txt" --save "./received-note.txt"
~~~

For a single-file invitation, omit `--path` when saving. For a desktop connection check without streaming, add `--list`. Use `--orbit PATH` if the receiver cannot locate your locally built Orbit desktop executable. The dedicated guest desktop profile is temporary. Guest access does not create a pairing on the owner's personal host.

The installed Mac client and Sunshine completed authenticated desktop listing over loopback. A second guest device was refused, and stopping or expiring the session closed the listener. File transfers were checked over mutual TLS using separate approvals for a file and a folder. We also ran both grants for the same device and verified that stopping one left the other usable. Live video across two physical machines and Linux guest streaming still require hardware validation. [Capability inventory](CAPABILITIES.md)
