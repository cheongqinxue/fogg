export const toggleDialogueCommand = 'toggle-fogg-dialogue';

export function toggledDialogueState(isOpen: boolean): boolean {
  return !isOpen;
}

export function messageForCommand(command: string): string | undefined {
  return command === toggleDialogueCommand ? 'assistant:toggle-dialogue' : undefined;
}

export function shouldSubmitOnShortcut(event: Pick<KeyboardEvent, 'key' | 'ctrlKey' | 'isComposing' | 'keyCode'>): boolean {
  return event.key === 'Enter' && event.ctrlKey && !event.isComposing && event.keyCode !== 229;
}

export function isCaptureCommand(value: string): boolean {
  return value.trim() === '/capture';
}
