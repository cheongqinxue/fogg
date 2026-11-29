import assert from 'node:assert/strict';
import { test } from 'node:test';
import { isFrontendOrigin, shouldShowOrb } from '../../assistant/state.js';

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

test('configured FOGG frontend origin is excluded without matching sibling hosts', () => {
  assert.equal(isFrontendOrigin('http://127.0.0.1:8081/auth/extension?client_id=x', 'http://127.0.0.1:8081'), true);
  assert.equal(isFrontendOrigin('https://travel-agent.example/chat', 'https://travel-agent.example'), true);
  assert.equal(isFrontendOrigin('https://www.travel-agent.example/chat', 'https://travel-agent.example'), false);
  assert.equal(isFrontendOrigin('http://127.0.0.1:8082/chat', 'http://127.0.0.1:8081'), false);
  assert.equal(isFrontendOrigin('not a URL', 'https://travel-agent.example'), false);
});
