# NYC 311 Service Analytics

Explore New York City service requests, compare boroughs, and check how quickly reported issues are closed. This Python and Streamlit app queries [NYC Open Data](https://data.cityofnewyork.us/d/erm2-nwe9) directly. No CSV download or paid AI key is needed.

[中文使用指南](README.zh-CN.md) · [Ask AI examples](#ask-ai) · [Run locally](#run-locally)

![Overview with borough and date filters, ranked categories and service request details](docs/overview.png)

## Explore the data

| Page | What you can do |
| --- | --- |
| Overview | Filter by borough and creation date, view totals and top categories, and inspect individual requests. |
| Trends & Comparisons | Compare boroughs over time and switch between counts and within-borough shares on the category heatmap. |
| Service Performance | Check closure times, find long-open requests, and review timestamp issues and agency workloads. |
| Ask AI | Ask questions in English or Chinese, build follow-up lists, and prepare bilingual meeting briefs. |

## Run locally

Use Python 3.12. On Windows, double-click **Start.bat** to set up the environment and launch the app at [localhost:8616](http://localhost:8616). With Ollama installed, the launcher checks for Qwen and can download the model on first use.

For a manual setup, run these commands in the project folder.

```bash
python -m venv .venv
# macOS or Linux
source .venv/bin/activate
# Windows PowerShell users can use .venv\Scripts\Activate.ps1 instead
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Open the local URL printed by Streamlit. The dashboards work without Ollama. To use the local model, install [Ollama](https://ollama.com/), run `ollama pull qwen2.5:3b`, and keep Ollama running. Turn off **Use local AI** to use the built-in queries and template briefs.

## Ask AI

![Ask AI with English example cards and expandable Chinese examples](docs/ask-ai.png)

- How many 311 requests were created in Queens last month?
- Are closures keeping up with rising residential noise and illegal parking requests in Brooklyn and Queens over the last six complete months?
- Prepare a bilingual community brief for Brooklyn in November. Focus on long-open requests and include one question for the meeting.

The app supports specific query types. Python validates filters and calculates statistics. Local Qwen helps interpret requests and select wording for briefs. The app sends structured queries to NYC Open Data, so an internet connection is still required.

## Reading the results

- Dates are inclusive and use New York creation time. A complete month excludes the current partial month.
- Open status is observed at query time. A request created last month may have closed since then.
- Time to close measures the interval from creation to closure. Invalid or missing closure times are excluded from the average.
- Reports measure requests submitted to 311. Differences in reporting behavior can affect comparisons.

## Tests

Run `python -m unittest` from the project root. Optional live tests are skipped by default. See the [detailed guide](README.zh-CN.md) for query definitions and test options.

## Project layout

- `app.py` is the Streamlit entry point and `Start.bat` starts it on Windows.
- `nyc311/` groups data access, analytics, Qwen integration, and UI code.
- `assets/`, `scripts/`, `tests/`, and `docs/` contain styles and artwork, setup tools, tests, and screenshots.
