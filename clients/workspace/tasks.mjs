import { randomUUID } from 'node:crypto';
import { device, execute } from './core.mjs';

// Each MCP transport owns its jobs. The owner configures fixed commands in the
// local CLI. MCP callers select a name and cannot supply arguments or shell text.
export class Tasks {
  jobs = new Map();
  start(computer, name, seconds = 300, signal) {
    const d = device(computer, 'terminal', true);
    const task = d.tasks?.find(t => t.name === name);
    if (!task) throw Error('The owner has not registered this task.');
    if (!Number.isInteger(seconds) || seconds < 1 || seconds > 3600) throw Error('Invalid task timeout.');
    if ([...this.jobs.values()].filter(j => j.state === 'running').length >= 2) throw Error('Two tasks are already running.');
    if (this.jobs.size >= 32) this.jobs.delete([...this.jobs.values()].find(j => j.state !== 'running').id);
    const controller = new AbortController();
    const j = {id:randomUUID(), computer, name, controller, state:'running'};
    this.jobs.set(j.id, j);
    const authorized = () => {
      const current = device(computer, 'terminal', true);
      if (current.local !== d.local || current.ssh !== d.ssh || !current.tasks?.some(t => t.name === name && t.command === task.command)) {
        throw Error('Task permission changed.');
      }
    };
    j.authorized = authorized;
    const watch = setInterval(() => {try { authorized(); } catch { controller.abort(); }}, 250);
    j.done = execute(d, task.command, {signal: signal ? AbortSignal.any([signal, controller.signal]) : controller.signal,
      timeout: seconds * 1000, limit: 65536}).then(output => {
      authorized(); j.state = 'complete'; j.output = output;
    }).catch(e => {j.state = 'stopped'; j.error = e.message;}).finally(() => clearInterval(watch));
    return j.id;
  }
  get(id) {
    const job = this.jobs.get(id);
    if (!job) throw Error('Unknown job in this MCP session.');
    job.authorized();
    return job;
  }
  status(id) {
    const {computer, name, state, output, error} = this.get(id);
    return {id, computer, name, state, output, error};
  }
  async close() {
    for (const j of this.jobs.values()) j.controller.abort();
    await Promise.all([...this.jobs.values()].map(j => j.done));
  }
}
