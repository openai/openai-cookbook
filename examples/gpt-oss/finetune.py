"""Plan or run parameter-efficient fine-tuning of gpt-oss-20b."""

import argparse
from pathlib import Path

MODEL = "openai/gpt-oss-20b"
DATASET = "HuggingFaceH4/Multilingual-Thinking"
TARGETS = [
    f"{layer}.mlp.experts.{projection}"
    for layer in (7, 15, 23)
    for projection in ("gate_up_proj", "down_proj")
]


def train(directory, max_steps):
    if directory.exists():
        raise FileExistsError(
            "Choose a new output directory to protect existing adapters."
        )
    from datasets import load_dataset
    from transformers import AutoTokenizer

    dataset = load_dataset(DATASET, split="train")
    tokenizer = AutoTokenizer.from_pretrained(MODEL)
    if "messages" not in dataset.column_names:
        raise ValueError("Expected a conversational dataset.")
    import torch
    from transformers import AutoModelForCausalLM, Mxfp4Config

    quantization_config = Mxfp4Config(dequantize=True)
    model_kwargs = dict(
        attn_implementation="eager",
        torch_dtype=torch.bfloat16,
        quantization_config=quantization_config,
        use_cache=False,
        device_map="auto",
    )

    model = AutoModelForCausalLM.from_pretrained("openai/gpt-oss-20b", **model_kwargs)

    from peft import LoraConfig, get_peft_model

    peft_config = LoraConfig(
        r=8, lora_alpha=16, target_modules="all-linear", target_parameters=TARGETS
    )
    peft_model = get_peft_model(model, peft_config)
    peft_model.print_trainable_parameters()

    from trl import SFTConfig

    training_args = SFTConfig(
        learning_rate=2e-4,
        gradient_checkpointing=True,
        num_train_epochs=1,
        logging_steps=1,
        per_device_train_batch_size=4,
        gradient_accumulation_steps=4,
        max_length=2048,
        warmup_ratio=0.03,
        lr_scheduler_type="cosine_with_min_lr",
        lr_scheduler_kwargs={"min_lr_rate": 0.1},
        output_dir=str(directory),
        max_steps=max_steps,
        report_to="none",
        push_to_hub=False,
    )

    from trl import SFTTrainer

    trainer = SFTTrainer(
        model=peft_model,
        args=training_args,
        train_dataset=dataset,
        processing_class=tokenizer,
    )
    trainer.train()

    trainer.save_model(training_args.output_dir)
    tokenizer.save_pretrained(directory)


def evaluate(directory, language):
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer, Mxfp4Config

    tokenizer = AutoTokenizer.from_pretrained(MODEL)
    base = AutoModelForCausalLM.from_pretrained(
        MODEL,
        device_map="auto",
        torch_dtype="auto",
        attn_implementation="eager",
        quantization_config=Mxfp4Config(dequantize=True),
    )
    model = PeftModel.from_pretrained(base, directory).eval()
    for question in (
        "¿Cuál es la capital de Australia?",
        "What is the national symbol of Canada?",
    ):
        messages = [
            {"role": "system", "content": f"reasoning language: {language}"},
            {"role": "user", "content": question},
        ]
        inputs = tokenizer.apply_chat_template(
            messages, add_generation_prompt=True, return_tensors="pt", return_dict=True
        ).to(model.device)
        outputs = model.generate(
            **inputs, max_new_tokens=512, do_sample=True, temperature=0.6
        )
        print(
            tokenizer.decode(
                outputs[0, inputs["input_ids"].shape[1] :], skip_special_tokens=False
            )
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=["plan", "train", "evaluate"], default="plan", nargs="?"
    )
    parser.add_argument(
        "--output", type=Path, default=Path("gpt-oss-20b-multilingual-reasoner")
    )
    parser.add_argument("--language", default="German")
    parser.add_argument("--max-steps", type=int, default=-1)
    args = parser.parse_args()
    if args.max_steps < 1 and args.max_steps != -1:
        parser.error("Use positive steps or -1 for one epoch.")
    if args.action == "plan":
        print(MODEL, DATASET, "LoRA rank 8", *TARGETS, sep="\n")
        return
    if (
        args.action == "evaluate"
        and not (args.output / "adapter_config.json").is_file()
    ):
        parser.error("Provide the local adapter directory with --output.")
    import torch

    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        parser.error("Use a CUDA GPU with bfloat16 support.")
    if args.action == "train":
        train(args.output, args.max_steps)
    else:
        evaluate(args.output, args.language)


if __name__ == "__main__":
    main()
