"""Load the project's CLIP model without Windows safetensors memory mapping."""

from __future__ import annotations

import sys
from pathlib import Path


def load_model(model_name: str, pretrained: str):
    import open_clip

    if sys.platform != "win32":
        return open_clip.create_model_and_transforms(model_name, pretrained=pretrained)

    # Windows can raise an uncatchable native access violation in the mmap
    # safetensors loader. The pread backend avoids mmap and a full-file bytes copy.
    # Keep the tag when creating transforms so normalization matches the weights.
    from open_clip.pretrained import download_pretrained, get_pretrained_cfg
    from safetensors.torch import load_file

    config = get_pretrained_cfg(model_name, pretrained)
    if not config:
        raise ValueError(f"Unknown pretrained model: {model_name}:{pretrained}")
    checkpoint = Path(download_pretrained(config))
    if checkpoint.suffix != ".safetensors":
        return open_clip.create_model_and_transforms(model_name, pretrained=pretrained)
    model, training, inference = open_clip.create_model_and_transforms(
        model_name, pretrained=pretrained, load_weights=False,
    )
    state = load_file(checkpoint, backend="pread")
    model.load_state_dict(state, strict=True)
    print(f"Loaded pretrained weights for {model_name}:{pretrained} using the Windows pread reader.", flush=True)
    return model, training, inference
