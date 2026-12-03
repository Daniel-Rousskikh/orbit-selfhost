import {spawn} from 'node:child_process';
import {existsSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {device} from './core.mjs';
const helper=fileURLToPath(new URL('./display-helper/build/Orbit Display.app/Contents/MacOS/orbit-display',import.meta.url));
export const displayActions=new Set(['status','requestPermissions','wiggle','createVirtual','removeVirtual','virtualOnly','mainDisplayOff','restorePhysical']);
export function validateDisplayRequest(input){
  if(!input||typeof input!=='object'||Array.isArray(input)||Object.keys(input).some(k=>!['computer','action','width','height','refreshRate','displayId'].includes(k)))throw Error('Invalid display request.');
  if(typeof input.computer!=='string'||!displayActions.has(input.action))throw Error('Choose a computer and display action.');
  const request={action:input.action};
  if(input.action==='createVirtual'){
    for(const [key,min,max] of [['width',640,7680],['height',480,4320],['refreshRate',24,240]]){if(!Number.isInteger(input[key])||input[key]<min||input[key]>max)throw Error('Choose a supported display size and refresh rate.');request[key]=input[key];}
  }
  if(['removeVirtual','virtualOnly','mainDisplayOff'].includes(input.action)){if(!Number.isInteger(input.displayId)||input.displayId<=0||input.displayId>0xffffffff)throw Error('Choose an Orbit virtual display.');request.displayId=input.displayId;}
  return request;
}
export function createDisplayController({command=helper,spawnImpl=spawn}={}){
  let child,nextId=0,buffer='';const waiting=new Map();
  function fail(error){for(const p of waiting.values()){clearTimeout(p.timer);p.reject(error);}waiting.clear();}
  function start(){
    if(child)return;
    const p=spawnImpl(command,[],{stdio:['pipe','pipe','pipe']});child=p;buffer='';
    p.stdout.on('data',chunk=>{buffer+=chunk;if(buffer.length>262144){p.kill();fail(Error('Display helper response exceeded its limit.'));return;}
      for(let pos;(pos=buffer.indexOf('\n'))>=0;){const line=buffer.slice(0,pos);buffer=buffer.slice(pos+1);try{const value=JSON.parse(line),pending=waiting.get(value.id);if(!pending)continue;waiting.delete(value.id);clearTimeout(pending.timer);value.ok===true||value.restartRequired===true?pending.resolve(value):pending.reject(Error(value.error||'Display operation failed.'));}catch{fail(Error('Display helper returned an invalid response.'));}}
    });
    p.stderr.on('data',()=>{});
    p.on('error',()=>{if(child===p){child=null;fail(Error('Display controls could not start.'));}});
    p.on('exit',()=>{if(child===p){child=null;fail(Error('Display controls stopped; temporary displays are being restored.'));}});
    p.stdin.on('error',()=>{if(child===p)fail(Error('Display controls stopped.'));});
  }
  return {
    request(value){start();const id=++nextId;return new Promise((resolve,reject)=>{const timer=setTimeout(()=>{waiting.delete(id);reject(Error('Display operation timed out.'));void this.stop();},20000);waiting.set(id,{resolve,reject,timer});child.stdin.write(JSON.stringify({...value,id})+'\n');});},
    async stop(){const p=child;if(!p)return;child=null;fail(Error('Display access was withdrawn.'));p.stdin.end();await new Promise(resolve=>{const timeout=setTimeout(()=>{p.kill('SIGTERM');resolve();},3000);p.once('exit',()=>{clearTimeout(timeout);resolve();});});}
  };
}
const controller=createDisplayController();
const activeGrants=new Map();let grantWatch;
export async function displayOperation(input,{agent=false}={}){
  const request=validateDisplayRequest(input),d=device(input.computer,'display',agent);
  if(!d.local||process.platform!=='darwin')throw Error('Direct display controls are currently available on this Mac. Configure Windows stream display modes in its hosting settings.');
  if(!existsSync(helper))throw Error('Build the local helper using clients/workspace/display-helper/build.sh to use this feature.');
  let result=await controller.request(request);
  if(result.restartRequired===true){
    if(input.action!=='removeVirtual'||result.displayId!==input.displayId)throw Error('Display cleanup could not be verified.');
    await controller.stop();
    let removed=false;
    for(let i=0;i<30;i++){const current=await controller.request({action:'status'});if(!current.displays?.some(d=>d.id===input.displayId)){removed=true;break;}await new Promise(r=>setTimeout(r,100));}
    if(!removed)throw Error('macOS has not removed the virtual monitor. Physical displays have been restored.');
    result={ok:true,removed:input.displayId,message:'Virtual monitor removed.'};
  }
  try{device(input.computer,'display',agent);}catch(error){await stopDisplays();throw error;}
  if(['createVirtual','virtualOnly','mainDisplayOff'].includes(input.action)){
    activeGrants.set(input.computer+':'+agent,{computer:input.computer,agent});
    if(!grantWatch){grantWatch=setInterval(()=>{try{for(const grant of activeGrants.values())device(grant.computer,'display',grant.agent);}catch{void stopDisplays();}},1000);grantWatch.unref();}
  }
  return result;
}
export async function stopDisplays(){clearInterval(grantWatch);grantWatch=null;activeGrants.clear();await controller.stop();}
