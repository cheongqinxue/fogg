import assert from 'node:assert/strict';
import { test } from 'node:test';
import { isCaptureCommand, messageForCommand, shouldSubmitOnShortcut, toggleDialogueCommand, toggledDialogueState } from '../../ui/orb/dialogue.js';

test('orb click toggles dialogue open and closed', () => {
  assert.equal(toggledDialogueState(false), true);
  assert.equal(toggledDialogueState(true), false);
});

test('keyboard command dispatch targets the dialogue toggle', () => {
  assert.equal(messageForCommand(toggleDialogueCommand), 'assistant:toggle-dialogue');
  assert.equal(messageForCommand('unrelated-command'), undefined);
});

test('Ctrl+Enter sends but ordinary Enter and IME composition remain untouched', () => {
  assert.equal(shouldSubmitOnShortcut({ key: 'Enter', ctrlKey: true, isComposing: false, keyCode: 13 }), true);
  assert.equal(shouldSubmitOnShortcut({ key: 'Enter', ctrlKey: false, isComposing: false, keyCode: 13 }), false);
  assert.equal(shouldSubmitOnShortcut({ key: 'Enter', ctrlKey: true, isComposing: true, keyCode: 13 }), false);
  assert.equal(shouldSubmitOnShortcut({ key: 'Enter', ctrlKey: true, isComposing: false, keyCode: 229 }), false);
});

test('only the exact slash command selects local capture', () => {
  assert.equal(isCaptureCommand('/capture'), true);
  assert.equal(isCaptureCommand(' /capture '), true);
  assert.equal(isCaptureCommand('/capture this page'), false);
  assert.equal(isCaptureCommand('please /capture'), false);
  assert.equal(isCaptureCommand('/Capture'), false);
});
