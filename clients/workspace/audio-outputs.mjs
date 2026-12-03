// A preference selects the control target; it never changes the OS playback route.
export const sameOutput=(a,b)=>!!a&&!!b&&a.id===b.id&&a.uid===b.uid&&a.platform===b.platform&&(a.platform!=='linux'||a.instance===b.instance);
const binding=d=>JSON.stringify([d.local===true,d.ssh||null]);
export async function selectAudioOutput(id,requested,{speakers,load,persist,device,outputs}){
 return speakers.exclusive(async()=>{
  const before=device(id,'audio'),identity=binding(before);
  if(load().audioRestore||load().autoSpeakers)throw Error('Turn off automatic speakers and restore coordinated sound before choosing an output.');
  let selected;
  if(requested!==null){
   if(!requested||!Number.isSafeInteger(requested.id)||requested.id<1||typeof requested.uid!=='string'||requested.uid.length>2048||!['darwin','linux'].includes(requested.platform))throw Error('Choose an available audio output.');
   const available=await outputs(id);selected=available.find(item=>sameOutput(item,requested));
   if(!selected||selected.controllable!==true)throw Error('This output is disconnected or does not support mute control. Refresh the list.');
   selected=Object.fromEntries(['id','uid','platform','instance','name','virtual'].filter(k=>selected[k]!==undefined).map(k=>[k,selected[k]]));
  }
  if(binding(device(id,'audio'))!==identity)throw Error('This computer changed while checking its outputs. Please retry.');
  const current=load();if(current.audioRestore||current.autoSpeakers)throw Error('Restore coordinated sound before choosing an output.');
  const d=current.devices.find(item=>item.id===id);
  if(!d||!d.enabled||!d.audio||binding(d)!==identity)throw Error('This computer has not granted audio access.');
  if(selected)d.audioOutput=selected;else delete d.audioOutput;
  persist(current);return {output:selected||null};
 });
}
