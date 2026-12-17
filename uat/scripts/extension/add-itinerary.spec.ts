import { execFileSync } from "node:child_process";
import { writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { expect, test } from "@playwright/test";
import { launchFoggExtensionBrowser } from "../../lib/extension.js";
import { startFixtureSite } from "../../lib/fixture-site.js";

const prompt = "Use my saved temple idea in Nagano, Japan, to create and save a new itinerary called Nagano Temple Visit. The temple should be the only stop. Start and end at home and leave the dates open. No research or bookings needed.";
const temple = /zenk[oō][ -]?ji|善光寺/i;

type TripEvidence = {
  trip_id: string;
  status: string;
  starts_on: string | null;
  ends_on: string | null;
  itinerary_version_id: string | null;
  itinerary_name: string | null;
  version_number: number | null;
  steps: { kind: string; label: string | null }[];
};

function readTrips(): TripEvidence[] {
  const evidence = JSON.parse(execFileSync(resolve("../.venv/bin/python"), [
    resolve("scripts/extension/itinerary-evidence.py"),
  ], { encoding: "utf8" })) as { trips: TripEvidence[] };
  return evidence.trips;
}

test("save an itinerary with one planned stop from a saved idea", async () => {
  test.setTimeout(180_000);
  const runDirectory = process.env.UAT_RUN_DIR;
  if (!runDirectory) throw new Error("Start this scenario with ./uat/run.sh.");
  const artifacts = resolve(runDirectory, "artifacts");
  const site = await startFixtureSite();
  const extension = await launchFoggExtensionBrowser(artifacts, { recordTrace: false });
  const record = (step: number, outcome: "pass" | "fail", remarks: string) =>
    execFileSync(process.execPath, [
      resolve("scripts/set-outcome.mjs"), runDirectory, String(step), outcome, remarks,
    ]);

  let step = 1;
  try {
    const page = await extension.context.newPage();
    const response = await page.goto(`${site.origin}/japan`);
    expect(response?.ok()).toBe(true);
    await expect(page.getByRole("heading", { name: "A few notes about Japan" })).toBeVisible();
    await expect(page.locator("body")).not.toContainText(temple);
    await expect(page.locator("#fogg-mechanical-orb")).toBeVisible({ timeout: 20_000 });
    await extension.clickShadowElement(page, ".split-flap-board");
    await expect.poll(async () =>
      (await extension.readShadowElement(page, ".chat-content")).hidden,
    ).toBe(false);
    record(step++, "pass", "The neutral Japan fixture loaded and authenticated chat opened.");

    const existingTripIds = new Set(readTrips().map((trip) => trip.trip_id));
    const previous = await extension.readShadowTexts(page, ".messages", ".ta-message.assistant");
    await extension.pointerClickShadowElement(page, "textarea");
    await page.keyboard.insertText(prompt);
    await page.keyboard.press("Control+Enter");
    await expect.poll(async () =>
      (await extension.readShadowTexts(page, ".messages", ".ta-message.user")).at(-1),
    ).toBe(prompt);

    let reply = "";
    let error = "";
    await expect.poll(async () => {
      const messages = await extension.readShadowTexts(page, ".messages", ".ta-message.assistant");
      reply = messages.slice(previous.length).at(-1) ?? "";
      [error = ""] = await extension.readShadowTexts(page, ".chat-content form", ".status.error");
      const send = await extension.readShadowElement(page, 'form button[type="submit"]');
      return !send.disabled && Boolean(reply || error);
    }, { timeout: 120_000, intervals: [500] }).toBe(true);

    await writeFile(resolve(artifacts, "visible-reply.txt"), reply + "\n");
    await page.screenshot({ path: resolve(artifacts, "itinerary-reply.png") });
    const confirmed = !error && temple.test(reply) && /nagano|長野/i.test(reply) &&
      /nagano temple visit/i.test(reply) && /\b(?:saved|created|added)\b/i.test(reply);
    record(step++, confirmed ? "pass" : "fail", error || reply || "No save confirmation appeared.");

    const trips = readTrips().filter((trip) => !existingTripIds.has(trip.trip_id));
    await writeFile(resolve(artifacts, "itinerary-evidence.json"), JSON.stringify({ trips }, null, 2) + "\n");
    expect(trips).toHaveLength(1);
    const [trip] = trips;
    expect(trip.status).toBe("draft");
    expect(trip.starts_on).toBeNull();
    expect(trip.ends_on).toBeNull();
    expect(trip.itinerary_version_id).toBeTruthy();
    expect(trip.version_number).toBe(1);
    expect(trip.itinerary_name).toBe("Nagano Temple Visit");
    expect(trip.steps.map(({ kind }) => kind)).toEqual(["home", "activity", "home"]);
    expect(trip.steps[1].label).toMatch(temple);
    record(step++, "pass", "Postgres shows one new draft with the requested name, no dates, and only Zenkōji Temple between the two home steps.");
    expect(confirmed, "The assistant should visibly confirm the save.").toBe(true);
  } catch (error) {
    if (step <= 3) {
      record(step, "fail", String(error));
      await extension.context.pages().at(-1)?.screenshot({
        path: resolve(artifacts, `step-${step}-failure.png`),
      }).catch(() => undefined);
    }
    for (let next = step + 1; next <= 3; next++) {
      record(next, "fail", `Blocked by step ${step}.`);
    }
    throw error;
  } finally {
    await extension.close();
    await site.close();
  }
});
