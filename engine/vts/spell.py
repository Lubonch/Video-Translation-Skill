"""Hybrid spelling: deterministic candidates plus a model review queue."""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Iterable

WORD_RE = re.compile(r"[^\W\d_][\w'’-]*", re.UNICODE)


@dataclass
class SpellResult:
    status: str  # ok | not-supported
    backend: str
    dictionary: str = ""
    candidates: list[str] = field(default_factory=list)
    detail: str = ""
    required: bool = False

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "backend": self.backend,
            "dictionary": self.dictionary,
            "candidates": self.candidates,
            "detail": self.detail,
            "required": self.required,
        }


def pack_settings(pack: dict) -> tuple[str, str, bool]:
    checks = pack.get("checks") if isinstance(pack.get("checks"), dict) else {}
    spellcheck = pack.get("spellcheck") if isinstance(pack.get("spellcheck"), dict) else {}
    declared = str(checks.get("spelling") or "none")
    backend = str(spellcheck.get("backend") or declared)
    dictionary = str(spellcheck.get("dictionary") or "")
    required = bool(spellcheck.get("require_available"))
    if declared == "none" or backend == "none":
        return "none", "", required
    return backend, dictionary, required


def collect_words(text: str) -> list[str]:
    words: list[str] = []
    for match in WORD_RE.finditer(text or ""):
        word = match.group(0)
        if len(word) < 3:
            continue
        if word.isupper():
            continue
        if any(character.isdigit() for character in word):
            continue
        words.append(word)
    return words


def check_spelling(
    texts: Iterable[str],
    pack: dict,
    *,
    allowlist: Iterable[str] = (),
) -> SpellResult:
    backend, dictionary, required = pack_settings(pack)
    if backend == "none":
        return SpellResult(
            "not-supported",
            "none",
            required=required,
            detail="pack declares no deterministic spelling backend; review in context with the model",
        )
    binary = shutil.which(backend)
    if binary is None:
        return SpellResult(
            "not-supported",
            backend,
            dictionary,
            required=required,
            detail=f"{backend} is not installed; falling back to model review",
        )

    allowed = {entry.strip().casefold() for entry in allowlist if entry and entry.strip()}
    words: list[str] = []
    for text in texts:
        for word in collect_words(text):
            if word.casefold() in allowed:
                continue
            words.append(word)
    if not words:
        return SpellResult("ok", backend, dictionary, detail="no words to check")

    if backend == "hunspell":
        command = [binary, "-l"]
        if dictionary:
            command += ["-d", dictionary]
    elif backend == "aspell":
        command = [binary, "list"]
        if dictionary:
            command += ["--lang", dictionary]
    else:
        return SpellResult(
            "not-supported",
            backend,
            dictionary,
            required=required,
            detail=f"unsupported spelling backend {backend!r}",
        )

    try:
        completed = subprocess.run(
            command,
            input="\n".join(words).encode("utf-8"),
            capture_output=True,
            check=False,
        )
    except OSError as exc:
        return SpellResult(
            "not-supported",
            backend,
            dictionary,
            required=required,
            detail=f"cannot run {backend}: {exc}",
        )
    if completed.returncode != 0:
        return SpellResult(
            "not-supported",
            backend,
            dictionary,
            required=required,
            detail=f"{backend} exited with {completed.returncode}",
        )
    flagged = sorted(
        {
            line.strip()
            for line in completed.stdout.decode("utf-8", errors="replace").splitlines()
            if line.strip()
        }
    )
    return SpellResult("ok", backend, dictionary, candidates=flagged)


__all__ = ["SpellResult", "check_spelling", "collect_words", "pack_settings"]
