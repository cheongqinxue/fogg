import { build } from 'esbuild';
import { copyFile, mkdir, readFile, rm, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

function getOrigin(name, fallback) {
  const url = new URL(process.env[name] ?? fallback);
  const loopback = ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname);
  if (
    (url.protocol !== 'https:' && !(url.protocol === 'http:' && loopback)) ||
    url.username || url.password || url.pathname !== '/' || url.search || url.hash
  ) {
    throw new Error(`${name} must be an HTTPS origin or a local HTTP origin.`);
  }
  return url.origin;
}

const webOrigin = getOrigin('FOGG_WEB_ORIGIN', 'http://127.0.0.1:8081');
const apiOrigin = getOrigin('FOGG_API_ORIGIN', 'http://127.0.0.1:18080');
const clientId = process.env.FOGG_EXTENSION_CLIENT_ID?.trim() || 'fogg-chrome';
const manifest = JSON.parse(await readFile(new URL('./manifest.auth.json', import.meta.url), 'utf8'));
const chatPresentationCss = await readFile(
  new URL('../../frontend/shared/chat/presentation.css', import.meta.url),
  'utf8',
);
// The user explicitly enables the assistant for all HTTP(S) sites.
manifest.host_permissions = ['http://*/*', 'https://*/*'];
// The web page can return the short-lived authorization code to this extension
// only from the configured first-party origin. Runtime code also checks origin.
manifest.externally_connectable = {
  matches: [`${new URL(webOrigin).protocol}//${new URL(webOrigin).hostname}/*`],
};

const outdir = process.env.FOGG_EXTENSION_BUILD_DIR
  ? pathToFileURL(resolve(process.env.FOGG_EXTENSION_BUILD_DIR) + '/')
  : new URL('./dist-auth/', import.meta.url);
await rm(outdir, { recursive: true, force: true });
await build({
  absWorkingDir: fileURLToPath(new URL('./', import.meta.url)),
  entryPoints: {
    'background/service-worker': './src/background/auth-worker.ts',
    'popup/main': './src/popup/main.ts',
    'content/orb': './src/content/orb.ts',
  },
  outdir: fileURLToPath(outdir),
  bundle: true,
  format: 'esm',
  target: 'chrome116',
  loader: { '.svg': 'text' },
  define: {
    API_ORIGIN: JSON.stringify(apiOrigin),
    WEB_ORIGIN: JSON.stringify(webOrigin),
    CLIENT_ID: JSON.stringify(clientId),
    CHAT_PRESENTATION_CSS: JSON.stringify(chatPresentationCss),
  },
});

await mkdir(new URL('popup/', outdir), { recursive: true });
await Promise.all([
  writeFile(new URL('manifest.json', outdir), JSON.stringify(manifest, null, 2) + '\n'),
  copyFile(new URL('../ui/popup/index.html', import.meta.url), new URL('popup/index.html', outdir)),
  copyFile(new URL('../ui/popup/popup.css', import.meta.url), new URL('popup/popup.css', outdir)),
]);
const icons = new URL('icons/', outdir);
await mkdir(icons, { recursive: true });
const sharp = (await import('sharp')).default;
for (const size of [16, 48, 128]) {
  const image = await sharp(fileURLToPath(new URL('assets/plane-logo.jpeg', import.meta.url)))
    .extract({ left: 430, top: 190, width: 540, height: 390 })
    .resize(size, size, { fit: 'contain', background: '#ffffff' })
    .png()
    .toBuffer();
  await writeFile(new URL(`plane-logo-${size}.png`, icons), image);
}
