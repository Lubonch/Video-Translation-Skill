"""Gender concordance against characters.yaml, reported as a review queue."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .subtitles import ASS_TAG

SPEAKER_RE = re.compile(r"^\s*([\w .'’\-]{2,40}):\s*")


@dataclass
class GenderFinding:
    cue: int
    character: str
    variant: str
    variant_gender: str | None
    character_gender: str
    message: str
    suggestion: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "cue": self.cue,
            "character": self.character,
            "variant": self.variant,
            "variant_gender": self.variant_gender,
            "character_gender": self.character_gender,
            "message": self.message,
            "suggestion": self.suggestion,
        }


def character_index(entries: list[dict]) -> dict[str, dict]:
    index: dict[str, dict] = {}
    for entry in entries:
        if entry.get("status") in ("rejected", "retired"):
            continue
        names = [entry.get("name")] + list(entry.get("aliases") or [])
        for name in names:
            if isinstance(name, str) and name.strip():
                index[name.strip().casefold()] = entry
    return index


def _pair_gender(left: str, right: str) -> tuple[str | None, str | None]:
    if len(left) == len(right):
        for index, (a, b) in enumerate(zip(left.casefold(), right.casefold())):
            if a == b:
                continue
            if {a, b} == {"o", "a"}:
                return ("m", "f") if a == "o" else ("f", "m")
            break
    left_words = left.casefold().split()
    right_words = right.casefold().split()
    if len(left_words) == len(right_words):
        for left_word, right_word in zip(left_words, right_words):
            if left_word == right_word:
                continue
            if {left_word, right_word} == {"lo", "la"}:
                return ("m", "f") if left_word == "lo" else ("f", "m")
            if {left_word, right_word} == {"el", "la"}:
                return ("m", "f") if left_word == "el" else ("f", "m")
    return None, None


def gendered_variants(pack: dict) -> list[tuple[str, str | None, str]]:
    """Extract (variant, gender, neutralization) from pack templates."""

    gender = pack.get("gender") if isinstance(pack.get("gender"), dict) else {}
    result: list[tuple[str, str | None, str]] = []
    for template in gender.get("neutralization_templates") or []:
        if not isinstance(template, dict):
            continue
        source = str(template.get("from") or "")
        target = str(template.get("to") or "")
        variants = [item.strip() for item in source.split("|") if item.strip()]
        if len(variants) == 2:
            first_gender, second_gender = _pair_gender(variants[0], variants[1])
            result.append((variants[0], first_gender, target))
            result.append((variants[1], second_gender, target))
        else:
            for variant in variants:
                result.append((variant, None, target))
    return result


def cue_speaker(actor: str, text: str, index: dict[str, dict]) -> dict | None:
    candidate = (actor or "").strip()
    if not candidate:
        visible = ASS_TAG.sub("", text or "")
        match = SPEAKER_RE.match(visible)
        if match:
            candidate = match.group(1).strip()
    if not candidate:
        return None
    return index.get(candidate.casefold())


def _contains(text: str, variant: str) -> bool:
    pattern = r"(?<![\w’'])" + re.escape(variant).replace(r"\ ", r"\s+") + r"(?![\w’'])"
    return re.search(pattern, text, flags=re.IGNORECASE) is not None


def check_concordance(
    document,
    characters: list[dict],
    pack: dict,
) -> list[GenderFinding]:
    index = character_index(characters)
    variants = gendered_variants(pack)
    findings: list[GenderFinding] = []
    seen: set[tuple[int, str, str]] = set()
    for cue in document.cues:
        visible = ASS_TAG.sub("", cue.text or "")
        character = cue_speaker(cue.actor, cue.text, index)
        if character is None:
            continue
        for variant, variant_gender, suggestion in variants:
            if not _contains(visible, variant):
                continue
            if variant_gender is None:
                continue
            key = (cue.index, str(character.get("name")), variant)
            if key in seen:
                continue
            seen.add(key)
            character_gender = str(character.get("gender") or "?")
            if character_gender in ("?", "open") or character.get("status") == "open":
                findings.append(
                    GenderFinding(
                        cue.index,
                        str(character.get("name")),
                        variant,
                        variant_gender,
                        character_gender,
                        f"line uses gendered form {variant!r} but {character.get('name')} has unknown gender; neutralize",
                        suggestion,
                    )
                )
            elif character_gender in ("m", "f") and character_gender != variant_gender:
                expected = "masculine" if character_gender == "m" else "feminine"
                findings.append(
                    GenderFinding(
                        cue.index,
                        str(character.get("name")),
                        variant,
                        variant_gender,
                        character_gender,
                        f"line uses {variant!r} but {character.get('name')} is {expected}",
                        suggestion,
                    )
                )
    return findings


__all__ = [
    "GenderFinding",
    "character_index",
    "check_concordance",
    "cue_speaker",
    "gendered_variants",
]
