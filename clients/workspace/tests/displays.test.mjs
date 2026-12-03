import test from 'node:test';
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {createDisplayController,validateDisplayRequest} from '../displays.mjs';

test('display requests reject arbitrary commands, invalid dimensions and foreign identifiers',()=>{
  for(const input of [{computer:'local',action:'run',command:'anything'},{computer:'local',action:'createVirtual',width:0,height:1440,refreshRate:60},{computer:'local',action:'createVirtual',width:2560,height:1440,refreshRate:Infinity},{computer:'local',action:'removeVirtual',displayId:-1},{computer:'local',action:'virtualOnly',displayId:'5'}])assert.throws(()=>validateDisplayRequest(input));
  assert.deepEqual(validateDisplayRequest({computer:'local',action:'createVirtual',width:2560,height:1440,refreshRate:180}),{action:'createVirtual',width:2560,height:1440,refreshRate:180});
});
test('display controller correlates replies and withdraws pending access when stopped',async()=>{
  const source=`const rl=require('node:readline').createInterface({input:process.stdin});rl.on('line',s=>{const r=JSON.parse(s);if(r.action==='wait')return;setTimeout(()=>process.stdout.write(JSON.stringify({id:r.id,ok:r.action!=='deny',error:'Permission denied',value:r.action})+'\\n'),r.action==='slow'?60:0)});rl.on('close',()=>process.exit());`;
  const controller=createDisplayController({spawnImpl:()=>spawn(process.execPath,['-e',source],{stdio:['pipe','pipe','pipe']})});
  try{
    const [slow,fast]=await Promise.all([controller.request({action:'slow'}),controller.request({action:'fast'})]);
    assert.equal(slow.value,'slow');assert.equal(fast.value,'fast');
    await assert.rejects(controller.request({action:'deny'}),/Permission denied/);
    const waiting=assert.rejects(controller.request({action:'wait'}),/withdrawn/);
    await controller.stop();await waiting;
    assert.equal((await controller.request({action:'restarted'})).value,'restarted');
  }finally{await controller.stop();}
});
