# Review listings and campaigns with the Decisions API

Use the [Decisions guide](https://developers.openai.com/api/docs/guides/decisions) and [walkthrough](product_content_review.md) to compare a submitted image with a fictional retailer's catalog or campaign. The script prints a recommended next step. You handle follow-up. It never contacts a reviewer or supplier and never publishes an image.

## Run the nine cases offline

Start in `examples/decisions/product_content_review` with Python 3.14 and [uv](https://docs.astral.sh/uv/).

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python review.py
```

The command installs the pinned Python SDK and builds the requests locally. It uses fixed labels to exercise the routing code without a key. Expect `"source": "fixture"` and the following actions.

| Action | Cases | Next step |
| --- | --- | --- |
| `editor_review` | 01, 05 | An editor checks the submission before publication. |
| `inspect_mismatch` | 02, 03, 06, 07, 09 | An editor investigates a visible contradiction. |
| `request_evidence` | 04, 08 | Ask for a clearer image or review an incomplete answer. |

## Run against the API

Review the [records](cases.json) and [image provenance](images/provenance.json). The live command uses the bundled fictional records and PNGs. It checks the record, manifest, and image hashes before using them. If a file has changed, restore the bundled copy. Keep credentials outside the example.

Set `OPENAI_API_KEY` in your environment for a project with access to the Decisions API and `gpt-6-luna`. A complete run makes nine paid requests, each with two questions, an approved reference and the proposed image. It creates no remote files or publications to clean up. If a call fails, earlier calls may still incur charges. Running again starts from case 01.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python review.py --live
```

Look for `"source": "model"`. Compare the answers with the offline labels. For example, case 02 changes the bag color, case 05 allows a different layout, and case 08 blurs the disclosure. Inspect disagreements against the images. A successful command means the requests completed. It doesn't guarantee the judgments were correct.

## Test and lint

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -s . -p test_product_content_review.py -v
uv run --no-env-file --project ../../../.github --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../.github --locked ruff format --check .
```

The sample is a candidate for ongoing maintenance. A maintainer and review date are pending. Repeat the tests and check the live results after SDK, model, or question changes.
