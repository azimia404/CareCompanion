"""Превращает текст в векторы (эмбеддинги), чтобы искать фрагменты по смыслу."""
from __future__ import annotations

import hashlib
import math
import re

import config


class SentenceTransformerEmbedder:
    """Настоящая модель эмбеддингов. Работает у вас на компьютере.

    При первом запуске скачивает модель (около 0,5 ГБ), потом работает без интернета.
    multilingual-e5-small хорошо понимает русский.
    """

    def __init__(self, model_name: str):
        # Импорт здесь, чтобы проверочный режим "hash" работал без тяжёлых библиотек
        from sentence_transformers import SentenceTransformer

        self.name = model_name
        self.model = SentenceTransformer(model_name)
        # Модели семейства e5 ждут приставки "query: " (вопрос) и "passage: " (текст)
        is_e5 = "e5" in model_name.lower()
        self.query_prefix = "query: " if is_e5 else ""
        self.passage_prefix = "passage: " if is_e5 else ""

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        vectors = self.model.encode(
            [self.passage_prefix + text for text in texts],
            batch_size=32,
            normalize_embeddings=True,
            show_progress_bar=len(texts) > 64,
        )
        return vectors.tolist()

    def embed_query(self, text: str) -> list[float]:
        vector = self.model.encode([self.query_prefix + text], normalize_embeddings=True)[0]
        return vector.tolist()


class HashEmbedder:
    """Упрощённые «векторы» по совпадению слов.

    Только для проверки, что проект запускается: смысл текста не понимает.
    """

    def __init__(self, dim: int = 512):
        self.name = "hash"
        self.dim = dim

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        for word in re.findall(r"\w+", text.lower().replace("ё", "е")):
            stem = word[:5]  # грубая замена стемминга: «бабушка», «бабушки» → «бабуш»
            index = int(hashlib.md5(stem.encode("utf-8")).hexdigest(), 16) % self.dim
            vector[index] += 1.0
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


def get_embedder(model_name: str | None = None):
    name = model_name or config.EMBEDDING_MODEL
    if name == "hash":
        return HashEmbedder()
    return SentenceTransformerEmbedder(name)
