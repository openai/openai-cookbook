import { readFileSync } from 'node:fs';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [{
    name: 'explorer-guide-links',
    // Serve the two footer links without exposing the starter's private state.
    configureServer(server) {
      const guide = readFileSync('../README.md');
      const timeline = readFileSync('../assets/release-timeline.svg');
      server.middlewares.use('/README.md', (_req, res) => {
        res.setHeader('Content-Type', 'text/plain; charset=utf-8');
        res.end(guide);
      });
      server.middlewares.use('/release-timeline.svg', (_req, res) => {
        res.setHeader('Content-Type', 'image/svg+xml');
        res.end(timeline);
      });
    },
  }],
});
