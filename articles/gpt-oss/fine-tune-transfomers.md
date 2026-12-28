# Fine-tuning a Multilingual Reasoner with Hugging Face

Authored by: [Edward Beeching](https://huggingface.co/edbeeching), [Quentin Gallouédec](https://huggingface.co/qgallouedec), and [Lewis Tunstall](https://huggingface.co/lewtun)

Large reasoning models like [OpenAI o3](https://openai.com/index/introducing-o3-and-o4-mini/) generate a chain-of-thought to improve the accuracy and quality of their responses. However, most of these models reason in English, even when a question is asked in another language.

In this example, we show how OpenAI's open-weight reasoning model [OpenAI gpt-oss-20b](https://huggingface.co/openai/gpt-oss-20b) can be fine-tuned to reason effectively in multiple languages. We'll do this by adding a new _"reasoning language"_ option to the model's system prompt, and applying [supervised fine-tuning](https://huggingface.co/learn/llm-course/chapter11/1) with Hugging Face's [TRL library](https://github.com/huggingface/trl) on a multilingual reasoning dataset.

## Run the example locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root, run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/gpt-oss/finetune.py).

```bash
cd examples/gpt-oss
python3 finetune.py plan
```

The plan prints the model, dataset and six expert parameters targeted by the adapter. It does not import PyTorch or download weights.

## Prepare a GPU environment

Use an isolated CUDA environment with bfloat16 support and enough memory for dequantized model weights and optimizer state. The training command downloads model and dataset files, consumes GPU time and writes checkpoints. Check the model and dataset licenses first. Use a fresh output directory. From the same directory, install the locked training group and check that PyTorch can access your GPU.

```bash
uv sync --locked --python 3.12 --group training
.venv/bin/python -c "import torch; print(torch.version.cuda, torch.cuda.is_bf16_supported())"
```

Check that the second value is `True` before you train. If your driver requires a different [PyTorch build](https://pytorch.org/get-started/locally/), install it in this environment after syncing. For example, for CUDA 12.8, use `uv pip install --reinstall torch --index-url https://download.pytorch.org/whl/cu128`. This local override changes the locked environment. Running `uv sync --locked --group training` restores the pinned packages.

## Prepare the dataset

Use the training split of [Multilingual Thinking](https://huggingface.co/datasets/HuggingFaceH4/Multilingual-Thinking). Each row contains a list of messages. The conversational dataset goes to `SFTTrainer` with the original tokenizer, so the trainer applies the model’s chat template. Inspect a formatted example before changing the dataset or its roles.

The `gpt-oss` models were trained on the Harmony response format for defining conversation structures, generating reasoning output and structuring function calls. The format is designed to mimic the OpenAI Responses API, and the table below summarizes the different message types used in the dataset:

| Field or channel | Purpose |
| --- | --- |
| `developer` | The developer message is used to provide custom instructions for the model (what we usually call the `system` role). |
| `user` | The user message is used to provide the input to the model. |
| `assistant` | Output by the model which can either be a tool call or a message output. The output might also be associated with a particular “channel” identifying what the intent of the message is. |
| `analysis` | These are messages that are being used by the model for its chain-of-thought |
| `final` | Messages tagged in the final channel are messages intended to be shown to the end-user and represent the responses from the model. |
| `messages` | The list of messages that combine the content of the above to produce a full conversation. This is the input to the model. |

## Adapt the model

The example loads [gpt-oss-20b](https://huggingface.co/openai/gpt-oss-20b) with eager attention and dequantizes the MXFP4 weights. Low-rank adaptation (LoRA) trains a small set of weights while keeping the base model frozen. The rank is 8 and the scaling parameter is 16. In addition to linear layers, the configuration targets the gate/up and down projections of the experts in layers 7, 15 and 23.

## Train and save a local adapter

First exercise one optimizer step. Inspect the loss and check that the output includes `adapter_config.json`. The second command trains for one epoch. The microbatch size is four and gradients accumulate over four batches, giving 16 examples per update on one GPU. Reduce the microbatch size if memory is tight.

```bash
.venv/bin/python finetune.py train --max-steps 1 --output pilot
.venv/bin/python finetune.py train --output multilingual
```

The script saves the adapter and tokenizer locally. It disables external reporting and Hub uploads. Keep the original base model available for inference.

## Evaluate the adapter

Run inference in a new process so the training state releases its GPU memory. The example reloads the local adapter and asks the same two questions with different target languages.

```bash
.venv/bin/python finetune.py evaluate --output multilingual --language German
.venv/bin/python finetune.py evaluate --output multilingual --language Chinese
```

Review both correctness and language adherence. Two prompts illustrate the workflow. Measure generalization on held-out examples before using the adapter elsewhere.

[View the original notebook and its saved content](https://github.com/openai/openai-cookbook/blob/06e8eb7f290531f69c21ef2fee1648733d3cae63/articles/gpt-oss/fine-tune-transfomers.ipynb).
