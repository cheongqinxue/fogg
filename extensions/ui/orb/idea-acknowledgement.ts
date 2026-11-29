import type { CaptureKind } from '../../capture/types.js';

export function ideaTypeLabel(kind: CaptureKind): string {
  switch (kind) {
    case 'image': return 'image';
    case 'video': return 'video';
    case 'place': return 'place';
    case 'link':
    case 'page': return 'website';
  }
}

export function ideaPromptPrefix(kind: CaptureKind): string {
  return `I have an idea related to this ${ideaTypeLabel(kind)}: `;
}
