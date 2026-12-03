import {commandRuntime, sshExecutable, terminalRuntime, pythonExecutable} from './platform-runtime.mjs';
import {assertPrivate, ensurePrivateDirectory, writePrivate, windows} from './private-storage.mjs';
import {readFileSync, existsSync, realpathSync, statSync, mkdirSync, rmdirSync} from 'node:fs';
import {homedir} from 'node:os';
import {dirname, resolve} from 'node:path';
import {spawn, execFile} from 'node:child_process';

export const configPath = process.env.ORBIT_WORKSPACE_CONFIG || resolve(homedir(), '.config/orbit/self-hosted/workspace.json');
export function config() {
    assertPrivate(dirname(configPath), {directory: true});
    assertPrivate(configPath, {max: 262144});
    const settings = JSON.parse(readFileSync(configPath, 'utf8'));
    if (!Array.isArray(settings.devices) || settings.devices.some(d => d.transport || (!d.local && !d.ssh))) {
        throw Error('Use a new local workspace configuration.');
    }
    return settings;
}
export function save(settings) {
    writePrivate(configPath, JSON.stringify(settings, null, 2) + '\n');
}
// Serialize permission changes and audio snapshots across CLI processes. A lock
// left by an abrupt exit must be removed by its owner before another write.
export async function withLock(name, operation) {
    ensurePrivateDirectory(dirname(configPath));
    const path = configPath + '.' + name + '.lock';
    try { mkdirSync(path, {mode: 0o700}); }
    catch (e) {
        if (e.code === 'EEXIST') throw Error('Workspace is busy. If all Orbit workspace processes have stopped, remove the stale lock at ' + path);
        throw e;
    }
    try { return await operation(); }
    finally { rmdirSync(path); }
}
export async function initialize() {
    return withLock('settings', () => {
        if (existsSync(configPath)) {config(); return configPath;}
        const root = resolve(homedir(), 'OrbitTransfers');
        ensurePrivateDirectory(root);
        const stat = statSync(root, {bigint:true});
        const rootIdentity = {dev: String(stat.dev), ino: String(stat.ino)};
        save({mcpEnabled: false, devices: [{id: 'this-computer', name: 'This computer', local: true,
            platform: process.platform, root: realpathSync(root), rootIdentity: windows ? undefined : rootIdentity, enabled: true, files: true, terminal: false,
            audio: false, agent: false}]});
        return configPath;
    });
}
export function device(id, permission, agent = false) {
    const settings = config();
    if (agent && !settings.mcpEnabled) throw Error('Local agent access is disabled');
    const d = settings.devices.find(d => d.id === id);
    if (!d?.enabled || d[permission] !== true || (agent && d.agent !== true)) {
        throw Error('This computer has not granted that permission');
    }
    return d;
}
export function connection(d,args=[]){if(d.local)return [terminalRuntime().command,args];if(typeof d.ssh!=='string'||!/^[-\w.@:]+$/.test(d.ssh)||d.ssh.startsWith('-'))throw Error('Invalid configured SSH target');return [sshExecutable,['-o','ClearAllForwardings=yes','-o','ForwardAgent=no','-o','ForwardX11=no','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=8','-o','ServerAliveInterval=5','-o','ServerAliveCountMax=2','--',d.ssh,...args]];}
export const quote=s=>"'"+s.replaceAll("'","'\\''")+"'";
const remoteSupervisor=readFileSync(new URL('./remote-command.py',import.meta.url),'utf8');
export function execute(d,command,{input='',signal,limit=2*1024*1024,timeout=30000,program}={}){return new Promise((ok,no)=>{
 if(signal?.aborted)return no(Error('Operation cancelled'));
 const [exe,args]=d.local?(program||commandRuntime(command)):connection(d,['python3 -c '+quote(remoteSupervisor)]);
 const p=spawn(exe,args,{stdio:['pipe','pipe','pipe'],detached:!windows,windowsHide:true,env:{...process.env,PYTHONDONTWRITEBYTECODE:'1'}});let out='',err='',done=false;
 function stop(){if(windows){if(p.pid&&p.exitCode===null){execFile(resolve(process.env.SystemRoot||'C:\\Windows','System32/taskkill.exe'),['/PID',String(p.pid),'/T','/F'],{windowsHide:true},()=>{});}return;}if(!p.pid)return;try{process.kill(-p.pid,'SIGTERM');}catch{return;}setTimeout(()=>{try{process.kill(-p.pid,'SIGKILL');}catch{}},250).unref();}
 const cancel=()=>{stop();finish(Error('Operation cancelled'));};signal?.addEventListener('abort',cancel,{once:true});
 const timer=setTimeout(()=>{stop();finish(Error('Operation timed out'));},timeout);
 function finish(e){if(done)return;done=true;clearTimeout(timer);signal?.removeEventListener('abort',cancel);e?no(e):ok(out);}
 p.on('error',finish);p.stdout.on('data',b=>{out+=b;if(Buffer.byteLength(out)>limit){stop();finish(Error('Output limit reached'));}});p.stderr.on('data',b=>{if(err.length<4096)err+=b;});
 p.on('close',code=>{p.stdin.destroy();stop();finish(code?Error(err.trim()||'Remote operation failed'):null);});p.stdin.on('error',()=>{});
 if(d.local)p.stdin.end(input);else p.stdin.write(JSON.stringify({command,input})+'\n');
 });}
const worker=readFileSync(new URL('./files.py',import.meta.url),'utf8');
const windowsWorker=readFileSync(new URL('./files-windows.py',import.meta.url),'utf8');
export function executePython(d,source,input,options={}){return execute(d,'python3 -B -c '+quote(source),{...options,input:JSON.stringify(input),...(d.local?{program:[pythonExecutable(),['-B','-c',source]]}:{})});}
export async function files(id,op,path='',extra={},agent=false,signal){const d=device(id,'files',agent);if(!d.root)throw Error('No transfer folder granted');const value=JSON.parse(await executePython(d,d.local&&windows?windowsWorker:worker,{...extra,op,root:d.root,rootIdentity:d.rootIdentity,path},{signal,timeout:op==='hash'||op==='commit'?3600000:30000}));if(typeof value.error==='string')throw Error(value.error);return value;}
export async function transfer(from,to,source,destination,options={}){const {copyFile}=await import('./transfers.mjs');return copyFile({from,to,source,destination},options);}
const audioWorker=readFileSync(new URL('./audio-device.py',import.meta.url),'utf8');
export async function audio(id,muted,output){const d=device(id,'audio');const result=JSON.parse(await executePython(d,audioWorker,{muted,output:output||d.audioOutput}));if(typeof result.error==='string')throw Error(result.error);return result;}
export async function audioOutputs(id){const d=device(id,'audio');const result=JSON.parse(await executePython(d,audioWorker,{list:true}));if(typeof result.error==='string')throw Error(result.error);if(!Array.isArray(result.outputs)||result.outputs.length>128)throw Error('Audio outputs are unavailable');return result.outputs;}
// A virtual sink can carry the stream itself. Never mute it as a physical speaker.
export async function hostSpeakerRoute(id){const status=await audio(id);if(status.output.virtual)return {hasSpeakers:false};throw Error('Automatic handoff needs a verified separate speaker output on this host. Individual audio controls remain available.');}
