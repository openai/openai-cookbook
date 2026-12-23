---
name: csv-insights
description: Summarize a CSV, compute basic statistics, and produce a Markdown report and a histogram when possible.
---

# CSV insights

Use this skill to summarize a local CSV file and count missing values.
Run the script from the directory containing this file. It needs pandas,
matplotlib, and tabulate. If any are missing, report the missing package
and ask before installing anything.

Use the requested input and a new or empty output directory. For example,
run this command to analyze the synthetic data.

```bash
python run.py --input assets/example.csv --outdir output
```

Check `output/report.md` for the row and column counts, missing values,
and numeric summary. Expect `output/plot.png` only when a numeric column
contains observations. The histogram uses the first such column.
