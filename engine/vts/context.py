"""Context extraction, confirmation, rejection, and the read-only context guard."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .keys import resolve_key
from .ledger import (
    CHARACTERS,
    GLOSSARY,
    entry_names,
    find_entry,
    load_ledger,
    save_ledger,
)
from .series import load_series
from .subtitles import parse_subtitle
from .validate import (
    CHARACTER_GENDERS,
    discover_language_packs,
    validate_characters,
    validate_glossary,
)

TOKEN_RE = re.compile(r"[^\W\d_][\w'’\-]*", re.UNICODE)
CLAUSE_SPLIT = re.compile(r"[:;,.!?¿¡…—–]")
SUBTITLE_EXTS = (".ass", ".ssa", ".srt", ".vtt")
MAX_RUN = 3


class ContextError(Exception):
    """Raised for invalid context operations."""


@dataclass
class ExtractStats:
    files: int = 0
    cues: int = 0
    terms_added: int = 0
    characters_added: int = 0
    skipped_existing: int = 0
    considered: int = 0
    added: list[str] = field(default_factory=list)


@dataclass
class _Candidate:
    label: str
    kind: str
    hits: int = 0
    evidence: str = ""
    episodes: set[str] = field(default_factory=set)
    all_caps: bool = False


def context_guard(series_directory: Path, manifest: dict):
    paths = manifest.get("paths") if isinstance(manifest.get("paths"), dict) else {}
    relative = str(paths.get("context") or "contexto")
    context_path = Path(relative).expanduser()
    if not context_path.is_absolute():
        context_path = series_directory / context_path
    context_path = context_path.resolve()

    def guard(target: str | Path) -> None:
        resolved = Path(target).expanduser().resolve()
        if resolved == context_path or context_path in resolved.parents:
            raise ContextError(f"refusing to write inside user context directory: {resolved}")

    return guard


def _source_stopwords(workspace: Path, manifest: dict) -> set[str]:
    packs, _ = discover_language_packs(workspace)
    languages = manifest.get("languages") if isinstance(manifest.get("languages"), dict) else {}
    sources = languages.get("source") if isinstance(languages.get("source"), list) else ["auto"]
    codes = list(packs) if "auto" in sources else [code for code in sources if code in packs]
    words: set[str] = set()
    for code in codes:
        detection = packs[code].get("detection") if isinstance(packs[code].get("detection"), dict) else {}
        for word in detection.get("stopwords") or []:
            if isinstance(word, str):
                words.add(word.casefold())
    return words


def _subtitle_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(
        path
        for path in directory.iterdir()
        if path.is_file() and path.suffix.casefold() in SUBTITLE_EXTS
    )


def _flush_run(
    run: list[str],
    evidence: str,
    episode: str | None,
    candidates: dict[str, _Candidate],
) -> None:
    if not run:
        return
    label = " ".join(run)
    key = label.casefold()
    candidate = candidates.get(key)
    if candidate is None:
        candidate = _Candidate(
            label=label,
            kind="term" if all(token.isupper() for token in run) else "character",
            evidence=evidence,
            all_caps=all(token.isupper() for token in run),
        )
        candidates[key] = candidate
    candidate.hits += 1
    if episode:
        candidate.episodes.add(episode)


def _collect(
    directory: Path,
    manifest: dict,
    stopwords: set[str],
) -> tuple[dict[str, _Candidate], int, int]:
    candidates: dict[str, _Candidate] = {}
    lower_tokens: set[str] = set()
    files = _subtitle_files(directory)
    cue_count = 0
    series_root = directory.parents[1] if len(directory.parents) > 1 else directory

    for path in files:
        try:
            relative_label = path.relative_to(series_root)
        except ValueError:
            relative_label = path
        episode = resolve_key(path.name, manifest)
        try:
            cues = parse_subtitle(path)
        except OSError:
            continue
        cue_count += len(cues)
        for cue in cues:
            evidence = f"{relative_label.as_posix()}:{cue.line}"
            for segment in CLAUSE_SPLIT.split(cue.text):
                tokens = TOKEN_RE.findall(segment)
                for token in tokens:
                    if token and token[0].islower():
                        lower_tokens.add(token.casefold())
                run: list[str] = []
                for token in tokens:
                    is_candidate_token = (
                        len(token) >= 2
                        and token[0].isupper()
                        and token.casefold() not in stopwords
                    )
                    if is_candidate_token:
                        if run and len(run) >= MAX_RUN:
                            _flush_run(run, evidence, episode, candidates)
                            run = []
                        run.append(token)
                    else:
                        _flush_run(run, evidence, episode, candidates)
                        run = []
                _flush_run(run, evidence, episode, candidates)

    filtered: dict[str, _Candidate] = {}
    for key, candidate in candidates.items():
        if any(token.casefold() in lower_tokens for token in candidate.label.split()):
            continue
        filtered[key] = candidate
    return filtered, len(files), cue_count


def extract_context(
    workspace: Path,
    code: str,
    *,
    min_hits: int = 2,
    limit: int = 200,
) -> ExtractStats:
    if min_hits < 1:
        raise ContextError("min_hits must be >= 1")
    directory, manifest = load_series(workspace, code)
    paths = manifest.get("paths") if isinstance(manifest.get("paths"), dict) else {}
    source_relative = str(paths.get("sub_source") or "Subtitulos/Originales")
    source_directory = directory / source_relative

    stopwords = _source_stopwords(workspace, manifest)
    candidates, file_count, cue_count = _collect(source_directory, manifest, stopwords)

    glossary = load_ledger(directory, GLOSSARY)
    characters = load_ledger(directory, CHARACTERS)
    known_terms = entry_names(glossary["entries"], "term")
    known_characters = entry_names(characters["entries"], "name")
    guard = context_guard(directory, manifest)

    stats = ExtractStats(files=file_count, cues=cue_count)
    ordered = sorted(candidates.values(), key=lambda item: (-item.hits, item.label.casefold()))
    for candidate in ordered:
        if len(stats.added) >= limit:
            break
        if candidate.hits < min_hits:
            continue
        stats.considered += 1
        key = candidate.label.casefold()
        if key in known_terms or key in known_characters:
            stats.skipped_existing += 1
            continue
        evidence = candidate.evidence
        episodes = sorted(candidate.episodes)
        if candidate.kind == "term":
            glossary["entries"].append(
                {
                    "term": candidate.label,
                    "aliases": [],
                    "translation": "",
                    "action": "keep" if candidate.all_caps else "translate",
                    "category": "term",
                    "status": "proposed",
                    "evidence": evidence,
                    "episodes": episodes,
                    "notes": "Extracted candidate; confirm translation and action.",
                }
            )
            known_terms.add(key)
            stats.terms_added += 1
        else:
            characters["entries"].append(
                {
                    "name": candidate.label,
                    "aliases": [],
                    "gender": "?",
                    "gender_evidence": "",
                    "register": "neutral",
                    "status": "proposed",
                    "notes": "Extracted candidate; confirm gender and register.",
                }
            )
            known_characters.add(key)
            stats.characters_added += 1
        stats.added.append(candidate.label)

    if stats.terms_added:
        save_ledger(directory, GLOSSARY, glossary, guard=guard)
    if stats.characters_added:
        save_ledger(directory, CHARACTERS, characters, guard=guard)
    return stats


def _validate_or_raise(payload: dict, validator, path: Path, kind: str) -> None:
    report = validator(payload, path)
    if not report.ok:
        details = "; ".join(problem.format() for problem in report.errors[:3])
        raise ContextError(f"{kind} ledger would become invalid: {details}")


def confirm_term(
    workspace: Path,
    code: str,
    *,
    term: str,
    translation: str,
    evidence: str,
    action: str = "translate",
    category: str = "term",
    aliases: list[str] | None = None,
) -> tuple[dict, bool]:
    if not term.strip():
        raise ContextError("term must not be empty")
    if not translation.strip():
        raise ContextError("translation must not be empty for a confirmed term")
    if not evidence.strip():
        raise ContextError("evidence is required to confirm a term")

    directory, manifest = load_series(workspace, code)
    glossary = load_ledger(directory, GLOSSARY)
    guard = context_guard(directory, manifest)
    existing = find_entry(glossary["entries"], "term", term)
    payload = {
        "term": term.strip(),
        "aliases": aliases or [],
        "translation": translation.strip(),
        "action": action,
        "category": category,
        "status": "confirmed",
        "evidence": evidence.strip(),
        "episodes": [],
        "notes": "",
    }

    created = existing is None
    if existing is None:
        glossary["entries"].append(payload)
        existing = payload
    elif existing.get("status") == "confirmed" and (
        existing.get("translation") != payload["translation"]
        or existing.get("action") != payload["action"]
        or existing.get("category") != payload["category"]
    ):
        replacement = dict(payload)
        replacement["supersedes"] = existing.get("term")
        replacement["episodes"] = list(existing.get("episodes") or [])
        glossary["entries"].append(replacement)
        existing = replacement
    else:
        existing.update(
            {key: value for key, value in payload.items() if key not in ("episodes", "notes")}
        )
        if aliases:
            existing["aliases"] = sorted({*(existing.get("aliases") or []), *aliases})

    _validate_or_raise(glossary, validate_glossary, directory / "glossary.yaml", "glossary")
    save_ledger(directory, GLOSSARY, glossary, guard=guard)
    return existing, created


def confirm_character(
    workspace: Path,
    code: str,
    *,
    name: str,
    gender: str,
    evidence: str,
    register: str = "neutral",
    aliases: list[str] | None = None,
) -> tuple[dict, bool]:
    if not name.strip():
        raise ContextError("name must not be empty")
    if gender not in CHARACTER_GENDERS:
        raise ContextError(f"gender must be one of {list(CHARACTER_GENDERS)}")
    if gender != "?" and (not evidence.strip() or evidence.strip().casefold() in ("none", "n/a")):
        raise ContextError("known gender requires real evidence")

    status = "open" if gender == "?" else "confirmed"
    directory, manifest = load_series(workspace, code)
    characters = load_ledger(directory, CHARACTERS)
    guard = context_guard(directory, manifest)
    existing = find_entry(characters["entries"], "name", name)
    payload = {
        "name": name.strip(),
        "aliases": aliases or [],
        "gender": gender,
        "gender_evidence": evidence.strip() or "none",
        "register": register,
        "status": status,
        "notes": "",
    }

    created = existing is None
    if existing is None:
        characters["entries"].append(payload)
        existing = payload
    elif existing.get("status") == "confirmed" and existing.get("gender") != gender:
        replacement = dict(payload)
        replacement["supersedes"] = existing.get("name")
        characters["entries"].append(replacement)
        existing = replacement
    else:
        existing.update(payload)
        if aliases:
            existing["aliases"] = sorted({*(existing.get("aliases") or []), *aliases})

    _validate_or_raise(characters, validate_characters, directory / "characters.yaml", "characters")
    save_ledger(directory, CHARACTERS, characters, guard=guard)
    return existing, created


def reject_entry(workspace: Path, code: str, *, kind: str, value: str, reason: str) -> dict:
    if not reason.strip():
        raise ContextError("a rejection reason is required")
    if kind not in (GLOSSARY, CHARACTERS):
        raise ContextError(f"kind must be '{GLOSSARY}' or '{CHARACTERS}'")

    directory, manifest = load_series(workspace, code)
    ledger = load_ledger(directory, kind)
    guard = context_guard(directory, manifest)
    field = "term" if kind == GLOSSARY else "name"
    existing = find_entry(ledger["entries"], field, value)

    if existing is None:
        raise ContextError(f"{kind} entry {value!r} not found; check the --kind and value")
    if existing.get("status") == "confirmed":
        replacement = dict(existing)
        replacement["status"] = "rejected"
        replacement["supersedes"] = existing.get(field)
        replacement["notes"] = f"{existing.get('notes') or ''} Rejected: {reason.strip()}".strip()
        ledger["entries"].append(replacement)
        result = replacement
    else:
        existing["status"] = "rejected"
        existing["notes"] = f"{existing.get('notes') or ''} Rejected: {reason.strip()}".strip()
        result = existing

    validator = validate_glossary if kind == GLOSSARY else validate_characters
    _validate_or_raise(ledger, validator, directory / f"{kind}.yaml", kind)
    save_ledger(directory, kind, ledger, guard=guard)
    return result
