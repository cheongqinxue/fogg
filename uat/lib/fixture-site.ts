import { createServer, type Server } from "node:http";
import { fileURLToPath } from "node:url";
import type { BrowserContext } from "@playwright/test";

const fillerIdeas = [
  { slug: "ceramic-cup", title: "Blue ceramic cup", description: "A hand-thrown blue ceramic cup with a cream glaze." },
  { slug: "film-camera", title: "Compact film camera", description: "A small mechanical film camera with a brushed metal body." },
  { slug: "wool-scarf", title: "Wool scarf", description: "A soft wool scarf with a simple green and ochre pattern." },
  { slug: "desk-lamp", title: "Brass desk lamp", description: "A compact brass desk lamp with a warm, rounded shade." },
] as const;

const seedMediaOrigin = "https://media.travel-assistant.test";

export async function serveSeedImages(context: BrowserContext): Promise<void> {
  const imagePath = fileURLToPath(new URL("./seed-image.svg", import.meta.url));
  for (const { slug } of fillerIdeas) {
    await context.route(`${seedMediaOrigin}/${slug}.svg`, (route) =>
      route.fulfill({ path: imagePath, contentType: "image/svg+xml" }),
    );
  }
}

function sendHtml(response: import("node:http").ServerResponse, body: string): void {
  response.writeHead(200, {
    "content-type": "text/html; charset=utf-8",
    "cache-control": "no-store",
  });
  response.end(body);
}

/** Serve local Japan and idea pages for repeatable extension UAT. */
export async function startFixtureSite(): Promise<{ origin: string; close: () => Promise<void> }> {
  const server: Server = createServer((request, response) => {
    const path = new URL(request.url ?? "/", "http://127.0.0.1").pathname;
    if (path === "/japan") {
      sendHtml(response, `<!doctype html><html lang="en"><head><meta charset="utf-8">
        <title>A few notes about Japan</title><meta name="description" content="Travel notes about Japan.">
        </head><body><main><h1>A few notes about Japan</h1>
        <p>Japan brings together lively cities, quiet gardens, mountain landscapes, and regional food.</p>
        <p>These notes are a starting point for a future trip, with plenty left to discover.</p>
        </main></body></html>`);
      return;
    }

    const onsenPages: Record<string, { title: string; description: string; link?: string }> = {
      "/onsen": {
        title: "Otaru Kourakuen Ryokan onsen roundup",
        description: "Otaru Kourakuen Ryokan in Otaru, Hokkaido, Japan has private open-air onsen baths.",
        link: "/onsen/otaru",
      },
      "/onsen/otaru": {
        title: "Otaru Kourakuen onsen",
        description: "Otaru Kourakuen in Otaru, Hokkaido, Japan has private open-air onsen baths.",
      },
      "/onsen/akan": {
        title: "Akan Tsuruga Besso Hinanoza onsen",
        description: "Akan Tsuruga Besso Hinanoza in Kushiro, Hokkaido, Japan has private open-air onsen baths.",
      },
    };
    if (Object.hasOwn(onsenPages, path)) {
      const { title, description, link } = onsenPages[path];
      sendHtml(response, `<!doctype html><html lang="en"><head><meta charset="utf-8">
        <title>${title}</title><meta name="description" content="${description}">
        </head><body><main><h1>${title}</h1><p>${description}</p>
        ${link ? `<a href="${link}">Otaru Kourakuen Ryokan</a>` : ""}</main></body></html>`);
      return;
    }

    const match = path.match(/^\/seed\/([a-z-]+)$/);
    const idea = fillerIdeas.find((item) => item.slug === match?.[1]);
    if (!idea) {
      response.writeHead(404);
      response.end();
      return;
    }
    const image = `${seedMediaOrigin}/${idea.slug}.svg`;
    sendHtml(response, `<!doctype html><html lang="en"><head><meta charset="utf-8">
      <title>${idea.title} inspiration</title><meta name="description" content="${idea.description}">
      </head><body><main><h1>${idea.title}</h1><figure>
      <img src="${image}" alt="${idea.description}" width="640" height="480">
      <figcaption>${idea.description}</figcaption></figure></main></body></html>`);
  });

  await new Promise<void>((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolve);
  });
  const address = server.address();
  if (!address || typeof address === "string") throw new Error("Fixture site did not bind a port.");
  return {
    origin: `http://127.0.0.1:${address.port}`,
    close: () => new Promise<void>((resolve, reject) => server.close((error) => error ? reject(error) : resolve())),
  };
}

export const ideaFixtureSlugs = fillerIdeas.map(({ slug }) => slug);
