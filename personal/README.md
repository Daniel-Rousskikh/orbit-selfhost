# Personal files and clipboard

A Mac or Linux computer can run this optional endpoint for your own Orbit apps. It serves metadata and read-only file downloads from folders you select. It also holds one short plain-text clipboard entry in memory. You can use either feature without starting a stream. Use the same endpoint in two or more of your own apps to exchange clipboard text. To browse folders from a second host, run a separate endpoint there and select it in the client.

## Set up a host

Use Python 3.9 or newer on macOS or Linux. Initial setup uses the `openssl` command to create the host's self-signed TLS identity. Run the commands in the repository root. Replace `studio.local` with a name or LAN/VPN IP your devices can reach. Substitute the host's own interface IP for `192.0.2.10`, which is a documentation address.

```sh
python3 -m personal init --name 'My Studio'
mkdir -p "$HOME/OrbitLibrary"
ORBIT_LIBRARY_ID=$(python3 -m personal folder Library "$HOME/OrbitLibrary")
python3 -m personal pair 'My phone' --host studio.local --grant files --root "$ORBIT_LIBRARY_ID" --grant clipboard
python3 -m personal serve --bind 192.0.2.10
```

`pair` prints a private setup URI. Open **Files & Clipboard** on one device you own and enter that URI. The example grants access to Library and the text mailbox. Create a separate URI for each device, including the host computer's own Orbit client if you want its clipboard to participate. The URI contains the host certificate fingerprint and a device credential. A person who copies it can use that device's grants until revocation. Keep it out of screenshots, issues, public QR codes, logs, and source control.

The Personal service uses TCP 48443 by default. `serve` without `--bind` listens only on `127.0.0.1`. For another device, bind to a specific reachable address on a trusted LAN or your own private VPN. If you change the port, use `--port` on both `serve` and `pair`. Orbit does not set up a tunnel, forward router ports, or launch this endpoint at login. Ctrl-C stops it and clears the clipboard entry. Sunshine's streaming PIN and paired-certificate list are managed separately on the host. A Sunshine pairing never grants file or clipboard privileges.

## Limit or withdraw access

Use `--grant clipboard` on its own for text exchange. A files grant includes the currently registered folders. Later folders need a new device enrollment. Add `--root FOLDER_ID` to a `pair` command to select only that folder; repeat it for each permitted folder. To change a device's existing grants, revoke it and create a replacement URI.

```sh
python3 -m personal folders
python3 -m personal devices
python3 -m personal revoke DEVICE_ID
python3 -m personal unfolder FOLDER_ID
```

Revocation takes effect on new requests. Long hash and download operations recheck grants during the operation. Bytes already received by a client stay on that device. Removing a folder withdraws it from every grant. The default host profile is `~/.local/share/orbit-personal`, mode `0700`. Use `--state PRIVATE_DIRECTORY` **before** the subcommand to work with a different profile. The profile stores the TLS private key and device token hashes. Pairings survive restarts. The TLS certificate lasts two years; initialize a new private profile and re-enroll clients when rotating the host identity.

## Browsing and transfer

Opening a directory reads names, sizes and entry types. It never opens file payloads. The browser can list a 20 GiB video without transferring or hashing it. After selection, the host computes the file's SHA-256. Larger selected files show a preparation phase; repeated requests reuse the digest while the file's identity and metadata match. A download can continue from an offset against the same version. Before publishing the downloaded file, clients must verify the complete byte count and digest. Read-only grants have no upload, delete or rename operation.

Orbit checks the approved folder's filesystem and inode on each request. Listings and downloads exclude hidden names, symbolic links, hard-linked files, special devices and entries on a different filesystem. A Linux bind mount can expose another directory on the same filesystem. Keep those mounts outside your approved folders. A listing supports 4,000 visible entries. A single file supports up to 1 TiB. Use a dedicated content folder. A change of folder identity requires a new approval.

## Clipboard

**Send clipboard** explicitly reads plain text on the initiating device and replaces the host's current entry. **Copy on this device** explicitly retrieves the current entry and places it in that device's clipboard. Up to 64 KiB of UTF-8 text is supported, including line breaks. The service never monitors a system clipboard. It keeps the entry in process memory without request or content logs. Reset it by sending an empty string or stopping the service. All of your clients with a clipboard grant for this endpoint can read its current entry. File transfers are separate. Image and rich-text clipboard formats are unsupported.

For access by another person, use a separate guest invitation. Personal enrollment is for your own devices. [Guest sharing](../GUESTS.md) Windows, Android and iOS can use a compatible Orbit client, while hosting the endpoint currently requires macOS or Linux.

## Protocol for client maintainers

Authenticate every request with `Authorization: Bearer TOKEN`. Complete TLS and compare the exact leaf certificate's SHA-256 DER fingerprint with the private setup URI **before sending credentials**. Do not follow redirects. The URI format is `orbit-personal://HOST:PORT/DEVICE_ID#FINGERPRINT:TOKEN`. The credential belongs in the native client's private pairing store. Regular URLs and request logs must exclude it.

| Request | Reply |
| --- | --- |
| `GET /v1/info` | `name`, `deviceId`, `grants`, and authorized `roots` with `id` and `name` |
| `GET /v1/files?root=ID&path=RELATIVE` | `entries` containing `name`, `type` (`file` or `directory`) and `size` (bytes or `null`) |
| `GET /v1/content?root=ID&path=RELATIVE` | A streamed regular file with `Content-Length`, full `X-Orbit-SHA256`, and a strong quoted digest `ETag`. `HEAD` has the same metadata. Files larger than 32 MiB can initially return 202 with `Retry-After`, `processed`, and `size`; repeat the same request after the delay. |
| Resume with `Range: bytes=N-` and `If-Match: "DIGEST"` | 206 with `Content-Range` and full-object digest. A changed version returns 412, a missing validator returns 428, and an unsatisfiable range returns 416. Verify the assembled file before opening it. |
| `PUT /v1/clipboard` | Accepts `application/json` with one `text` string and returns `{"ok":true}` |
| `GET /v1/clipboard` | Returns `{"text":"..."}`. Status 404 means the mailbox has no entry. |

Encode relative paths and folder IDs as UTF-8 query parameters. A revoked token returns 401; an operation outside the device grant returns 403. The standard-library host reuses Workspace's descriptor-relative approved-root opener and its transfer limits. Run real loopback TLS tests from the repository root with `python3 -m unittest discover -s personal/tests -v`.
