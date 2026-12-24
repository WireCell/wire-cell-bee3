# Bee Display for Wire-Cell — Overview

## Purpose

`wire-cell-bee3` is a Django 4.1 web application that visualizes particle physics events from liquid-argon time projection chamber (LArTPC) detectors (MicroBooNE, ProtoDUNE, ICARUS, SBND). Users browse catalogued or uploaded event sets, view 3D event displays rendered client-side by Three.js r145, view 2D pre-rendered plots, inspect wire geometry for different detectors, and browse the PDG particle table. Originally written in Python 2.7 / Django 1.7, now updated to Python 3.8 / Django 4.1 / Three.js r145 / Bootstrap 5.2.

## Project Layout

```
wire-cell-bee3/
├── manage.py              # Django CLI entry point
├── requirements.txt       # Pinned dependencies (see Python version note in local-setup.md)
├── bee/                   # Django project config
│   ├── settings.py        # Site configuration (hostname-switched — see Configuration section)
│   ├── urls.py            # Top-level URL routing
│   ├── wsgi.py / asgi.py  # Standard Django WSGI/ASGI app objects
│   └── bee.conf           # GITIGNORED — must be created manually (see local-setup.md)
├── events/                # Main app: event sets, 3D/2D displays, uploads, wire geometry
│   ├── models.py          # EventSet model
│   ├── views.py           # All view functions
│   ├── urls.py            # events URL patterns
│   ├── templates/events/  # HTML templates
│   └── static/            # CSS (Bootstrap 5.2), JS (Three.js r145, app code)
├── particles/             # Secondary app: PDG particle table browser
│   ├── models.py          # PDGParticles — reads particles/data/pdg_table.json; no DB table
│   ├── views.py
│   ├── urls.py
│   └── data/              # pdg_table.json, pdg_table.txt (shipped with repo)
├── convention/            # Empty module stub (imported by events/models.py for SORTED_RECON_FILES)
└── docs/                  # This documentation
```

## URL Routes

| URL pattern | View | Description |
|---|---|---|
| `/` | `events.views.eventsets` | List all catalogued `EventSet` rows |
| `/set/<set_id>/event/<event_id>/` | `events.views.event` | 3D event display (Three.js) |
| `/set/<set_id>/event/<event_id>/evd-2d/` | `events.views.evd_2D` | 2D plot viewer |
| `/set/<set_id>/event/<event_id>/deadarea/` | `events.views.deadarea_info` | Dead-area info |
| `/set/<set_id>/event/<event_id>/<name>/` | `events.views.data` | AJAX JSON endpoint for `mc`, `op`, `truth`, recon layers |
| `/set/<set_id>/event/list/` | `events.views.event_list` | Event listing from `summary.json` |
| `/collection/<collection_id>/` | `events.views.collection` | Directory browser under `MEDIA_ROOT` |
| `/upload/` | `events.views.upload` | Upload `.zip` event bundle or `.bz2` wire-geometry file |
| `/wires/` | `events.views.wires` | Default wire geometry (uboone) — needs `MEDIA_ROOT/WireGeometry/uboone.json` |
| `/wires/<exp>/` | `events.views.wires` | Wire geometry for a named detector |
| `/wires/archive/` | `events.views.wires` | Browse uploaded `.json.bz2` geometry files |
| `/wires/<exp>/<file>/` | `events.views.wires` | Serve a specific archived geometry file |
| `/particles/` | `particles.views.particle_list` | PDG particle table |
| `/particles/<pdg>/` | `particles.views.details` | Particle detail page |
| `/particles/<pdg>/decays/` | `particles.views.decay_list` | Decay modes |
| `/admin/` | Django admin | Admin interface |

## Database

SQLite at `BASE_DIR/db.sqlite3` (gitignored). The only DB-backed model is `EventSet` (`events/models.py:10`):

| Field | Type | Notes |
|---|---|---|
| `event_type` | CharField | e.g. `nue`, `numu`, `cosmic` |
| `num_events` | IntegerField | Expected event count |
| `energy` | CharField | e.g. `1 GeV` |
| `geometry` | CharField | Detector name |
| `desc` | CharField | Optional description |
| `alias` | CharField | Directory name under `DATA_DIR` |
| `created_at` | DateTimeField | |

The `particles` app has **no DB model** — it reads `particles/data/pdg_table.json` at import time.

## On-Disk Event Data Layout

The app reads event data from JSON files on disk. Two kinds of event sets:

### Catalogued sets (registered in the DB)

Path: `BASE_DIR/<DATA_DIR>/<alias>/data/`

- `DATA_DIR` is site-dependent (see Configuration section): `../wire-cell` locally, `../../public_html/examples` on BNL.
- Per-set `summary.json` at `<alias>/data/summary.json` — generated automatically on first access if absent.
- Per-event directory `<alias>/data/<event_id>/` containing:
  - `<event_id>-mc.json` — Monte Carlo truth
  - `<event_id>-op.json` — optical data (per-flash `op_t`/`op_pes`/`op_cluster_ids`/`apa`…; flashes are emitted in ascending `op_t` so the viewer's flash next/prev steps low→high in time; optional `op_flash_group` ties TPC0/TPC1 flashes within a ±80 ns coincidence — when present the viewer shows a whole group together, else one flash at a time; optional `op_beam` 0/1 array labels the in-beam flash — when present the `/` key steps through the labelled flash(es) instead of applying the experiment's `beamTimeMin/Max` op_t window, shows it even if unmatched, and the status line tags it `[BEAM]`; an all-zero array means the event was labelled and has no in-beam flash); optional `op_cluster_anodes`, one list per row parallel to `op_cluster_ids`, names each matched cluster's anode — PDVD's side panel (detector frame) takes a cluster's drift volume from it instead of guessing it from the uncorrected x, which cannot separate the two volumes within v·t of the cathode
  - `<event_id>-rec_charge_blob.json` — blob reconstruction
  - `<event_id>-rec_simple.json` — simple reconstruction
  - `<event_id>-rec_charge_cell.json` — cell reconstruction
  - `<event_id>-truth.json` — truth info
  - Additional files for dead-area: `<event_id>-channel-deadarea*.json`

### Uploaded (temporary) sets

Uploaded `.zip` files are extracted to `MEDIA_ROOT/<uuid>/data/` (locally `BASE_DIR/tmp/<uuid>/data/`). These are not persisted to the DB; a temporary `EventSet` object with `pk=None` is created in memory.

### Wire geometry

- Active geometry: `MEDIA_ROOT/WireGeometry/<exp>.json`
- Archived geometries: `MEDIA_ROOT/WireGeometry/archive/<exp>-<tag>.json.bz2`

Supported detector names (`exp`): `protodune`, `protodunehd`, `protodunevd`, `uboone` / `microboone`, `icarus`, `sbnd`.

## Configuration

`bee/settings.py` branches on `socket.gethostname()` at startup (`settings.py:18–36`):

| Condition | Site flag | `DEBUG` | `ALLOWED_HOSTS` | `DATA_DIR` |
|---|---|---|---|---|
| hostname starts with `lycastus` | `SITE_BNL` | `False` | `phy.bnl.gov`, `lycastus.phy.bnl.gov` | `../../public_html/examples` |
| hostname starts with `twister` | `SITE_TWISTER` | `False` | `phy.bnl.gov`, `twister.phy.bnl.gov` | `../../public_html/examples` |
| anything else | `SITE_LOCAL` | `True` | `[]` (empty — dev only) | `../wire-cell` |

**`bee/bee.conf`** is required at startup — the app crashes on import if this file is absent. It is an INI file at `BASE_DIR/bee/bee.conf` (gitignored):

```ini
[common]
SECRET_KEY = <secret>
MEDIA_ROOT = /path/to/media   # only needed on non-local (production) hosts
```

An optional `UPLOAD_LOG = /path/to/uploads.log` in the same section makes Bee3 write one line for every upload (id, sender's address, size, accepted or rejected with the reason) and for every read it refuses because the path leads outside the data folders. The web server's user must be able to write the file.

An optional `UPLOAD_FROM = 127.0.0.0/8, 130.199.0.0/16` in the same section limits uploading to those networks. An upload is refused, before its body is read, unless the sender's address and every address in `X-Forwarded-For` are inside one of them. The gallery page leaves the upload box out for a visitor who would be refused. Without the option anyone may upload.

The wire-geometry files are not uploaded: they are copied by hand into the folder that an optional `WIRES_ROOT = /path/to/wire-geometry` in the same section names (`<detector>.json` for the default of each detector, and any number of `*.json.bz2` in `archive/`). The web server's user should be able to read that folder but not write it. Without the option it is `WireGeometry` inside `MEDIA_ROOT`.

**Static files**: `STATIC_ROOT = BASE_DIR/'../bee3-static'` (sibling directory of the repo). `STATIC_URL` is `static/` locally and site-specific paths on BNL hosts. `collectstatic` is required for production.

**`CSRF_TRUSTED_ORIGINS`** is hardcoded to `['https://www.phy.bnl.gov']` — must be extended for any other production domain.

## 3D Viewer Controls

The 3D event display is served at `/set/<set_id>/event/<event_id>/` and built from the Parcel-bundled ES-module source under `events/static/js/bee/`.

### Keyboard shortcuts

| Key | Action |
|---|---|
| `x` | Look down the drift axis (Y-Z front view) |
| `y` | Look down the vertical axis (X-Z top view) |
| `z` | Look down the beam axis (X-Y side view) |
| `u` | W-plane projection along U wires (time × U-channel) |
| `v` | W-plane projection along V wires (time × V-channel) |
| `w` | W-plane projection along W wires (time × W-channel) |
| `r` | Reset camera |

### dat.GUI panel

The panel (top-right) is divided into folders:

| Folder | Notable controls |
|---|---|
| **General** | Event number, light/dark theme, charge display, cluster colours, overlay mode |
| **Helper** | Show Axes, Show TPC outlines, Show Beam, Show Ph. Det., **Reverse Drift Axis** (see below) |
| **Monte Carlo** | Show/hide MC truth particles (present only when MC data is available) |
| **Optical Flash** | Show/hide flash-matched clusters and PMT predictions |
| **3-D Imaging** | Toggle visibility and colour of each reco layer (SST) |
| **Box of Interest** | Crop the display to an XYZ bounding box |
| **Time Slice** | Semi-transparent slice plane along the drift axis |
| **Camera** | Ortho/perspective, multi-view, 2D-view dropdown, **Origin X/Y/Z** (rotation pivot), fullscreen |

### Multi-view insets (Camera folder)

**Camera → multi-view** overlays three small orthographic insets on the main view,
drawn each frame by the `scene.js` render loop with `setViewport`/`setScissor`:

- **front** — bottom-left corner.
- **side** and **top** — stacked vertically in the **top-right** corner, each
  `0.25·W × 0.25·H`, positioned left of the (~270 px) dat.GUI panel so the controls
  never cover them.

Positions are recomputed from the live canvas size each frame, so they track window
resizing. (WebGL viewport coordinates have their origin at the bottom-left, which is
why the inset `bottom` values are measured up from the bottom of the canvas.)

### Origin X/Y/Z controls (Camera folder)

**Camera → Origin X (cm) / Origin Y (cm) / Origin Z (cm)** set the rotation/orbit pivot of the 3D display.  Coordinates are in **detector global cm** (the LArSoft/reco frame), matching the `(x, y, z)` readout shown in the status bar when you single-click a hit.

Behaviour:
- On page load the pivot is initialised to the TPC bounding-box centre and a small semi-transparent sphere is drawn there.
- **Double-clicking** a reconstructed hit moves the pivot to that hit's global coordinates and updates the three GUI inputs automatically.
- **Editing** any of the three inputs directly moves the pivot (and the marker sphere) to the typed coordinates — the new origin does not have to correspond to any data point.
- **Reset Camera** returns the pivot to the TPC centre and resets the inputs.

Typical workflow:
1. Rotate the scene to find a feature of interest.
2. Double-click the feature — the orbit centre snaps to it, making fine-grained rotation around that point easy.
3. Alternatively, type known detector coordinates directly (e.g. from a reco file) into Origin X/Y/Z.

### Reverse Drift Axis toggle (Helper folder)

Multi-drift detectors (SBND, PDHD, PDVD) have TPCs/anodes that drift in opposite
directions.  **Helper → Reverse Drift Axis** flips the drift (X) axis of the entire
scene (`scene.scale.x = -1`) so the reversed-drift TPC's projections show drift
(time) running the correct way.  The U/V/W projection rotation is `-rot` for a
reversed TPC (the wire planes are the mirror of the nominal TPC's), so the wires
collapse correctly.

#### Projection ↔ signal-processing consistency

The SP reference image plots **horizontal = channel number**.  The channel→wire
mapping in the WCT wire-geometry files (`wire-cell-data/*.json.bz2`) does **not**
run uniformly along global +Z — its direction depends on detector / plane /
readout-face.  Bee, by contrast, projects the horizontal axis along the wire-plane
**pitch** (monotonic in +Z).  Wherever the SP channel direction disagrees with
Bee's +Z, the two images are **horizontal mirrors**.

Channel-vs-Z direction on each readout face (derived from the wire files):

| Detector | readout face | U | V | W |
|---|---|---|---|---|
| SBND (`sbnd-wires-geometry-v0206`) | both TPCs | +Z | +Z | +Z |
| PDHD (`protodunehd-wires-larsoft-v1`) | nominal | +Z | **−Z** | +Z |
| PDHD | reverse | **−Z** | +Z | +Z |
| PDVD (`protodunevd-wires-larsoft-v3`) | nominal (anodes 0–3) | −Z | +Z | +Z |
| PDVD | reverse (anodes 4–7) | **+Z** | **−Z** | +Z |

W is +Z on every face, so the W projection is never mirrored.  SBND numbers
channels consistently in +Z, so it needs no correction.  PDHD/PDVD (larsoft files)
number channels in a plane/face-dependent direction and need per-plane correction.

The correction lives in `Experiment.projView(index, reverseDrift)`
(`events/static/js/bee/physics/experiment.js`), which returns the scene rotation
angle and a horizontal-mirror flag.  `scene.js:tpcView()` applies a mirror as an
extra 180° about the drift axis (horizontal-drift detectors) or an opposite-side
camera view (vertical-drift):

- **SBND / default** — `viewAngle[index]`, no mirror.
- **PDHD** — mirror **V** in nominal drift, **U** in reverse drift (`projMirror`).
- **PDVD** — reverse anodes (4–7) have their U/V wire tilts *swapped* vs nominal
  (U +60↔−60, V −60↔+60), so a reverse anode is geometrically a nominal anode with
  U and V exchanged.  `projView` renders the reverse view as the nominal view with
  **U↔V swapped**; the drift/vertical flip is handled by the toggle's `scale.x`.

Typical workflow:
1. Load an event with data from multiple TPCs/anodes.
2. Press `w` — note which TPC's W projection matches the SP W image and which looks mirrored.
3. Toggle **Reverse Drift Axis** and press `w` again — the mirrored TPC should now match.
4. Press `u` and `v` to verify those planes also match the SP U/V images.
5. Toggle off to return to the original orientation.

## What Is Not in the Repo

The following deployment artifacts are gitignored and live only on the BNL production machines:

- `bee/bee.conf` — `*.conf` is gitignored
- `fabfile.py` — explicitly gitignored; `fabric`/`paramiko`/`invoke` in `requirements.txt` are unused in committed code
- `db.sqlite3` — gitignored
- `tmp/` — upload staging directory
- nginx / Apache / gunicorn / systemd configs
- Event data under `DATA_DIR`
