# Generate and check transparent PNG assets

A transparent product photo can look fine on cream and show a pale fringe on navy. Check the same file on both backgrounds before you reuse it. This example uses twelve PNGs to show what to check on a product page, a presentation, a design template and two garments.

Start with the bundled examples. The original GPT Image 2 assets and screenshots illustrate the four layouts. The optional [Image API](https://developers.openai.com/api/docs/guides/image-generation) run uses `gpt-image-2.6-flare` and labels each new image separately.

## Open the local review page

Use Python 3.14, [uv](https://docs.astral.sh/uv/), a browser and a checkout of the [Cookbook](https://github.com/openai/openai-cookbook). From the repository root, run the commands below. The first run installs the [dependencies](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/transparent_assets/pyproject.toml). You don't need an API key for the bundled examples.

```bash
cd examples/multimodal/transparent_assets
uv run --no-env-file --python 3.14 --locked python assets.py
```

Open the `index.html` path that the command prints. The page shows the same print over two garments, followed by a light and dark comparison for each image. The [runner](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/transparent_assets/assets.py) creates a new `png-review-*` directory for each run and keeps the original files intact.

### Inspect the bundled products

The [prompt catalog](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/transparent_assets/prompts.py) combines a description of each product with a shared STILLROOM brief. These are the original four PNGs.

| Wild Fig Eau de Parfum | Meadow Botanical Oil |
| --- | --- |
| ![Wild Fig Eau de Parfum in a transparent amber-glass bottle](images/transparent-image-assets/amber-parfum.png) | ![Meadow Botanical Oil in a transparent amber-glass bottle](images/transparent-image-assets/botanical-oil.png) |
| **Cedar Reed Diffuser** | **Garden After Rain Candle** |
| ![Cedar Reed Diffuser with fine reeds and feathery pampas fibers](images/transparent-image-assets/reed-diffuser.png) | ![Garden After Rain Candle in a frosted amber-glass vessel](images/transparent-image-assets/garden-candle.png) |

You can check the alpha channel without generating new images. In the same directory, start `uv run --no-env-file --python 3.14 --locked python` and paste this code.

```python
from assets import BUNDLED, inspect_png
from prompts import products

for name in products:
    data = (BUNDLED / f"{name}.png").read_bytes()
    print(f"{name}: {inspect_png(data):.1f}% clear")
```

```text
amber-parfum: 57.4% clear
botanical-oil: 77.5% clear
reed-diffuser: 69.8% clear
garden-candle: 45.8% clear
```

A larger percentage can simply mean a narrower bottle. Use the gallery to check the edge of the glass on both backgrounds.

To see what details to look for, print the description used for the oil. The shared brief adds instructions about lighting, padding and the transparent background.

```python
from textwrap import fill

from prompts import ASSETS, brand_prompt

prompt, size = ASSETS["botanical-oil"]
print(size)
print(fill(prompt.removesuffix(brand_prompt).strip(), width=72))
```

```text
1024x1536
A slim elegant cylindrical deep honey-amber transparent hand-blown glass
botanical body-oil bottle, tall slender polished brushed-brass dropper
cap with tiny ivory rubber bulb, translucent pale golden botanical oil
inside and a tiny delicate preserved sprig of green wild fennel visible
suspended within the liquid; subtle refraction, premium apothecary
design.
```

Exit Python to return to your shell.

## Generate one example from each group

To use the API, set `OPENAI_API_KEY` in your shell for a project with access to [GPT-Image-2.6 Flare](https://developers.openai.com/api/docs/guides/gpt-image-2.6). Run the following command from the same directory.

It makes **four paid requests**, one for each name after `--generate`. You can reduce the cost by choosing just one name. Only the prompts and generation options go to the API. Remove the output directory when you finish comparing the images. If a request fails, check the partial output before trying again. A new run requests every selected asset again.

```bash
uv run --no-env-file --python 3.14 --locked python assets.py --generate botanical-oil quarterly-revenue-growth design-sticker merchandise-design
```

If you run the command as shown, look for the model name on four cards in the new gallery. The other eight use the bundled PNGs.

The `generate` function in [assets.py](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/transparent_assets/assets.py) looks up each prompt and size, requests a transparent PNG from `gpt-image-2.6-flare` and checks the response before decoding it.

```python
def generate(client: OpenAI, name: str) -> bytes:
    prompt, size = ASSETS[name]
    result = client.images.generate(
        model=MODEL,
        prompt=prompt,
        n=1,
        size=size,
        quality="high",
        output_format="png",
        background="transparent",
    )
    if not result.data or len(result.data) != 1 or not result.data[0].b64_json:
        raise ValueError("Expected one image in the response.")
    return base64.b64decode(result.data[0].b64_json, validate=True)
```

The runner decodes the response and checks for a non-interlaced, 8-bit RGBA PNG with the requested dimensions. Some bundled images use older sizes. A file with an alpha channel can still be completely opaque. For this exercise, at least 1% of pixels must be fully transparent and at least 1% must have an alpha value of 128 or more out of 255. These thresholds reject images with too little clear space or too little visible artwork. They can't tell whether an edge looks natural.

## Check the four layouts

### 1. Reuse a product across campaigns

Compare the botanical oil bottle on the two backgrounds. Check the thin dropper, the glass edges and the liquid inside. A solid rectangle or a pale outline will stand out on navy. Fine details can disappear on cream.

![STILLROOM spring campaign with the original transparent fragrance products](images/transparent-image-assets/stillroom-spring-campaign.png)

Now compare the diffuser and candle with the winter campaign. Check the fine reeds and the edge of the frosted glass against the dark background.

![STILLROOM winter campaign with the reed diffuser and candle on dark blue](images/transparent-image-assets/stillroom-winter-campaign.png)

To try a seasonal storefront in Codex, give it the four product PNGs from your review directory and a brief like this.

> Build a responsive storefront for STILLROOM. Use amber-parfum.png, botanical-oil.png, reed-diffuser.png and garden-candle.png. Add four season buttons that change only the background and copy. Let me compare the same bottle across seasons and toggle a checkerboard behind it. Keep each PNG unchanged.

### 2. Check chart data before a slide review

The two chart prompts use fictional data. Verify the labels and the relative heights or areas before using a chart.

| Chart | Values to verify |
| --- | --- |
| Quarterly revenue | Q1 $42M, Q2 $51M, Q3 $63M, Q4 $78M |
| Regional pipeline | North America 46%, Europe 29%, APAC 25% |

These are the two transparent assets before placement on the slide.

| Quarterly revenue | Regional pipeline mix |
| --- | --- |
| ![Transparent bar chart showing quarterly revenue increasing from 42 million to 78 million dollars](images/transparent-image-assets/quarterly-revenue-growth.png) | ![Transparent doughnut chart showing regional pipeline shares for North America, Europe, and APAC](images/transparent-image-assets/regional-pipeline-mix.png) |

Q4 revenue is about 86% higher than Q1. A bar chart with a zero baseline should show the fourth bar at about 1.86 times the height of the first. Check the proportions even if all four labels are correct. The regional figures describe shares at a point in time. They don't show whether each region grew. Use a native chart linked to the data if you need editable values or reliable numeric precision.

![Historical board slide with two charts over a navy gradient](images/transparent-image-assets/enterprise-chart-slide.png)

For a PowerPoint draft, give Codex the two chart files and the verified data.

> Create one 16:9 slide with a navy-to-teal background. Use quarterly-revenue-growth.png and regional-pipeline-mix.png as separate images. Keep the title and captions editable. Label the data as fictional. Compare each label with the supplied values and flag any mismatch before using the chart.

### 3. Inspect a sticker and fine details

The design examples include an app icon, a strawberry sticker and a botanical decoration. Look for a close-fitting sticker border and transparent gaps between the leaves. Compare the cards with the [bundled template demo](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/transparent-design-template-demo.html). Open that file in your local checkout to try the background controls. It uses the original files.

| App icon | Transparent sticker | Decorative element |
| --- | --- | --- |
| ![Transparent rounded app icon with an abstract folded paper bird](images/transparent-image-assets/design-app-icon.png) | ![Transparent strawberry character sticker with a close-fitting die-cut border](images/transparent-image-assets/design-sticker.png) | ![Transparent botanical decoration with fine branches and separate leaves](images/transparent-image-assets/design-decoration.png) |

![Historical template preview showing the icon, strawberry sticker and decoration](images/transparent-image-assets/design-template-studio.png)

### 4. Place one print on two garments

| Reusable print design | Blank ivory T-shirt | Blank forest-green sweatshirt |
| --- | --- | --- |
| ![Transparent outdoor apparel illustration with mountains, pine trees, and a setting sun](images/transparent-image-assets/merchandise-design.png) | ![Transparent product photograph of a blank ivory crew-neck T-shirt](images/transparent-image-assets/merchandise-blank-tshirt.png) | ![Transparent product photograph of a blank forest-green crew-neck sweatshirt](images/transparent-image-assets/merchandise-blank-sweatshirt.png) |

The [review page template](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/transparent_assets/preview.html) places the same `merchandise-design.png` over a T-shirt and a sweatshirt using CSS. The two mockups reference the current run's PNGs directly. Check that the artwork sits below each neckline and fits between the seams. Adjust the CSS position if a new garment has different margins.

![Original outdoor print over a T-shirt and a sweatshirt](images/transparent-image-assets/merchandise-print-mockups.png)

The mockups show approximate placement. Check the print dimensions and color requirements with your supplier before production. The [README](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/transparent_assets/README.md) includes the regression tests and links to all source files.
