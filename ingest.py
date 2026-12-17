"""Загружает методички из папки knowledge/ в векторную базу.

Запуск:  python ingest.py
Запускайте заново каждый раз, когда добавили, удалили или изменили файлы.

Что происходит:
1. Читаем PDF, DOCX, TXT и MD.
2. Режем текст на фрагменты примерно по CHUNK_SIZE символов (по абзацам).
3. Для каждого фрагмента считаем вектор (эмбеддинг).
4. Сохраняем фрагменты, векторы и источник (файл, страница) в базу Chroma.
"""
from __future__ import annotations

import hashlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import chromadb

import config
from embeddings import get_embedder

SUPPORTED = {".pdf", ".docx", ".txt", ".md"}
MIN_CHUNK_CHARS = 40  # обрывки короче (номера страниц, колонтитулы) не сохраняем


@dataclass
class Section:
    text: str
    page: int | None  # номер страницы для PDF


@dataclass
class Chunk:
    text: str
    source: str
    page: int | None


def title_from_path(path: Path) -> str:
    """«Памятка_для_родственников.pdf» → «Памятка для родственников». Это имя бот покажет как источник."""
    return re.sub(r"_+", " ", path.stem).strip()


def clean(text: str) -> str:
    text = text.replace("\r", "\n").replace("­", "")  # мягкие переносы
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)          # слова, разорванные переносом строки
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def read_pdf(path: Path) -> list[Section]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    sections = []
    for number, page in enumerate(reader.pages, start=1):
        text = clean(page.extract_text() or "")
        if text:
            sections.append(Section(text, number))
    return sections


def read_docx(path: Path) -> list[Section]:
    import docx

    document = docx.Document(str(path))
    paragraphs = []
    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style = (paragraph.style.name if paragraph.style is not None else "") or ""
        if style.lower().startswith(("heading", "заголовок", "title")):
            text = "## " + text  # заголовки помогают резать текст по темам
        paragraphs.append(text)
    for table in document.tables:
        for row in table.rows:
            cells: list[str] = []
            for cell in row.cells:
                value = cell.text.strip()
                if value and (not cells or cells[-1] != value):  # объединённые ячейки повторяются
                    cells.append(value)
            if cells:
                paragraphs.append(" | ".join(cells))
    return [Section(clean("\n\n".join(paragraphs)), None)]


def read_text(path: Path) -> list[Section]:
    return [Section(clean(path.read_text(encoding="utf-8", errors="ignore")), None)]


def read_file(path: Path) -> list[Section]:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return read_pdf(path)
    if suffix == ".docx":
        return read_docx(path)
    return read_text(path)


def split_long(paragraph: str, size: int) -> list[str]:
    """Режет слишком длинный абзац по предложениям."""
    sentences = re.split(r"(?<=[.!?…])\s+", paragraph)
    parts: list[str] = []
    current = ""
    for sentence in sentences:
        if len(sentence) > size:  # «предложение» без точек — режем по длине
            if current:
                parts.append(current)
                current = ""
            parts.extend(sentence[i:i + size] for i in range(0, len(sentence), size))
            continue
        if current and len(current) + 1 + len(sentence) > size:
            parts.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        parts.append(current)
    return parts


def is_heading(paragraph: str) -> bool:
    return paragraph.startswith("#")


def chunk_text(text: str, size: int, overlap: int) -> list[str]:
    """Собирает абзацы во фрагменты примерно по size символов с перекрытием overlap.

    Каждый заголовок (строка с #) начинает новый фрагмент, чтобы одна тема не смешивалась с другой.
    """
    paragraphs: list[str] = []
    for block in re.split(r"\n\s*\n", text):
        for paragraph in re.split(r"\n(?=#)", block):  # заголовок без пустой строки перед ним
            paragraph = paragraph.strip()
            if paragraph:
                paragraphs.extend(split_long(paragraph, size) if len(paragraph) > size else [paragraph])

    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        if is_heading(paragraph) and current:
            chunks.append(current)  # новая тема — новый фрагмент, без перекрытия
            current = paragraph
            continue
        if current and len(current) + 2 + len(paragraph) > size:
            chunks.append(current)
            tail = current[-overlap:] if overlap > 0 else ""
            if " " in tail:  # перекрытие начинаем с целого слова
                tail = tail[tail.index(" ") + 1:]
            current = f"{tail}\n\n{paragraph}" if tail else paragraph
        else:
            current = f"{current}\n\n{paragraph}" if current else paragraph
    if current:
        chunks.append(current)
    return chunks


def build_chunks(path: Path) -> list[Chunk]:
    title = title_from_path(path)
    chunks = []
    for section in read_file(path):
        for text in chunk_text(section.text, config.CHUNK_SIZE, config.CHUNK_OVERLAP):
            if len(text) >= MIN_CHUNK_CHARS:
                chunks.append(Chunk(text, title, section.page))
    return chunks


def find_files() -> list[Path]:
    if not config.KNOWLEDGE_DIR.exists():
        return []
    return sorted(
        path for path in config.KNOWLEDGE_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() in SUPPORTED and not path.name.startswith((".", "~$"))
    )


def main() -> None:
    files = find_files()
    if not files:
        print(f"В папке {config.KNOWLEDGE_DIR} нет файлов. Положите туда методички (PDF, DOCX, TXT, MD).")
        sys.exit(1)

    print("Читаю файлы:")
    chunks: list[Chunk] = []
    for path in files:
        try:
            file_chunks = build_chunks(path)
        except Exception as error:  # битый файл не должен ронять всю загрузку
            print(f"  ! {path.name}: не удалось прочитать ({error})")
            continue
        if not file_chunks:
            print(f"  ! {path.name}: текст не найден — возможно, это скан, нужен файл с текстом")
            continue
        print(f"  {path.name}: {len(file_chunks)} фрагм.")
        chunks.extend(file_chunks)

    if not chunks:
        print("Нет текста для загрузки.")
        sys.exit(1)

    print(f"Считаю векторы для {len(chunks)} фрагментов (модель {config.EMBEDDING_MODEL})...")
    embedder = get_embedder()
    vectors = embedder.embed_passages([chunk.text for chunk in chunks])

    config.DB_DIR.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(config.DB_DIR))
    existing = [getattr(c, "name", c) for c in client.list_collections()]
    if config.COLLECTION_NAME in existing:
        client.delete_collection(config.COLLECTION_NAME)  # пересобираем базу целиком
    collection = client.create_collection(
        config.COLLECTION_NAME,
        configuration={"hnsw": {"space": "cosine"}},
        metadata={"embedding_model": embedder.name},
        embedding_function=None,  # векторы считаем сами
    )

    ids = [hashlib.sha1(f"{c.source}|{c.page}|{i}".encode("utf-8")).hexdigest() for i, c in enumerate(chunks)]
    metadatas = [{"source": c.source, "page": c.page or 0} for c in chunks]
    batch = 500
    for start in range(0, len(chunks), batch):
        end = start + batch
        collection.add(
            ids=ids[start:end],
            documents=[c.text for c in chunks[start:end]],
            embeddings=vectors[start:end],
            metadatas=metadatas[start:end],
        )
    print(f"Готово: {collection.count()} фрагментов в базе {config.DB_DIR}")


if __name__ == "__main__":
    main()
