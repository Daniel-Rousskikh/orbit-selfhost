// Keep original states on disk before changing a speaker, so restoration survives a restart.
export class AudioCoordinator {
  constructor({audio,load,store,devices}) {Object.assign(this,{audio,load,store,devices});this.busy=false;this.error=null;}
  status(){return {busy:this.busy,mode:this.load()?.mode||null,pending:Object.keys(this.load()?.before||{}),error:this.error};}
  async exclusive(fn){if(this.busy)throw Error('A speaker change is already running');this.busy=true;try{return await fn();}finally{this.busy=false;}}
  async restoreInternal(){const saved=this.load();if(!saved)return [];const results=[];for(const [id,previous] of Object.entries(saved.before)){try{if(!previous||typeof previous!=='object'||!previous.output)throw Error('Original output identity is missing; check this computer manually');await this.audio(id,previous.muted,previous.output);delete saved.before[id];this.store(Object.keys(saved.before).length?saved:null);results.push({id,ok:true});}catch(e){results.push({id,error:e.message});}}this.error=results.some(x=>x.error)?'Some computers could not restore sound. Restore again when they are available.':null;return results;}
  async restore(){return this.exclusive(()=>this.restoreInternal());}
  async set(id,muted){return this.exclusive(async()=>{if(this.load())throw Error('Restore coordinated sound before changing one computer');return this.audio(id,muted);});}
  async apply(mode,targets){return this.exclusive(async()=>{
    const existing=this.load();if(existing&&(existing.mode!==mode||(mode==='handoff'&&JSON.stringify(existing.targets)!==JSON.stringify(targets)))){const r=await this.restoreInternal();if(r.some(x=>x.error))throw Error('Restore the previous speaker settings before switching modes');}
    const saved=this.load()||{mode,targets,before:{}};const results=[];
    for(const [id,muted]of targets){try{if(!(id in saved.before)){saved.before[id]=await this.audio(id);this.store(saved);}await this.audio(id,muted,saved.before[id].output);results.push({id,ok:true});}catch(e){results.push({id,error:e.message});}}
    if(mode==='handoff'&&results.some(x=>x.error)){await this.restoreInternal();this.error='Speaker handoff failed. Check each computer and restore any pending settings.';}else this.error=null;
    return results;
  });}
  muteAll(){return this.apply('all',this.devices().map(d=>[d.id,true]));}
  handoff(host,client,hostHasSpeakers=true){return this.apply('handoff',hostHasSpeakers?[[host,true],[client,false]]:[[client,false]]);}
}
