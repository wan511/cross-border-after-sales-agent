"""支持热更新的多语言 Hybrid RAG：BM25 + 本地向量相似度 + RRF。"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from time import monotonic

from .language import Language, detect_language


PROJECT_ROOT = Path(__file__).resolve().parents[2]
KNOWLEDGE_DIRECTORY = PROJECT_ROOT / "data" / "knowledge"
SUPPORTED_SUFFIXES = {".md", ".txt"}
MAX_EXCERPT_LENGTH = 280
VECTOR_DIMENSIONS = 384
RRF_K = 60
SOURCE_URL_PATTERN = re.compile(
    r"^(?:官方来源(?:链接)?|Official source|المصدر الرسمي)\s*[:：]\s*(https?://\S+)",
    re.IGNORECASE,
)
# A lexical score just above zero is not evidence that a document answers a
# question.  The value is intentionally conservative: when in doubt, the chat
# layer should hand the conversation to a person rather than cite an unrelated
# policy because of a shared common word.
MIN_BM25_SCORE = 3.0
MIN_RELEVANCE_CORPUS_SIZE = 8
ENGLISH_STOP_WORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "been", "being", "by", "can", "could",
        "did", "do", "does", "for", "from", "how", "i", "in", "into", "is", "it", "me", "my",
        "of", "on", "or", "please", "should", "tell", "that", "the", "these", "this", "those",
        "to", "was", "we", "were", "what", "when", "where", "which", "who", "why", "with",
        "would", "you", "your", "about",
    }
)
ARABIC_STOP_WORDS = frozenset(
    {
        "هل", "ما", "ماذا", "من", "في", "على", "إلى", "عن", "مع", "هذا", "هذه", "ذلك", "تلك",
        "يمكن", "كيف", "متى", "أين", "الذي", "التي", "هو", "هي", "أنا", "نحن", "يرجى",
    }
)
REGULATORY_PATH_MARKERS = ("eu_returns", "eu_legal", "saudi_ecommerce")
REGULATORY_QUERY_MARKERS = (
    "eu ", "european", "legal", "law", "saudi", "欧盟", "法律", "法规", "沙特",
    "الاتحاد", "السعود", "قانون",
)


@dataclass(frozen=True)
class KnowledgeChunk:
    title: str
    section: str
    path: str
    content: str
    language: Language = "zh"
    source_url: str | None = None
    customer_facing: bool = True


@dataclass(frozen=True)
class KnowledgeMatch:
    chunk: KnowledgeChunk
    score: float
    bm25_score: float = 0.0
    vector_score: float = 0.0
    rrf_score: float = 0.0


class KnowledgeDataUnavailableError(RuntimeError):
    """Knowledge files cannot be read as approved UTF-8 source material."""


def _first_title(lines: list[str], fallback: str) -> str:
    for line in lines:
        if line.startswith("# "):
            return line.removeprefix("# ").strip() or fallback
    return fallback


def _official_source_url(lines: list[str]) -> str | None:
    """Return a document-level official source link when the author supplied one."""

    for line in lines:
        match = SOURCE_URL_PATTERN.match(line.strip())
        if match:
            return match.group(1).rstrip(".,;)")
    return None


def _is_customer_facing(lines: list[str]) -> bool:
    """Keep operational templates in the corpus but out of public-chat retrieval."""

    header = "\n".join(lines[:8]).casefold()
    return "禁止直接对客引用" not in header and "not for customer-facing answers" not in header


def _to_excerpt(content: str) -> str:
    normalized = " ".join(content.split())
    return normalized if len(normalized) <= MAX_EXCERPT_LENGTH else f"{normalized[:MAX_EXCERPT_LENGTH].rstrip()}…"


def _tokens(text: str) -> list[str]:
    """英文、阿拉伯语按词切分，中文额外使用双字词，便于可解释 BM25。"""

    normalized = text.casefold()
    tokens: list[str] = []
    # Use Arabic letter ranges rather than the full Arabic Unicode block: the
    # latter also contains punctuation such as ``؟``, which would turn
    # ``ألمانيا؟`` into a different token from ``ألمانيا`` in a document.
    for word in re.findall(r"[a-z0-9]+|[\u0621-\u063a\u0641-\u064a]+", normalized):
        if len(word) >= 2 and word not in ENGLISH_STOP_WORDS and word not in ARABIC_STOP_WORDS:
            tokens.append(word[:-1] if len(word) > 3 and word.endswith("s") else word)
    for phrase in re.findall(r"[\u4e00-\u9fff]+", normalized):
        tokens.extend(phrase if len(phrase) == 1 else (phrase[index : index + 2] for index in range(len(phrase) - 1)))
    # Expand a few high-frequency support intents into terms used by the
    # approved knowledge documents.  This is deterministic retrieval routing,
    # not answer generation: every returned answer still cites the matched
    # source chunk.
    if "多久" in normalized:
        tokens.extend(("时效", "预计", "工作", "作日"))
    if "退货" in normalized and "政策" in normalized:
        tokens.extend(("资格", "申请", "条件"))
    if "how long" in normalized:
        tokens.extend(("shipping", "delivery", "estimate", "business"))
    if "return policy" in normalized:
        tokens.extend(("return", "eligibility", "condition"))
    return tokens


def _vector_tokens(text: str) -> list[str]:
    """无 GPU 的确定性向量化基线，包含词元及文本字符三元组。"""

    compact = re.sub(r"\s+", "", text.casefold())
    trigrams = [compact[index : index + 3] for index in range(max(0, len(compact) - 2))]
    return [*_tokens(text), *trigrams]


def _embedding(text: str) -> dict[int, float]:
    values: dict[int, float] = defaultdict(float)
    for token, count in Counter(_vector_tokens(text)).items():
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=4).digest()
        index = int.from_bytes(digest, "big") % VECTOR_DIMENSIONS
        sign = 1.0 if digest[0] % 2 else -1.0
        values[index] += sign * float(count)
    norm = math.sqrt(sum(value * value for value in values.values()))
    return {index: value / norm for index, value in values.items()} if norm else {}


def _is_regulatory_query(question: str) -> bool:
    normalized = f" {question.casefold()} "
    return any(marker in normalized for marker in REGULATORY_QUERY_MARKERS)


def _is_regulatory_chunk(chunk: KnowledgeChunk) -> bool:
    return any(marker in chunk.path for marker in REGULATORY_PATH_MARKERS)


def _cosine(left: dict[int, float], right: dict[int, float]) -> float:
    return sum(value * right.get(index, 0.0) for index, value in left.items())


class HybridKnowledgeIndex:
    """每次检索比较文件签名；资料变动后下一个请求自动重建索引。"""

    def __init__(self, directory: Path = KNOWLEDGE_DIRECTORY, refresh_interval_seconds: float = 0.0) -> None:
        self._directory = directory
        self._refresh_interval_seconds = max(0.0, refresh_interval_seconds)
        self._last_signature_check = 0.0
        self._lock = RLock()
        self._signature: tuple[tuple[str, int, int], ...] = ()
        self._chunks: list[KnowledgeChunk] = []
        self._term_frequencies: list[Counter[str]] = []
        self._document_frequencies: Counter[str] = Counter()
        self._document_lengths: list[int] = []
        self._vectors: list[dict[int, float]] = []
        self.generation = 0

    def _files(self) -> list[Path]:
        if not self._directory.is_dir():
            return []
        return sorted(
            path
            for path in self._directory.rglob("*")
            if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES
        )

    @staticmethod
    def _current_signature(files: list[Path]) -> tuple[tuple[str, int, int], ...]:
        return tuple((str(path), path.stat().st_mtime_ns, path.stat().st_size) for path in files)

    def _load_chunks(self, files: list[Path]) -> list[KnowledgeChunk]:
        chunks: list[KnowledgeChunk] = []
        for path in files:
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError) as error:
                raise KnowledgeDataUnavailableError(f"知识库文件不可读取：{path.name}") from error
            title = _first_title(lines, path.stem)
            source_url = _official_source_url(lines)
            customer_facing = _is_customer_facing(lines)
            section = title
            section_lines: list[str] = []
            relative = (
                path.relative_to(PROJECT_ROOT).as_posix()
                if path.is_relative_to(PROJECT_ROOT)
                else path.as_posix()
            )
            path_language = next(
                (part for part in path.relative_to(self._directory).parts if part in {"zh", "en", "ar"}),
                None,
            )

            def save_section() -> None:
                content = _to_excerpt("\n".join(section_lines))
                if content:
                    chunks.append(
                        KnowledgeChunk(
                            title=title,
                            section=section,
                            path=relative,
                            content=content,
                            language=path_language or detect_language(f"{title} {section} {content}"),
                            # A catalog can contain several products from
                            # different manufacturers.  Prefer the official
                            # link declared inside the cited section over a
                            # document-wide source link.
                            source_url=_official_source_url(section_lines) or source_url,
                            customer_facing=customer_facing,
                        )
                    )

            for line in lines:
                if line.startswith("# "):
                    continue
                if line.startswith("## "):
                    save_section()
                    section = line.removeprefix("## ").strip() or title
                    section_lines = []
                else:
                    section_lines.append(line)
            save_section()
        return chunks

    def refresh_if_changed(self, force: bool = False) -> None:
        with self._lock:
            now = monotonic()
            if (
                not force
                and self._refresh_interval_seconds
                and now - self._last_signature_check < self._refresh_interval_seconds
            ):
                return
            self._last_signature_check = now
            files = self._files()
            signature = self._current_signature(files)
            if not force and signature == self._signature:
                return
            chunks = self._load_chunks(files)
            term_frequencies = [
                Counter(_tokens(f"{chunk.title} {chunk.section} {chunk.content}")) for chunk in chunks
            ]
            document_frequencies: Counter[str] = Counter()
            document_lengths: list[int] = []
            for frequencies in term_frequencies:
                document_frequencies.update(frequencies.keys())
                document_lengths.append(sum(frequencies.values()))
            vectors = [_embedding(f"{chunk.title} {chunk.section} {chunk.content}") for chunk in chunks]
            # Replace every index component together while locked. Searchers
            # take local references below, so they never observe a half-built index.
            self._signature = signature
            self._chunks = chunks
            self._term_frequencies = term_frequencies
            self._document_frequencies = document_frequencies
            self._document_lengths = document_lengths
            self._vectors = vectors
            self.generation += 1

    def chunks(self) -> list[KnowledgeChunk]:
        self.refresh_if_changed()
        with self._lock:
            return list(self._chunks)

    def search(self, question: str, language: Language | None = None, limit: int = 2) -> list[KnowledgeMatch]:
        self.refresh_if_changed()
        with self._lock:
            chunks = self._chunks
            term_frequencies = self._term_frequencies
            document_frequencies = self._document_frequencies
            document_lengths = self._document_lengths
            vectors = self._vectors
        query_tokens = _tokens(question)
        if not query_tokens or not chunks:
            return []
        requested_language = language or detect_language(question)
        language_indexes = [
            index
            for index, chunk in enumerate(chunks)
            if chunk.language == requested_language and chunk.customer_facing
        ]
        candidate_indexes = language_indexes or [
            index for index, chunk in enumerate(chunks) if chunk.customer_facing
        ]
        average_length = (
            sum(document_lengths) / len(document_lengths) if document_lengths else 1.0
        )
        query_vector = _embedding(question)
        regulatory_query = _is_regulatory_query(question)
        bm25_scores: dict[int, float] = {}
        vector_scores: dict[int, float] = {}
        total_documents = len(chunks)
        for index in candidate_indexes:
            frequencies = term_frequencies[index]
            bm25 = 0.0
            for token in set(query_tokens):
                frequency = frequencies.get(token, 0)
                if not frequency:
                    continue
                document_frequency = document_frequencies[token]
                idf = math.log(1 + (total_documents - document_frequency + 0.5) / (document_frequency + 0.5))
                denominator = frequency + 1.2 * (
                    1 - 0.75 + 0.75 * document_lengths[index] / average_length
                )
                bm25 += idf * (frequency * 2.0) / denominator
            # Regulatory summaries remain retrievable for explicitly legal
            # questions, but should not outrank the store's own policy when a
            # customer simply asks a commercial return or delivery question.
            if not regulatory_query and _is_regulatory_chunk(chunks[index]):
                bm25 *= 0.25
            bm25_scores[index] = bm25
            vector_scores[index] = _cosine(query_vector, vectors[index])
        ranked_bm25 = sorted(
            candidate_indexes, key=lambda index: (-bm25_scores[index], chunks[index].path)
        )
        ranked_vector = sorted(
            candidate_indexes, key=lambda index: (-vector_scores[index], chunks[index].path)
        )
        bm25_rank = {index: rank for rank, index in enumerate(ranked_bm25, start=1)}
        vector_rank = {index: rank for rank, index in enumerate(ranked_vector, start=1)}
        best_bm25 = max(bm25_scores.values(), default=0.0)
        # A one-document knowledge base may legitimately answer a short,
        # exact query with a smaller score.  Apply the conservative absolute
        # threshold once there are enough same-language candidates for common
        # words to create plausible-looking false positives.
        if best_bm25 <= 0 or (
            len(candidate_indexes) >= MIN_RELEVANCE_CORPUS_SIZE and best_bm25 < MIN_BM25_SCORE
        ):
            return []
        shortlisted = [
            index for index in candidate_indexes if bm25_scores[index] >= best_bm25 * 0.72
        ]
        matches = [
            KnowledgeMatch(
                chunk=chunks[index],
                score=bm25_scores[index],
                bm25_score=bm25_scores[index],
                vector_score=vector_scores[index],
                rrf_score=1 / (RRF_K + bm25_rank[index]) + 1 / (RRF_K + vector_rank[index]),
            )
            for index in shortlisted
        ]
        # A lexical match is the evidence gate for public answers.  RRF still
        # breaks close ties with the local semantic rank, but it must not lift
        # an unrelated vector-neighbour above a document with stronger exact
        # evidence (for example a return-policy chunk for a return question).
        return sorted(
            matches, key=lambda match: (-match.bm25_score, -match.rrf_score, match.chunk.path)
        )[:limit]


_index = HybridKnowledgeIndex(refresh_interval_seconds=1.0)


def load_knowledge_chunks() -> list[KnowledgeChunk]:
    return _index.chunks()


def search_knowledge(
    question: str, limit: int = 2, language: Language | None = None
) -> list[KnowledgeMatch]:
    return _index.search(question, language=language, limit=limit)


def reload_knowledge() -> int:
    """管理端或部署钩子可调用；普通请求也会在文件改动后自动刷新。"""

    _index.refresh_if_changed(force=True)
    return _index.generation


def knowledge_data_is_ready() -> bool:
    try:
        _index.chunks()
        return True
    except KnowledgeDataUnavailableError:
        return False
