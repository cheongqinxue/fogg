# Chrome preview checks

[Load the unpacked extension](../README.md#load-the-preview) and check each case below.

- On an ordinary HTTP(S) page, right-click an empty area. **FOGG** contains **Save current page**.
- Right-click a link, an image, and a native HTML video. Each includes **Save current page** and the corresponding clicked-item option. An image that is also a link shows both clicked-item options.
- Right-click a blank area on a YouTube watch or Shorts page. **Save YouTube video** appears. Repeat on the YouTube homepage, where only the general page and applicable clicked-item options appear.
- Open a specific place on Google Maps and right-click beside the place details. **Save Google Maps place** appears when the address path starts with `/maps/place/`. Repeat on the main map or a search-results page, where only the general page and applicable clicked-item options appear.
- Select a FOGG option. The menu closes and the current page stays open. The extension makes no requests and creates no saved ideas.
- Reload the extension and restart Chrome. The menu remains available without duplicate entries.
