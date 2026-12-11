// Starts the engine service and the API (which also serves the built lab).
// Builds the lab first if it hasn't been built yet.
import { spawn, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
if (!fs.existsSync(path.join(root, 'web', 'dist', 'index.html'))) {
  console.log('Building the lab screens...');
  const r = spawnSync('npm', ['--prefix', 'web', 'run', 'build'], { cwd: root, stdio: 'inherit' });
  if (r.status) process.exit(r.status);
}
const kids = [
  spawn('python3', ['engine/service.py'], { cwd: root, stdio: 'inherit' }),
  spawn('node', ['server/index.mjs'], { cwd: root, stdio: 'inherit' }),
];
const stop = () => { kids.forEach(k => k.kill('SIGTERM')); process.exit(0); };
process.on('SIGINT', stop);
process.on('SIGTERM', stop);
kids.forEach(k => k.on('exit', code => { if (code) { console.error('a service stopped with code', code); stop(); } }));
