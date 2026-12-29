# Catch product and campaign mistakes with the Decisions API

A retailer asks suppliers for a photo of a navy backpack with one large zippered front pocket. The wrong color calls for a correction. A cropped photo calls for another view. If you ask only whether the product matches, you lose the difference.

Use the [Decisions API](https://developers.openai.com/api/docs/guides/decisions) to ask two focused questions per image. Then use application code to decide what a person should review. This walkthrough covers four listing photos and five campaign assets for a fictional product.

## Start with a catalog record

![Approved navy backpack with a single front pocket](images/backpack_reference.png)

The [catalog and cases](https://github.com/openai/openai-cookbook/blob/main/examples/decisions/product_content_review/cases.json) specify the product color, front pocket configuration, approved images, and allowed campaign changes. In [review.py](https://github.com/openai/openai-cookbook/blob/main/examples/decisions/product_content_review/review.py), the shared `input` contains the relevant record and the approved reference image.

For listings, the submitted photo follows the reference in `input`. Both questions judge the second image without attaching another copy to each question. For campaigns, each question includes the submitted creative in its `instructions` alongside the criterion to check.

In `request()`, `attachments` is empty for listings and contains the submitted image for campaigns. Each question gets its own criterion and the same set of choices.

```python
questions = [
    {
        "type": "choice",
        "name": name,
        "instructions": [
            {"type": "input_text", "text": focus + instruction},
            *attachments,
        ],
        "choices": CHOICES,
    }
    for name, instruction in CHECKS[case["stage"]].items()
]
```

The model sees the approved reference separately from the submission. It never receives the case title or expected answers. For a listing, the two checks are `listing_color` and `listing_detail`. Each accepts three choices.

| Choice | How to use it |
| --- | --- |
| `match` | The submitted image shows the required feature. |
| `mismatch` | The visible feature contradicts the catalog. |
| `insufficient_evidence` | The image hides the feature or makes it too hard to judge. |

## Compare the listing photos

Case 01 uses the approved photo itself as the submission. Both features match. Now change one feature at a time.

![Submitted backpack in burgundy](images/listing_burgundy.png)

Case 02 changes the bag color. The front pocket can still match. Keeping the checks separate tells the editor which detail to investigate.

![Navy backpack with two smaller zippered front pockets](images/listing_two_pockets.png)

Case 03 keeps the navy color but replaces the single front pocket with two smaller pockets. Here you can count both pockets. Compare that with the next photo.

![Cropped listing that hides the front pocket](images/listing_cropped.png)

In case 04 the front pocket falls outside the frame. The reference shows how the pocket should look, but it cannot establish what the cropped submission contains. Request a clearer image.

## Check the campaign against its own requirements

![Approved weekend campaign with a disclosure](images/backpack_campaign.png)

For campaign assets, switch to the approved creative and the campaign requirements. Ask `campaign_product` whether the color and front pockets still match. Ask `campaign_disclosure` whether the words “Illustrative product image” are visible. This is a fictional editorial requirement.

A different headline, background, or layout is allowed. A missing disclosure on an otherwise legible image is a mismatch. A blurred disclosure needs better evidence. Check both against the candidate, even when the reference is perfectly clear.

| Case 05 · New layout | Case 06 · New product color |
| --- | --- |
| ![New layout with the navy backpack and required disclosure](images/campaign_layout.png) | ![Burgundy backpack with the required disclosure](images/campaign_burgundy.png) |

Both campaigns keep the disclosure. Only the second changes the backpack. Now look at the same part of the next two submissions.

| Case 07 · Missing disclosure | Case 08 · Unreadable disclosure |
| --- | --- |
| ![Campaign with a blank area where the disclosure was](images/campaign_missing_disclosure.png) | ![Campaign with the disclosure area blurred](images/campaign_unreadable_disclosure.png) |

In case 09, the bag is navy again. Count the pockets and read the disclosure.

![Navy backpack with two front pockets and the words “Actual product photograph”](images/campaign_two_pockets_changed_disclosure.png)

Both checks fail. The editor needs to fix the product image and the wording.

## Run the routing policy offline

From a Cookbook checkout with [uv](https://docs.astral.sh/uv/) and Python 3.14, build all nine requests and exercise the routing policy with fixed labels. You don't need a key.

```bash
cd examples/decisions/product_content_review
uv run --no-env-file --python 3.14 --locked python review.py
```

Look for `"source": "fixture"` and one of three actions (`editor_review`, `inspect_mismatch` or `request_evidence`). Use these cases to assess both false alarms and missed issues.

| Case | What changed | Expected next step |
| --- | --- | --- |
| 01 | Approved listing | Editor review |
| 02 | Burgundy bag | Inspect the color mismatch |
| 03 | Two front pockets | Inspect the pocket mismatch |
| 04 | Cropped front | Request evidence |
| 05 | Allowed layout and background changes | Editor review |
| 06 | Different bag color in the campaign | Inspect the product mismatch |
| 07 | Disclosure removed | Inspect the disclosure mismatch |
| 08 | Disclosure blurred | Request evidence |
| 09 | Different pockets and disclosure | Inspect both mismatches |

The script recommends inspection if either answer indicates a mismatch. Otherwise, it recommends routine editor review only when each expected question has exactly one matching answer. A refusal, duplicate, missing answer or unclear detail prevents routine advancement. The script prints its recommendation. It never contacts anyone or publishes an asset.

[`next_step()`](https://github.com/openai/openai-cookbook/blob/main/examples/decisions/product_content_review/review.py) turns the two answers into one action.

```python
def next_step(answers, checks):
    if any(answer["choice"] == "mismatch" for answer in answers):
        return "inspect_mismatch"
    if (
        checks
        and len(answers) == len(checks)
        and {answer["name"] for answer in answers} == set(checks)
        and all(answer["choice"] == "match" for answer in answers)
    ):
        return "editor_review"
    return "request_evidence"
```

From the same directory, run `uv run --no-env-file --python 3.14 --locked python`. Print the product choice, disclosure choice and action for the last three campaigns. `run()` uses the hand-labeled answers when you omit the client.

```python
from review import run

for result in run()[-3:]:
    product, disclosure = result["answers"]
    print(result["case"], product["choice"], disclosure["choice"], result["action"])
```

```text
case_07 match mismatch inspect_mismatch
case_08 match insufficient_evidence request_evidence
case_09 mismatch mismatch inspect_mismatch
```

Cases 07 and 09 take the same route. Keep the named answers so the editor can see which changes to make. Exit Python before running the live command.

## Compare live answers with the examples

Set `OPENAI_API_KEY` in your environment for a project with access to the Decisions API. A complete live run sends nine paid requests to `gpt-6-luna` using the bundled fictional records and images. It creates no remote files to remove.

The script checks the hashes of the [records](https://github.com/openai/openai-cookbook/blob/main/examples/decisions/product_content_review/cases.json) and the [image manifest](https://github.com/openai/openai-cookbook/blob/main/examples/decisions/product_content_review/images/provenance.json) before the first request. It then verifies each case’s PNGs before sending that case. If a file has changed, restore the bundled copy. Earlier requests may still incur charges, and each run starts at case 01.

```bash
uv run --no-env-file --python 3.14 --locked python review.py --live
```

Here's how the live branch sends a case. The `request` function builds the shared evidence and two named questions from the records and verified PNGs.

```python
payload = request(data, case, hashes)
response = client.decisions.create(**payload)
```

Look for `"source": "model"` in the JSON output. Compare the actions with the table and the named choices with the offline output. Only live results include model confidence values. For any disagreement, compare the [submitted images](https://github.com/openai/openai-cookbook/tree/main/examples/decisions/product_content_review/images) with the reference.

Case 08 shows why the distinction matters. In the [recorded November 2026 response](https://github.com/openai/openai-cookbook/blob/a4c3c4697537f1640e84d48a6394825df6cb6577/examples/decisions/product_content_review/images/screenshots/case_08.png), the model marked both the backpack and the disclosure as `mismatch`. The question wording has since changed. The current fixture expects `match` for the product and `insufficient_evidence` for the disclosure. Compare the blurred strip in case 08 with the blank area in case 07. Which image lets you conclude that the disclosure is missing?

![Recorded November 2026 result for case 08 with two mismatch answers and an instruction to inspect the mismatch](images/screenshots/case_08.png)

A confidence value alone can't tell you whether the text is legible. The [tests](https://github.com/openai/openai-cookbook/blob/main/examples/decisions/product_content_review/test_product_content_review.py) show how malformed results affect routing.

## Test and lint

```bash
uv run --no-env-file --python 3.14 --locked python -m unittest discover -s . -p test_product_content_review.py -v
uv run --no-env-file --project ../../../ci --locked ruff check --select E4,E7,E9,F,I,B,UP --target-version py314 .
uv run --no-env-file --project ../../../ci --locked ruff format --check .
```

Repeat the tests and check the live results after SDK, model, or question changes.
