# India GNSS TEC Analysis and Exploratory Ionospheric Anomaly Mapping

**Personal Python research project by Rakesh Ghosh**  
**Status:** Experimental research prototype; not an operational earthquake prediction system.

This repository explores ionospheric **Total Electron Content (TEC)** over India using publicly accessible Global Navigation Satellite System (GNSS) observations. It discovers Indian International GNSS Service (IGS) stations, downloads compressed RINEX observation files from the German Federal Agency for Cartography and Geodesy (BKG), estimates satellite-wise slant TEC (STEC), applies preliminary carrier-phase leveling and cycle-slip screening, and produces geographic visualizations. A separate NASA CDDIS/IONEX workflow supports global-grid TEC mapping.

> \*\*Scientific warning:\*\* Current station-derived STEC estimates are \*\*not calibrated VTEC\*\*. Receiver/satellite differential code biases (DCBs), elevation-dependent geometry, and ionospheric pierce-point positions are not fully corrected. The historical Z-scores are \*\*exploratory\*\*, not established ionospheric disturbances or evidence of impending earthquakes.

## Contents

1. [Project goals and scope](#project-goals-and-scope)
2. [Repository structure](#repository-structure)
3. [Data sources and attribution](#data-sources-and-attribution)
4. [System requirements and installation](#system-requirements-and-installation)
5. [Quick start](#quick-start)
6. [Workflows and modules](#workflows-and-modules)
7. [Data formats and station selection](#data-formats-and-station-selection)
8. [Scientific calculations](#scientific-calculations)
9. [Historical deviation methodology](#historical-deviation-methodology)
10. [Geographic interpolation and maps](#geographic-interpolation-and-maps)
11. [Performance and progress](#performance-and-progress)
12. [Outputs and data retention](#outputs-and-data-retention)
13. [Troubleshooting](#troubleshooting)
14. [Reproducibility and validation](#reproducibility-and-validation)
15. [Limitations and research roadmap](#limitations-and-research-roadmap)
16. [Licensing and acknowledgments](#licensing-and-acknowledgments)

## Project goals and scope

* Access **free GNSS observations** rather than requiring a paid Survey of India CORS subscription.
* Discover Indian IGS stations and distinguish **recent reporting** from **historical RINEX availability**.
* Estimate **GPS L1/L2 satellite-wise STEC**, including tracking-arc segmentation and preliminary slip detection.
* Visualize spatially interpolated STEC and a separate historical deviation surface, with explicit coverage limitations.
* Plot Indian state boundaries and known CORS/IGS station locations, highlighting only stations with successfully processed observations.
* Keep paths portable across Windows, Linux, and macOS, with dates supplied at runtime.
* Use temporary files for downloaded/decompressed observations in the combined mapping workflow.

**Out of scope:** reliable earthquake prediction, calibrated ionospheric tomography, dense nationwide GNSS coverage, and proof of a causal relationship between TEC changes and earthquakes.

## Repository structure

```text
India-GNSS-TEC-Analysis/
├── README.md
├── LICENSE                       # Optional, e.g. MIT for original code
├── requirements.txt
├── .gitignore
├── config.py
├── main.py
├── downloader.py
├── parser.py
├── tec\_map.py
├── india\_tec\_downloader.py
├── tec\_anomaly.py
├── cors\_extractor.py
├── boundaries/
│   └── india\_states.geojson      # Include only with redistribution rights
├── CORS Stations/
│   └── <approved station metadata JSON files>
├── maps/                         # Generated locally; usually ignored by Git
├── data/                         # Optional IONEX intermediates; ignored
└── logs/                         # Local logs; ignored
```

Folder names matter: the scripts expect **`boundaries/india\_states.geojson`** and **`CORS Stations/`** (including the space and capitalization). The main scripts use `Path(\_\_file\_\_).resolve().parent`, so **no absolute `C:\\Users\\...` path should be committed**. The exact set of files in your checkout may vary; modules listed here reflect the project's two workflows.

### Main files

|File|Role|Notes|
|-|-|-|
|`config.py`|Paths, NASA provider settings|Keep `BASE\_DIR`, `DATA\_DIR`, `LOG\_DIR`, `TEC\_PROVIDER` names stable for imports.|
|`india\_tec\_downloader.py`|IGS station discovery, BKG RINEX acquisition, satellite-wise STEC|Can run alone; standalone mode may write station JSON and a station-location PNG.|
|`tec\_anomaly.py`|Combined STEC + historical-deviation PNG|Imports the BKG downloader's functions; reads existing CORS JSON.|
|`cors\_extractor.py`|Collects publicly displayed CORS station metadata|Uses Playwright; subject to source-site terms and availability.|
|`downloader.py`|NASA CDDIS IONEX download/decompression|Separate from BKG RINEX workflow.|
|`parser.py`|Parses IONEX grids to tabular records|Used by `main.py` and/or `tec\_map.py`.|
|`tec\_map.py`|India-focused IONEX-based VTEC mapping|Separate workflow, not identical to station STEC.|
|`main.py`|Original IONEX parse/export entry point|May generate CSV depending on version; not required for combined PNG.|

## Data sources and attribution

|Provider|What is used|Official link|Access notes|
|-|-|-|-|
|**IGS Network**|Station ID, coordinates, receiver, constellations, last RINEX date|[IGS Network](https://network.igs.org/) and [public API](https://network.igs.org/api/public/stations/)|Public metadata; endpoint is paginated.|
|**BKG GNSS Data Center**|Daily RINEX GNSS observations|[BKG home](https://igs.bkg.bund.de/) and [IGS archive](https://igs.bkg.bund.de/root_ftp/IGS/obs/)|HTTPS directory `IGS/obs/<year>/<day-of-year>/`; station/day availability varies.|
|**NASA CDDIS / IGS**|Global ionospheric TEC grids in IONEX|[NASA Earthdata IGS VTEC](https://www.earthdata.nasa.gov/data/catalog/cddis-gnss-igs-ion-vtec-fnl-1)|Some archive endpoints require a free NASA Earthdata login.|
|**Survey of India CORS station map**|Station **locations/metadata**, not necessarily observation files|Source URL in `cors\_extractor.py`|Check permitted access, attribution and redistribution before including extracted metadata.|
|**India state-boundary GeoJSON**|State polygons, external outline and geographic mask|**Record the exact origin, author, licence and version of your chosen file here.**|The local file declares **EPSG:7755**; do not claim ownership or redistribution permission without checking.|

IGS describes a worldwide freely distributed network of GNSS observations. BKG documents its daily observation archive and RINEX holdings. NASA's IGS final VTEC product is a **global gridded model**, not the same measurement as station-level slant TEC. [IGS data](https://igs.org/data/) · [BKG data centre description](https://files.igs.org/pub/center/data/bkg.dcn) · [BKG holdings](https://igs.bkg.bund.de/holdings).

### Example BKG archive and file

For **19 November 2026**, the day of year is **323**:

```text
https://igs.bkg.bund.de/root\_ftp/IGS/obs/2026/323/
BHPL00IND\_R\_20263230000\_01D\_30S\_MO.crx.gz
```

Filename fields:

* `BHPL00IND`: station identifier (Bhopal).
* `R`: receiver-originated observation stream.
* `20263230000`: start year/day/time in the long RINEX convention.
* `01D`: one-day file; `30S`: 30-second sampling.
* `MO`: mixed-constellation **observation** file; `.crx.gz`: gzip-compressed Compact/Hatanaka RINEX.
* Files ending in `MN.rnx.gz` are **navigation** files and must not be substituted for observation files.

Refer to the [IGS RINEX 3.05 specification](https://files.igs.org/pub/data/format/rinex305.pdf) for full definitions.

### Observed example, not a coverage guarantee

During development, the 19 November 2026 BKG archive exposed observation files for eight Indian stations: **BHPL00IND, DRDN00IND, GDKG00IND, IISC00IND, JDPR00IND, LCK400IND, PBR400IND and SHLG00IND**. The IGS metadata inventory also listed **HYDE00IND** and **IITK00IND** as recently reporting, but their observation files were not found in that tested BKG directory. This example must not be interpreted as a permanent or exhaustive station list.

## System requirements and installation

* Python **3.11+** recommended; the project has also been exercised in a Windows Python 3.13 environment, but compatibility depends on installed package wheels.
* Network access to `network.igs.org` and `igs.bkg.bund.de`.
* Sufficient disk space and RAM to decompress daily RINEX observations; files may be several MB compressed and much larger expanded.
* Optional: Git, VS Code, PowerShell (Windows).

### 1\. Clone and enter the repository

```powershell
git clone https://github.com/YOUR\_USERNAME/India-GNSS-TEC-Analysis.git
cd India-GNSS-TEC-Analysis
```

Replace `YOUR\_USERNAME` with the actual account name. If you downloaded a ZIP, extract it and open PowerShell in the extracted folder instead.

### 2\. Create a virtual environment (Windows PowerShell)

```powershell
python -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
python -m pip install --upgrade pip
```

If your organization restricts PowerShell script execution, use `.venv\\Scripts\\python.exe` directly rather than changing system policy.

### 3\. Install dependencies

```powershell
python -m pip install -r requirements.txt
```

A practical `requirements.txt` for **all** workflows is:

```text
numpy
pandas
matplotlib
scipy
pyproj
shapely
cartopy
requests
georinex
hatanaka
tqdm
playwright
```

* `numpy`, `georinex`, `hatanaka`: GNSS observation arrays and Compact RINEX handling.
* `matplotlib`, `scipy`, `pyproj`, `tqdm`: combined mapping, interpolation, CRS transformation and progress.
* `pandas`, `requests`, `cartopy`, `shapely`: original IONEX/Cartopy workflow.
* `playwright`: only needed for `cors\_extractor.py`.

For browser-based CORS extraction, also run:

```powershell
python -m playwright install chromium
```

**Dependency caution:** Installing Cartopy can require compatible binary packages. If you only use the BKG combined map, you can start with:

```powershell
python -m pip install numpy matplotlib scipy pyproj georinex hatanaka tqdm
```

### 4\. Check paths and syntax

```powershell
python -m py\_compile config.py india\_tec\_downloader.py tec\_anomaly.py
python -c "from pathlib import Path; print('Boundary present:', Path('boundaries/india\_states.geojson').exists())"
```

`config.py` should use a portable root:

```python
from pathlib import Path
BASE\_DIR = Path(\_\_file\_\_).resolve().parent
DATA\_DIR = BASE\_DIR / 'data'
LOG\_DIR = BASE\_DIR / 'logs'
MAP\_DIR = BASE\_DIR / 'maps'
```

Keep the existing `TEC\_PROVIDER` dictionary expected by `downloader.py`; do not rename its keys.

## Quick start

### A. Check Indian IGS stations only

```powershell
python india\_tec\_downloader.py --date 2026-11-19 --stations-only
```

This runs the standalone downloader's metadata workflow. It may save `CORS Stations/IGS\_India\_Stations.json` and `maps/IGS\_India\_Stations.png`.

### B. Process one day's satellite-wise STEC

```powershell
python india\_tec\_downloader.py --date 2026-11-19 --max-stations 10
```

This standalone workflow attempts all selected Indian GPS-capable stations. If successful, it saves a JSON summary under `CORS Stations/`. **It is not the one-PNG-only workflow.**

### C. Generate the combined map (recommended)

```powershell
python tec\_anomaly.py
```

Enter the requested observation date when prompted. Alternatively:

```powershell
python tec\_anomaly.py --date 2026-11-19 --workers 3
```

Default combined-map settings in the current faster implementation:

|Argument|Default|Meaning|
|-|-:|-|
|`--date`|Prompt|Target observation date; no hardcoded date.|
|`--max-stations`|10|Maximum Indian IGS stations attempted per day.|
|`--baseline-days`|7|Number of preceding days to attempt for historical comparison.|
|`--min-baseline-days`|3|Minimum historical matches required per satellite/time bin.|
|`--workers`|3|Concurrent station-processing threads; allowed range 1–4.|
|`--radius-km`|450|Maximum distance from nearest observed station for interpolated coverage.|

For a longer baseline:

```powershell
python tec\_anomaly.py --date 2026-11-19 --baseline-days 15 --min-baseline-days 5 --workers 3
```

For a faster smoke test (anomaly map may be blank because of sparse matches):

```powershell
python tec\_anomaly.py --date 2026-11-19 --max-stations 3 --baseline-days 3 --min-baseline-days 2 --workers 2
```

**Expected combined output:** `maps/India\_TEC\_Combined\_YYYY-MM-DD.png`. The combined workflow writes no permanent intermediate data files itself; temporary RINEX files are cleaned by the downloader. It does **not** delete pre-existing files or maps.

## Workflows and modules

### Workflow A: BKG satellite-wise STEC

1. **IGS metadata:** Request paginated station API records. Check next-page links or page-number metadata and reject repeated pages.
2. **Indian stations:** Select records with geographic coordinates in the configured India bounding box and Indian country/station identifiers. This bounding box is only an initial filter; it is not an exact national-border test.
3. **Activity:** Classify by latest RINEX date (`ACTIVE`, `RECENT`, `STALE`, `UNKNOWN`). A recently reporting station may still lack files for a historical date.
4. **BKG listing:** Read `IGS/obs/YYYY/DDD/` once per day; find station-specific `\_MO.crx.gz` files.
5. **Temporary extraction:** Download, gzip/Hatanaka decompress, and load GPS observations using `georinex`.
6. **Quality control:** Require matching L1/L2 pseudorange and carrier-phase observables, valid samples, and sufficiently long continuous tracking arcs.
7. **STEC:** Calculate code and phase geometry-free combinations; level phase arcs to code using robust median offsets.
8. **Result:** Summarize satellites, tracking arcs, possible cycle slips and station-level medians. Values are **uncalibrated STEC**.

### Workflow B: Combined STEC and historical deviation

1. Read India GeoJSON, transform its **declared EPSG:7755** coordinates into **EPSG:4326** longitude/latitude.
2. Read CORS coordinates from existing JSON files; remove coordinate duplicates.
3. Discover IGS stations once.
4. For the selected date and each preceding baseline date, download/process available stations. The faster implementation uses a `ThreadPoolExecutor` for independent stations and a `tqdm` day-level progress bar.
5. Build historical comparisons from matched **station + GPS satellite + UTC-hour** arc summaries.
6. Calculate exploratory robust deviation scores for bins with sufficient historical coverage.
7. Interpolate target-day station STEC and eligible deviation scores separately using bounded inverse-distance weighting (IDW).
8. Mask to Indian polygons, draw state boundaries, plot all known CORS markers and highlight stations with successful target-day data.
9. Save **one side-by-side PNG** with a shared station legend and **separate colorbars**.

### Workflow C: NASA IONEX mapping (separate)

`downloader.py` obtains global IONEX files, `parser.py` extracts TEC grid values and timestamps, and `tec\_map.py` can create an India-focused map. This workflow uses a **gridded VTEC product** and must not be mixed numerically with the uncalibrated BKG station STEC without suitable calibration and geometry handling. `main.py` may create CSV files in the original workflow; use the combined workflow if your goal is only a PNG.

## Data formats and station selection

**RINEX** stands for Receiver Independent Exchange Format. Common RINEX 3 observation fields:

|Field example|Meaning|Units|
|-|-|-|
|`C1C`|L1 pseudorange/code observable|metres|
|`C2W`|L2 pseudorange/code observable|metres|
|`L1C`|L1 carrier-phase observable|cycles|
|`L2W`|L2 carrier-phase observable|cycles|
|`G01`, `G12`|GPS satellite identifiers|n/a|

The processor tries a supported matching quartet, such as `C1C/C2W/L1C/L2W`. Availability depends on station equipment and RINEX headers. GPS L1/L2 frequencies are **1575.42 MHz** and **1227.60 MHz**. The code does **not** currently derive STEC from every possible multi-GNSS signal combination.

**Data-quality fields:** `valid\_samples`, `satellites\_processed`, `usable\_arcs`, `cycle\_slips\_detected`, `median\_raw\_code\_stec\_tecu`, `median\_smoothed\_stec\_tecu`. “Detected slips” means **algorithm-flagged candidates**, not independently confirmed cycle slips.

## Scientific calculations

### 1\. TEC definition and units

TEC is the line integral of electron density along a signal path:

\[
\\mathrm{TEC}=\\int\_{\\mathrm{path}}N\_e(s),ds,
\\qquad 1\\ \\mathrm{TECU}=10^{16}\\ \\mathrm{electrons/m^2}.
]

**STEC** is measured along the slanted satellite-to-receiver ray. **VTEC** refers to a vertical column. They are not interchangeable.

### 2\. Dual-frequency code-based STEC

The first-order ionospheric group delay in metres is approximately:

\[
I\_f=\\frac{40.3,\\mathrm{STEC}}{f^2}.
]

For two pseudoranges in metres, (P\_1) and (P\_2):

\[
\\boxed{\\mathrm{STEC}\_{\\rm code}(\\mathrm{TECU})=
\\frac{f\_1^2 f\_2^2}{40.3(f\_1^2-f\_2^2),10^{16}}(P\_2-P\_1)}
]

with (f\_1=1.57542\\times10^9,\\mathrm{Hz}) and (f\_2=1.22760\\times10^9,\\mathrm{Hz}).

**Caveat:** The difference also contains receiver/satellite code biases, noise and multipath. A large code-derived STEC is not necessarily a large physical electron column.

### 3\. Carrier-phase geometry-free STEC

RINEX phase observables (L\_1,L\_2) are in cycles. Convert to metres using wavelengths (\\lambda\_i=c/f\_i):

\[
\\boxed{\\mathrm{STEC}\_{\\rm phase}(\\mathrm{TECU})=
\\frac{f\_1^2f\_2^2}{40.3(f\_1^2-f\_2^2),10^{16}}
(\\lambda\_1L\_1-\\lambda\_2L\_2)}
]

The carrier-phase ionospheric contribution has the opposite sign to code group delay; this combination includes unknown phase ambiguities and hardware terms. Phase STEC cannot be treated as absolute without leveling/calibration.

### 4\. Arc segmentation and preliminary cycle-slip screening

For each GPS satellite, observations are divided into continuous tracking arcs. The current prototype uses approximately:

* **120 s:** maximum allowed gap between accepted observations.
* **5 TECU:** threshold for an abrupt change in the difference between phase and code STEC increments.
* **15 TECU:** additional large phase-jump threshold.
* **10 samples:** minimum accepted arc length.
* **500 TECU absolute code threshold:** coarse outlier rejection, **not** a validated physical TEC bound.

At adjacent epochs (t,t-1), a candidate discontinuity is flagged when:

\[
\\left|\\Delta\\mathrm{STEC}*{\\rm phase}-
\\Delta\\mathrm{STEC}*{\\rm code}\\right|>5\\ \\mathrm{TECU}
]

or the separate phase jump exceeds the configured threshold. The thresholds are **heuristics**: code noise can create false positives, and smaller slips may go undetected. This implementation does not constitute a validated GNSS cycle-slip detector; geometry-free and Melbourne–Wübbena methods, lock-loss indicators, and signal-dependent thresholds are future improvements.

### 5\. Phase-to-code leveling (“smoothing”)

For each retained arc (a), the code-minus-phase offset is estimated robustly:

\[
b\_a=\\operatorname{median}*{t\\in a}
\\left(\\mathrm{STEC}*{\\rm code}(t)-\\mathrm{STEC}\_{\\rm phase}(t)\\right).
]

Then:

\[
\\boxed{\\mathrm{STEC}*{\\rm leveled}(t)=
\\mathrm{STEC}*{\\rm phase}(t)+b\_a.}
]

This preserves phase variations while aligning the arc to the noisy code scale. It is **median phase-to-code leveling**, not a Hatch filter, and **does not remove DCBs**. Arc and satellite medians are summarized for mapping; these summaries discard within-day temporal structure.

### 6\. Why bias correction and geometry matter

For scientifically defensible absolute VTEC, further processing should include:

* Satellite and receiver **differential code biases (DCBs)**, consistent with the actual signal pair.
* Precise or broadcast satellite orbits and receiver positions.
* Satellite azimuth/elevation and an elevation cutoff, commonly considered around 15–30° depending on the study.
* Ionospheric pierce-point coordinates and a documented mapping function (for example a thin shell near 350–450 km, with sensitivity testing).
* Multipath and receiver quality screening, geomagnetic and solar activity context.

None of these corrections should be claimed as completed by the current combined mapping script.

## Historical deviation methodology

The current exploratory algorithm compares a target-day arc summary with preceding days for the same **station, GPS satellite identifier and UTC-hour bin**. Each historical day contributes at most one median value for that bin. It is not a full local-time/elevation-matched physical model.

For a target value (x) and historical values (h\_1,\\ldots,h\_n):

\[
m=\\operatorname{median}(h\_i),\\qquad
\\mathrm{MAD}=\\operatorname{median}(|h\_i-m|).
]

\[
\\boxed{Z=\\frac{x-m}{\\max(1.4826,\\mathrm{MAD},\\ 2.0\\ \\mathrm{TECU})}.}
]

The **2.0 TECU floor** prevents unstable huge scores when MAD is near zero. The current default baseline is **7 preceding days**, requiring **3 matching days** per satellite/hour bin; at least **3 valid bins** are required to assign a station deviation. A station's displayed deviation is the median of its eligible bin scores.

**Interpretation:** These are *relative historical deviations in uncalibrated STEC*. Satellite geometry, elevation, time-of-day selection, changes in receiver hardware, and geomagnetic storms can affect them. They are **not validated physical anomalies** and should never be interpreted alone as earthquake precursors. A blank anomaly panel means the baseline did not meet the matching criteria; it is not evidence of no anomaly.

## Geographic interpolation and maps

### India boundary CRS

The local `india\_states.geojson` used during development contains **36 features**, mostly **MultiPolygon** geometries, with a declared CRS:

```text
urn:ogc:def:crs:EPSG::7755
```

Coordinates are projected in metres (example values near `5546318, 2227560`), not longitude/latitude. `tec\_anomaly.py` uses `pyproj.Transformer.from\_crs(source\_crs, 'EPSG:4326', always\_xy=True)` to transform every polygon ring before drawing or masking. The source GeoJSON is **not modified**. An empty mask is treated as an error instead of producing a misleading blank map.

### IDW interpolation

For geographic grid point (p), nearby station values (v\_i) are combined:

\[
\\boxed{\\hat v(p)=\\frac{\\sum\_i w\_i(p)v\_i}{\\sum\_i w\_i(p)},
\\qquad w\_i(p)=\\frac{1}{\\max(d\_i(p),1\\ \\mathrm{km})^2}.}
]

The script uses up to **5 nearest stations**, approximate great-circle distances computed through 3D Earth-centred unit vectors and a `scipy.spatial.cKDTree`, and a default **450 km** maximum distance to the nearest station. The output grid is approximately **0.15°** in longitude/latitude. Cells outside India or beyond the support radius remain transparent.

**Do not interpret 0.15° grid spacing as observation resolution.** With only about eight successful IGS stations on the demonstrated date, the surface is a smooth visualization of sparse station summaries, not a measured high-resolution nationwide ionosphere. CORS locations without accessible observation files are **markers only** and do not enter the interpolation.

### Combined map layout

|Left panel|Right panel|
|-|-|
|IDW-interpolated **uncalibrated phase-leveled STEC**|IDW-interpolated **exploratory robust historical deviation**|
|`turbo` color palette; **TECU** colorbar|Diverging `RdBu\_r` palette; nominal **−3 to +3 Z-score** colorbar|
|Stations with target-day data|Stations with sufficient historical matches for the anomaly surface|

Both panels show state lines, all loaded CORS/IGS location markers in **green**, and target-day IGS stations with successfully processed STEC in **red**. A **shared station legend** appears beneath the panels; each panel has its **own colorbar**. Red markers on the right mean target-day STEC is available, **not** necessarily that a valid anomaly was calculated for that station; use the right-panel station count for that distinction.

## Performance and progress

* `tqdm` shows the number of observation **days** completed and an estimated time remaining.
* `ThreadPoolExecutor` processes independent stations concurrently **within each day**; days are processed sequentially to avoid excessive network load.
* Defaults are **7 baseline days + 1 target day**, **10 stations**, **3 workers**: up to **80 station-day attempts**.
* A 15-day baseline plus target can require up to **160 station-day attempts**.
* Actual time depends on BKG bandwidth, server response, compressed RINEX size, CPU and how many files are present. No fixed completion time is guaranteed.

To stop a running PowerShell program, press **Ctrl+C**. If the process is unresponsive, inspect Python process IDs and stop only the correct process:

```powershell
Get-CimInstance Win32\_Process -Filter "name = 'python.exe'" | Select-Object ProcessId,CommandLine
Stop-Process -Id YOUR\_PID -Force
```

Stopping the process may interrupt the current download; previously existing files remain untouched.

## Outputs and data retention

|Command|Typical outputs|Retention behavior|
|-|-|-|
|`python tec\_anomaly.py ...`|`maps/India\_TEC\_Combined\_YYYY-MM-DD.png`|Intended to write only the final PNG; downloads are temporary.|
|`python india\_tec\_downloader.py --stations-only ...`|`CORS Stations/IGS\_India\_Stations.json`, `maps/IGS\_India\_Stations.png`|Standalone station inventory/map are retained.|
|`python india\_tec\_downloader.py --date ...`|Station inventory, station map, `IGS\_India\_STEC\_YYYY-MM-DD.json`|Standalone STEC summaries retained.|
|`python tec\_map.py`|India IONEX-based map|Follow that script's own cleanup logic; some versions remove prior maps.|
|`python main.py`|IONEX-derived CSV|Separate legacy workflow; may retain CSV.|

**Important:** “Only final PNG” applies to the **combined mapping script's new outputs**, not a command to delete all other files. Keep source code, licensed boundaries and approved station metadata. Review `tec\_map.py` cleanup behavior before running it if you want to preserve existing maps.

Suggested `.gitignore`:

```gitignore
\_\_pycache\_\_/
\*.py\[cod]
.venv/
venv/
.env
.netrc
\_netrc
\*.pem
\*.key
\*.rnx
\*.crx
\*.gz
\*.Z
data/
logs/
maps/
\*.csv
\*.tmp
\*\_backup.py
CORS Stations/IGS\_India\_STEC\_\*.json
.vscode/
.idea/
Thumbs.db
Desktop.ini
```

To publish one demonstration image, copy it to `examples/` after confirming that its source data may be used in that way. Do not commit raw GNSS files or private credentials. Git does not track empty folders; add `.gitkeep` if necessary.

## Troubleshooting

|Symptom|Likely explanation|Action|
|-|-|-|
|`pip` not recognized|Python scripts path not on `PATH`|Use `python -m pip install ...`.|
|`ModuleNotFoundError: tqdm` / `pyproj` / `georinex`|Package absent from current interpreter|Run `python -m pip install -r requirements.txt` with the same Python used to run the script.|
|Madrigal timeout|Separate legacy server unavailable|The current GNSS workflow uses BKG instead of Madrigal.|
|IGS API returns only 20 stations|API response pagination|Use the integrated paginated station retrieval; inspect links/page metadata if API changes.|
|`No Indian IGS stations discovered`|Incomplete pagination, country/coordinate parsing|Check API response, country code and `llh` fields.|
|BKG 404 / connection failure|Wrong `YYYY/DDD` directory, unavailable file, or network issue|Open BKG daily archive in browser; confirm station `\_MO.crx.gz` filename.|
|BKG page accessible but no observations|Station did not submit to that archive/date|Try another date/station; do not fabricate values.|
|No supported GPS code/phase quartet|Missing L1/L2 observable fields|Inspect RINEX header and available `georinex` data variables.|
|Excessive cycle-slip flags|Thresholds too strict or noisy code|Inspect satellite/arc quality and adjust only with documented validation.|
|No India outline or all-NaN map|CRS mismatch / empty geographic mask|Confirm GeoJSON declares EPSG:7755 and transforms to EPSG:4326; test mask > 0.|
|STEC map appears only around stations|Coverage radius and sparse observations|Expected; increasing radius increases unsupported extrapolation.|
|Historical deviation panel blank|Too few matched historical station/satellite/hour bins|Increase baseline days or lower the minimum **for testing only**, and disclose reduced robustness.|
|Very slow execution|Many sequential day downloads and large RINEX files|Use 7-day baseline, 2–3 workers and fewer stations for a smoke test.|
|`401 Unauthorized` from NASA CDDIS|Earthdata authentication needed|Configure authorized Earthdata credentials; never commit `.netrc`/`\_netrc`.|
|`Ctrl+C` not immediately responsive|Active network/CPU operation|Wait briefly, then interrupt again or stop the specific process.|

### Diagnostic commands

```powershell
python -m py\_compile india\_tec\_downloader.py tec\_anomaly.py
python -c "import json; d=json.load(open('boundaries/india\_states.geojson',encoding='utf-8-sig')); print(d.get('crs'))"
Test-NetConnection igs.bkg.bund.de -Port 443
curl.exe -I --max-time 30 https://igs.bkg.bund.de/root\_ftp/IGS/obs/2026/323/
```

The last command uses an **example** date; substitute the appropriate year/day-of-year for your analysis.

## Reproducibility and validation

A publication-quality analysis should record:

* Python version and dependency versions (`python --version`, `python -m pip freeze`).
* UTC target date, baseline date range, station IDs and exact RINEX filenames.
* Station coordinates, receiver/antenna metadata, observation pairs and signal frequencies.
* Counts of valid samples, arcs and possible cycle slips per satellite.
* Code-versus-phase differences, phase-level offsets and rejected samples.
* The exact India GeoJSON source, CRS, licence and transformation.
* IDW power, number of neighbours, grid spacing, radius and masking method.
* Availability of satellite/receiver DCB, orbit and geomagnetic indices.
* Independent comparison with IGS/NASA **VTEC** after consistent slant-to-vertical mapping and bias correction.

**Validation tests to add:** synthetic geometry-free combinations with known TEC; injected phase cycle slips; time-gap segmentation; stable-satellite phase-level offsets; geospatial mask non-emptiness; station coordinates within India; consistency of day-of-year naming; missing historical days; and reproducibility of summary statistics. Synthetic inputs belong in tests only and must not be represented as real observations.

### Development observation (19 November 2026)

An earlier **code-only**, uncalibrated version processed eight stations and reported the following station medians. **These are historical development diagnostics, not calibrated VTEC and not the phase-leveled results of the latest version.**

|Station|Preliminary code STEC (TECU)|Valid code samples|
|-|-:|-:|
|BHPL00IND|71.88|3,953|
|DRDN00IND|64.78|30,892|
|GDKG00IND|30.07|31,392|
|IISC00IND|30.41|22,627|
|JDPR00IND|83.48|28,742|
|LCK400IND|76.46|29,247|
|PBR400IND|100.77|4,089|
|SHLG00IND|78.79|26,035|

These counts differ considerably across stations and should prompt investigation of receiver tracking, missing observations, observable availability and filtering. **Do not compare these station medians as if they were directly overhead VTEC.**

## Limitations and research roadmap

**Current limitations**

1. **No calibrated absolute VTEC:** satellite/receiver DCB and slant-to-vertical mapping are absent.
2. **Sparse coverage:** around eight usable Indian stations on the demonstrated day; CORS location markers are not additional measurements.
3. **Preliminary phase quality control:** slip thresholds and arc-level median leveling are heuristics.
4. **Simplified historical matching:** same station/satellite/UTC hour, but not necessarily the same elevation, pierce point or geomagnetic environment.
5. **IDW is visual interpolation, not physical reconstruction:** it can create smooth patterns without independent evidence between stations.
6. **Availability is variable:** some dates, stations or archives may be missing.
7. **No demonstrated predictive validity:** earthquake precursors cannot be inferred from these maps alone.

**Suggested next steps**

* Add DCB handling for actual GPS code pairs, satellite ephemerides, elevation masks and ionospheric pierce points.
* Compare calibrated VTEC with IGS IONEX at matched locations/times.
* Implement robust cycle-slip detection using geometry-free and Melbourne–Wübbena combinations plus receiver lock indicators.
* Replace station-day scalar mapping with time-resolved, satellite/pierce-point observations.
* Include solar flux, Kp/Dst or equivalent geomagnetic context and quiet-day controls.
* Evaluate any seismic hypothesis with independent earthquakes, negative controls, pre-registered criteria and out-of-sample tests.
* Add unit tests, pinned dependency versions, CI, example images and provenance manifests.

## Licensing and acknowledgments

The author may license **original project code** under the MIT License by adding a `LICENSE` file. **That does not automatically license third-party data**. Verify each data provider's terms before redistributing RINEX files, CORS station metadata or the India GeoJSON. The author retains responsibility for attribution, any required provider contact and scientific interpretation.

**Acknowledgments and primary technical references**

1. International GNSS Service, [Data](https://igs.org/data/) and [Network Resources](https://igs.org/network-resources/).
2. IGS, [Public Station API](https://network.igs.org/api/public/stations/) and [RINEX Version 3.05 specification](https://files.igs.org/pub/data/format/rinex305.pdf).
3. BKG GNSS Data Center, [Home](https://igs.bkg.bund.de/), [Daily archive](https://igs.bkg.bund.de/root_ftp/IGS/obs/), [Holdings](https://igs.bkg.bund.de/holdings), and [IGS data-centre directory description](https://files.igs.org/pub/center/data/bkg.dcn).
4. NASA Earthdata, [IGS Final Ionosphere VTEC Product](https://www.earthdata.nasa.gov/data/catalog/cddis-gnss-igs-ion-vtec-fnl-1), DOI: [10.5067/GNSS/GNSS\_IGSIONOTEC\_001](https://doi.org/10.5067/GNSS/GNSS_IGSIONOTEC_001).
5. Python libraries: [NumPy](https://numpy.org/), [SciPy](https://scipy.org/), [Matplotlib](https://matplotlib.org/), [pyproj](https://pyproj4.github.io/pyproj/), [georinex](https://github.com/geospace-code/georinex), [hatanaka](https://pypi.org/project/hatanaka/), [tqdm](https://tqdm.github.io/).
6. **India boundaries and Survey of India CORS metadata:** add the precise source URL, access date, author and redistribution permission for the files actually included in this repository.

\---

**Research-use disclaimer:** This software is provided as an experimental analytical tool. Outputs require independent validation and must not be used for earthquake early warning, public safety decisions, navigation integrity, or operational forecasting.

