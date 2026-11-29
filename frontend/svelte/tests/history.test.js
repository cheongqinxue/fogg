import test from "node:test";
import assert from "node:assert/strict";
import { mergePolledHistory } from "../src/lib/history.js";
import { renderIdeaCaptureNotification } from "../../shared/chat/idea-notification.js";

const userMessage = (id, text, source) => ({
  id,
  role: "user",
  text,
  timestamp: "2026-11-29T10:00:00Z",
  source,
});

test("poll replaces committed local turns without collapsing repeated prompts", () => {
  const localTurns = [
    userMessage("local-user-1", "hi", "current"),
    userMessage("local-assistant-1", "hello", "current"),
    userMessage("local-user-2", "hi", "current"),
    userMessage("local-assistant-2", "hello", "current"),
  ];
  const archivedTurns = [
    userMessage("archive-user-1", "hi", "history"),
    userMessage("archive-assistant-1", "hello", "history"),
    userMessage("archive-user-2", "hi", "history"),
    userMessage("archive-assistant-2", "hello", "history"),
  ];

  const merged = mergePolledHistory(
    localTurns,
    archivedTurns,
    new Set(localTurns.map((message) => message.id)),
  );

  assert.deepEqual(merged.map(({ id }) => id), archivedTurns.map(({ id }) => id));
  assert.equal(merged.filter(({ text }) => text === "hi").length, 2);
});

test("poll keeps partial local output and deduplicates repeated archive pages by ID", () => {
  const partial = { ...userMessage("streaming", "partial", "current"), role: "assistant" };
  const archived = userMessage("archive", "hi", "history");
  const merged = mergePolledHistory(
    [archived, partial],
    [archived],
    new Set(),
  );

  assert.deepEqual(merged.map(({ id }) => id), ["archive", "streaming"]);
});

test("idea notification renders a safe preview without showing identifiers from its message", () => {
  const html = renderIdeaCaptureNotification({
    idea_id: "private-idea-id",
    capture_id: "private-capture-id",
    message_text: "Capture private-capture-id saved. Background checks are pending.",
    status: "quarantined",
    page_title: "A <great> place",
    source_url: "https://www.example.com/travel",
    page_url: "https://www.example.com/travel",
    media_url: "https://cdn.example.com/cover.jpg",
  });

  assert.match(html, /A &lt;great&gt; place/);
  assert.match(html, /ta-idea-notification-image/);
  assert.match(html, /ta-idea-notification-icon/);
  assert.match(html, /Saved · background checks pending/);
  assert.doesNotMatch(html, /private-idea-id|private-capture-id/);
  assert.doesNotMatch(html, /<great>/);
});
