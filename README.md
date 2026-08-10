# AGRO CEO / Field Monitor

This repository contains AGRO CEO: Fortune Rice's private operating system for
field execution, supply capture, chemical-record proof, and early field
intervention. The active product is a calm manager and field experience built
around reviewed farms, crop seasons, people, evidence, and owned follow-up.

The original satellite experiment remains here as a legacy prototype. It is
not the Fortune product's source of truth and it does not determine a farm
health score or diagnose crop issues.

For the product, data, and manager-experience contract, start with the
[AGRO CEO documentation](docs/ffl/README.md). For the shipped manager
experience and its current evidence boundaries, read the
[current product surface](docs/ffl/CURRENT-PRODUCT.md) first.

## Setup

```bash
cd field-monitor
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Configure legacy satellite credentials

Copy `.env.example` to `.env` and fill in your Sentinel Hub credentials:

```bash
cp .env.example .env
```

The tool supports two endpoints:

- **Sentinel Hub** (default): Register at [sentinel-hub.com](https://www.sentinel-hub.com/)
- **Copernicus Data Space (CDSE)** (free): Register at [dataspace.copernicus.eu](https://dataspace.copernicus.eu/), create OAuth credentials in the dashboard, and set `SENTINEL_HUB_ENDPOINT=cdse` in `.env`

### Initialize the legacy satellite database

```bash
python scripts/setup_db.py
```

This parses the KML file, extracts the field polygon, and registers it in SQLite.

## Usage

### Run AGRO CEO locally

AGRO CEO has two deliberately separate surfaces:

- `apps/web`: the Next.js manager experience. Its primary navigation is
  Today, Field, Farmers, Insights, and Campaigns; Accountable work and
  Settings are supporting routes.
- `ffl`: the FastAPI operating kernel, which owns the private operating record,
  signed launch and manager sessions, evidence lifecycle, imports, and field
  capture.

See [the local run guide](docs/ffl/LOCAL-RUN.md) for the kernel and
[the Next.js web README](apps/web/README.md) for the product surface.

### Fetch legacy satellite data

```bash
# Fetch last 90 days of data
python scripts/fetch_data.py --lookback 90

# Verbose output
python scripts/fetch_data.py --lookback 180 -v
```

### Launch the legacy dashboard

```bash
streamlit run dashboard/app.py
```

The dashboard opens at `http://localhost:8501` with five pages:

- **Overview** -- Map with field overlay, health score gauge, latest index values, recent alerts
- **Time series** -- Interactive charts for each vegetation index with threshold lines and anomaly markers
- **Imagery** -- Satellite images (true color, false color, NDVI map, NDWI map) with date comparison
- **Alerts** -- Filterable anomaly alert table with acknowledge and CSV export
- **Observations** -- Log ground-truth pest/disease observations to calibrate the risk model

You can also click "Fetch latest data" in the sidebar to pull new satellite data directly from the dashboard.

## Architecture

```
KML file --> parse polygon --> GeoJSON
                                  |
                OAuth2 token  <---+--> Sentinel Hub Statistical API (6 indices)
                                  +--> Sentinel Hub Process API (satellite images)
                                  v
                         anomaly detection + risk scoring
                                  |
                               SQLite
                                  |
                         Streamlit dashboard
```

### Vegetation indices monitored

| Index | What it detects |
|-------|----------------|
| NDVI  | General vegetation health and chlorophyll density |
| NDRE  | Nitrogen/chlorophyll stress, early disease indicator |
| NDWI  | Canopy water content and drought stress |
| EVI   | Canopy structure (corrected for atmosphere/soil) |
| SAVI  | Vegetation health with soil brightness correction |
| NDMI  | Leaf moisture content and irrigation effectiveness |

### Anomaly detection

Three complementary methods run on each index time series:

1. **Rolling baseline deviation** -- z-score against last 6 readings; flags at 2-sigma drops
2. **Absolute threshold breach** -- per-index stress/severe thresholds from agronomic literature
3. **Trend decline** -- linear regression over last 10 readings; flags if projected to cross stress threshold within 14 days

### Legacy satellite risk scoring

Four categories (pest, disease, water stress, nutrient stress), each a weighted combination of index stress scores. Overall risk = max of the four categories. Ground-truth observations boost the relevant category.

## Testing

```bash
pytest tests/ -v
```

## Field details

- **Name**: Untitled polygon
- **Location**: 28.09N, 77.81E (near Delhi/NCR)
- **Area**: 0.38 hectares (~38 pixels at Sentinel-2's 10m resolution)
