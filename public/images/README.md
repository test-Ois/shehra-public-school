# School Photo Assets

Curated, EXIF-stripped photographs of Shehra Public School stored under `public/images/` and served via relative paths (`public/images/...`). Each photo is encoded as responsive `.avif`, `.webp`, and progressive `.jpg` files by `scripts/optimize_images.py`.

## Active Assets

| Folder | Slug | Widths | Where Used | Subject |
|---|---|---|---|---|
| `campus/` | `morning-assembly` | `480`, `800`, `1079` | Hero (`#home`) | Elevated courtyard view of morning assembly |
| `campus/` | `morning-pt-courtyard` | `480`, `800`, `1080` | About (`#about`) | Morning physical exercise in courtyard with school signboard |
| `campus/` | `formal-assembly` | `480`, `800` | School Life grid (`#campus-life`) | Formal morning assembly (cropped clean top frame) |
| `classrooms/` | `handprint-tree-activity` | `480`, `800` | School Life grid (`#campus-life`) | Early-years students holding handprint tree poster |
| `events/` | `world-environment-day` | `480`, `800` | School Life grid (`#campus-life`) | Students holding World Environment Day letters |
| `achievements/` | `cricket-medals-stage` | `480`, `800` | School Life grid (`#campus-life`) | Cricket tournament participants with medals, bats, and trophies |
| `events/` | `poster-presentation-gate` | `480`, `800`, `1080` | Wide panoramic strip (`#campus-life`) | Water-conservation posters at the main gate (`2.29:1`) |
| `achievements/` | `prize-distribution` | `480`, `800`, `1080` | Wide panoramic strip (`#campus-life`) | Medal winners with teachers and community elders (`2.33:1`) |
| `events/` | `stage-observance` | `480`, `800`, `1080` | Wide panoramic strip (`#campus-life`) | Students on stage during a commemorative observance (`2.27:1`) |

## Branding Assets (`public/images/branding/`)

- `shehra-crest.svg` — Interim flattened heritage navy & brass crest (replace once official school emblem is supplied).
- `favicon-32.png` — 32×32 browser favicon.
- `apple-touch-icon.png` — 180×180 iOS home-screen icon.
- `icon-192.png`, `icon-512.png` — Web app manifest icons.
- `og-image.jpg` — 1200×630 Open Graph / social preview card (courtyard PT photo with full school signboard).

## Retired Raw Uploads

The original unoptimized Android `Screenshot_*.jpg` files (5.38 MB total), including the noisy CCTV-clipart promotional flyer and the raw 1.34 MB 10-panel collage screenshot, were removed from the working tree to keep deployments lightweight. Originals remain available in git history.

## Reserved Folders & Consent

- Unused folders (`about/`, `facilities/`, `faculty/`, `gallery/`) are ready for future approved original uploads (such as indoor classrooms, pre-primary activity room, clean entrance gate, and staff portraits).
- **Important:** Only publish school-authorised photographs. Obtain guardian and school permission before publishing identifiable student photos (especially close-up photos such as `handprint-tree-activity`).
