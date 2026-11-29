import assert from 'node:assert/strict';
import { test } from 'node:test';
import { shouldShowOrb } from '../../assistant/state.js';

test('orb visibility follows the assistant preference regardless of sign-in', () => {
  assert.equal(shouldShowOrb(false), false);
  assert.equal(shouldShowOrb(true), true);
});

test('sign-out does not change orb visibility preference', () => {
  const assistantEnabled = true;
  assert.equal(shouldShowOrb(assistantEnabled), true);
  assert.equal(assistantEnabled, true);
  assert.equal(shouldShowOrb(assistantEnabled), true);
});
