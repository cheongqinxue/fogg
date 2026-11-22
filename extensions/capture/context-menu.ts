export const pageContexts = [
  'page', 'frame', 'selection', 'editable', 'link', 'image', 'video', 'audio',
] as const;

type Context = (typeof pageContexts)[number];

interface CaptureOption {
  id: string;
  title: string;
  contexts?: readonly [Context, ...Context[]];
  documentUrlPatterns?: readonly string[];
}

export const webPages = ['*://*/*'] as const;

export const captureOptions: readonly CaptureOption[] = [
  { id: 'page', title: 'Save current page' },
  { id: 'link', title: 'Save clicked link', contexts: ['link'] },
  { id: 'image', title: 'Save clicked image', contexts: ['image'] },
  { id: 'video', title: 'Save clicked video', contexts: ['video'] },
  {
    id: 'youtube',
    title: 'Save YouTube video',
    documentUrlPatterns: [
      '*://*.youtube.com/watch?v=*',
      '*://*.youtube.com/watch?*&v=*',
      '*://*.youtube.com/shorts/*',
      '*://*.youtube.com/live/*',
      '*://*.youtube.com/embed/*',
      '*://*.youtube-nocookie.com/embed/*',
    ],
  },
  {
    id: 'place',
    title: 'Save Google Maps place',
    documentUrlPatterns: [
      '*://*.google.com/maps/place/*',
      '*://*.google.com.sg/maps/place/*',
    ],
  },
];
