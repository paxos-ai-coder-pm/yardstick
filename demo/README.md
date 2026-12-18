# Yardstick interactive demo

[Visit the published demo](https://yardstick-benchmarks.vikrantmnnitcs.chatgpt.site/).

This standalone website uses simulated benchmark results and prices. Its seven views include an overview, experiments, benchmarks, traces, failures, costs and an ROI calculator. Simulations run in the browser and clear on refresh. No account or model API keys are required.

## Run locally

From the repository root, run the following command with Python 3 installed:

```shell
python -m http.server 8080 --bind 127.0.0.1 --directory demo/dist
```

Open http://localhost:8080/ in your browser. The static site is designed to be served at the root of an origin.

## Source

The `dist/` directory contains the published HTML, JavaScript, CSS, demo data, fonts, icons and logo. The static website is independent of the FastAPI and Next.js application. See [DESIGN.md](DESIGN.md) for the visual direction.
