# Regional OSM geocoding experiment

**Status:** local experiment complete; no implementation or commit
**Run date:** 2026-12-02

## Decision summary

Photon can cover the combination we want: forward and structured search, reverse geocoding, typo-tolerant search, and full polygon output. Full polygons require a geometry-bearing JSON import and `geometry=true` on the search request. The ready-made Photon database archives omit full geometry; the regional JSON dumps can include it.

The OSM → Nominatim → Photon path worked for a small region. On this machine, a complete Andorra data set was searchable in about 48 seconds after its PBF was downloaded. That is a promising import path, but it does **not** mean we can load and unload arbitrary regions in-place cheaply: Photon imports rebuild its index, and Nominatim imports a PostgreSQL database for the region. We should measure a custom Hakuba/Nagano-area extract before settling the two-day expiry design.

## Data sources, retrieval, and size

Sizes below use decimal units (1 MB = 1,000,000 bytes; 1 GB = 1,000 MB).

| Region | Provider / producer | Dataset and format | Size (decimal) | Retrieval or build notes |
|---|---|---|---:|---|
| Andorra | Geofabrik | OSM PBF extract | 3.42 MB | Downloaded in 50.16 s from this host. |
| Andorra | GraphHopper (Photon) | Photon compressed JSONL dump | 0.86 MB | Downloaded in 6.23 s from this host; includes geometry. |
| Andorra | FOGG local experiment | Photon OpenSearch index | 4.40 MB | Built locally in 8.06 s. |
| Japan | GraphHopper (Photon) | Photon compressed JSONL dump | 401.3 MB | Listed as a country dump; we did not download the full file. |
| Japan | Geofabrik | OSM PBF extract | 2.4 GB | Latest country extract. |
| Chūbu | Geofabrik | OSM PBF extract | 523.44 MB | Current file size checked 2026-12-03; Japan subregion that covers Nagano. |
| Shikoku | Geofabrik | OSM PBF extract | 88.3 MB | Smallest of the listed Japan subregion PBFs. |

### Chūbu download-time estimate

On 2026-12-03, Geofabrik's current Chūbu file advertised **523,438,365 bytes (523.44 MB)**. I started a download and stopped it after 16 seconds, at **2,469,888 bytes** transferred. `curl` reported an average rate of about **142 kB/s** during that sample. Extrapolated across the full file, that rate suggests roughly **61 minutes** to download. This is a short-sample estimate, not a completed download; network throughput may vary over a longer transfer.

The tested Andorra PBF-to-searchable-Photon path was:

1. Download the 3.42 MB PBF: **50.16 s**.
2. Import into Nominatim with `IMPORT_STYLE=extratags`: the OSM import itself logged **15.67 s**; the service was ready **38 s** after container start, including initialization and indexing.
3. Export 5,810 place records to Photon JSONL with full geometry and extra tags: **2.04 s**, producing a **5.7 MB** file.
4. Import the Photon JSONL index: **8.06 s**, producing a **4.4 MB** index.

That is about **98 seconds end-to-end** in this environment, including the slow PBF download. With the PBF already available, the Nominatim-to-Photon portion took about **48 seconds**. These are tiny-country measurements, not a prediction for a city extract or a larger region. Network throughput dominated the data download here.

For smaller-than-country custom areas, [BBBike's OSM extract service](https://extract.bbbike.org/extract.html) accepts a custom bounding box or area. It reports **2–7 minutes** to generate an extract; file size varies with the chosen area and format. [Geofabrik](https://download.geofabrik.de/) offers maintained country and subregion PBFs. There is no fixed minimum area in the custom-extract model: the size depends on the boundary and how densely mapped it is.

### Dataset contents

The Andorra Photon JSON export contained **5,811** place records: 2,040 points, 938 polygons, 2 multipolygons, and line geometries for roads and other mapped features. With Nominatim's `extratags` import style, the export included OSM tags such as website, phone, opening hours, cuisine, access, and transit tags.

In this sample, 268 places had a phone tag, 280 a website tag, 169 opening-hours tags, and 133 cuisine tags. These numbers are **coverage counts for Andorra only**. OSM's details vary by place and contributor; it does not provide Google-style reviews or ratings. A test query for Casa de la Vall returned its website and a full polygon.

OSM data is licensed under [ODbL](https://www.openstreetmap.org/copyright); attribution and database-license obligations need to be accounted for before using it in a hosted product.

### What each source lets FOGG do

Geofabrik and BBBike provide extracts of the underlying OpenStreetMap data. GraphHopper provides data prepared for the Photon geocoder. These are different kinds of input: PBF is a flexible source dataset that FOGG must process; a Photon database dump is already shaped for geocoding.

| Source and artifact | What we can do with it in FOGG | What we can return or index | What it does not give us / operational limits |
|---|---|---|---|
| **[Geofabrik regional OSM PBF](https://download.geofabrik.de/)** | Import the region into Nominatim, then use Nominatim directly or export records into a Photon index. Select OSM tags during import/export. Parse the PBF ourselves to build specialized indexes, such as amenity search or boundary lookup. Keep the original OSM identifiers and geometries for linking derived records back to their source objects. | Forward and reverse geocoding; canonical OSM place IDs; coordinates and address hierarchy; point, line, and polygon features that exist in OSM; custom indexes for chosen tags; administrative boundaries when present. With a geometry-bearing Photon export, the experiment returned full polygons. | A PBF is not directly queryable as a geocoder. It needs an importer and storage/index space. Published Geofabrik regions are coarser than Hakuba; Chūbu was 523.44 MB. OSM has no guaranteed reviews/ratings, and place details such as opening hours or phone numbers are present only when mapped. |
| **[BBBike custom OSM PBF](https://extract.bbbike.org/extract.html)** | Do the same kinds of imports and transformations as with Geofabrik PBF, but start with a rectangle or polygon tailored to a user's area of interest. This can make a per-region PBF and subsequent index much smaller than downloading all of Chūbu. | The same kinds of OSM-derived results as a PBF from another provider: mapped features, tags, coordinates, and geometries inside the requested area, subject to extract clipping and the input data. Useful for building an area-specific Photon/Nominatim index and local geo-search. | Free extracts omit OSM edit-history metadata (version, author, timestamp), not the normal map tags used for geocoding. Generation is asynchronous: BBBike says typically 2–7 minutes and sends a download link. The free service is for general end-user use; BBBike directs commercial use to its Pro service, so FOGG cannot assume the free workflow is suitable for production. |
| **[GraphHopper prepared Photon database dump](https://github.com/komoot/photon)** | Download the prebuilt Photon search database for the world or a supported country and run Photon against it. Use Photon search-as-you-type, multilingual name search, typo tolerance, location bias, tag/bounding-box filters, and reverse geocoding without first importing a PBF through Nominatim. | Photon-formatted place candidates with names and address context, plus search results/coordinates. It is the shortest route to a usable geocoder when country-level coverage is acceptable. | It is not a general-purpose OSM extract and does not expose the whole source dataset for arbitrary processing. The ready-made databases do not support full geometry output. Public dumps are for selected countries, not a custom Hakuba polygon; Japan's listed artifact was 401.3 MB. GraphHopper updates its dumps weekly. |

**Practical FOGG examples:**

- Given “restaurants near Hakuba,” a local index can return nearby mapped restaurants and their coordinates. It may also return cuisine, website, phone, or opening-hours tags if those are present and retained during import. It cannot supply Google-style review text or ratings.
- Given “where is Hakuba Valley?” or “which places are inside Nagano?”, an OSM-derived boundary index can return the relevant boundary geometry if OSM maps that boundary and the import retains its polygon. The application can then test whether points fall inside it or display it on the map.
- Given a user saying “Nagano,” a geocoder can resolve the name to a canonical candidate, coordinates, address hierarchy, and (if available) geometry. FOGG can then use those coordinates to request a custom regional extract. The extract service itself does not resolve the name; the location must be resolved first.
- A raw PBF lets us decide later which tags and feature classes to index. A prepared Photon dump has already made those decisions for its geocoder schema, so we get faster setup with less freedom.

For any of these OSM-based options, coverage is community-mapped and uneven. OSM tags are factual map attributes where contributors have supplied them; they are not curated business listings, and their presence does not guarantee that a place is currently open or operating. ODbL attribution and database obligations apply. BBBike's free-service commercial-use restriction is an additional provider-specific constraint beyond the OSM license.

## Geocoder comparison

| Requirement | Photon | Nominatim |
|---|---|---|
| Forward search | Yes; `/api` | Yes; `/search` |
| Structured address search | Yes; `/structured` | Yes; structured search fields |
| Reverse geocoding | Yes; `/reverse` | Yes; `/reverse` |
| Autocomplete / as-you-type | Search-as-you-type behavior on Photon search | Not its main search experience |
| Typo handling | Corrected `Canilo` to `Canillo` in this test | Returned no result for `Canilo` in this test |
| Polygon output | Yes, with geometry-bearing import and `geometry=true` | Yes, with `polygon_geojson=1` |
| Useful filters | Location bias, bounding box, country, OSM tags/categories, result layer | Country/layer restrictions, viewbox/bounded area, address layers |
| Extra mapped tags | Returned under `properties.extra` when included in the import | Can return OSM extra tags when the import style includes them |
| Import source | Nominatim database or Photon JSON dump; not raw PBF | OSM PBF extract |

Photon documents search-as-you-type, multilingual matching, typo tolerance, tag and bounding-box filters, and reverse geocoding in its [feature list](https://github.com/komoot/photon). Its API includes forward, structured, and reverse endpoints ([API guide](https://github.com/komoot/photon/blob/master/docs/api-v1.md)). Nominatim offers free-form and structured search, reverse search, and lookup ([API docs](https://nominatim.org/release-docs/latest/api/)). Both can return full geometry when the underlying object has it.

### Polygon finding

The Photon request used for the test was equivalent to:

```text
/api?q=Canillo&osm_tag=boundary:administrative&geometry=true
```

It returned a `Polygon`. The misspelled query `Canilo` returned the same boundary polygon. Photon’s import must use a JSON dump that actually contains geometry and the `-full-geometries` option. Photon’s prebuilt database archives do not include full geometry; see its [import guide](https://github.com/komoot/photon/blob/master/docs/usage.md).

Nominatim returned the same boundary as `Polygon` with `polygon_geojson=1`. The correct-spelling request had a warm median of **6.8 ms** after one cold request around **310 ms**. The misspelling returned no results. Photon’s geometry-enabled search had a warm median around **23 ms** in the custom import, and returned the boundary for both spellings. These are five-request local samples, not production load tests.

## Resource use and FOGG compatibility

Observed with Andorra data and low local request volume:

- Photon 1.3.0 with embedded OpenSearch, Java 21, and `-Xms1g -Xmx4g`: approximately **536–814 MiB** container memory, depending on the process and query run; the search index was **4.4 MB**.
- Nominatim 5.3.3 with two Gunicorn workers and tuned Postgres settings: approximately **181–204 MiB** container memory after startup; its Postgres data directory was **348 MB**.
- The temporary combined setup used under 2 GB of container memory on a 31 GiB host. Larger regional imports and concurrent requests will use more; these figures are not sizing guarantees.

Both fit beside FOGG as separate Docker services, called over their HTTP APIs from the async Python service. Photon needs Java 21 and can run its own embedded OpenSearch. Nominatim needs PostgreSQL/PostGIS and should have its own Nominatim database/schema; it is not just another table in FOGG's application database. Neither needs the GPU. The container setup does add operational components and disk use.

## Implications for the two-day region policy

The test confirms that regional data can be small **after** conversion: a 3.42 MB PBF produced a 4.4 MB Photon index. The import pipeline and Nominatim staging database are larger than the final Photon index. For an exact, temporary geocoder, we can build a regional Photon index and later delete it.

However, Photon import creates a database from scratch and replaces existing index contents. It is not an API for independently loading and evicting arbitrary city shards. Supporting several simultaneously active regions would require separate Photon indexes/instances or a rebuildable combined index. Nominatim also imports a region into its own PostgreSQL database; removing one stale region from a shared Nominatim import was not tested here.

This makes the intended behavior plausible for a small, bounded active-region set, but the lifecycle and concurrent-region strategy remain open. Next experiment should use a custom Hakuba-area extract, record its generated PBF size, run the same import/export/index pipeline, and measure warm and cold query latency and memory. We should decide whether to retain the Photon index per active region or cache only resolved place records/geometries in FOGG after that measurement.

## Reproduction notes

- Data: Geofabrik Andorra OSM PBF and GraphHopper Photon Andorra JSON dump.
- Nominatim: `mediagis/nominatim:5.3.3`, `IMPORT_STYLE=extratags`, two HTTP workers.
- Photon: `photon-1.3.0.jar`, Java 21 embedded OpenSearch; `-full-geometries -extra-tags ALL` on import/export as applicable.
- No Google Maps or other paid APIs were called.
- All PBFs, dumps, source checkout, indexes, and temporary containers were removed after the experiment. Only this report remains.

## References

- [Geofabrik regional downloads](https://download.geofabrik.de/)
- [BBBike custom extracts](https://extract.bbbike.org/extract.html)
- [Photon features and requirements](https://github.com/komoot/photon)
- [Photon import, update, and geometry options](https://github.com/komoot/photon/blob/master/docs/usage.md)
- [Photon API](https://github.com/komoot/photon/blob/master/docs/api-v1.md)
- [Nominatim installation and resource requirements](https://nominatim.org/release-docs/latest/admin/Installation/)
- [Nominatim search and geometry output](https://nominatim.org/release-docs/latest/api/)
- [OpenStreetMap copyright and ODbL](https://www.openstreetmap.org/copyright)
