import { readdir, readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';

const modelsDir = join(process.cwd(), 'src', 'api', 'generated', 'models');

for (const entry of await readdir(modelsDir, { withFileTypes: true })) {
  if (!entry.isFile() || !entry.name.endsWith('.ts')) continue;

  const file = join(modelsDir, entry.name);
  const source = await readFile(file, 'utf8');
  const normalized = source.replaceAll('\r\n', '\n');
  if (normalized !== source) await writeFile(file, normalized, 'utf8');
}
