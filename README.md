# MSP Deals ✈️

A personal deal finder for cheap trips **leaving from Minnesota**: **MSP**, **RST** (Rochester) and **DLH** (Duluth). Connections anywhere are fine, but every trip starts in Minnesota.
Every 2 days (6:17am Central), GitHub Actions does the following. Run the workflow by hand for an extra update:

1. Sweeps cached fares from all three airports, 9 months out, round trip and one way, using the **Travelpayouts / Aviasales Data API**.
2. Reads deal-site **RSS** feeds: The Flight Deal and Thrifty Traveler, keeping only deals that depart MSP, RST or DLH. Secret Flying blocks scripts, so it's skipped automatically.
3. Scores each fare against the route's **typical price**, using its own price history in `data/history.json`. 30%+ below typical = deal; 60%+ = possible mistake fare. Also computes **$ per 1,000 miles**.
4. Re-checks the best few with **live Google Flights prices via SerpApi**. A hard budget guard caps this at 10 flight checks + 4 hotel searches per run and 230 a month, and it also checks SerpApi's own counter.
5. Adds **Unsplash** destination photos, with credit.
6. Opens a **GitHub Issue** for standout deals, which GitHub emails to you.
7. Commits the data back and publishes `site/` to **GitHub Pages**.

No server, no paid services.

## Run locally

```bash
cp .env.example .env        # then paste your three keys into .env (gitignored)
python3 -m dealfinder.run --fetch-only --verify-max 0   # phase 1: fetch & print
python3 -m dealfinder.run --verify-max 0                # full pipeline, no SerpApi spend
python3 -m http.server 8765 --directory site            # open http://localhost:8765
python3 tests/test_scoring.py                           # unit tests
```

## API keys: GitHub Secrets only

Repo → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**. Add three:

| Name | Where to get it |
|---|---|
| `TRAVELPAYOUTS_TOKEN` | app.travelpayouts.com → Profile → API token |
| `SERPAPI_KEY` | serpapi.com → Dashboard → API Key |
| `UNSPLASH_ACCESS_KEY` | unsplash.com/oauth/applications → your app → Access Key (**not** the Secret key) |

Or from this folder, with the GitHub CLI. Each command reads the value from `.env`, so it never shows on screen:

```bash
for k in TRAVELPAYOUTS_TOKEN SERPAPI_KEY UNSPLASH_ACCESS_KEY; do grep "^$k=" .env | cut -d= -f2- | gh secret set "$k"; done
```

## Things to know

- **Cached prices go stale.** Travelpayouts prices come from other people's searches over the last few days. In testing, two MSP→Cancún fares cached at $266 and $285 were really $515 and $537 live. That's why there are ✓ Live vs. Cached badges.
- **"% below normal" gets better over time.** For the first 5 days, routes fall back to Travelpayouts' monthly lows, labelled "bootstrap". "Possible mistake fare" needs a solid baseline (5+ days of history or Google's typical range).
- **SerpApi:** the free plan's 250 searches a month covers about 14 live checks per run (10 flights + 4 hotels) at one run every 2 days.
- **Unsplash demo apps get 50 requests an hour**, so new destination photos fill in about 22 per run. Cards without one get a colored placeholder.
- **RST and DLH are small airports**, with only a few cached fares per sweep. MSP has the real volume.
- **GitHub pauses scheduled workflows** after 60 days with no repo activity. The bot's data commits count as activity.
- **Turn off alerts:** close the issues or unwatch the repo. Change the threshold with `ALERT_SCORE` in `dealfinder/config.py`.
