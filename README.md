# Shehra Public School Website

A fast, mobile-first static website for **Shehra Public School**, Nakardei, Sugauli, East Champaran, Bihar – 845431. Built with semantic HTML5, vanilla CSS, progressive-enhancement JavaScript, inline SVG icons, responsive AVIF/WebP/JPEG photographs, and an offline-capable Service Worker.

## Project Structure

```text
.
├── index.html                  # Main single-page site (8 editorial sections, incl. FAQ & live map)
├── offline.html                # Tiny zero-image offline fallback page
├── manifest.webmanifest        # Web app manifest
├── sw.js                       # Low-data versioned Service Worker (sps-v6)
├── vercel.json                 # Cache-Control & security headers
├── css/
│   └── styles.css              # Mobile-first Warm Academic Prospectus stylesheet
├── js/
│   └── main.js                 # Interactive hero, blur-fade scroll, lightbox, form, SW
├── scripts/
│   └── optimize_images.py      # Pillow 13 image optimization & icon generation script
└── public/
    └── images/
        ├── README.md           # Photo inventory & replacement guide
        ├── branding/           # shehra-crest.svg, favicons, app icons, og-image.jpg
        ├── campus/             # morning-assembly, morning-pt-courtyard, formal-assembly
        ├── classrooms/         # handprint-tree-activity
        ├── events/             # world-environment-day, poster-presentation-gate, stage-observance
        └── achievements/       # cricket-medals-stage, prize-distribution
```

## Hosting & Asset Paths

Vercel deploys this repository directly from the **repository root** (`https://shehra-public-school.vercel.app/`), NOT with `public/` rewritten to `/`. All HTML, CSS, manifest, and Service Worker references use **relative paths** (`css/styles.css?v=6`, `js/main.js?v=6`, `public/images/...`) so the site works cleanly on Vercel, local static servers, and subpath previews alike.

`vercel.json` sets:
- `public, max-age=0, must-revalidate` for `/`, `/index.html`, `/offline.html`, `/sw.js`, and `/manifest.webmanifest`.
- `public, max-age=86400, stale-while-revalidate=604800` for `css/` and `js/` (**important:** whenever editing CSS or JS, bump `?v=` in `index.html`, `CORE_SHELL` in `sw.js`, AND `CACHE_NAME` in `sw.js` together so returning and offline visitors stay in sync; `sw.js` uses stale-while-revalidate for CSS/JS).
- `public, max-age=2592000, stale-while-revalidate=86400` for `public/images/`.
- Security headers: `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Content-Security-Policy: frame-ancestors 'self'`, `Referrer-Policy: strict-origin-when-cross-origin`, and `Permissions-Policy`.

## Local Preview

Serve the repository root with any static HTTP server:

```bash
python3 -m http.server 8000
```

Then open `http://127.0.0.1:8000/`. (Service Workers register on `localhost`, `127.0.0.1`, and `https://` origins.)

## Optimizing & Adding Photos

Requires Python 3 with Pillow 13+ (AVIF, WebP, and JPEG support) and optionally Google Chrome for crisp SVG-to-PNG icon rasterization.

1. Note that the original raw `Screenshot_*.jpg` source files were removed from the working tree after optimization (they remain in git history). Restore them into `public/images/` or update `SPECS` in `scripts/optimize_images.py` with new approved originals before re-running.
2. Run from the repository root:

```bash
python3 scripts/optimize_images.py
```

3. Reference the generated `480`/`800`/`1080` `.avif`, `.webp`, and `.jpg` files via `<picture>` with explicit `width`, `height`, `alt`, `sizes`, and `loading="lazy"` (keep hero `fetchpriority="high"` without lazy loading).

## [School to confirm] Pre-Launch Owner Checklist

Please confirm each item with the school management before treating details as final:

1. **Official school logo**: Supply `public/images/branding/logo.png` (or vector SVG) matching the gate arch and uniform pocket emblem to replace the interim crest.
2. **Exact pre-primary classes**: Confirm whether pre-primary includes `Nursery` only, or `Playgroup / Nursery / LKG / UKG`.
3. **Hostel details**: Confirm boys/girls eligibility, minimum age, supervision, meals, capacity, and fee details.
4. **Founding year**: Confirm `2024` (visible on painted wall signage) as the official establishment year.
5. **Legal trust name & leadership**: Confirm the registered spelling of `Shehra Welfare Trust` and whether to publish leadership details (`Director: Dr. Tabrez Khan`), a Principal/Director note, or approved staff profiles.
6. **CBSE status & UDISE code**: Confirm current board status (currently worded strictly as *"follows the CBSE curriculum pattern"*, NOT *"CBSE Affiliated"*), plus Bihar State recognition and UDISE code.
7. **Gyandeep RTE portal**: Confirm active 25% free entry-level seat registration for the current admission session (`gyandeep-rte.bihar.gov.in`) before displaying any live RTE notice.
8. **School timings & office hours**: Provide summer/winter school timings and office visiting hours.
9. **Contact channels**: Confirm WhatsApp is active on `082280 08442`, `shehrapublicschool@gmail.com` is monitored, and supply a permanent canonical Facebook page URL (currently uses a `/share/` link).
10. **Original un-collaged photographs & consent**: Supply clean original files for the main entrance gate (replacing the retired flyer poster), indoor classrooms, pre-primary activity room, and community gathering. Confirm guardian/school permission for publishing identifiable student photos (especially `handprint-tree-activity`).
11. **Facilities to advertise**: Confirm operational status before publicly listing CCTV, Wi-Fi, transport/van routes, library, or science/computer labs.
12. **Official motto preference**: Site currently displays `Knowledge, Character & Discipline` (confirm whether to keep this or switch to `Come to Learn, Go to Serve` painted on the entrance gate pillars).
13. **Optional Hindi support**: Confirm whether parents would benefit from a short Hindi summary section or bilingual admission guide.
