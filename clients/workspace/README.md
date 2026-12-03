# Orbit Workspace

Use a terminal on your computer to copy files, open shells, control audio, or connect an MCP client to computers you administer. Each permission is local to this installation. Workspace opens an outbound SSH connection only when you select a remote computer for an operation.

## Start here

Run these commands from the Orbit source directory with Node.js 22.13 or newer. File operations also require Python 3 (`python3` on macOS and Linux, `python` on Windows). `ORBIT_WORKSPACE_PYTHON` can point to a specific local interpreter. The ordinary CLI runs with the libraries included in Node and Python. On Windows, PowerShell must allow the included private-storage script to check Windows ACLs.

```sh
node clients/workspace/start.mjs help
node clients/workspace/start.mjs init
node clients/workspace/start.mjs devices
node clients/workspace/start.mjs files this-computer
```

Initialization creates `~/OrbitTransfers` and private settings in `~/.config/orbit/self-hosted`. It grants this installation access to the local transfer folder. Terminal, audio, display and agent permissions each require a separate grant. Prior Orbit installations keep their own settings and grants. On Unix, existing folders used for settings and transfers must be owned by the current user and private (mode `0700`).

## Use another computer

Configure your own SSH access first. Verify the host key with the owner and record it in `known_hosts`. The SSH account must have key-based access to the target and permission to use an existing transfer directory. Remote file and audio helpers support macOS and Linux hosts with Python 3. An SSH shell has all the privileges of that SSH login. Use a dedicated login if people sharing a machine need different access.

```sh
node clients/workspace/start.mjs add studio user@studio.local /home/user/OrbitTransfers
node clients/workspace/start.mjs devices
node clients/workspace/start.mjs grant COMPUTER_ID files
node clients/workspace/start.mjs copy this-computer sample.txt COMPUTER_ID incoming.txt
node clients/workspace/start.mjs grant COMPUTER_ID terminal
node clients/workspace/start.mjs terminal COMPUTER_ID
```

Replace `COMPUTER_ID` with the ID printed by `add`. Put `sample.txt` in `~/OrbitTransfers` first. Each side resolves relative file paths under its granted folder. Copies verify SHA-256 and reserve a new destination name. Press Ctrl+C during a CLI copy to pause it. Use `transfers`, `resume JOB_ID`, or `cancel JOB_ID` to manage it. Files on remote computers stay subject to the permissions of their SSH login. Revoke one permission with `revoke COMPUTER_ID files` or forget the SSH destination with `remove COMPUTER_ID`.

## Sound

Grant `audio` for each computer you want to control. Use `audio COMPUTER_ID outputs` to list actual devices and `audio COMPUTER_ID select OUTPUT_ID` to choose one. `audio COMPUTER_ID mute` and `unmute` control that computer. Linux audio control uses PipeWire and `wpctl`. macOS uses Core Audio. Hardware mute support varies by device.

`speakers mute-all` saves the original output IDs and mute states before changing them. `speakers restore` restores those same outputs. `speakers follow` runs in the foreground on macOS or Linux and watches for a single native Orbit stream to an approved SSH hostname with audio permission. Handoff can unmute the local client when the host uses a verified virtual output. A physical host output requires individual control because Orbit cannot verify its separation from stream capture. Press Ctrl+C to finish and restore the original settings.

## Optional MCP tools

From the Orbit directory, install the locked MCP dependencies, register the devices and tasks you intend the local client to use, then enable MCP. You can revoke grants while it runs. A terminal grant and an agent grant on a device allow MCP to run only named commands that the owner registers for that device. Register commands you trust and keep them independent of untrusted files and programs.

```sh
npm ci --prefix clients/workspace --ignore-scripts
node clients/workspace/start.mjs grant this-computer agent
node clients/workspace/start.mjs grant this-computer files
node clients/workspace/start.mjs grant this-computer terminal
node clients/workspace/start.mjs task-add this-computer uptime uptime
node clients/workspace/start.mjs mcp on
```

In the local MCP client, configure a stdio server with the absolute path to your Node executable as its command and the absolute path to `clients/workspace/mcp.mjs` as its sole argument. `orbit_computers` lists devices and registered task names available to that session. File listing and verified transfers require a files grant. `orbit_run` runs a named task. `orbit_job_submit`, `orbit_job_status`, and `orbit_job_cancel` manage up to two concurrent tasks for the life of the MCP connection. Each task has a time limit and bounded output. `mcp off` withdraws all agent access. `task-remove COMPUTER_ID NAME` withdraws an individual task.

Optional display controls use the included Objective-C helper on macOS 14 or newer. Build it locally using `sh clients/workspace/display-helper/build.sh` with the Xcode Command Line Tools, then grant `display` and `agent` to `this-computer`. `orbit_displays` reports current hardware and permissions. `orbit_display_control` can request a temporary virtual display. Some operations require macOS Accessibility or Screen Recording approval, and virtual displays depend on private macOS interfaces. The helper is ad-hoc signed for local development.

## Development

```sh
cd clients/workspace
node --test tests/*.test.mjs
```

The stdio integration test also runs when the locked MCP dependencies are installed. Each test creates disposable settings. For manual testing in an isolated user profile, set `ORBIT_WORKSPACE_CONFIG` to a file inside a private test directory. Keep that directory outside the checkout or use the Git-ignored `.orbit-workspace/` directory for local development. It can contain approved paths, SSH hostnames, task commands and transfer history. `init` always places the default transfer folder in the current user's home. A process interrupted during a locked operation can leave a lock directory. Check that all workspace commands have stopped before removing the specific empty lock directory named by the CLI.
