import { build } from 'esbuild';
import { copyFile, mkdir } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

const chromeDir = new URL('./', import.meta.url);
const outdir = new URL('dist/', chromeDir);
await build({
  absWorkingDir: fileURLToPath(chromeDir),
  entryPoints: { 'background/service-worker': './src/background/service-worker.ts' },
  outdir: fileURLToPath(outdir),
  bundle: true,
  format: 'esm',
  target: 'chrome116',
});
await copyFile(new URL('manifest.json', chromeDir), new URL('manifest.json', outdir));
const icons = new URL('icons/', outdir);
await mkdir(icons, { recursive: true });
for (const size of [16, 48, 128]) {
  const result = await import('sharp').then(({ default: sharp }) =>
    sharp(fileURLToPath(new URL('assets/plane-logo.jpeg', chromeDir)))
      .extract({ left: 430, top: 190, width: 540, height: 390 })
      .resize(size, size, { fit: 'contain', background: '#ffffff' })
      .png()
      .toBuffer(),
  );
  await import('node:fs/promises').then(({ writeFile }) =>
    writeFile(new URL(`plane-logo-${size}.png`, icons), result),
  );
}
