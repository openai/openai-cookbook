import { existsSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { defineConfig, type PreviewServer, type UserConfig, type ViteDevServer } from 'vite';
import { openAnalyst } from './main.ts';
import { analystApi } from './server.ts';

const root = join(import.meta.dirname, 'web');
const loopback = { host: '127.0.0.1', port: 8000, strictPort: true, cors: false };

export function analystConfig(open: () => ReturnType<typeof openAnalyst>): UserConfig {
  let close: (() => Promise<void>) | undefined;

  function configure(server: ViteDevServer | PreviewServer) {
    if (server.config.server.host !== loopback.host || server.config.preview.host !== loopback.host) {
      throw new Error('The local analyst must run on 127.0.0.1.');
    }
    const app = open();
    server.middlewares.use(analystApi(app.warehouse, app.analyst));
    // Ctrl+C must also close API sessions and remove temporary notes.
    const stop = () => void server.close();
    process.on('SIGINT', stop);
    close = async () => {
      process.off('SIGINT', stop);
      await app.close();
    };
  }

  return {
    root,
    appType: 'mpa',
    envDir: false,
    publicDir: false,
    server: { ...loopback, fs: { strict: 'extended', allow: [root] } },
    preview: loopback,
    plugins: [{
      name: 'data-analyst-api',
      configureServer: configure,
      configurePreviewServer(server) {
        if (!existsSync(resolve(root, server.config.build.outDir, 'index.html'))) {
          throw new Error('Run npm run build before npm run preview.');
        }
        configure(server);
      },
      closeServer: () => close?.(),
      closePreviewServer: () => close?.(),
    }],
  };
}

export default defineConfig(({ mode }) => analystConfig(() => openAnalyst(mode !== 'warehouse')));
