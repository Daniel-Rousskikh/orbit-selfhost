// SPDX-License-Identifier: GPL-3.0-only
import { existsSync, mkdirSync, mkdtempSync, renameSync, rmSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const external = fileURLToPath(new URL('../external/', import.meta.url));
const pins = {
  'moonlight-qt': ['moonlight-stream', 'de2467e433821664cdd2224aad8c89a625be1ad9'],
  'moonlight-android': ['moonlight-stream', 'b48494cb96bff23d8886c4775cc4f39a1075495d'],
  'moonlight-ios': ['moonlight-stream', '85af0f75622bb2636481afda8b0fc5cc33d5956e'],
  'Sunshine': ['SunshineStream', '7c8926d7019d99881986fb53fb4bba7d98daa606'],
};
const names = process.argv.slice(2);
if (!names.length || names.some(name => !Object.hasOwn(pins, name))) {
  console.error(`Choose one or more sources: ${Object.keys(pins).join(', ')}`);
  process.exit(2);
}
mkdirSync(external, { recursive: true });
for (const name of names) {
  const [owner, revision] = pins[name];
  const target = join(external, name);
  if (existsSync(target)) {
    const actual = execFileSync('git', ['-C', target, 'rev-parse', 'HEAD'], { encoding: 'utf8' }).trim();
    if (actual !== revision) throw new Error(`${name} differs from its source pin; inspect the existing checkout.`);
    console.log(`${name} is at ${revision}. Existing changes have been preserved.`);
    continue;
  }
  const stage = mkdtempSync(join(external, '.fetch-'));
  const git = (...args) => execFileSync('git', ['-C', stage, ...args], { stdio: 'inherit' });
  try {
    git('init', '--quiet');
    git('remote', 'add', 'origin', `https://github.com/${owner}/${name}.git`);
    git('fetch', '--depth=1', 'origin', revision);
    git('checkout', '--quiet', '--detach', revision);
    renameSync(stage, target);
  } finally {
    rmSync(stage, { recursive: true, force: true });
  }
}
