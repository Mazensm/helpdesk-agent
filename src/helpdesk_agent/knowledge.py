"""A small, dependency-free BM25 search over Markdown knowledge base articles."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

_WORD = re.compile(r"[a-z0-9]+")
_PSEUDONYM = re.compile(r"<[A-Z_]+_\d+>")
_STOP = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "but",
        "by",
        "can",
        "do",
        "for",
        "from",
        "has",
        "have",
        "i",
        "i'm",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "my",
        "me",
        "of",
        "on",
        "or",
        "our",
        "so",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "this",
        "to",
        "was",
        "we",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "will",
        "with",
        "you",
        "your",
        "not",
        "no",
        "can't",
        "cannot",
        "dont",
        "don't",
        "get",
        "got",
        "just",
        "now",
        "please",
        "help",
        "hi",
        "hello",
        "thanks",
    ]
)


def tokenize(text: str) -> list[str]:
    # Pseudonym tokens (<EMAIL_1>) carry no meaning for search; drop them before matching.
    words = _WORD.findall(_PSEUDONYM.sub(" ", text).lower().replace("wi-fi", "wifi"))
    return [_stem(w) for w in words if w not in _STOP and len(w) > 1]


def _stem(word: str) -> str:
    # Light suffix stripping so "printing"/"printer"/"prints" meet; deliberately conservative.
    for suffix in ("ing", "ers", "er", "ed", "es", "s"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


@dataclass(frozen=True)
class Article:
    id: str
    title: str
    body: str

    @property
    def summary(self) -> str:
        """First paragraph after the title: the short answer."""
        paragraphs = [p.strip() for p in self.body.split("\n\n") if p.strip() and not p.startswith("#")]
        return paragraphs[0] if paragraphs else ""


@dataclass(frozen=True)
class Hit:
    article: Article
    score: float


class KnowledgeBase:
    def __init__(self, articles: list[Article], k1: float = 1.4, b: float = 0.75) -> None:
        self.articles = articles
        self.k1, self.b = k1, b
        # Titles count twice: they're the best summary of what an article is about.
        self._docs = [Counter(tokenize(a.title) * 2 + tokenize(a.body)) for a in articles]
        self._lengths = [sum(d.values()) for d in self._docs]
        self._avg = sum(self._lengths) / len(self._lengths) if articles else 0.0
        df: Counter[str] = Counter()
        for doc in self._docs:
            df.update(doc.keys())
        n = len(articles)
        self._idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    @classmethod
    def from_directory(cls, path: Path) -> KnowledgeBase:
        articles = []
        for file in sorted(path.glob("*.md")):
            text = file.read_text(encoding="utf-8")
            first = text.splitlines()[0] if text else file.stem
            articles.append(Article(file.stem, first.lstrip("# ").strip(), text))
        return cls(articles)

    def get(self, article_id: str) -> Article | None:
        return next((a for a in self.articles if a.id == article_id), None)

    def search(self, query: str, k: int = 3) -> list[Hit]:
        terms = set(tokenize(query))
        scored = []
        for article, doc, length in zip(self.articles, self._docs, self._lengths, strict=True):
            score = 0.0
            for t in terms:
                tf = doc.get(t, 0)
                if tf:
                    norm = tf * (self.k1 + 1) / (tf + self.k1 * (1 - self.b + self.b * length / self._avg))
                    score += self._idf[t] * norm
            if score > 0:
                scored.append(Hit(article, round(score, 3)))
        scored.sort(key=lambda h: (-h.score, h.article.id))
        return scored[:k]
