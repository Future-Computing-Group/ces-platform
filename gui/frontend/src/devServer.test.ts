import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { resolve } from 'node:path';
import { expect, it } from 'vitest';

const execute = promisify(execFile);

it('rejects a second dev server instead of silently choosing another port', async () => {
  // Vite/esbuild need Node's native globals, rather than jsdom's typed arrays.
  const configFile = resolve('vite.config.ts');
  const { stdout } = await execute(process.execPath, ['--input-type=module', '-e', `
    import assert from 'node:assert/strict';
    import { createServer as createNetServer } from 'node:net';
    import { createServer } from 'vite';
    const occupied = createNetServer();
    await new Promise((resolve, reject) => {
      occupied.once('error', reject);
      occupied.listen(0, '127.0.0.1', resolve);
    });
    const { port } = occupied.address();
    let vite;
    try {
      vite = await createServer({
        configFile: process.argv[1],
        server: { port },
        // Exercise binding without rebuilding the live app's dependency cache.
        optimizeDeps: { noDiscovery: true, include: [] },
        logLevel: 'silent',
      });
      assert.equal(vite.config.server.host, '127.0.0.1');
      await assert.rejects(vite.listen(), new RegExp('Port ' + port + ' is already in use'));
      console.log('occupied port rejected');
    } finally {
      await vite?.close();
      await new Promise((resolve, reject) => {
        occupied.close(error => error ? reject(error) : resolve());
      });
    }
  `, configFile], {
    cwd: process.cwd(),
    timeout: 10_000,
  });
  expect(stdout).toContain('occupied port rejected');
}, 15_000);
