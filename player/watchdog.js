// A second, tiny program that only watches the first. When the player dies without having been
// closed, it starts it again, and the player goes on where the song is by then.
import { spawn } from 'node:child_process';
import { existsSync, rmSync } from 'node:fs';

const [pid, closed, exe, ...args] = process.argv.slice(2);
const alive = () => { try { process.kill(Number(pid), 0); return true; } catch (err) { return err.code === 'EPERM'; } };
const timer = setInterval(() => {
  if (alive()) return;
  clearInterval(timer);
  if (existsSync(closed)) { rmSync(closed, { force: true }); return; }
  const env = { ...process.env }; delete env.ELECTRON_RUN_AS_NODE;
  spawn(exe, [...args, '--again'], { detached: true, stdio: 'ignore', env }).unref();
}, 250);
