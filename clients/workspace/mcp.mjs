import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import { z } from 'zod';
import { config, device, files, transfer } from './core.mjs';

import { displayOperation, stopDisplays } from './displays.mjs';
import { Tasks } from './tasks.mjs';

const tasks = new Tasks();
const server = new McpServer({name:'orbit-local', version:'0.1.0'});
const value = data => ({content:[{type:'text', text:JSON.stringify(data)}]});
const guarded = fn => async (...args) => {
  try {
    if (!config().mcpEnabled) throw Error('Local agent access is disabled');
    return value(await fn(...args));
  } catch (e) { return {...value({error:e.message}), isError:true}; }
};
const id = z.string().min(1).max(80);
const path = z.string().max(4096);
server.registerTool('orbit_computers', {description:'List computers explicitly granted to this local MCP client.',inputSchema:{}}, guarded(() =>
  config().devices.filter(d => d.enabled && d.agent).map(d => ({id:d.id, name:d.name, files:d.files === true, display:d.display === true, tasks:d.terminal ? (d.tasks || []).map(t => t.name) : []}))
));
server.registerTool('orbit_files', {description:'List a directory inside a granted transfer folder.',inputSchema:{computer:id,path:path.default('')}}, guarded(async ({computer,path}, {signal}) => {
  const result = await files(computer, 'list', path, {}, true, signal);
  device(computer, 'files', true);
  return result;
}));
server.registerTool('orbit_transfer', {description:'Copy a file between granted folders. Verifies SHA-256 and requires a new destination.',inputSchema:{from:id,to:id,source:path,destination:path}}, guarded(async ({from,to,source,destination}, {signal}) =>
  transfer(from, to, source, destination, {agent:true,signal})
));
const task = {computer:id, name:z.string().min(1).max(48), timeoutSeconds:z.number().int().min(1).max(3600).default(300)};
server.registerTool('orbit_run', {description:'Run one named task registered by the owner and return its output.',inputSchema:task}, guarded(async ({computer,name,timeoutSeconds}, {signal}) => {
  const job = tasks.start(computer, name, timeoutSeconds, signal);
  await tasks.get(job).done;
  return tasks.status(job);
}));
server.registerTool('orbit_job_submit', {description:'Start a named task for this stdio session. Up to two may run at once.',inputSchema:task}, guarded(({computer,name,timeoutSeconds}) => ({id:tasks.start(computer, name, timeoutSeconds)})));
server.registerTool('orbit_job_status', {description:'Inspect a task started in this session.',inputSchema:{id:z.string().uuid()}}, guarded(({id}) => tasks.status(id)));
server.registerTool('orbit_job_cancel', {description:'Stop a running task in this session.',inputSchema:{id:z.string().uuid()}}, guarded(async ({id}) => {
  const job = tasks.get(id); job.controller.abort(); await job.done; return tasks.status(id);
}));
server.registerTool('orbit_displays', {description:'Read displays on an approved local Mac.',inputSchema:{computer:id}}, guarded(({computer}) => displayOperation({computer,action:'status'}, {agent:true})));
server.registerTool('orbit_display_control', {description:'Control the local Mac display with separate display and agent grants.',inputSchema:{computer:id,
  action:z.enum(['wiggle','createVirtual','removeVirtual','mainDisplayOff','virtualOnly','restorePhysical']), width:z.number().int().optional(),
  height:z.number().int().optional(), refreshRate:z.number().int().optional(), displayId:z.number().int().optional()}}, guarded(input => displayOperation(input, {agent:true})));
server.server.onclose = () => { void tasks.close(); void stopDisplays(); };
const transport = new StdioServerTransport(process.stdin, process.stdout, {maxBufferSize: 1048576});
const disconnect = () => { void transport.close(); };
process.stdin.once('end', disconnect);
process.stdin.once('error', disconnect);
process.once('SIGINT', disconnect);
process.once('SIGTERM', disconnect);
await server.connect(transport);
