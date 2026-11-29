import { cpSync, existsSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import type { Plugin } from 'vite';
import { vditorCdnBase } from '../src/utils/vditorCdn.ts';

// 仅复制编辑器实际用到的运行时资源。mermaid / flowchart 保留：正文中的流程图代码块此前经 unpkg
// 按需渲染，自托管后保持同等能力；echarts/脑图/MathJax/graphviz/代码高亮等未用到的重型渲染器不随包发布
const RUNTIME_ENTRIES = [
  'css',
  'images',
  'js/lute',
  'js/katex',
  'js/i18n',
  'js/icons',
  'js/mermaid',
  'js/flowchart.js',
];

const MIME: Record<string, string> = {
  js: 'text/javascript',
  css: 'text/css',
  json: 'application/json',
  png: 'image/png',
  svg: 'image/svg+xml',
  gif: 'image/gif',
  woff2: 'font/woff2',
  woff: 'font/woff',
  ttf: 'font/ttf',
};

/** 定位 vditor 包根目录并读取版本号 */
export function readVditorPackage(): { root: string; version: string } {
  const req = createRequire(import.meta.url);
  const root = dirname(req.resolve('vditor/package.json'));
  const { version } = JSON.parse(readFileSync(join(root, 'package.json'), 'utf8')) as {
    version: string;
  };
  return { root, version };
}

/** 构建期把 Vditor 运行时资源复制到产物 /vendor/vditor/<版本>/dist，开发期由中间件同源提供 */
export function vditorAssets(): Plugin {
  const { root, version } = readVditorPackage();
  const base = vditorCdnBase(version);
  let outDir = 'dist';
  return {
    name: 'vditor-assets',
    configResolved(cfg) {
      outDir = join(cfg.root, cfg.build.outDir);
    },
    configureServer(server) {
      server.middlewares.use(base, (req, res, next) => {
        const rel = decodeURIComponent((req.url ?? '').split('?')[0]);
        const file = join(root, rel);
        if (rel.includes('..') || !existsSync(file)) return next();
        res.setHeader(
          'Content-Type',
          MIME[file.split('.').pop() ?? ''] ?? 'application/octet-stream',
        );
        res.end(readFileSync(file));
      });
    },
    closeBundle() {
      for (const entry of RUNTIME_ENTRIES) {
        cpSync(join(root, 'dist', entry), join(outDir, base, 'dist', entry), {
          recursive: true,
        });
      }
    },
  };
}
