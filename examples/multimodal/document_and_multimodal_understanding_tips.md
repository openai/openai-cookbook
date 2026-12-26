# Read documents and check visual evidence with the Responses API

A form can contain two perfectly legible numbers in neighboring fields. Even a well-formed JSON answer can attach the wrong number to the year of construction. This example reads the form, locates both fields, and checks the year again using a crop that excludes the other number.

Use the [runnable Python example](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/document_understanding/README.md) to try five documents. The [Responses API](https://developers.openai.com/api/docs/guides/images-vision) handles each image separately. The program checks the answers against the documents before printing them.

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
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python -m unittest discover -v
```

For a paid run, follow the [live setup and cleanup steps](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/document_understanding/README.md#run-the-live-example). The sample uses `gpt-6.3-astra` and requires access to image inputs, structured outputs, files and containers.

## Read handwriting and transcribe a heading

[regions.py](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/document_understanding/regions.py) checks the source image's digest before applying a fixed crop. It re-encodes the property section in memory, leaving out the contact fields and original file metadata. For a different form, review the layout and the pixels you plan to send before changing the digest.

[read_documents.py](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/document_understanding/read_documents.py) asks for the square footage and construction year as integers. The property section shows 1,200 square feet and the year 2005. The script uses [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs) to enforce the response shape. It checks the values separately.

For the newspaper page, the prompt names the arts section and requests only the heading and first play title. The checker ignores capitalization, line breaks, and punctuation. For a verbatim transcription test, compare the original text without that normalization.

## Check relationships across an image

![Apartment plan with a north arrow and labeled room dimensions.](images/apartment_floorplan.png)

The rooms immediately east of the kitchen and south of the study are Dining and Bedroom 2. The example also verifies both bedroom areas. Multiply 14 by 12 for Bedroom 1 and 12 by 8 for Bedroom 2. The expected areas are 168 and 96 square feet.

![Profit by distribution channel from the first quarter of 2021 through the fourth quarter of 2024.](../../images/NotRealCorp_chart.png)

For the chart, fix the interval before comparing slopes. From the fourth quarter of 2023 to the first quarter of 2024, Online Sales rose by about $0.14 million and Retail Partners fell by about $0.05 million. The plotted lines give estimates, so the test accepts a range for each signed change.

In the [tournament bracket](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/images/bracket.png), use the championship boxes in the center of each half. Ask for team names without scores or seeds. The script checks both winners and both runners-up.

## Locate, crop, and reread

1. Upload only the property section. Give Code Interpreter a temporary container with network access disabled. Check that a tool call completed in that container.
2. Ask for one box per field. Each box uses `[left, top, right, bottom]` on a grid from 0 through 999, with the origin at the upper left.
3. Convert the endpoints to pixels. For an image of width `w`, column `x` maps to `round(x * (w - 1) / 999)`. Add one to the right and bottom pixel indices when slicing so the crop includes the last column and row.
4. Reject duplicate labels, reversed boxes, and boxes that miss the known reference points or fall outside the expected size range. Add a small margin around the year and send the crop without the first answer.
5. Compare the two reads with the reference year. Agreement alone can hide a repeated mistake.

If you already have reviewed coordinates, pass them to `crop_year` directly. The [offline test](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/document_understanding/test_documents.py) demonstrates this path without a container. For unfamiliar layouts, collect your own reference boxes and route uncertain cases to a person before using the values.
