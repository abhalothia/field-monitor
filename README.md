# AGRO CEO / Field Monitor

AGRO CEO is Fortune Rice's private operating system for field execution, supply
capture, chemical-record proof, and early field intervention. The active product
is a calm manager and field experience built around reviewed farms, crop seasons,
people, evidence, and owned follow-up.

Start with the [AGRO CEO documentation](docs/ffl/README.md). For the shipped
manager experience and its current evidence boundaries, read the
[current product surface](docs/ffl/CURRENT-PRODUCT.md) first.

> The original Sentinel-Hub satellite experiment has been retired and removed
> from this repository. It was a legacy prototype and never the Fortune product's
> source of truth.

## Surfaces

AGRO CEO has two deliberately separate surfaces:

- **`ffl`** — the FastAPI operating kernel. It owns the private operating record,
  signed launch and manager sessions, evidence lifecycle, imports, field capture,
  and the LoopMessage/WhatsApp communications control plane. Deployed to Vercel as
  a Python function (`index.py` → `ffl.app:app`).
- **`apps/web`** — the Next.js manager experience. Its primary navigation is
  Today, Field, Farmers, Insights, and Campaigns; Accountable work and Settings
  are supporting routes.

See [the local run guide](docs/ffl/LOCAL-RUN.md) for the kernel and
[the Next.js web README](apps/web/README.md) for the product surface.

## Setup

```bash
cd field-monitor
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt   # runtime + test deps
cp .env.example .env                  # fill in the FFL_* server secrets
```

## Testing

```bash
pytest tests/ffl -q
```

## Communications (LoopMessage / WhatsApp)

Inbound provider webhooks land on the kernel at
`POST /communications/loopmessage/webhook`. The transport is configured entirely
through `FFL_LOOPMESSAGE_*` environment variables — see `.env.example` for the
full list. Auto-reply rules are administered from the web **Settings** surface.
