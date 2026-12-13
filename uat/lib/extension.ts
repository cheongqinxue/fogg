import { chromium, type BrowserContext, type Page } from "@playwright/test";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const uatRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const extensionPath = process.env.UAT_EXTENSION_DIR ?? resolve(uatRoot, "../extensions/chrome/dist-auth");

export type FoggExtensionBrowser = {
  context: BrowserContext;
  extensionId: string;
  close: () => Promise<void>;
  clickShadowElement: (page: import("@playwright/test").Page, selector: string) => Promise<void>;
  pointerClickShadowElement: (page: Page, selector: string) => Promise<void>;
  readShadowElement: (
    page: import("@playwright/test").Page,
    selector: string,
  ) => Promise<{ hidden: boolean; text: string; disabled: boolean }>;
  readShadowTexts: (
    page: Page,
    containerSelector: string,
    itemSelector: string,
  ) => Promise<string[]>;
};

type CdpNode = {
  nodeId: number;
  localName?: string;
  attributes?: string[];
  children?: CdpNode[];
  shadowRoots?: CdpNode[];
};

/** Launch an isolated headed Chromium profile with the built FOGG auth extension. */
export async function launchFoggExtensionBrowser(
  artifactsDir: string,
  options: { recordTrace?: boolean } = {},
): Promise<FoggExtensionBrowser> {
  await mkdir(artifactsDir, { recursive: true });
  const recordTrace = options.recordTrace ?? true;
  const savedProfile = process.env.UAT_BROWSER_PROFILE;
  const userDataDir = savedProfile ?? await mkdtemp(resolve(tmpdir(), "fogg-uat-chrome-"));
  const removeTemporaryProfile = async () => {
    if (!savedProfile) await rm(userDataDir, { recursive: true, force: true });
  };
  let context: BrowserContext;

  try {
    context = await chromium.launchPersistentContext(userDataDir, {
      channel: "chromium",
      headless: false,
      args: [
        `--disable-extensions-except=${extensionPath}`,
        `--load-extension=${extensionPath}`,
      ],
      viewport: { width: 1440, height: 900 },
      recordVideo: { dir: artifactsDir },
    });
  } catch (error) {
    await removeTemporaryProfile();
    throw error;
  }

  try {
    const serviceWorker =
      context.serviceWorkers()[0] ??
      (await context.waitForEvent("serviceworker", { timeout: 15_000 }));
    const extensionId = new URL(serviceWorker.url()).host;
    if (!extensionId) throw new Error("Could not determine the FOGG extension ID.");
    if (recordTrace) {
      await context.tracing.start({ screenshots: true, snapshots: true, sources: true });
    }

    async function resolveShadowElement(page: Page, selector: string) {
      const session = await context.newCDPSession(page);
      await session.send("DOM.enable");
      const { root } = await session.send("DOM.getDocument", { depth: -1, pierce: true });
      const className = selector.startsWith(".") ? selector.slice(1) : undefined;
      const localName = className ? undefined : selector.toLowerCase();
      const findExtensionHost = (node: CdpNode): CdpNode | undefined => {
        const attributes = node.attributes ?? [];
        if (
          attributes[attributes.indexOf("id") + 1] === "fogg-mechanical-orb"
        ) return node;
        for (const child of node.children ?? []) {
          const found = findExtensionHost(child);
          if (found) return found;
        }
        return undefined;
      };
      const find = (node: CdpNode): number | undefined => {
        const attributes = node.attributes ?? [];
        const classValue = attributes[attributes.indexOf("class") + 1] ?? "";
        const matches = className
          ? classValue.split(/\s+/).includes(className)
          : node.localName === localName;
        if (matches) return node.nodeId;
        for (const child of [...(node.children ?? []), ...(node.shadowRoots ?? [])]) {
          const found = find(child);
          if (found !== undefined) return found;
        }
        return undefined;
      };
      const extensionHost = findExtensionHost(root);
      let nodeId: number | undefined;
      const shadowRoot = extensionHost?.shadowRoots?.[0];
      if (shadowRoot && /[\s\[\]#>:]/.test(selector)) {
        const query = await session.send("DOM.querySelector", {
          nodeId: shadowRoot.nodeId,
          selector,
        });
        if (query.nodeId !== 0) nodeId = query.nodeId;
      }
      nodeId ??= extensionHost?.shadowRoots
        ?.map(find)
        .find((candidate) => candidate !== undefined);
      if (nodeId === undefined) {
        await session.detach();
        throw new Error(`Could not find FOGG shadow element ${selector}.`);
      }
      return { session, nodeId };
    }

    async function clickShadowElement(page: Page, selector: string): Promise<void> {
      const { session, nodeId } = await resolveShadowElement(page, selector);
      try {
        const { object } = await session.send("DOM.resolveNode", { nodeId });
        await session.send("Runtime.callFunctionOn", {
          objectId: object.objectId,
          functionDeclaration: "function () { this.click(); }",
        });
      } finally {
        await session.detach();
      }
    }

    async function readShadowElement(
      page: Page,
      selector: string,
    ): Promise<{ hidden: boolean; text: string; disabled: boolean }> {
      const { session, nodeId } = await resolveShadowElement(page, selector);
      try {
        const { object } = await session.send("DOM.resolveNode", { nodeId });
        const { result } = await session.send("Runtime.callFunctionOn", {
          objectId: object.objectId,
          functionDeclaration:
            "function () { const style = getComputedStyle(this); const rect = this.getBoundingClientRect(); return { hidden: style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0 || rect.width === 0 || rect.height === 0, text: this.textContent?.trim() ?? '', disabled: this instanceof HTMLButtonElement && this.disabled }; }",
          returnByValue: true,
        });
        return result.value as { hidden: boolean; text: string; disabled: boolean };
      } finally {
        await session.detach();
      }
    }

    async function readShadowTexts(
      page: Page,
      containerSelector: string,
      itemSelector: string,
    ): Promise<string[]> {
      const { session, nodeId } = await resolveShadowElement(page, containerSelector);
      try {
        const { object } = await session.send("DOM.resolveNode", { nodeId });
        const { result } = await session.send("Runtime.callFunctionOn", {
          objectId: object.objectId,
          functionDeclaration: `function () {
            return Array.from(this.querySelectorAll(${JSON.stringify(itemSelector)}),
              (element) => element.textContent?.trim() ?? '');
          }`,
          returnByValue: true,
        });
        return result.value as string[];
      } finally {
        await session.detach();
      }
    }

    async function pointerClickShadowElement(page: Page, selector: string): Promise<void> {
      const { session, nodeId } = await resolveShadowElement(page, selector);
      try {
        const { quads } = await session.send("DOM.getContentQuads", { nodeId });
        const quad = quads[0];
        if (!quad) throw new Error(`FOGG shadow element ${selector} has no visible layout.`);
        const x = (quad[0] + quad[2] + quad[4] + quad[6]) / 4;
        const y = (quad[1] + quad[3] + quad[5] + quad[7]) / 4;
        await page.mouse.click(x, y);
      } finally {
        await session.detach();
      }
    }

    return {
      context,
      extensionId,
      clickShadowElement,
      pointerClickShadowElement,
      readShadowElement,
      readShadowTexts,
      close: async () => {
        try {
            if (recordTrace) {
              await context.tracing.stop({ path: resolve(artifactsDir, "trace.zip") });
            }
        } finally {
          try {
            if (savedProfile) {
              const previousPages = context.pages();
              await context.newPage();
              await Promise.all(previousPages.map((page) => page.close()));
            }
          } finally {
            try {
              await context.close();
            } finally {
              await removeTemporaryProfile();
            }
          }
        }
      },
    };
  } catch (error) {
    await context.close();
    await removeTemporaryProfile();
    throw error;
  }
}
