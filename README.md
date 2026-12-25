# LinkGuard

A URL shortener that checks links for phishing before it shortens them. It also has custom aliases, expiry dates, password protection, QR codes and click analytics that don't store IP addresses.

FastAPI, SQLite, scikit-learn, and plain HTML/CSS/JS.

![LinkGuard flagging a phishing-style link, above a table of shortened links](docs/screenshot.png)

*Local demo data.*

## How it works

```mermaid
flowchart LR
  U[Browser] -->|POST /api/links| V[Rate limit + URL checks]
  V --> M[Phishing model]
  M -->|allow / warn| DB[(SQLite)]
  M -->|block| X[422 + reasons]
  U -->|GET /code| C[In-process cache]
  C -->|miss| DB
  C -->|allow| R[302 redirect]
  C -->|warn| W[Warning page]
  R -.-> Q[Click queue]
  W -.-> Q
  Q -->|batch write| DB
```

The model runs once, when a link is created. Redirects never wait for it.

## Run it (Windows PowerShell)

Needs Python 3.13. The virtual environment lives outside the project because OneDrive tries to sync it otherwise.

```powershell
python -m venv "$HOME\.linkguard\venv"
& "$HOME\.linkguard\venv\Scripts\Activate.ps1"
pip install -r requirements-dev.txt
python -m app
```

Open http://127.0.0.1:8000. API docs are at `/api/docs`.

```powershell
python -m pytest             # tests
python -m bench.load_test    # benchmark, about a minute
```

If Windows says "An Application Control policy has blocked this file", Smart App Control doesn't recognise a package's binary. scikit-learn 1.10.0 was blocked this way during development and 1.9.1 wasn't, which is why it's pinned.

## API

| Endpoint | What it does |
|---|---|
| `POST /api/links` | Takes `original_url`, optional `alias`, `expires_at`, `password` and `track_clicks`. Returns the short URL, risk result and a management token |
| `POST /api/inspect` | Scores a URL without saving it |
| `POST /api/links/summary` | Status and click count for up to 100 links you hold tokens for |
| `POST /{code}` | Unlocks a password-protected link |
| `GET /api/status` | Version, model version and average redirect time |
| `GET /{code}` | 302 to the destination, or a warning page. 404 if unknown, 410 if expired or disabled |
| `GET /api/links/{code}/stats` | Click analytics, needs the token |
| `DELETE /api/links/{code}` | Disables the link, needs the token |
| `GET /api/links/{code}/qr` | QR code as SVG |
| `GET /healthz`, `/readyz`, `/metrics` | Liveness, readiness, Prometheus metrics |

The token goes in `Authorization: Bearer <token>`. It is shown once and only its hash is stored.

## Benchmark

Median of three rounds. Latency at a steady 500 requests/s, throughput with 32 connections.

| Variant | p50 | p95 | p99 | Throughput |
|---|---|---|---|---|
| No cache, a write per click | 0.74 ms | 1.15 ms | 19.86 ms | 1,268 req/s |
| Cache only | 0.67 ms | 4.82 ms | 23.88 ms | 1,493 req/s |
| Buffered writes only | 0.61 ms | 0.85 ms | 1.37 ms | 1,617 req/s |
| Cache + buffered writes | 0.56 ms | 0.85 ms | 1.44 ms | 2,539 req/s |

Buffering cuts p99 from about 20 ms to under 2 ms, and adding the cache gives most of the throughput gain. Every click sent was saved in all four variants.

These are localhost numbers (i7-14650HX, Windows 11, one worker, client on the same machine), so they measure the server and not a network. Raw results are in `bench/results/latest.json`.

## Phishing model

Character n-grams of the registered domain, fed to logistic regression. Trained on the PhiUSIIL dataset and tested on domains that never appear in training.

| Model | PR-AUC | Recall at warn | False positives | Everyday links flagged |
|---|---|---|---|---|
| domain n-grams + logistic regression (shipped) | 0.82 | 36% | 1.1% | 4/80 |
| host n-grams + logistic regression | 0.88 | 59% | 1.1% | 15/80 |
| full URL n-grams + logistic regression | 0.92 | 70% | 0.9% | 70/80 |
| lexical features + gradient boosting | 0.85 | 58% | 1.2% | 78/80 |

The shipped model is not the one with the best score. In the dataset, every legitimate URL is a bare `https://www.` homepage, so a model that reads the path or subdomain learns "anything else is phishing". The full-URL model scores highest and flags most ordinary links. Reading only the domain name costs recall and gives far fewer false alarms.

What that means in practice:

- It catches about 36% of phishing domains and misses the rest. It is a warning aid, not a safety guarantee.
- It auto-blocks only very high scores (20% recall, 0.08% false positives).
- Phishing hosted on Google, Microsoft, Dropbox and similar isn't scored, because the domain says nothing about the page.

Details are in [ml/MODEL_CARD.md](ml/MODEL_CARD.md). To retrain, download the dataset from UCI (CC BY 4.0) and run:

```powershell
python -m ml.train --data path\to\PhiUSIIL_Phishing_URL_Dataset.csv
```

## Decisions and trade-offs

- **302, not 301.** Browsers cache 301s, so clicks would go uncounted and a link couldn't be expired or disabled. The cost is that every click reaches the server.
- **Random codes, no lookup before insert.** Codes are 7 random Base62 characters. The `UNIQUE` constraint settles races and a collision is retried.
- **Buffered clicks can be lost.** They are written every half second. A clean shutdown saves everything, a crash loses what is still queued.
- **One worker.** The cache, rate limiter and click queue live in memory. Running several would need shared state such as Redis, plus Postgres in place of SQLite.
- **The warning page links straight to the destination.** A bypass parameter on the short link could be shared to skip the warning.
- **Visitor counts are per day.** Visitors are hashed with a random salt that changes daily and is never saved, so someone who returns the next day counts again.
- **Passwords are hashed with scrypt** and unlock attempts are rate limited per link and client.
- **The server never fetches submitted URLs.** That avoids SSRF, but it also means the page content isn't checked.

## Deployment

It needs one long-running process and a persistent disk, so serverless hosts such as Vercel don't fit. On Railway or similar:

1. Deploy with the `Dockerfile` and mount a volume at `/data`.
2. Set `LINKGUARD_BASE_URL` to the public address.
3. Set `LINKGUARD_TRUSTED_PROXIES` to the number of proxies in front of the app. If it is wrong, rate limiting groups everyone together or can be bypassed.
4. Set `LINKGUARD_METRICS_TOKEN` to read `/metrics` remotely.

To run the same image locally with Docker Desktop:

```powershell
docker build -t linkguard .
docker run --rm -p 8080:8000 -v linkguard-data:/data -e LINKGUARD_BASE_URL=http://localhost:8080 linkguard
```

Then open http://localhost:8080.

## Licence

Code is MIT licensed. The model was trained on the [PhiUSIIL dataset](https://doi.org/10.1016/j.cose.2023.103545) by Prasad and Chandra, CC BY 4.0.
