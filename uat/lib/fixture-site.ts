import { createServer, type Server } from "node:http";

const fillerIdeas = [
  { slug: "ceramic-cup", title: "Blue ceramic cup", description: "A hand-thrown blue ceramic cup with a cream glaze." },
  { slug: "film-camera", title: "Compact film camera", description: "A small mechanical film camera with a brushed metal body." },
  { slug: "wool-scarf", title: "Wool scarf", description: "A soft wool scarf with a simple green and ochre pattern." },
  { slug: "desk-lamp", title: "Brass desk lamp", description: "A compact brass desk lamp with a warm, rounded shade." },
] as const;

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

    const match = path.match(/^\/seed\/([a-z-]+)$/);
    const idea = fillerIdeas.find((item) => item.slug === match?.[1]);
    if (!idea) {
      response.writeHead(404);
      response.end();
      return;
    }
    const image = `https://placehold.co/640x480.png?text=${encodeURIComponent(idea.title)}`;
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
