import { spawn } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { selectAudioOutput } from './audio-outputs.mjs';
import { AudioCoordinator } from './audio.mjs';
import { audio, audioOutputs, config, configPath, connection, device, files, hostSpeakerRoute, initialize, save, withLock } from './core.mjs';
import { TransferStore } from './transfers.mjs';
import { addComputer } from './onboarding.mjs';
import { assertPrivate, writePrivate } from './private-storage.mjs';
import { terminalEnvironment, terminalRuntime } from './platform-runtime.mjs';
import { handoffPair, localStreams } from './streams.mjs';

const usage = `Orbit Workspace

  init                                     Create private local settings
  devices                                  Show saved computer IDs and permissions
  add NAME SSH_TARGET ABSOLUTE_FOLDER      Register a trusted macOS/Linux SSH host
  remove ID                                Forget a registered SSH computer
  grant ID files|terminal|audio|display|agent      Enable a permission on one computer
  revoke ID files|terminal|audio|display|agent     Disable a permission
  task-add ID NAME COMMAND                 Register a fixed command for MCP
  task-remove ID NAME                      Withdraw a registered task
  mcp on|off                               Allow or disable local MCP clients
  terminal ID                              Open a terminal in this window
  files ID [RELATIVE_FOLDER]               List a transfer folder
  copy FROM_ID SOURCE TO_ID DESTINATION    Copy a file between granted folders
  transfers                                Show transfer history and IDs
  resume JOB_ID | cancel JOB_ID            Resume or discard a paused transfer
  audio ID status|outputs|mute|unmute      Inspect or set an output
  audio ID select OUTPUT_ID|default        Choose the output used by Orbit
  speakers mute-all|restore|follow         Coordinate sound on approved computers

The local computer ID is this-computer. Run init once before using other commands.`;
const print = value => console.log(JSON.stringify(value, null, 2));
const allowed = new Set(['terminal', 'files', 'audio', 'display', 'agent']);
const audioState = resolve(dirname(configPath), 'speaker-state.json');
const speakers = new AudioCoordinator({
  audio,
  load: () => {
    if (!existsSync(audioState)) return null;
    assertPrivate(audioState, {max: 65536});
    return JSON.parse(readFileSync(audioState, 'utf8'));
  },
  store: state => writePrivate(audioState, JSON.stringify(state)),
  devices: () => config().devices.filter(d => d.enabled && d.audio)
});

async function openTerminal(id) {
  const remote = device(id, 'terminal');
  if (!process.stdin.isTTY || !process.stdout.isTTY) throw Error('Open a terminal window for this interactive command.');
  const shell = terminalRuntime();
  const [command, args] = remote.local ? [shell.command, shell.args] : connection(remote);
  const child = spawn(command, args, {stdio: 'inherit', cwd: shell.cwd, env: terminalEnvironment()});
  const watch = setInterval(() => {
    try { device(id, 'terminal'); }
    catch { child.kill('SIGTERM'); }
  }, 500);
  try {
    process.exitCode = await new Promise((ok, fail) => {
      child.once('error', fail);
      child.once('exit', code => ok(code ?? 1));
    });
  } finally { clearInterval(watch); }
}

async function followSpeakers() {
  if (process.platform === 'win32') throw Error('Stream speaker handoff requires macOS or Linux.');
  if (speakers.status().mode) throw Error('Restore coordinated sound before enabling stream handoff.');
  const stop = new AbortController();
  const finish = () => stop.abort();
  process.once('SIGINT', finish); process.once('SIGTERM', finish);
  console.log('Watching local Orbit stream sessions. Press Ctrl+C to restore sound and exit.');
  try {
    while (!stop.signal.aborted) {
      const pair = handoffPair(await localStreams(), config().devices);
      if (pair) {
        const {hasSpeakers} = await hostSpeakerRoute(pair.host);
        if (speakers.status().mode !== 'handoff' || speakers.load()?.targets?.at(-1)?.[0] !== pair.client || speakers.load()?.pairHost !== pair.host) {
          const result = await speakers.handoff(pair.host, pair.client, hasSpeakers);
          if (result.some(d => d.error)) throw Error('Could not complete speaker handoff. Check your audio devices.');
          const snapshot = speakers.load();
          if (snapshot) speakers.store({...snapshot, pairHost: pair.host});
        }
      } else if (speakers.status().mode === 'handoff') {
        const result = await speakers.restore();
        if (result.some(d => d.error)) throw Error('Some outputs still need restoration.');
      }
      await delay(1200, undefined, {signal: stop.signal}).catch(e => {if (e.name !== 'AbortError') throw e;});
    }
  } finally {
    process.removeListener('SIGINT', finish); process.removeListener('SIGTERM', finish);
    const result = await speakers.restore();
    if (result.some(d => d.error)) throw Error('Some outputs still need restoration. Reconnect and run speakers restore.');
  }
}

async function transferCommand(command, args) {
  return withLock('transfers', async () => {
    const store = new TransferStore();
    if (command === 'transfers') return print(store.list());
    if (command === 'cancel') { await store.cancel(args[0]); return print({id:args[0], state:'cancelled'}); }
    const [from,source,to,destination] = args;
    let id;
    if (command === 'copy') id = store.create({from,to,source,destination});
    else { id = args[0]; store.resume(id); }
    const pause = () => { if (store.active.has(id)) void store.pause(id); };
    process.once('SIGINT', pause); process.once('SIGTERM', pause);
    try {
      await store.active.get(id)?.promise;
      const job = store.jobs.get(id);
      print({id, state:job.state, bytes:job.bytes, sha256:job.sha256, error:job.error});
      if (job.state !== 'complete') process.exitCode = 1;
    } finally {
      process.removeListener('SIGINT', pause); process.removeListener('SIGTERM', pause);
    }
  });
}

async function run(command = 'help', ...args) {
  const [first, second, third] = args;
  if (command === 'help' || command === '--help' || command === '-h') return console.log(usage);
  if (command === 'init' && args.length === 0) return print({configuration: await initialize()});
  if (!existsSync(configPath)) throw Error('Initialize Orbit Workspace with the init command first.');
  if (command === 'devices' && !args.length) return print(config());
  if (command === 'add' && args.length === 3) {
    return print(await withLock('settings', () => addComputer({name:first, ssh:second, root:third, approved:true})));
  }
  if (command === 'remove' && args.length === 1) {
    return withLock('settings', () => {
      const settings = config(), found = settings.devices.find(d => d.id === first);
      if (!found || found.local) throw Error('Select a registered SSH computer.');
      settings.devices = settings.devices.filter(d => d.id !== first);
      save(settings); print({removed:first});
    });
  }
  if (['grant', 'revoke'].includes(command) && args.length === 2 && allowed.has(second)) {
    return withLock('settings', () => {
      const settings = config();
      const computer = settings.devices.find(d => d.id === first);
      if (!computer) throw Error('Unknown computer. Run devices to see computer IDs.');
      if (computer.local && process.platform === 'win32' && second === 'audio' && command === 'grant') throw Error('Audio controls require macOS or Linux.');
      if (second === 'display' && command === 'grant' && (!computer.local || process.platform !== 'darwin')) throw Error('Display controls require a local Mac.');
      computer[second] = command === 'grant';
      save(settings);
      print({id:first, [second]:computer[second]});
    });
  }
  if ((command === 'task-add' && args.length === 3) || (command === 'task-remove' && args.length === 2)) {
    if (!/^[a-z][a-z0-9-]{0,47}$/.test(second)) throw Error('Choose a lowercase task name, up to 48 characters.');
    return withLock('settings', () => {
      const settings = config(), d = settings.devices.find(d => d.id === first);
      if (!d) throw Error('Unknown computer.');
      const remaining = (d.tasks || []).filter(t => t.name !== second);
      if (command === 'task-add') {
        if (!third.trim() || third.includes('\0') || Buffer.byteLength(third) > 8192 || remaining.length >= 32) throw Error('Choose a command under 8192 bytes and at most 32 tasks.');
        remaining.push({name:second, command:third});
      }
      d.tasks = remaining; save(settings); print({id:first, tasks:remaining.map(t => t.name)});
    });
  }
  if (command === 'mcp' && args.length === 1 && ['on','off'].includes(first)) {
    return withLock('settings', () => {
      const settings = config(); settings.mcpEnabled = first === 'on'; save(settings);
      print({mcpEnabled: settings.mcpEnabled});
    });
  }
  if (command === 'terminal' && args.length === 1) return openTerminal(first);
  if (command === 'files' && [1,2].includes(args.length)) return print(await files(first, 'list', second || ''));
  if ((command === 'copy' && args.length === 4) || (command === 'transfers' && !args.length) ||
      (['cancel', 'resume'].includes(command) && args.length === 1)) return transferCommand(command, args);
  if (command === 'audio' && args.length === 3 && second === 'select') {
    return withLock('speakers', () => withLock('settings', async () => {
      let selected = null;
      if (third !== 'default') {
        selected = (await audioOutputs(first)).find(output => String(output.id) === third);
        if (!selected) throw Error('Choose an output ID from audio outputs.');
      }
      const load = () => ({...config(), audioRestore:speakers.load()});
      const persist = ({audioRestore,...settings}) => save(settings);
      print(await selectAudioOutput(first, selected, {speakers,load,persist,device,outputs:audioOutputs}));
    }));
  }
  if (command === 'audio' && args.length === 2) {
    if (second === 'status') return print(await audio(first));
    if (second === 'outputs') return print(await audioOutputs(first));
    if (['mute','unmute'].includes(second)) return print(await withLock('speakers', () => speakers.set(first, second === 'mute')));
  }
  if (command === 'speakers' && args.length === 1) {
    if (first === 'follow') return withLock('speakers', followSpeakers);
    if (['mute-all','restore'].includes(first)) {
      const result = await withLock('speakers', () => first === 'restore' ? speakers.restore() : speakers.muteAll());
      print(result);
      if (result.some(d => d.error)) process.exitCode = 1;
      return;
    }
  }
  throw Error('Unknown command or arguments. Run help for usage.');
}

run(...process.argv.slice(2)).catch(e => {console.error(e.message); process.exitCode = 1;});
