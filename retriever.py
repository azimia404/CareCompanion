"""Поиск подходящих фрагментов в векторной базе (буква R в RAG)."""
from __future__ import annotations

from dataclasses import dataclass

import chromadb

import config
from embeddings import get_embedder


@dataclass
class Fragment:
    text: str
    source: str
    page: int | None
    score: float  # похожесть на вопрос: чем ближе к 1, тем лучше
    query: str = ""  # по какому запросу нашёлся (видно в /debug)

    def label(self) -> str:
        return f"{self.source}, стр. {self.page}" if self.page else self.source


class Retriever:
    def __init__(self, embedder=None, db_dir=None):
        client = chromadb.PersistentClient(path=str(db_dir or config.DB_DIR))
        try:
            self.collection = client.get_collection(config.COLLECTION_NAME)
        except Exception as error:
            raise RuntimeError("База знаний не найдена. Сначала запустите: python ingest.py") from error
        self.embedder = embedder or get_embedder()
        built_with = (self.collection.metadata or {}).get("embedding_model")
        if built_with and built_with != self.embedder.name:
            raise RuntimeError(
                f"База собрана моделью «{built_with}», а сейчас выбрана «{self.embedder.name}». "
                "Запустите python ingest.py заново."
            )

    def search(self, query: str, k: int | None = None) -> list[Fragment]:
        total = self.collection.count()
        if total == 0:
            return []
        result = self.collection.query(
            query_embeddings=[self.embedder.embed_query(query)],
            n_results=min(k or config.TOP_K, total),
            include=["documents", "metadatas", "distances"],
        )
        fragments = []
        for text, meta, distance in zip(result["documents"][0], result["metadatas"][0], result["distances"][0]):
            score = 1.0 - float(distance)  # в базе косинусное расстояние: похожесть = 1 − расстояние
            if score < config.MIN_SIMILARITY:
                continue
            page = int(meta.get("page") or 0) or None
            fragments.append(Fragment(text=text, source=str(meta.get("source", "")), page=page,
                                      score=score, query=query))
        return fragments

    def search_many(self, queries: list[str], k: int | None = None) -> list[Fragment]:
        """Ищет по нескольким вариантам вопроса и оставляет k самых похожих фрагментов без повторов."""
        k = k or config.TOP_K
        best: dict[tuple, Fragment] = {}
        for query in queries:
            for fragment in self.search(query, k):
                key = (fragment.source, fragment.page, fragment.text)
                if key not in best or fragment.score > best[key].score:
                    best[key] = fragment  # один фрагмент нашёлся по разным запросам — берём лучшую похожесть
        return sorted(best.values(), key=lambda fragment: fragment.score, reverse=True)[:k]
