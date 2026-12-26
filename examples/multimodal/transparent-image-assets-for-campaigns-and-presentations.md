# Generate and check transparent PNG assets

A transparent product photo can look fine on cream and show a pale fringe on navy. Check the same file on both backgrounds before you reuse it. This example uses twelve PNGs to show what to check on a product page, a presentation, a design template and two garments.

Start with the bundled examples. The original GPT Image 2 assets and screenshots illustrate the four layouts. The optional [Image API](https://developers.openai.com/api/docs/guides/image-generation) run uses `gpt-image-2.6-flare` and labels each new image separately.

## Open the local review page

Use Python 3.14, [uv](https://docs.astral.sh/uv/), a browser and a checkout of the [Cookbook](https://github.com/openai/openai-cookbook). From the repository root, run the commands below. The first run installs the [dependencies](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/transparent_assets/requirements.txt). You don't need an API key for the bundled examples.

```bash
cd examples/multimodal/transparent_assets
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python assets.py
```

Open the `index.html` path that the command prints. The page shows the same print over two garments, followed by a light and dark comparison for each image. The [runner](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/transparent_assets/assets.py) creates a new `png-review-*` directory for each run and keeps the original files intact.

## Generate one example from each group

To use the API, set `OPENAI_API_KEY` in your shell for a project with access to [GPT-Image-2.6 Flare](https://developers.openai.com/api/docs/guides/gpt-image-2.6). Run the following command from the same directory.

It makes **four paid requests**, one for each name after `--generate`. You can reduce the cost by choosing just one name. Only the prompts and generation options go to the API. Remove the output directory when you finish comparing the images. If a request fails, check the partial output before trying again. A new run requests every selected asset again.

```bash
uv run --no-env-file --python 3.14 --with-requirements requirements.txt python assets.py --generate botanical-oil quarterly-revenue-growth design-sticker merchandise-design
```

If you run the command as shown, look for the model name on four cards in the new gallery. The other eight use the bundled PNGs. In [prompts.py](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/transparent_assets/prompts.py), each name maps to a prompt and the dimensions for a new image. The request asks for a transparent background and a file format that preserves the alpha channel.

```python
result = client.images.generate(
    model="gpt-image-2.6-flare",
    prompt=prompt,
    n=1,
    size=size,
    quality="high",
    output_format="png",
    background="transparent",
)
```

The runner decodes the response and checks for a non-interlaced, 8-bit RGBA PNG with the requested dimensions. Some bundled images use older sizes. A file with an alpha channel can still be completely opaque. For this exercise, at least 1% of pixels must be fully transparent and at least 1% must have an alpha value of 128 or more out of 255. These thresholds reject images with too little clear space or too little visible artwork. They can't tell whether an edge looks natural.

## Check the four layouts

### 1. Reuse a product across campaigns

Compare the botanical oil bottle on the two backgrounds. Check the thin dropper, the glass edges and the liquid inside. A solid rectangle or a pale outline will stand out on navy. Fine details can disappear on cream.

![STILLROOM spring campaign with the original transparent fragrance products](images/transparent-image-assets/stillroom-spring-campaign.png)

To try a seasonal storefront in Codex, give it the four product PNGs from your review directory and a brief like this.

> Build a responsive storefront for STILLROOM. Use amber-parfum.png, botanical-oil.png, reed-diffuser.png and garden-candle.png. Add four season buttons that change only the background and copy. Let me compare the same bottle across seasons and toggle a checkerboard behind it. Keep each PNG unchanged.

### 2. Check chart data before a slide review

The two chart prompts use fictional data. Verify the labels and the relative heights or areas before using a chart.

| Chart | Values to verify |
| --- | --- |
| Quarterly revenue | Q1 $42M, Q2 $51M, Q3 $63M, Q4 $78M |
| Regional pipeline | North America 46%, Europe 29%, APAC 25% |

Q4 revenue is about 86% higher than Q1. A bar chart with a zero baseline should show the fourth bar at about 1.86 times the height of the first. Check the proportions even if all four labels are correct. The regional figures describe shares at a point in time. They don't show whether each region grew. Use a native chart linked to the data if you need editable values or reliable numeric precision.

![Historical board slide with two charts over a navy gradient](images/transparent-image-assets/enterprise-chart-slide.png)

For a PowerPoint draft, give Codex the two chart files and the verified data.

> Create one 16:9 slide with a navy-to-teal background. Use quarterly-revenue-growth.png and regional-pipeline-mix.png as separate images. Keep the title and captions editable. Label the data as fictional. Compare each label with the supplied values and flag any mismatch before using the chart.

### 3. Inspect a sticker and fine details

The design examples include an app icon, a strawberry sticker and a botanical decoration. Look for a close-fitting sticker border and transparent gaps between the leaves. Compare the cards with the [bundled template demo](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/transparent-design-template-demo.html). Open that file in your local checkout to try the background controls. It uses the original files.

![Historical template preview showing the icon, strawberry sticker and decoration](images/transparent-image-assets/design-template-studio.png)

### 4. Place one print on two garments

The [review page template](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/transparent_assets/preview.html) places the same `merchandise-design.png` over a T-shirt and a sweatshirt using CSS. The two mockups reference the current run's PNGs directly. Check that the artwork sits below each neckline and fits between the seams. Adjust the CSS position if a new garment has different margins.

![Original outdoor print over a T-shirt and a sweatshirt](images/transparent-image-assets/merchandise-print-mockups.png)

The mockups show approximate placement. Check the print dimensions and color requirements with your supplier before production. The [README](https://github.com/openai/openai-cookbook/blob/main/examples/multimodal/transparent_assets/README.md) includes the regression tests and links to all source files.
