from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz


def load_config(path: str) -> dict[str, Any]:
    config_path = Path(path)
    if not config_path.exists():
        example_path = config_path.parent / "config.example.json"
        if example_path.exists():
            with example_path.open("r", encoding="utf-8") as file:
                return json.load(file)
        raise FileNotFoundError(
            f"Config file not found: {config_path}. Create it from config.example.json."
        )
    with config_path.open("r", encoding="utf-8") as file:
        return json.load(file)


def normalize_spaces(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def normalize_fio(text: str) -> str:
    lowered = text.lower().replace("ё", "е")
    lowered = unicodedata.normalize("NFKC", lowered)
    lowered = normalize_spaces(lowered)
    return lowered


def normalize_phone(text: str) -> str:
    digits = re.sub(r"\D+", "", text)
    return digits


def confidence_label(score: float) -> str:
    if score >= 0.82:
        return "high"
    if score >= 0.62:
        return "medium"
    return "low"


def score_fio(query_fio: str, candidate_fio: str) -> float:
    query_norm = normalize_fio(query_fio)
    cand_norm = normalize_fio(candidate_fio)
    if not query_norm or not cand_norm:
        return 0.0
    ratio = fuzz.token_set_ratio(query_norm, cand_norm) / 100.0
    return ratio


def slugify(text: str) -> str:
    value = normalize_fio(text)
    value = re.sub(r"[^a-zа-я0-9]+", "_", value, flags=re.IGNORECASE)
    value = value.strip("_")
    return value or "profile"
