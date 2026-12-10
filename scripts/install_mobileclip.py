#!/usr/bin/env python3
"""Install Apple's pinned MobileCLIP-S0 Core ML encoders and CLIP tokenizer weights."""
from pathlib import Path
import shutil
import tempfile
from urllib.request import urlopen

from download_models import default_dest, sha256

REPO = "https://huggingface.co/apple/coreml-mobileclip/resolve/3e0a7bfb9fe83da8a3efaa3fd8f7df24214bb947/"
TOKENIZER = "https://raw.githubusercontent.com/openai/CLIP/a1d071733d7111c9c014f024669f959182114e33/clip/bpe_simple_vocab_16e6.txt.gz"
FILES = {
    "image": ("fe07dde983dae92c1799132816ce55f9ff8487f2681b530abf7222025aa27fa4",
              "2c1afa132c41c6535817cc67894bd7484bc2cbd084ed5e2f12b24f611af17591",
              "87d8f63997bbd2f38ba7defeaaa2c571928bdece56aa9629542198b3ce906ed6"),
    "text": ("a7cb0864a627468a953afd107262097ad74a0fcf82e49df7e00b9c86385bb7db",
             "81eba836ff4dbc8ae021d70006288b533ba7eed3c2973d245b0d5ea047305bfd",
             "34723e51445b2630106e94e1fdbebed80e7676b404fb839f4eb9bec97bdcad68"),
}
DEST = default_dest() / "mobileclip-s0"


def install(origin: str, dest: Path, digest: str) -> None:
    if dest.is_file() and sha256(dest) == digest:
        return
    print(f"Downloading {dest.name} for {dest.parent.name}", flush=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        part = Path(temp) / dest.name
        with urlopen(origin, timeout=90) as source, part.open("wb") as out:
            shutil.copyfileobj(source, out)
        if sha256(part) != digest:
            raise ValueError(f"Checksum mismatch: {dest}")
        part.replace(dest)


if __name__ == "__main__":
    for kind, (manifest, model, weights) in FILES.items():
        package = f"mobileclip_s0_{kind}.mlpackage"
        for name, digest in (("Manifest.json", manifest), ("Data/com.apple.CoreML/model.mlmodel", model),
                             ("Data/com.apple.CoreML/weights/weight.bin", weights)):
            install(f"{REPO}{package}/{name}", DEST / package / name, digest)
    install(TOKENIZER, DEST / "bpe.gz", "924691ac288e54409236115652ad4aa250f48203de50a9e4722a6ecd48d6804a")
    print(f"MobileCLIP ready in {DEST}")
