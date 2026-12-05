"""Train a LoRA adapter on the author's pairs (QLoRA), evaluate it on held-out pairs, activate it or roll back.

Run with the engine environment:   .venv\\Scripts\\python -m texthumanizer.engine.train
"""
from __future__ import annotations

import argparse
import json
import sys
import time

from ..voice import analyse_voice, traits_line
from . import TRAIN_MIN, engine_home, jev
from .evaluate import run as evaluate, should_activate
from .guard import CopyGuard
from .model import chat_messages, load
from .store import Store


def train_adapter(train_pairs: list, out_dir, epochs: float, max_steps: int):
    from datasets import Dataset
    from peft import LoraConfig, prepare_model_for_kbit_training
    from trl import SFTConfig, SFTTrainer

    model, tok = load(for_training=True)
    model = prepare_model_for_kbit_training(model)
    data = Dataset.from_list([{"messages": chat_messages(p["ai_text"], p["my_text"])} for p in train_pairs])
    cfg = SFTConfig(
        output_dir=str(out_dir / "run"), num_train_epochs=epochs, max_steps=max_steps,
        per_device_train_batch_size=1, gradient_accumulation_steps=8, learning_rate=2e-4,
        lr_scheduler_type="cosine", warmup_steps=5, logging_steps=5, save_strategy="no", report_to="none",
        bf16=True, optim="paged_adamw_8bit", gradient_checkpointing=True, max_length=512,
        assistant_only_loss=True,        # learn to produce the author's side only, not the AI-sounding input
    )
    lora = LoraConfig(r=16, lora_alpha=32, lora_dropout=0.05, task_type="CAUSAL_LM",
                      target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"])
    trainer = SFTTrainer(model=model, train_dataset=data, args=cfg, peft_config=lora, processing_class=tok)
    trainer.train()
    trainer.model.save_pretrained(str(out_dir))
    return trainer.model, tok


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--epochs", type=float, default=3)
    ap.add_argument("--max-steps", type=int, default=-1, help="stop early (for a smoke test)")
    ap.add_argument("--jev", action="store_true",
                    help="also ask Jev (TypeSafe cloud) to judge the held-out rewrites; sends those paragraphs")
    ap.add_argument("--allow-small", action="store_true", help=f"train with fewer than {TRAIN_MIN} pairs (testing only)")
    a = ap.parse_args(argv)

    store = Store()
    train_pairs, eval_pairs = store.pairs("train"), store.pairs("eval")
    if len(train_pairs) < TRAIN_MIN and not a.allow_small:
        print(f"Not trained: {len(train_pairs)} training pairs, {TRAIN_MIN} needed. With fewer, the adapter would "
              "memorise your text instead of learning your style.")
        return 2
    unseen = store.eval_is_unseen_topics()
    if not eval_pairs:                       # too few documents to hold one out: hold out the last pairs instead
        k = max(2, len(train_pairs) // 7)
        train_pairs, eval_pairs = train_pairs[:-k], train_pairs[-k:]
    print(f"Training on {len(train_pairs)} pairs; evaluating on {len(eval_pairs)} held-out pairs "
          f"({'from documents never trained on' if unseen else 'NOT unseen topics: add more documents'}).", flush=True)

    held_out = {p["my_text"] for p in eval_pairs}
    own = [t for t in store.corpus() if t not in held_out]        # what the adapter could have memorised
    guard = CopyGuard(own)

    out_dir = engine_home() / "adapters" / time.strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    model, tok = train_adapter(train_pairs, out_dir, a.epochs, a.max_steps)
    print("Evaluating the new adapter...", flush=True)
    model.eval()
    new = evaluate(model, tok, eval_pairs, own, guard)
    del model
    import torch
    torch.cuda.empty_cache()

    active = store.active_adapter()
    print(f"Evaluating the {'adapter in use' if active else 'base model'} for comparison...", flush=True)
    ref_model, tok = load(active["path"] if active else None)
    ref = evaluate(ref_model, tok, eval_pairs, own, guard)

    ok, reason = should_activate(new, ref)
    samples = {"new": new.pop("samples"), "reference": ref.pop("samples")}
    (out_dir / "samples.json").write_text(json.dumps(samples, ensure_ascii=False, indent=1), encoding="utf-8")
    report = {"new": new, "reference": ref, "unseen_topics": unseen}
    if a.jev:
        if not jev.available():
            print(f"Jev: no key at {jev.KEY_FILE}; skipped.", flush=True)
        else:
            style = traits_line(analyse_voice("\n\n".join(own)))      # measurements only, never the author's text
            print("Asking Jev (second opinion, advice only)...", flush=True)
            report["jev"] = {k: jev.review(v, style) for k, v in samples.items()}
            for k, r in report["jev"].items():
                print(f"Jev on {k}: meaning {r['meaning']}, plainer {r['plain']}, style fit {r['style']} | "
                      f"controls {r['controls_ok']}{'' if r['trusted'] else ' -> NOT trusted, ignore these scores'}"
                      + (f" | errors: {r['errors']}" if r["errors"] else ""), flush=True)
    adapter_id = store.add_adapter(out_dir, len(train_pairs), report, reason)
    if ok:
        store.activate(adapter_id)
    print(f"new: {new}\nreference: {ref}")
    print(("New adapter is now in use. " if ok else "Kept the previous model (rollback). ") + reason, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
