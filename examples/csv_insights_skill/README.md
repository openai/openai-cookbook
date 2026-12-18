# Run the CSV insights skill locally

From this directory, use Python 3.11 or later in a virtual environment.
The script uses synthetic data and needs no API key.

```bash
python -m pip install -r requirements.txt
python run.py --input assets/example.csv --outdir output
```

Open `output/report.md`. Expect three rows, three columns, and one missing
`quantity`. The histogram in `output/plot.png` shows quantities 2 and 3.
Choose a fresh output directory on each run to avoid mixing results.

Run `python ../test_skills_in_api.py` to check the script with and without
numeric data. For optional live steps, see the [packaging walkthrough](../skills_in_api.ipynb)
and [Skills guide](https://developers.openai.com/api/docs/guides/tools-skills).
The walkthrough explains which files to upload and when charges apply.
