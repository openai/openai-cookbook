# Fine-tuning with gpt-oss and Hugging Face Transformers

By [Edward Beeching](https://huggingface.co/edbeeching), [Quentin Gallouédec](https://huggingface.co/qgallouedec), and [Lewis Tunstall](https://huggingface.co/lewtun)

Can you ask a question in Spanish and have [gpt-oss-20b](https://huggingface.co/openai/gpt-oss-20b) reason in German? This example uses [supervised fine-tuning](https://huggingface.co/learn/llm-course/chapter11/1) with Hugging Face’s [TRL library](https://github.com/huggingface/trl) to train an adapter on multilingual conversations. At evaluation time, you change the `reasoning language` instruction while keeping the questions fixed.

## Run the example locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root, run the [Python example](https://github.com/openai/openai-cookbook/blob/main/examples/gpt-oss/finetune.py).

```bash
cd examples/gpt-oss
python3 finetune.py plan
```

The plan prints the model, dataset, adapter rank and six expert parameters without importing PyTorch or downloading weights.

```text
openai/gpt-oss-20b
HuggingFaceH4/Multilingual-Thinking
LoRA rank 8
7.mlp.experts.gate_up_proj
7.mlp.experts.down_proj
15.mlp.experts.gate_up_proj
15.mlp.experts.down_proj
23.mlp.experts.gate_up_proj
23.mlp.experts.down_proj
```

## Prepare a GPU environment

Use an isolated CUDA environment with bfloat16 support and enough memory for dequantized model weights and optimizer state. The training command downloads model and dataset files, consumes GPU time and writes checkpoints. Check the model and dataset licenses first. Use a fresh output directory. From the same directory, install the locked training group and check that PyTorch can access your GPU.

```bash
uv sync --locked --python 3.12 --group training
.venv/bin/python -c "import torch; print(torch.version.cuda, torch.cuda.is_bf16_supported())"
```

Check that the second value is `True` before you train. If your driver requires a different [PyTorch build](https://pytorch.org/get-started/locally/), install it in this environment after syncing. For example, for CUDA 12.8, use `uv pip install --reinstall torch --index-url https://download.pytorch.org/whl/cu128`. This local override changes the locked environment. Running `uv sync --locked --group training` restores the pinned packages.

## Prepare the dataset

Use the training split of [Multilingual Thinking](https://huggingface.co/datasets/HuggingFaceH4/Multilingual-Thinking). Each row contains a list of messages. `SFTTrainer` uses the original tokenizer to apply the model’s chat template.

Preview one formatted row with the GPU environment’s Python interpreter. The first call downloads the dataset and tokenizer. Look for the language instruction, the question and the assistant’s response in the formatted conversation.

```python
from datasets import load_dataset
from transformers import AutoTokenizer

from finetune import DATASET, MODEL

dataset = load_dataset(DATASET, split="train")
tokenizer = AutoTokenizer.from_pretrained(MODEL)
print(tokenizer.apply_chat_template(dataset[0]["messages"], tokenize=False))
```

The [Harmony format](https://github.com/openai/harmony) separates message roles from output channels. For example, an `assistant` response can include reasoning in `analysis` and the answer shown to the user in `final`. Check each channel separately when evaluating language adherence.

## Adapt the model

The example loads [gpt-oss-20b](https://huggingface.co/openai/gpt-oss-20b) with eager attention and dequantizes the MXFP4 weights. Low-rank adaptation (LoRA) trains a small set of weights while keeping the base model frozen. The rank is 8 and the scaling parameter is 16. In addition to linear layers, the configuration targets the gate/up and down projections of the experts in layers 7, 15 and 23.

The expert projections are parameters, so `train` names them explicitly alongside the linear modules. Here’s how the script applies the plan to the loaded base model.

```python
from peft import LoraConfig, get_peft_model

from finetune import TARGETS


def add_adapter(model):
    config = LoraConfig(
        r=8,
        lora_alpha=16,
        target_modules="all-linear",
        target_parameters=TARGETS,
    )
    model = get_peft_model(model, config)
    model.print_trainable_parameters()
    return model
```

## Train and save a local adapter

Run one optimizer step first. Check that the trainable parameter count is nonzero, the loss is finite and the script saves the adapter configuration.

```bash
.venv/bin/python finetune.py train --max-steps 1 --output pilot
test -f pilot/adapter_config.json
```

If those checks pass, start a fresh one-epoch run. The script refuses to overwrite an existing directory. It accumulates gradients across four batches of four examples each, giving 16 examples per update on one GPU. If memory is tight, reduce `per_device_train_batch_size` in `SFTConfig`.

```bash
.venv/bin/python finetune.py train --output multilingual
```

The script saves the adapter and tokenizer locally. It disables external reporting and Hub uploads. Keep the original base model available for inference.

## Evaluate the adapter

Run inference in a new process so the training state releases its GPU memory. The example reloads the local adapter and asks the same two questions with different target languages.

```bash
.venv/bin/python finetune.py evaluate --output multilingual --language German
.venv/bin/python finetune.py evaluate --output multilingual --language Chinese
```

For the first question, `evaluate` builds these messages in the German run.

```python
language = "German"
messages = [
    {"role": "system", "content": f"reasoning language: {language}"},
    {"role": "user", "content": "¿Cuál es la capital de Australia?"},
]
```

Look for Canberra in the answer and German in the reasoning. Switch to Chinese and check whether the language changes while the fact stays the same. Repeat for the question about Canada’s national symbol. Generation uses sampling, so wording can vary. Use held-out examples to measure how often the adapter gets both the language and the answer right.

[View the original notebook and its saved content](https://github.com/openai/openai-cookbook/blob/06e8eb7f290531f69c21ef2fee1648733d3cae63/articles/gpt-oss/fine-tune-transfomers.ipynb).
