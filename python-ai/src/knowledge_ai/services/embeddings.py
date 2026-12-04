import math
from collections.abc import Sequence
from threading import Lock
from typing import Protocol

from fastembed import TextEmbedding

from knowledge_ai.config import settings
from knowledge_ai.embedding_config import EMBEDDING_DIMENSION, EMBEDDING_MODEL_NAME


class EmbeddingProvider(Protocol):
    model_name: str
    dimension: int

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class FastEmbedProvider:
    model_name = EMBEDDING_MODEL_NAME
    dimension = EMBEDDING_DIMENSION

    def __init__(self) -> None:
        self._model: TextEmbedding | None = None
        self._model_lock = Lock()

    def _get_model(self) -> TextEmbedding:
        if self._model is None:
            with self._model_lock:
                if self._model is None:
                    self._model = TextEmbedding(
                        model_name=self.model_name,
                        cache_dir=str(settings.embedding_cache_dir),
                    )
        return self._model

    def _embed(
        self,
        texts: Sequence[str],
        *,
        is_query: bool = False,
    ) -> list[list[float]]:
        if not texts:
            return []
        if any(not text.strip() for text in texts):
            raise ValueError("Embedding input text must not be empty.")

        model = self._get_model()
        raw_vectors = (
            model.query_embed(list(texts))
            if is_query
            else model.embed(list(texts))
        )
        vectors = [
            [float(value) for value in vector]
            for vector in raw_vectors
        ]
        if len(vectors) != len(texts):
            raise RuntimeError("Embedding provider returned an unexpected result count.")
        if any(len(vector) != self.dimension for vector in vectors):
            raise RuntimeError(
                f"Embedding provider must return vectors with {self.dimension} values."
            )
        if any(not math.isfinite(value) for vector in vectors for value in vector):
            raise RuntimeError("Embedding provider returned a non-finite value.")
        return vectors

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return self._embed(texts)

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text], is_query=True)[0]


_default_provider = FastEmbedProvider()


def get_embedding_provider() -> EmbeddingProvider:
    return _default_provider
