"""Run PaddleOCR-VL on a PDF or image, one progress line per page.

Executed by the Python of the PaddleOCR-VL installation, not by HeronLab, so it
must not import anything from HeronLab. The installation itself is left alone;
temporary files go next to the output.
"""
import argparse
import json
import os
import sys
from pathlib import Path


def emit(**data):
    print("HERON " + json.dumps(data, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    root, out = Path(args.root), Path(args.output)
    temp = out / "tmp"
    temp.mkdir(parents=True, exist_ok=True)
    os.environ.update(
        PADDLE_PDX_CACHE_HOME=str(root / "cache" / "paddlex"),
        HF_HOME=str(root / "cache" / "hf"),
        MODELSCOPE_CACHE=str(root / "cache" / "modelscope"),
        PADDLE_HOME=str(root / "cache" / "paddle"),
        TEMP=str(temp),
        TMP=str(temp),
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
    pages = []
    for index, result in enumerate(pipeline.predict_iter(str(args.input))):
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


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
