import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd


def finite_numeric(df: pd.DataFrame) -> pd.DataFrame:
    """Exclude infinities from statistics and plots without changing missing counts."""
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
            lines.append("Infinite values are excluded from the summary and histogram.\n")
        lines.append(numeric.describe().to_markdown())

    outpath.write_text("\n".join(lines), encoding="utf-8")


def make_plot(df: pd.DataFrame, outpath: Path) -> None:
    numeric = finite_numeric(df).dropna(axis="columns", how="all")
    if numeric.empty:
        return

    # Plot the first numeric column that has finite observations.
    col = numeric.columns[0]
    plt.figure()
    numeric[col].dropna().hist(bins=30)
    plt.title(f"Histogram: {col}")
    plt.xlabel(col)
    plt.ylabel("Count")
    plt.tight_layout()
    plt.savefig(outpath)
    plt.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, help="Path to input CSV")
    parser.add_argument("--outdir", required=True, help="Directory for outputs")
    args = parser.parse_args()

    inpath = Path(args.input)
    outdir = Path(args.outdir)
    df = pd.read_csv(inpath)
    outdir.mkdir(parents=True, exist_ok=True)
    if any(outdir.iterdir()):
        parser.error("Choose a new or empty output directory.")

    write_report(df, outdir / "report.md")
    make_plot(df, outdir / "plot.png")


if __name__ == "__main__":
    main()
