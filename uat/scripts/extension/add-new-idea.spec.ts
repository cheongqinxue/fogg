import { execFileSync } from "node:child_process";
import { writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { expect, test } from "@playwright/test";
import { launchFoggExtensionBrowser } from "../../lib/extension.js";

type IdeaEvidence = {
  ideas: {
    idea_id: string;
    kind: string;
    source_url: string;
    media_url: string | null;
    page_context_captured: boolean;
    status: string;
    failure_reason: string | null;
  }[];
  places: {
    idea_id: string;
    name: string;
    country_code: string;
    parent_region: string;
    provider: string;
    longitude: number;
    latitude: number;
  }[];
  notification_count: number;
};

function readEvidence(pageUrl: string): IdeaEvidence {
  return JSON.parse(execFileSync(resolve("../.venv/bin/python"), [
    resolve("scripts/extension/idea-evidence.py"), pageUrl,
  ], { encoding: "utf8" })) as IdeaEvidence;
}

test("capture a temple photo as an idea", async () => {
  test.setTimeout(180_000);
  const runDirectory = process.env.UAT_RUN_DIR;
  if (!runDirectory) throw new Error("Start this scenario with ./uat/run.sh.");
  const artifacts = resolve(runDirectory, "artifacts");
  const extension = await launchFoggExtensionBrowser(artifacts, { recordTrace: false });
  let step = 1;
  const record = (number: number, outcome: "pass" | "fail", remarks: string) => {
    execFileSync(process.execPath, [
      resolve("scripts/set-outcome.mjs"), runDirectory, String(number), outcome, remarks,
    ]);
  };
  try {
    const page = extension.context.pages()[0] ?? await extension.context.newPage();
    const response = await page.goto("https://www.gltjp.com/en/article/item/20174/", {
      waitUntil: "load",
    });
    expect(response?.ok()).toBe(true);
    await expect(page.locator("article img, main img").first()).toBeAttached();
    record(step++, "pass", "The article loaded and contains images.");

    await expect(page.locator("#fogg-mechanical-orb")).toBeVisible({ timeout: 20_000 });
    await extension.clickShadowElement(page, ".split-flap-board");
    await expect.poll(async () =>
      (await extension.readShadowElement(page, ".chat-content")).hidden,
    ).toBe(false);
    await extension.clickShadowElement(page, ".split-flap-board");
    record(step++, "pass", "The split-flap assistant opened authenticated chat.");

    const photo = page.getByRole("img", { name: /zenk[oō]ji|善光寺/i }).first();
    await photo.scrollIntoViewIfNeeded();
    await expect.poll(() => photo.evaluate((image: HTMLImageElement) => image.naturalWidth))
      .toBeGreaterThanOrEqual(48);
    await expect.poll(async () => {
      await page.mouse.move(0, 0);
      await photo.hover({ timeout: 5_000 });
      return (await extension.readShadowElement(page, ".image-hover-save")).hidden;
    }).toBe(false);
    const photoDetails = await photo.evaluate((element: HTMLImageElement) => ({
      mediaUrl: element.currentSrc || element.src,
      linkUrl: element.closest("a[href]")?.getAttribute("href") ?? null,
    }));
    const pageUrl = page.url();
    await page.screenshot({ path: resolve(artifacts, "temple-hover.png") });
    record(step++, "pass", "The temple photo showed the extension's Save idea control.");

    const failures: string[] = [];
    const artifact = "idea-evidence.json";
    const evidence = () => readEvidence(pageUrl);
    const check = async (number: number, action: () => Promise<string>) => {
      try {
        record(number, "pass", await action());
      } catch (error) {
        const message = error instanceof Error ? error.message.replace(/\x1b\[[0-9;]*m/g, "") : String(error);
        record(number, "fail", message);
        failures.push(`Step ${number}: ${message}`);
      }
    };
    const saveEvidence = async () => {
      const snapshot = evidence();
      await writeFile(resolve(artifacts, artifact), JSON.stringify(snapshot, null, 2) + "\n");
      return snapshot;
    };
    await check(4, async () => {
      const apiStatuses: number[] = [];
      const hoverLabels = new Set<string>();
      extension.context.on("response", (response) => {
        if (new URL(response.url()).pathname === "/v1/ideas" &&
            response.request().method() === "POST") apiStatuses.push(response.status());
      });
      try {
        await extension.pointerClickShadowElement(page, ".image-hover-save");
        await expect.poll(async () => {
          hoverLabels.add((await extension.readShadowElement(page, ".image-hover-save")).text);
          return (await extension.readShadowElement(page, ".idea-ack")).hidden;
        }, { intervals: [100, 200, 400] }).toBe(false);
      } catch (error) {
        await page.screenshot({ path: resolve(artifacts, "step-4-failure.png") });
        throw new Error(
          `Save acknowledgement was absent. Button states: ${[...hoverLabels].join(", ")}. ` +
          `Idea POST statuses: ${apiStatuses.join(", ") || "none observed"}.`,
          { cause: error },
        );
      }
      await page.screenshot({ path: resolve(artifacts, "idea-saved.png") });
      return "The Save idea button produced a save acknowledgement.";
    });
    await check(5, async () => {
      const { ideas } = await saveEvidence();
      expect(ideas).toHaveLength(1);
      const idea = ideas[0];
      const link = photoDetails.linkUrl && new URL(photoDetails.linkUrl, pageUrl);
      if (link && ["http:", "https:"].includes(link.protocol)) {
        expect(idea.kind).toBe("link");
        expect(idea.source_url).toBe(link.href);
      } else {
        expect(idea.kind).toBe("image");
        expect(idea.media_url).toBe(photoDetails.mediaUrl);
      }
      expect(idea.page_context_captured).toBe(true);
      return `Postgres contains exactly one ${idea.kind} idea with the expected URL and captured page context. Evidence: artifacts/${artifact}.`;
    });

    await check(6, async () => {
      expect(evidence().ideas).toHaveLength(1);
      try {
        await expect.poll(() => evidence().ideas[0]?.status, {
          timeout: 95_000,
          intervals: [500, 1_000, 2_000],
        }).toMatch(/^(ready|fail_check|enrichment_failed)$/);
      } finally {
        await saveEvidence();
      }
      const { ideas, places } = evidence();
      const idea = ideas[0];
      expect(idea.status, idea.failure_reason ?? "Idea must finish enrichment").toBe("ready");
      expect(places, `No account-scoped place association. See artifacts/${artifact}.`).toHaveLength(1);
      const temple = places[0];
      expect(temple.idea_id).toBe(idea.idea_id);
      expect(temple.name.normalize("NFKD").replace(/\p{Mark}/gu, "")).toMatch(/zenko[- ]?ji|善光寺/i);
      expect(temple.country_code).toBe("JP");
      expect(temple.parent_region).toMatch(/nagano|長野/i);
      expect(temple.provider).toBe("nominatim_public");
      expect(Math.abs(temple.longitude - 138.1877)).toBeLessThan(0.02);
      expect(Math.abs(temple.latitude - 36.6616)).toBeLessThan(0.02);
      return `Postgres links the idea to ${temple.name}, Japan via the Nominatim ${process.env.UAT_NOMINATIM_MODE} mode. Evidence: artifacts/${artifact}.`;
    });

    await check(7, async () => {
      expect(evidence().notification_count).toBe(1);
      const verifyNotification = async () => {
        await expect(page.locator("#fogg-mechanical-orb")).toBeVisible({ timeout: 20_000 });
        await extension.clickShadowElement(page, ".split-flap-board");
        await expect.poll(async () => {
          try {
            return await extension.readShadowElement(page, ".ta-idea-notification");
          } catch {
            return { hidden: true, text: "" };
          }
        }, { timeout: 15_000 }).toMatchObject({
          hidden: false,
          text: expect.stringMatching(/Idea captured[\s\S]*gltjp\.com/i),
        });
      };
      await verifyNotification();
      await page.reload({ waitUntil: "load" });
      await verifyNotification();
      await page.screenshot({ path: resolve(artifacts, "persisted-idea-notification.png") });
      return "The account has one stored idea notification, and the assistant displays it with its source after reload.";
    });
    step = 8;
    expect(failures).toEqual([]);
  } catch (error) {
    if (step <= 7) {
      record(step, "fail", String(error));
      await extension.context.pages()[0]?.screenshot({
        path: resolve(artifacts, `step-${step}-failure.png`),
      }).catch(() => undefined);
    }
    for (let next = step + 1; next <= 7; next++) {
      record(next, "fail", `Blocked by step ${step}.`);
    }
    throw error;
  } finally {
    await extension.close();
  }
});
