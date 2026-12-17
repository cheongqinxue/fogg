import { execFileSync } from "node:child_process";
import { writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { expect, test } from "@playwright/test";
import { launchFoggExtensionBrowser } from "../../lib/extension.js";
import { startFixtureSite } from "../../lib/fixture-site.js";

type Evidence = {
  ideas: {
    idea_id: string;
    capture_id: string;
    kind: string;
    source_url: string;
    page_url: string;
    status: string;
    failure_reason: string | null;
  }[];
  places: { linked_idea_ids: string[]; place_id: string; provider_place_id: string; name: string }[];
  notification_count: number;
};

test("recall duplicate onsen captures as one idea", async () => {
  test.setTimeout(240_000);
  const runDirectory = process.env.UAT_RUN_DIR;
  if (!runDirectory) throw new Error("Start this scenario with ./uat/run.sh.");
  const artifacts = resolve(runDirectory, "artifacts");
  const site = await startFixtureSite();
  const extension = await launchFoggExtensionBrowser(artifacts, { recordTrace: false });
  const roundup = `${site.origin}/onsen`;
  const otaru = `${site.origin}/onsen/otaru`;
  const akan = `${site.origin}/onsen/akan`;
  const evidence = () => JSON.parse(execFileSync(resolve("../.venv/bin/python"), [
    resolve("scripts/extension/idea-evidence.py"), roundup, otaru, akan,
  ], { encoding: "utf8" })) as Evidence;
  const record = (step: number, outcome: "pass" | "fail", remarks: string) =>
    execFileSync(process.execPath, [
      resolve("scripts/set-outcome.mjs"), runDirectory, String(step), outcome, remarks,
    ]);
  let step = 1;
  try {
    const page = extension.context.pages()[0] ?? await extension.context.newPage();
    const capture = async (url: string, menuItemId: string, linkUrl?: string) => {
      await page.goto(url, { waitUntil: "load" });
      await page.bringToFront();
      await expect(page.locator("#fogg-mechanical-orb")).toBeVisible({ timeout: 20_000 });
      if (linkUrl) {
        await expect(page.getByRole("link", { name: "Otaru Kourakuen Ryokan" }))
          .toHaveAttribute("href", "/onsen/otaru");
      }
      const worker = extension.context.serviceWorkers()[0] ??
        await extension.context.waitForEvent("serviceworker");
      await worker.evaluate(({ pageUrl, menuId, target }) => {
        const fixture = globalThis as unknown as {
          uatSelectCaptureMenu: (url: string, menuId: string, target?: string) => Promise<void>;
        };
        return fixture.uatSelectCaptureMenu(pageUrl, menuId, target);
      }, { pageUrl: url, menuId: menuItemId, target: linkUrl });
      await expect.poll(async () =>
        (await extension.readShadowElement(page, ".idea-ack")).hidden,
      { timeout: 20_000 }).toBe(false);
      await page.screenshot({ path: resolve(artifacts, `capture-${step}.png`) });
      await expect.poll(() => evidence().ideas.filter((idea) => idea.page_url === url).length).toBe(1);
      return evidence().ideas.find((idea) => idea.page_url === url)!;
    };

    const link = await capture(roundup, "fogg-link", otaru);
    expect(link.kind).toBe("link");
    expect(link.source_url).toBe(otaru);
    record(step++, "pass", "The browser acknowledged the link capture and SQL recorded the roundup and destination.");

    const detail = await capture(otaru, "fogg-page");
    expect(detail.kind).toBe("page");
    expect(detail.source_url).toBe(link.source_url);
    expect(detail.capture_id).not.toBe(link.capture_id);
    record(step++, "pass", "The browser acknowledged the page capture. Its capture ID differs and the source URL matches.");

    const other = await capture(akan, "fogg-page");
    await expect.poll(() => {
      const stored = evidence().ideas;
      return stored.length === 3 && stored.every((idea) =>
        ["ready", "fail_check", "enrichment_failed"].includes(idea.status));
    }, { timeout: 150_000, intervals: [500, 1000, 2000] }).toBe(true);
    const stored = evidence();
    await writeFile(resolve(artifacts, "duplicate-idea-evidence.json"), JSON.stringify(stored, null, 2) + "\n");
    const akanPlace = stored.places.find((place) => place.linked_idea_ids.includes(other.idea_id));
    const otherReady = stored.ideas.find((idea) => idea.idea_id === other.idea_id)?.status === "ready";
    if (otherReady && akanPlace?.provider_place_id === "node:10003") {
      record(step++, "pass", "The separate onsen was ready and linked to its own fixture place.");
    } else {
      record(step++, "fail", `Akan status or place differed. Ready: ${otherReady}; place: ${akanPlace?.name ?? "unlinked"}.`);
    }

    const otaruIdeas = stored.ideas.filter((idea) =>
      [link.idea_id, detail.idea_id].includes(idea.idea_id) && idea.status === "ready");
    const otaruPlaces = stored.places.filter((place) =>
      place.linked_idea_ids.some((ideaId) => [link.idea_id, detail.idea_id].includes(ideaId)));
    const otaruLinkCount = otaruPlaces.reduce((count, place) => count +
      place.linked_idea_ids.filter((ideaId) => [link.idea_id, detail.idea_id].includes(ideaId)).length, 0);
    const placeIds = new Set(otaruPlaces.map((place) => place.place_id));
    const groupingPassed = otaruIdeas.length === 2 && otaruPlaces.length === 1 &&
      otaruLinkCount === 2 && placeIds.size === 1 &&
      Boolean(akanPlace && !placeIds.has(akanPlace.place_id)) && stored.notification_count === 3;
    record(step++, groupingPassed ? "pass" : "fail",
      `SQL found ${otaruIdeas.length} ready Otaru ideas linked through ${otaruLinkCount} associations to ${otaruPlaces.length} unique canonical Otaru place row(s), and ${stored.notification_count} capture notifications. See the SQL evidence.`);

    await page.goto(`${site.origin}/japan`);
    await expect(page.locator("body")).not.toContainText(/Otaru|Akan/i);
    await expect(page.locator("#fogg-mechanical-orb")).toBeVisible({ timeout: 20_000 });
    await extension.clickShadowElement(page, ".split-flap-board");
    await expect.poll(async () => (await extension.readShadowElement(page, ".chat-content")).hidden).toBe(false);
    await extension.pointerClickShadowElement(page, "textarea");
    await page.keyboard.insertText("onsen onsen!");
    await page.keyboard.press("Control+Enter");
    let reply = "";
    let error = "";
    await expect.poll(async () => {
      reply = (await extension.readShadowTexts(page, ".messages", ".ta-message.assistant")).at(-1) ?? "";
      [error = ""] = await extension.readShadowTexts(page, ".chat-content form", ".status.error");
      const send = await extension.readShadowElement(page, 'form button[type="submit"]');
      return !send.disabled && Boolean(reply || error);
    }, { timeout: 90_000, intervals: [500] }).toBe(true);
    await writeFile(resolve(artifacts, "visible-reply.txt"), reply + "\n");
    await page.screenshot({ path: resolve(artifacts, "onsen-reply.png") });
    const mentions = [...reply.matchAll(/\bOtaru\s+Kourakuen\b/gi)].length;
    const impliesCommitment = /definitely heading|you(?:'re| are) going to|(?:already|have|has|you) booked/i.test(reply);
    record(step++, !error && mentions === 1 && !impliesCommitment ? "pass" : "fail",
      `Visible reply mentions Otaru Kourakuen ${mentions} time(s). ${error || reply}`);
  } catch (error) {
    if (step <= 5) record(step, "fail", String(error));
    for (let next = step + 1; next <= 5; next++) record(next, "fail", `Blocked by step ${step}.`);
    throw error;
  } finally {
    await extension.close();
    await site.close();
  }
});
