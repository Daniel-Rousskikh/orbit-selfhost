# Orbit project entry point

Orbit is a free, personal, self-hosted Sunshine/Moonlight project. Each owner runs their own host and controls their own devices. Its source and tests are intended for independent collaborators.

- For install, network reachability, host startup and Sunshine PIN pairing, start with [the main guide](README.md).
- For app actions, platforms, grants, test coverage, and the full local MCP tool list, read [the capability inventory](CAPABILITIES.md).
- For read-only Personal folders, explicit text exchange, TLS pinning, device enrollment and revocation, use [the Personal guide](personal/README.md). Setup codes authorize a device. Keep them, private keys, clipboard text and personal state out of logs and commits.
- For guest access, read [Guest sharing](GUESTS.md). The owner approves a verified guest device for one scope in their own terminal. Use the separate grant for the requested action. Keep the terminal approval with the owner.
- For local/SSH tools and stdio MCP setup, use [the Workspace guide](clients/workspace/README.md). Start with MCP `tools/list`, then call `orbit_computers` with `{}`. Use only returned computer IDs and registered task names. Request the narrowest grant for the work, such as `files` plus `agent` to list one computer's transfer folder. Terminal and display actions require separate grants.
- For a change, choose the affected component and follow its build guide. [Desktop](clients/moonlight/README.md) · [Android](clients/android/README.md) · [iPhone/iPad](clients/ios/README.md) · [Linux host](platform/linux/README.md)
- Run the relevant tests and record which physical devices or platform builds were actually exercised. Submit source, pins, notices and reproducible build changes through [the contribution guide](CONTRIBUTING.md). [License](LICENSE) · [Upstream attribution](THIRD_PARTY_NOTICES.md)
