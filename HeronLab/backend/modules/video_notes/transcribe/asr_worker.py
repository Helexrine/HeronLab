"""Whisper worker. Runs inside the external venv, so it must not import anything from HeronLab.

    python -I asr_worker.py <audio> <out.json> --model large-v3 --model-dir DIR --device cuda

Whisper's own progress bar goes to stderr. The result is written to <out.json>.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

ZH_PROMPT = "以下是普通话的句子，请使用简体中文转写。"
PROMPT_ECHOES = (ZH_PROMPT, "以下是普通话的句子", "请使用简体中文转写。", "请使用简体中文转写")
# Stock phrases Whisper invents over music or silence.
ARTIFACTS = ("请不吝点赞", "订阅转发", "打赏支持", "明镜与点点", "字幕由Amara", "Amara.org",
             "优优独播剧场", "中文字幕提供", "感谢观看", "谢谢观看")


def clean_segments(raw: list[dict]) -> list[dict]:
    segments = []
    for seg in raw:
        text = str(seg["text"])
        for echo in PROMPT_ECHOES:
            text = text.replace(echo, "")
        text = text.strip()
        if not text or (len(text) < 40 and any(a in text for a in ARTIFACTS)):
            continue
        if seg.get("no_speech_prob", 0) > 0.8 and len(text) < 8:
            continue
        segments.append({
            "start": round(float(seg["start"]), 3),
            "end": round(float(seg["end"]), 3),
            "text": text,
            "words": [
                {"w": w.get("word", ""), "start": round(float(w.get("start", 0)), 3),
                 "end": round(float(w.get("end", 0)), 3)}
                for w in seg.get("words") or []
            ],
        })
    return segments


def is_gpu_failure(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(word in text for word in ("cuda", "cudnn", "out of memory", "nvml"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("audio")
    ap.add_argument("out")
    ap.add_argument("--model", required=True)
    ap.add_argument("--model-dir", required=True)
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--language", default="")
    ap.add_argument("--word-timestamps", action="store_true")
    args = ap.parse_args()

    import torch
    import whisper

    # Whisper only knows its own models by name; others, such as fine-tuned ones, by their file.
    name = args.model
    if name not in whisper.available_models():
        name = os.path.join(args.model_dir, f"{name}.pt")

    def run(device: str) -> dict:
        model = whisper.load_model(name, device=device, download_root=args.model_dir)
        options = {"language": args.language} if args.language else {}
        if args.language in ("", "zh"):
            options["initial_prompt"] = ZH_PROMPT
        return model.transcribe(
            args.audio,
            fp16=device == "cuda",  # the only GPU precision switch Whisper has
            verbose=False,
            word_timestamps=args.word_timestamps,
            condition_on_previous_text=False,
            no_speech_threshold=0.6,
            compression_ratio_threshold=2.4,
            **options,
        )

    warnings = []
    device = args.device
    if device == "cuda" and not torch.cuda.is_available():
        device = "cpu"
        warnings.append("No usable GPU was found; the CPU was used, which is much slower.")
    failure = None
    try:
        result = run(device)
    except Exception as exc:
        if device != "cuda" or not is_gpu_failure(exc):
            raise
        failure = str(exc)
    if failure is not None:  # outside the handler, so the failed model can be freed
        print(f"HERON_GPU_FAILED {failure}".replace("\n", " "), file=sys.stderr, flush=True)
        torch.cuda.empty_cache()
        device = "cpu"
        warnings.append(
            "The GPU failed, probably because other programs use its memory; the CPU was used. "
            "Close them or lower the local model's -ngl before the next run."
        )
        result = run(device)

    payload = {
        "segments": clean_segments(result.get("segments") or []),
        "language": result.get("language", ""),
        "model": args.model,
        "device": device,
        "warnings": warnings,
    }
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
