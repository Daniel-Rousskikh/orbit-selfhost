import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, statSync, writeFileSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const base = mkdtempSync(join(tmpdir(), 'orbit-selfhost-'));
const start = fileURLToPath(new URL('../start.mjs', import.meta.url));
const file = join(base, 'settings', 'workspace.json');
const env = {...process.env, HOME:base, USERPROFILE:base, ORBIT_WORKSPACE_CONFIG:file};
const run = (...args) => JSON.parse(execFileSync(process.execPath, [start,...args], {env, encoding:'utf8'}));

test('private CLI initialization, permissions and copy survive fresh processes', () => {
  assert.equal(run('init').configuration, file);
  const cfg = run('devices');
  assert.equal(cfg.mcpEnabled, false);
  const [d] = cfg.devices;
  assert.equal(d.agent, false); assert.equal(d.terminal, false); assert.equal(d.audio, false);
  if (process.platform !== 'win32') assert.equal(statSync(file).mode & 0o777, 0o600);
  run('grant', d.id, 'terminal'); run('init'); assert.equal(run('devices').devices[0].terminal, true);
  writeFileSync(join(d.root,'original'), 'stage one');
  assert.equal(run('files', d.id).entries[0].name, 'original');
  const result = run('copy', d.id, 'original', d.id, 'duplicate');
  assert.equal(result.state, 'complete'); assert.equal(result.sha256.length, 64);
  assert.equal(readFileSync(join(d.root, 'duplicate'), 'utf8'), 'stage one');
  assert.equal(run('transfers')[0].id, result.id);
  run('revoke', d.id, 'files');
  const denied = spawnSync(process.execPath, [start,'files',d.id], {env, encoding:'utf8'});
  assert.notEqual(denied.status, 0); assert.match(denied.stderr, /permission/);
});

const sdkInstalled = existsSync(new URL('../node_modules/@modelcontextprotocol/sdk/package.json', import.meta.url));
test('MCP stdio grants, scoped files, fixed commands and revocation', {skip:!sdkInstalled}, async () => {
  const {Client} = await import('@modelcontextprotocol/sdk/client/index.js');
  const {StdioClientTransport} = await import('@modelcontextprotocol/sdk/client/stdio.js');
  run('init');
  const transport = new StdioClientTransport({command:process.execPath,args:[fileURLToPath(new URL('../mcp.mjs',import.meta.url))], env});
  const client = new Client({name:'orbit-test', version:'1'});
  try {
    await client.connect(transport);
    const tools = await client.listTools(); assert.ok(tools.tools.some(t => t.name === 'orbit_files'));
    const call = (name, args={}) => client.callTool({name, arguments:args});
    assert.equal((await call('orbit_computers')).isError, true);
    run('mcp','on'); const d = 'this-computer'; run('grant',d,'files');
    assert.equal((await call('orbit_files',{computer:d})).isError, true);
    run('grant',d,'agent'); assert.ok(!(await call('orbit_files',{computer:d})).isError);
    assert.equal((await call('orbit_run',{computer:d,name:'unknown'})).isError, true);
    run('grant',d,'terminal'); run('task-add',d,'hello','echo orbit-ready');
    const job = await call('orbit_run',{computer:d,name:'hello'});
    assert.equal(JSON.parse(job.content[0].text).output.trim(), 'orbit-ready');
    run('task-remove',d,'hello'); assert.equal((await call('orbit_run',{computer:d,name:'hello'})).isError, true);
    run('mcp','off'); assert.equal((await call('orbit_files',{computer:d})).isError, true);
    if (process.platform !== 'win32') {
      run('mcp','on'); run('task-add',d,'delayed','sleep 1; touch "$HOME/finished"');
      const submitted = await call('orbit_job_submit',{computer:d,name:'delayed'});
      assert.ok(!submitted.isError);
      await client.close();
      await new Promise(ok => setTimeout(ok,1150));
      assert.equal(existsSync(join(base,'finished')), false, 'disconnect cancels owner-approved tasks');
    }
  } finally {await client.close();}
});
test.after(() => rmSync(base, {recursive:true, force:true}));
