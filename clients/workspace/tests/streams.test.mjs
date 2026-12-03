import test from 'node:test';
import assert from 'node:assert/strict';
import {chmodSync, mkdirSync, mkdtempSync, rmSync} from 'node:fs';
import {createServer} from 'node:net';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';

const run = promisify(execFile);
test('stream status is discovered only from private owner-only IPC', {skip:process.platform === 'win32'}, async () => {
  const home = mkdtempSync(join(process.platform === 'darwin' ? '/private/tmp' : tmpdir(), 'orbit-status-'));
  const cache = join(home, process.platform === 'darwin' ? 'Library/Caches' : 'custom-cache');
  const directory = join(cache, 'orbit/sessions'); mkdirSync(directory, {recursive:true, mode:0o700});
  const socket = join(directory, 'stream-17');
  const server = createServer(peer => peer.once('data', data => {
    assert.equal(data.toString(), 'status\n'); peer.end('{"address":"studio.local","host":"studio"}\n');
  }));
  const read = async () => {
    const module = new URL('../streams.mjs', import.meta.url).href;
    const code = `import {localStreams} from ${JSON.stringify(module)}; console.log(JSON.stringify(await localStreams()));`;
    return JSON.parse((await run(process.execPath, ['--input-type=module','-e',code], {env:{...process.env,HOME:home,XDG_CACHE_HOME:cache}})).stdout);
  };
  try {
    await new Promise((ok, fail) => {server.once('error',fail); server.listen(socket,ok);});
    chmodSync(socket,0o600); assert.deepEqual(await read(), [{address:'studio.local',host:'studio'}]);
    chmodSync(socket,0o660); assert.deepEqual(await read(), []);
    chmodSync(socket,0o600); chmodSync(directory,0o750); assert.deepEqual(await read(), []);
  } finally {await new Promise(ok => server.close(ok)); rmSync(home, {recursive:true,force:true});}
});
