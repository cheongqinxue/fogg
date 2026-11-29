export interface ImageHoverTarget {
  image: HTMLImageElement;
  focus: HTMLElement;
  link?: HTMLAnchorElement;
}

/** Normalize an image and its surrounding anchor to one stable hover target. */
export function resolveImageHoverTarget(target: EventTarget | null): ImageHoverTarget | undefined {
  if (!target || typeof target !== 'object' || !('nodeType' in target) || target.nodeType !== 1) return undefined;
  const element = target as Element;
  const image = element.tagName === 'IMG'
    ? element as HTMLImageElement
    : element.closest('a')?.querySelector('img') ?? undefined;
  if (!image) return undefined;
  const link = image.closest('a') ?? undefined;
  return { image, focus: link ?? image, ...(link ? { link } : {}) };
}
