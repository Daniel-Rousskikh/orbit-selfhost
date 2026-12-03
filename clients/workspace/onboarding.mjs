import {randomUUID} from 'node:crypto';
import {config,save,connection,execute,quote} from './core.mjs';
const probeScript=`import json,os,sys,stat
p=json.loads(sys.stdin.read())['root']
if not os.path.isabs(p) or os.path.realpath(p)!=p or not os.path.isdir(p): raise ValueError('Choose an existing folder without symbolic links')
if not os.access(p,os.R_OK|os.W_OK): raise ValueError('The transfer folder must be readable and writable')
s=os.stat(p)
print(json.dumps({'platform':sys.platform,'root':p,'rootIdentity':{'dev':str(s.st_dev),'ino':str(s.st_ino)}}))`;
export async function addComputer(input,{load=config,persist=save,probe=execute}={}){
 if(!input||typeof input.name!=='string'||!input.name.trim()||input.name.length>80)throw Error('Enter a computer name, up to 80 characters.');
 if(typeof input.ssh!=='string'||input.ssh.length>253)throw Error('Enter your existing SSH address or alias.');
 const target=input.ssh.trim();connection({ssh:target});
 if(typeof input.root!=='string'||input.root.length>4096||!input.root.startsWith('/')||input.root==='/'||/[\x00-\x1f]/.test(input.root))throw Error('Choose an existing absolute transfer folder, such as /home/you/OrbitTransfers.');
 const root=input.root.replace(/\/+$/,'');if(root.split('/').some(p=>p==='.'||p==='..'))throw Error('Use the full transfer folder path without dot segments.');
 if(input.approved!==true)throw Error('Approve this computer and the selected permissions first.');
 if(load().devices.length>=32)throw Error('This workspace supports up to 32 computers.');
 let info;try{info=JSON.parse(await probe({ssh:target},'python3 -c '+quote(probeScript),{input:JSON.stringify({root}),timeout:15000}));}catch{throw Error('Could not verify this computer. Check its saved SSH key, trusted host identity, Python 3, and an existing writable transfer folder.');}
 if(!['linux','darwin'].includes(info.platform)||info.root!==root||!/^\d+$/.test(info.rootIdentity?.dev)||!/^\d+$/.test(info.rootIdentity?.ino))throw Error('Workspace connections currently support macOS and Linux with Python 3.');
 const current=load();if(current.devices.length>=32)throw Error('This workspace supports up to 32 computers.');if(current.devices.some(d=>d.ssh===target))throw Error('This SSH computer is already approved.');
 const device={id:randomUUID(),name:input.name.trim(),ssh:target,root,rootIdentity:info.rootIdentity,platform:info.platform,enabled:true,terminal:input.terminal===true,files:input.files===true,audio:input.audio===true,agent:false};current.devices.push(device);persist(current);return {id:device.id,name:device.name};
}
