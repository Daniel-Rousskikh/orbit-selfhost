import {assertPrivate,writePrivate} from './private-storage.mjs';
import {readFileSync} from 'node:fs';
import {dirname,resolve} from 'node:path';
import {randomUUID,createHash} from 'node:crypto';
import {configPath,device,files} from './core.mjs';
const MAX_BYTES=1024**4;
const binding=d=>createHash('sha256').update(JSON.stringify({id:d.id,local:!!d.local,ssh:d.ssh||null,root:d.root})).digest('hex');
function path(value){if(typeof value!=='string'||!value||value.length>4096||value.startsWith('/')||value.includes('\0')||value.split('/').some(p=>!p||p==='.'||p==='..'))throw Error('Choose a relative file path inside the approved folder');return value;}
function permits(j){const from=device(j.from,'files',j.agent),to=device(j.to,'files',j.agent);if(binding(from)!==j.sourceGrant||binding(to)!==j.destinationGrant)throw Error('A computer or transfer folder changed. Start a new transfer.');}
function newJob(input,{agent=false}={}){const {from,to}=input,source=path(input.source),destination=path(input.destination),id=randomUUID();const a=device(from,'files',agent),b=device(to,'files',agent);if(from===to&&source===destination)throw Error('Choose a different destination');const parent=destination.split('/').slice(0,-1);return {id,from,to,source,destination,temporary:[...parent,'.orbit-transfer-'+id].join('/'),sourceGrant:binding(a),destinationGrant:binding(b),agent:!!agent,state:'paused',bytes:0,total:0,created:Date.now(),updated:Date.now(),sourceMetadata:null,temporaryIdentity:null,sha256:null};}
async function cleanup(j){if(binding(device(j.to,'files',j.agent))!==j.destinationGrant)throw Error('Destination grant changed');await files(j.to,'remove',j.temporary,j.temporaryIdentity?{identity:j.temporaryIdentity}:{},j.agent);}
export async function runTransfer(j,{signal:outerSignal,checkpoint=()=>{},progress=()=>{}}={}){
 const revoked=new AbortController(),signal=outerSignal?AbortSignal.any([outerSignal,revoked.signal]):revoked.signal;let revocationError;
 const watchdog=setInterval(()=>{try{permits(j);}catch(e){revocationError=e;revoked.abort();}},500);
 try{
 const changed=()=>{j.updated=Date.now();checkpoint(j);progress({bytes:j.bytes,total:j.total,phase:j.phase});};
 const check=()=>{if(signal?.aborted)throw Error('Transfer paused');permits(j);};
 check();const source=await files(j.from,'stat',j.source,{},j.agent,signal);
 if(!source.exists)throw Error('Source file no longer exists');
 if(j.sourceMetadata&&JSON.stringify(source.fingerprint)!==JSON.stringify(j.sourceMetadata))throw Error('Source changed; start a new transfer');
 if(!j.sourceMetadata){j.sourceMetadata=source.fingerprint;j.total=source.size;changed();}
 if(!Number.isSafeInteger(j.total)||j.total<0||j.total>MAX_BYTES)throw Error('Maximum file size is 1 TiB');
 let partial=await files(j.to,'stat',j.temporary,{},j.agent,signal);
 const destination=await files(j.to,'stat',j.destination,{},j.agent,signal);
 // Recover an atomic commit whose success reply/checkpoint was lost. Both names
 // must still point to the same private inode, and the published bytes must hash.
 if(destination.exists){
  if(!partial.exists||!j.sha256||JSON.stringify(destination.identity)!==JSON.stringify(partial.identity))throw Error('A file already exists at the destination');
  const published=await files(j.to,'hash',j.destination,{identity:partial.identity},j.agent,signal);
  if(published.sha256!==j.sha256||published.size!==j.total)throw Error('Published destination changed');
  j.bytes=j.total;j.phase='complete';changed();return {bytes:j.total,sha256:j.sha256};
 }
 if(partial.exists){
  if(j.temporaryIdentity&&JSON.stringify(j.temporaryIdentity)!==JSON.stringify(partial.identity))throw Error('Transfer temporary was replaced');
  if(partial.size>j.total)throw Error('Partial transfer is larger than the source');
  j.phase='checking';changed();
  const [a,b]=await Promise.all([files(j.from,'hash',j.source,{length:partial.size,fingerprint:j.sourceMetadata},j.agent,signal),files(j.to,'hash',j.temporary,{identity:partial.identity},j.agent,signal)]);
  if(a.sha256!==b.sha256)throw Error('Partial transfer does not match the source. Cancel it and start again.');
  j.temporaryIdentity=partial.identity;j.bytes=partial.size;changed();
 }else if(j.bytes>0||j.temporaryIdentity)throw Error('Partial transfer is missing. Start a new transfer.');
 j.phase='copying';changed();
 while(j.bytes<j.total||!partial.exists){
  check();const chunk=await files(j.from,'read',j.source,{offset:j.bytes,fingerprint:j.sourceMetadata},j.agent,signal);const size=Buffer.byteLength(chunk.data,'base64');
  if(chunk.size!==j.total||j.bytes+size>j.total||(!size&&j.bytes<j.total))throw Error('Source changed while copying');
  check();const result=await files(j.to,'write',j.temporary,{offset:j.bytes,data:chunk.data,create:!partial.exists,...(j.temporaryIdentity?{identity:j.temporaryIdentity}:{})},j.agent,signal);
  j.temporaryIdentity=result.identity;partial.exists=true;j.bytes+=size;changed();
 }
 check();j.phase='verifying';changed();const hash=await files(j.from,'hash',j.source,{fingerprint:j.sourceMetadata},j.agent,signal);j.sha256=hash.sha256;changed();
 check();await files(j.to,'commit',j.temporary,{destination:j.destination.split('/').pop(),sha256:j.sha256,size:j.total,identity:j.temporaryIdentity},j.agent,signal);
 j.phase='complete';changed();return {bytes:j.total,sha256:j.sha256};
 }catch(error){throw revocationError||error;}finally{clearInterval(watchdog);}
}
export async function copyFile(input,options={}){const j=newJob(input,options);try{const result=await runTransfer(j,options);await cleanup(j);return result;}catch(error){await cleanup(j).catch(()=>{});throw error;}}
export class TransferStore{
 constructor({file=process.env.ORBIT_TRANSFER_STATE||resolve(dirname(configPath),'transfers.json')}={}){this.file=file;this.jobs=new Map();this.active=new Map();try{assertPrivate(file,{max:1048576});const records=JSON.parse(readFileSync(file,'utf8'));if(!Array.isArray(records)||records.length>100)throw Error('Invalid transfer history');for(const j of records){if(!/^[a-f0-9-]{36}$/.test(j.id)||!['paused','running','complete','cancelled'].includes(j.state)||!Number.isSafeInteger(j.bytes)||j.bytes<0||j.bytes>MAX_BYTES)throw Error('Invalid saved transfer');path(j.source);path(j.destination);if(j.temporary!==[...j.destination.split('/').slice(0,-1),'.orbit-transfer-'+j.id].join('/'))throw Error('Invalid transfer temporary');if(j.state==='running'){j.state='paused';j.error='Paused when Orbit restarted. Resume to continue.';}this.jobs.set(j.id,j);}}catch(e){if(e.code!=='ENOENT')throw e;}this.persist();}
 persist(){writePrivate(this.file,JSON.stringify([...this.jobs.values()]));}
 list(){return [...this.jobs.values()].map(({temporaryIdentity,sourceMetadata,sourceGrant,destinationGrant,temporary,agent,...j})=>({...j})).reverse();}
 create(input){if(this.active.size>=2)throw Error('Two transfers are already running');if(this.jobs.size>=100){for(const [id,j]of this.jobs)if(['complete','cancelled'].includes(j.state)&&!j.cleanupPending){this.jobs.delete(id);break;}if(this.jobs.size>=100)throw Error('Finish or cancel an existing transfer first');}const j=newJob(input);this.jobs.set(j.id,j);this.persist();this.resume(j.id);return j.id;}
 resume(id){const j=this.jobs.get(id);if(!j||j.state!=='paused')throw Error('This transfer cannot be resumed');if(this.active.size>=2)throw Error('Two transfers are already running');permits(j);j.state='running';j.error=null;this.persist();const control={abort:new AbortController(),action:'pause'};this.active.set(id,control);control.promise=(async()=>{try{await runTransfer(j,{signal:control.abort.signal,checkpoint:()=>this.persist()});j.state='complete';j.error=null;this.persist();try{await cleanup(j);j.cleanupPending=false;}catch(e){j.cleanupPending=true;j.error='Transferred. Temporary cleanup is pending.';}}catch(error){j.state=control.action==='cancel'?'cancelled':'paused';j.error=error.message;if(control.action==='cancel'){try{await cleanup(j);j.cleanupPending=false;j.error=null;}catch(e){j.cleanupPending=true;j.error='Cancelled. Temporary cleanup needs the original computer permissions.';}}}finally{j.updated=Date.now();this.active.delete(id);this.persist();}})();control.promise.catch(()=>{j.state='paused';j.error='Could not save transfer progress. Check storage space.';});return control.promise;}
 async pause(id){const control=this.active.get(id);if(!control)throw Error('This transfer is not running');control.action='pause';control.abort.abort();await control.promise;}
 async cancel(id){const j=this.jobs.get(id);if(!j)throw Error('Transfer not found');const control=this.active.get(id);if(control){control.action='cancel';control.abort.abort();await control.promise;return;}if(j.state==='complete'&&!j.cleanupPending)throw Error('Completed transfers cannot be cancelled');if(j.state!=='complete')j.state='cancelled';try{await cleanup(j);j.cleanupPending=false;j.error=null;}catch{j.cleanupPending=true;j.error='Cancelled. Temporary cleanup needs the original computer permissions.';}j.updated=Date.now();this.persist();}
 async shutdown(){await Promise.all([...this.active].map(([id])=>this.pause(id)));}
}
