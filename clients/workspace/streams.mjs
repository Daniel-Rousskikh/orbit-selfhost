import {readdir,lstat} from 'node:fs/promises';
import {homedir,platform} from 'node:os';
import {join,isAbsolute} from 'node:path';
import {createConnection} from 'node:net';
const cache=platform()==='darwin'?join(homedir(),'Library/Caches'):
 isAbsolute(process.env.XDG_CACHE_HOME || '')?process.env.XDG_CACHE_HOME:join(homedir(),'.cache');
const directory=join(cache,'orbit/sessions');
export async function localStreams(){let names;try{const s=await lstat(directory);if(!s.isDirectory()||s.isSymbolicLink()||s.uid!==process.getuid() || (s.mode & 0o077))return [];names=await readdir(directory);}catch{return [];}
 const found=await Promise.all(names.filter(n=>/^stream-\d+$/.test(n)).slice(0,16).map(async name=>{const path=join(directory,name);try{const s=await lstat(path);if(!s.isSocket()||s.uid!==process.getuid() || (s.mode & 0o077))return null;}catch{return null;}
 return new Promise(resolve=>{let data='',done=false;const socket=createConnection(path);function end(result){if(done)return;done=true;socket.destroy();resolve(result);}socket.setTimeout(1000,()=>end(null));socket.on('connect',()=>socket.write('status\n'));socket.on('error',()=>end(null));socket.on('end',()=>end(null));socket.on('data',chunk=>{data+=chunk;if(data.length>16384)return end(null);if(data.includes('\n')){try{const x=JSON.parse(data.split('\n')[0]);end(typeof x.address==='string'?{host:x.host,address:x.address}:null);}catch{end(null);}}});});}));return found.filter(Boolean);
}
export function handoffPair(streams,devices){const local=devices.find(d=>d.local&&d.enabled&&d.audio);if(!local||streams.length!==1)return null;const host=devices.find(d=>!d.local&&d.enabled&&d.audio&&[d.streamAddress,d.ssh?.split('@').pop()].includes(streams[0].address));return host?{host:host.id,client:local.id}:null;}
