import argparse
from pathlib import Path

import pandas as pd


def finite_numeric(df: pd.DataFrame) -> pd.DataFrame:
    """Exclude infinities without changing the input's missing-value counts."""
    numeric = df.select_dtypes(include="number")
    return numeric.replace([float("inf"), float("-inf")], float("nan"))


def write_report(df: pd.DataFrame, outpath: Path) -> None:
    lines = []
    lines.append("# CSV Insights Report\n")
    lines.append(f"**Rows:** {len(df)}  \n**Columns:** {len(df.columns)}\n")
    lines.append("\n## Columns\n")
    lines.append("\n".join([f"- `{c}` ({df[c].dtype})" for c in df.columns]))

    missing = df.isna().sum()
    if missing.any():
        lines.append("\n## Missing values\n")
        for col, count in missing[missing > 0].items():
            lines.append(f"- `{col}`: {int(count)}")
    else:
        lines.append("\n## Missing values\nNo missing values detected.\n")

    numeric = finite_numeric(df)
    if not numeric.empty:
        lines.append("\n## Numeric summary (describe)\n")
        if numeric.isna().sum().gt(missing[numeric.columns]).any():
            lines.append(
                "Infinite values are excluded from the summary and histogram.\n"
            )
        lines.append("```text\n" + numeric.describe().to_string() + "\n```")

    outpath.write_text("\n".join(lines), encoding="utf-8")


def write_histogram(df: pd.DataFrame, outpath: Path) -> None:
    numeric = finite_numeric(df).dropna(axis="columns", how="all")
    if numeric.empty:
        return

    values = numeric.iloc[:, 0].dropna()
    # Group continuous data into at most ten intervals. Keep small sets exact.
    bins = 10 if values.nunique() > 10 else None
    counts = values.value_counts(bins=bins).sort_index()
    lines = [str(values.name)]
    for label, count in counts.items():
        value = int(label) if isinstance(label, float) and label.is_integer() else label
        lines.append(f"{value} | {'#' * min(count, 40)} ({count})")
    outpath.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, help="Path to input CSV")
    parser.add_argument("--outdir", required=True, help="Directory for outputs")
    args = parser.parse_args(argv)

    inpath = Path(args.input)
    outdir = Path(args.outdir)
    df = pd.read_csv(inpath)
    outdir.mkdir(parents=True, exist_ok=True)
    if any(outdir.iterdir()):
        parser.error("Choose a new or empty output directory.")

    write_report(df, outdir / "report.md")
    write_histogram(df, outdir / "histogram.txt")


if __name__ == "__main__":
    main()
