# Read documents and check visual evidence with the Responses API

A form can contain two perfectly legible numbers in neighboring fields. Even a well-formed JSON answer can attach the wrong number to the year of construction. This example reads the form, locates both fields, and checks the year again using a crop that excludes the other number.

Use the [runnable Python example](#start-with-the-local-tests) to try five documents. The [Responses API](https://developers.openai.com/api/docs/guides/images-vision) handles each image separately. The program checks the answers against the documents before printing them.

## Choose a setting for the error you see

| What went wrong | What to try | What to check |
| --- | --- | --- |
| The model missed small handwriting. | Try `detail="original"` on a model that supports it. | Compare each digit with the source. Higher detail can increase image tokens. |
| A transcription paraphrased the text. | Specify the exact section and ask for a literal copy. Try high text verbosity. | Compare the actual words. Verbosity alone can't enforce fidelity. |
| The answer mixes up chart lines or rooms. | Ask for the relevant labels and raise reasoning effort. | Recalculate the answer from the visible evidence. |
| A value may come from the wrong field. | Use [Code Interpreter](https://developers.openai.com/api/docs/guides/tools-code-interpreter) to locate it, then send only that region in a fresh request. | Check the box against an annotated point and compare the two reads. |

## Start with the local tests

Use Python 3.14 and [uv](https://docs.astral.sh/uv/) from a Cookbook checkout. The first command changes to the sample directory. The second installs the pinned packages and tests the image handling without calling the API.

```bash
cd examples/multimodal/document_understanding
uv run --no-env-file --python 3.14 --locked python -m unittest discover -v
```

### Test locally

Look for `OK`. The tests decode the actual images and use scripted replies for the model calls. [test_documents.py](test_documents.py) also covers incomplete responses, invalid boxes, and cleanup when a request fails.

For a paid run, set `OPENAI_API_KEY` and follow the [live setup and cleanup steps](#run-the-live-example). The sample uses `gpt-6.3-astra` and requires access to image inputs, structured outputs, files and containers.

## Read handwriting and transcribe a heading

[regions.py](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/document_understanding/regions.py) checks the source image's digest before applying a fixed crop. It re-encodes the property section in memory, leaving out the contact fields and original file metadata. For a different form, review the layout and the pixels you plan to send before changing the digest.

![Property section with neighboring handwritten Square Footage and Year of Construction fields](../images/property-section.png)

[read_documents.py](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/document_understanding/read_documents.py) asks for the square footage and construction year as integers. The [property section](../images/property-section.png) shows 1,200 square feet and the year 2005. The script uses [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs) to enforce the response shape. It checks the values separately.

The `read` helper sends the text and image together with `detail="original"`. This excerpt from the paid run limits the answer to the two fields in `Property`.

```python
section = fixture("form")
prop = read(
    client,
    section,
    "Read the handwritten Square Footage and Year of Construction.",
    Property,
)
```

Compare the expected fields with the handwriting above.

```json
{"square_feet": 1200, "year_built": 2005}
```

![Newspaper page with the Ticket To The Arts listings](../images/newspaper.png)

For the [newspaper page](../images/newspaper.png), the prompt names the arts section and requests only the heading and first play title. The checker ignores capitalization, line breaks, and punctuation. For a verbatim transcription test, compare the original text without that normalization.

The sample passes `text={"verbosity": "high"}` to `read` for this page. Check the first play under THEATER against the reference transcription from the offline test.

```json
{"section": "Ticket To\nThe Arts", "first_play": "Crumbs from the Table of Joy"}
```

## Check relationships across an image

![Apartment plan with a north arrow and labeled room dimensions.](../images/apartment_floorplan.png)

The rooms immediately east of the kitchen and south of the study are Dining and Bedroom 2. The example also verifies both bedroom areas. Multiply 14 by 12 for Bedroom 1 and 12 by 8 for Bedroom 2. The expected areas are 168 and 96 square feet.

![Profit by distribution channel from the first quarter of 2021 through the fourth quarter of 2024.](../../../images/NotRealCorp_chart.png)

For the chart, fix the interval before comparing slopes. From the fourth quarter of 2023 to the first quarter of 2024, Online Sales rose by about $0.14 million and Retail Partners fell by about $0.05 million. The plotted lines give estimates, so the test accepts a range for each signed change.

Here is how the example narrows the question and requests more reasoning for the comparison.

```python
chart = read(
    client,
    fixture("chart"),
    "Compare 2023 Q4 to 2024 Q1 only. Give the channel names from the legend with "
    "the largest gain and largest loss. Estimate their signed changes in millions. "
    "Use a negative number for the loss.",
    Chart,
    effort="high",
)
```

![Tournament brackets with the final matchups in the center of each half](../images/bracket.png)

In the [tournament bracket](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/images/bracket.png), use the championship boxes in the center of each half. Ask for team names without scores or seeds. The script checks both winners and both runners-up.

| Bracket | Champion | Runner-up |
| --- | --- | --- |
| Women | L.S.U. | Iowa |
| Men | Connecticut | S.D. State |

## Locate, crop, and reread

1. Upload only the property section. Give Code Interpreter a temporary container with network access disabled. Check that a tool call completed in that container.
2. Ask for one box per field. Each box uses `[left, top, right, bottom]` on a grid from 0 through 999, with the origin at the upper left.
3. Convert the endpoints to pixels. For an image of width `w`, column `x` maps to `round(x * (w - 1) / 999)`. Add one to the right and bottom pixel indices when slicing so the crop includes the last column and row.
4. Reject duplicate labels, reversed boxes, and boxes that miss the known reference points or fall outside the expected size range. Add a small margin around the year and send the crop without the first answer.
5. Compare the two reads with the reference year. Agreement alone can hide a repeated mistake.

If you already have reviewed coordinates, pass them to `crop_year` directly. The [offline test](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/document_understanding/test_documents.py) demonstrates this path without a container. For unfamiliar layouts, collect your own reference boxes and route uncertain cases to a person before using the values.

From the sample directory, start `uv run --no-env-file --python 3.14 --locked python`. Use the two boxes from the test to reproduce the crop locally. These coordinates apply to the 1,570 by 265 pixel property section above.

```python
import png

from regions import Region, Regions, boxes_in_pixels, crop_year, fixture

section = fixture("form")
regions = Regions(
    fields=[
        Region(label="year_built", box=[889, 386, 936, 477]),
        Region(label="square_feet", box=[628, 378, 674, 492]),
    ]
)
width, height, _, _ = png.Reader(bytes=section).read()
for label, box in boxes_in_pixels(regions, width, height).items():
    print(label, box)

year_image = crop_year(section, regions)
print("Padded crop", png.Reader(bytes=year_image).read()[:2])
```

```text
year_built (1396, 102, 1471, 127)
square_feet (986, 100, 1060, 131)
Padded crop (91, 41)
```

The right and bottom bounds in the output are exclusive. After padding, the second request sees just this part of the form.

![Isolated handwritten year 2005](../images/year-built.png)

In the live example, `locate` asks Code Interpreter for the boxes. The second read receives only the crop and a fresh prompt.

```python
regions = locate(client, section)
year = read(
    client,
    crop_year(section, regions),
    "Read the handwritten four-digit year in this crop.",
    Year,
)
```

The expected answer is `{"year_built": 2005}`. If the first read had picked up `1200` from the neighboring field, this check would catch the error.

## Run the live example

Set `OPENAI_API_KEY` in the environment. Use a project with access to `gpt-6.3-astra`, image input, Structured Outputs, file uploads, containers and Code Interpreter. Keep your key out of source control and shell history.

The command makes seven paid Responses requests, including one with a 1 GB Code Interpreter container. [Model and container charges](https://developers.openai.com/api/docs/pricing) apply. The requests use the bundled newspaper, plan, chart and bracket, plus a local crop of the property section. The full application stays on your machine. The sample sets `store=False` and prints the checked fields to the terminal.

The script tries to delete the temporary container and uploaded crop even if extraction fails. It reports cleanup failures separately and exits without printing a result. If cleanup fails or you interrupt the run, check the project for leftover resources. The upload expires after an hour and the container expires after 20 minutes of inactivity. No output files are required.

```bash
uv run --no-env-file --python 3.14 --locked python read_documents.py --live
```

A successful run prints seven JSON objects inside one result. Look for `2005` in both `Property` and `Year`. The bedrooms measure 168 and 96 square feet. The two boxes and chart estimates can vary.

If the checks fail, inspect the indicated source image and the relevant prompt in [read_documents.py](read_documents.py). Keep the reference checks independent of model output. The image digests, crop and reference points in [regions.py](regions.py) apply only to these fixtures. Review new inputs for sensitive information before adapting this code.

The sample awaits a maintainer and a review date. Rerun both checks after changing a model, dependency, input image, or tool configuration.
