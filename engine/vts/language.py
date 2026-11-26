"""Content-based language classification driven by language-pack stopwords."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .subtitles import SubtitleDocument

WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)
SUFFIX_RE = re.compile(r"(?:^|[._-])([a-z]{2,3})(?:$|[._-])", re.IGNORECASE)


@dataclass
class Detection:
    code: str | None
    status: str  # ok | indeterminate | no-pack
    hits: int = 0
    tokens: int = 0
    cues_used: int = 0
    scores: dict[str, dict[str, int]] = field(default_factory=dict)
    reason: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "status": self.status,
            "hits": self.hits,
            "tokens": self.tokens,
            "cues_used": self.cues_used,
            "scores": self.scores,
            "reason": self.reason,
        }


def words(text: str) -> list[str]:
    return [match.group(0).casefold() for match in WORD_RE.finditer(text or "")]


def _detection_settings(pack: dict) -> tuple[set[str], int, int]:
    detection = pack.get("detection") if isinstance(pack.get("detection"), dict) else {}
    stopwords = {
        str(item).casefold()
        for item in (detection.get("stopwords") or [])
        if isinstance(item, str) and item.strip()
    }
    min_tokens = int(detection.get("min_tokens") or 3)
    min_hits = int(detection.get("min_hits") or 2)
    return stopwords, min_tokens, min_hits


def classify_texts(
    texts: Iterable[str],
    packs: dict[str, dict],
    *,
    candidates: Iterable[str] | None = None,
) -> Detection:
    """Classify cue texts by stopword hits. Never guesses a language."""

    codes = list(candidates) if candidates is not None else sorted(packs)
    usable: dict[str, tuple[set[str], int, int]] = {}
    for code in codes:
        pack = packs.get(code)
        if not isinstance(pack, dict):
            continue
        stopwords, min_tokens, min_hits = _detection_settings(pack)
        if stopwords:
            usable[code] = (stopwords, min_tokens, min_hits)

    if not usable:
        return Detection(
            code=None,
            status="no-pack",
            reason="no candidate language pack declares stopwords",
        )

    scores: dict[str, dict[str, int]] = {
        code: {"hits": 0, "tokens": 0} for code in usable
    }
    cues_used = 0
    for text in texts:
        tokens = words(text)
        if not tokens:
            continue
        used = False
        for code, (stopwords, min_tokens, _min_hits) in usable.items():
            # Cues shorter than the pack's min_tokens are too weak to classify.
            if len(tokens) < min_tokens:
                continue
            used = True
            scores[code]["tokens"] += len(tokens)
            scores[code]["hits"] += sum(1 for token in tokens if token in stopwords)
        if used:
            cues_used += 1

    ranked = sorted(
        scores.items(),
        key=lambda item: (item[1]["hits"], item[1]["hits"] / max(1, item[1]["tokens"])),
        reverse=True,
    )
    if not ranked:
        return Detection(None, "indeterminate", cues_used=cues_used, reason="no cues")
    best_code, best = ranked[0]
    _stopwords, _min_tokens, min_hits = usable[best_code]
    if best["tokens"] == 0:
        return Detection(
            None,
            "indeterminate",
            cues_used=cues_used,
            scores=scores,
            reason="no tokens",
        )
    if best["hits"] < min_hits:
        return Detection(
            None,
            "indeterminate",
            hits=best["hits"],
            tokens=best["tokens"],
            cues_used=cues_used,
            scores=scores,
            reason=f"fewer than {min_hits} stopword hits",
        )
    if len(ranked) > 1 and ranked[1][1]["hits"] == best["hits"]:
        return Detection(
            None,
            "indeterminate",
            hits=best["hits"],
            tokens=best["tokens"],
            cues_used=cues_used,
            scores=scores,
            reason="tie between candidate languages",
        )
    score = best["hits"] / max(1, best["tokens"])
    if score < 0.03:
        return Detection(
            None,
            "indeterminate",
            hits=best["hits"],
            tokens=best["tokens"],
            cues_used=cues_used,
            scores=scores,
            reason="stopword ratio too low",
        )
    del _stopwords
    return Detection(
        best_code,
        "ok",
        hits=best["hits"],
        tokens=best["tokens"],
        cues_used=cues_used,
        scores=scores,
        reason="classified by stopword hits",
    )


def classify_document(
    document: SubtitleDocument,
    packs: dict[str, dict],
    *,
    candidates: Iterable[str] | None = None,
) -> Detection:
    return classify_texts((cue.text for cue in document.cues), packs, candidates=candidates)


def classify_file(
    path: str | Path,
    packs: dict[str, dict],
    *,
    candidates: Iterable[str] | None = None,
) -> Detection:
    from .subtitles import load_document

    try:
        document = load_document(path)
    except Exception as exc:  # noqa: BLE001 - surfaced through the detection status
        return Detection(None, "indeterminate", reason=f"cannot read subtitle: {exc}")
    return classify_document(document, packs, candidates=candidates)


def declared_suffix_language(filename: str | Path) -> str | None:
    """Best-effort suffix guess. Only used to report a misleading name."""

    stem = Path(str(filename)).stem
    base = stem.split(".")[-1]
    match = SUFFIX_RE.search(f".{base}.")
    if match:
        code = match.group(1).casefold()
        if code in {"es", "en", "fr", "de", "pt", "it", "ja", "ko", "zh", "ru"}:
            return code
    return None


__all__ = [
    "Detection",
    "classify_document",
    "classify_file",
    "classify_texts",
    "declared_suffix_language",
    "words",
]
