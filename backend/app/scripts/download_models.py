"""Pre-download the configured embedding model into the local Hugging Face cache.

Usage (from backend/):  python -m app.scripts.download_models

Run once during setup so the first factory run does not stall on a ~90 MB
download, and so the real-model tests are not skipped.
"""

import time

from app.core.config import get_settings
from app.services.retrieval.embeddings import SentenceTransformerEmbedder, is_model_cached


def main() -> None:
    settings = get_settings()
    model = settings.embedding_model
    print(f"Embedding model: {model}")
    print(f"Already cached:  {is_model_cached(model)}")

    started = time.perf_counter()
    embedder = SentenceTransformerEmbedder(model, device=settings.embedding_device)
    vector = embedder.embed(["ForgeAI embedding warm-up"])[0]
    print(f"Loaded in {time.perf_counter() - started:.1f}s - dimension {vector.shape[0]}, norm {float((vector**2).sum()) ** 0.5:.3f}")


if __name__ == "__main__":
    main()
