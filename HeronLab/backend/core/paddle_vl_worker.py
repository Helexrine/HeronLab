"""Keep PaddleOCR-VL loaded and recognize the files it is asked for.

Executed by the Python of the PaddleOCR-VL installation, not by HeronLab, so it
must not import anything from HeronLab. The installation itself is left alone;
temporary files go next to the output.

Requests arrive on stdin, one JSON object per line: {"input": ..., "output": ...}.
Every answer line starts with "HERON ". The process ends when stdin closes or
when HeronLab is gone.
"""
import argparse
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path


def emit(**data):
    # The leading newline keeps the marker at the start of a line after native prints.
    print("\nHERON " + json.dumps(data, ensure_ascii=False), flush=True)


def exit_with(parent):
    """End this process as soon as HeronLab does, also in the middle of a page."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        handle = kernel32.OpenProcess(0x00100000, False, parent)  # SYNCHRONIZE
        if handle:
            kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)
            os._exit(0)
        return
    while True:
        try:
            os.kill(parent, 0)
        except OSError:
            os._exit(0)
        time.sleep(1)


def use_temp(out):
    temp = out / "tmp"
    temp.mkdir(parents=True, exist_ok=True)
    os.environ.update(TEMP=str(temp), TMP=str(temp))
    tempfile.tempdir = str(temp)


def recognize(pipeline, source, out):
    pages = []
    for index, result in enumerate(pipeline.predict_iter(str(source))):
        markdown = result._to_markdown(pretty=False)["markdown_texts"]
        pages.append(
            {
                "width": result["width"],
                "height": result["height"],
                "markdown": markdown,
                "blocks": [
                    {"label": b.label, "bbox": [float(v) for v in b.bbox], "content": b.content}
                    for b in result["parsing_res_list"]
                ],
            }
        )
        emit(stage="page", current=index + 1, total=result["page_count"] or 1)
    (out / "paddle_pages.json").write_text(json.dumps(pages, ensure_ascii=False), encoding="utf-8")
    emit(stage="done", total=len(pages))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--parent", type=int, required=True)
    args = parser.parse_args()
    root = Path(args.root)
    threading.Thread(target=exit_with, args=(args.parent,), daemon=True).start()
    use_temp(Path(args.output))
    os.environ.update(
        PADDLE_PDX_CACHE_HOME=str(root / "cache" / "paddlex"),
        HF_HOME=str(root / "cache" / "hf"),
        MODELSCOPE_CACHE=str(root / "cache" / "modelscope"),
        PADDLE_HOME=str(root / "cache" / "paddle"),
        HF_HUB_OFFLINE="1",
        PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK="True",
    )
    emit(stage="loading")
    from paddleocr import PaddleOCRVL

    pipeline = PaddleOCRVL(
        pipeline_version="v1.8",
        layout_detection_model_dir=str(root / "models" / "PP-DocLayoutV4"),
        vl_rec_model_dir=str(root / "models" / "PaddleOCR-VL-1.8"),
    )
    for line in iter(sys.stdin.readline, ""):
        request = json.loads(line)
        out = Path(request["output"])
        use_temp(out)
        recognize(pipeline, request["input"], out)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
