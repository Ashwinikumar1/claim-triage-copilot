# Copyright 2026 Ashwini Kumar
# SPDX-License-Identifier: Apache-2.0
"""FNOL intake logic: merging partial updates, validation errors, follow-up questions,
and a small offline language detector so replies match the claimant's language."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from pydantic import ValidationError

from claimsdesk.domain.models import FnolDraft

SUPPORTED_LANGUAGES = ("en", "es", "fr", "de", "hi", "pt")

_STOPWORDS: dict[str, set[str]] = {
    "en": {"the", "and", "my", "was", "i", "car", "with", "on", "at", "it", "is", "hit"},
    "es": {"el", "la", "mi", "coche", "que", "con", "por", "fue", "un", "una", "estaba", "y"},
    "fr": {"le", "la", "ma", "mon", "voiture", "est", "avec", "pour", "une", "et", "été", "je"},
    "de": {"der", "die", "das", "mein", "auto", "und", "ist", "mit", "wurde", "ich", "ein"},
    "pt": {"o", "a", "meu", "carro", "com", "foi", "uma", "estava", "e", "não", "batida"},
}

_DEVANAGARI = re.compile(r"[\u0900-\u097F]")
_WORD = re.compile(r"[a-zà-ÿ]+", re.IGNORECASE)


def detect_language(text: str) -> str:
    """Return an ISO 639-1 code for `text` using script and stopword overlap.

    It is intentionally simple: the LLM does the actual translation; this only gives the
    agent and the follow-up templates a stable language hint. Defaults to English.
    """
    if not text or not text.strip():
        return "en"
    if len(_DEVANAGARI.findall(text)) >= 3:
        return "hi"
    words = [w.lower() for w in _WORD.findall(text)]
    if not words:
        return "en"
    scores = {lang: sum(w in sw for w in words) for lang, sw in _STOPWORDS.items()}
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] >= 2 and scores[best] > scores["en"] else "en"


_QUESTIONS: dict[str, dict[str, str]] = {
    "en": {
        "policy_number": "What is your policy number? It looks like LMI-PV-123456.",
        "claimant_name": "Could you tell me your full name?",
        "contact_phone": "What is the best phone number to reach you on?",
        "vehicle_registration": "What is the registration number of your vehicle?",
        "incident_date": "On what date did this happen?",
        "incident_location": "Where did it happen? A street and city is enough.",
        "incident_type": "Was it a collision, theft, fire, flood, vandalism or glass damage?",
        "narrative": "In a sentence or two, what happened?",
        "third_party_involved": "Was another vehicle or person involved?",
        "third_party_plate": "Do you have the other vehicle's registration number?",
        "injuries_reported": "Was anyone hurt?",
    },
    "es": {
        "policy_number": "¿Cuál es su número de póliza? Tiene el formato LMI-PV-123456.",
        "claimant_name": "¿Me puede decir su nombre completo?",
        "contact_phone": "¿En qué número de teléfono le podemos contactar?",
        "vehicle_registration": "¿Cuál es la matrícula de su vehículo?",
        "incident_date": "¿En qué fecha ocurrió?",
        "incident_location": "¿Dónde ocurrió? Basta con la calle y la ciudad.",
        "incident_type": "¿Fue una colisión, robo, incendio, inundación, vandalismo o rotura de cristal?",  # noqa: E501
        "narrative": "En una o dos frases, ¿qué pasó?",
        "third_party_involved": "¿Hubo otro vehículo o persona involucrada?",
        "third_party_plate": "¿Tiene la matrícula del otro vehículo?",
        "injuries_reported": "¿Hubo algún herido?",
    },
    "fr": {
        "policy_number": "Quel est votre numéro de police ? Il ressemble à LMI-PV-123456.",
        "claimant_name": "Pouvez-vous me donner votre nom complet ?",
        "contact_phone": "À quel numéro pouvons-nous vous joindre ?",
        "vehicle_registration": "Quelle est l'immatriculation de votre véhicule ?",
        "incident_date": "À quelle date cela s'est-il produit ?",
        "incident_location": "Où cela s'est-il produit ? La rue et la ville suffisent.",
        "incident_type": "S'agit-il d'une collision, d'un vol, d'un incendie, d'une inondation, de vandalisme ou d'un bris de glace ?",  # noqa: E501
        "narrative": "En une ou deux phrases, que s'est-il passé ?",
        "third_party_involved": "Un autre véhicule ou une autre personne était-il impliqué ?",
        "third_party_plate": "Avez-vous l'immatriculation de l'autre véhicule ?",
        "injuries_reported": "Y a-t-il eu des blessés ?",
    },
    "hi": {
        "policy_number": "आपका पॉलिसी नंबर क्या है? यह LMI-PV-123456 जैसा दिखता है।",
        "claimant_name": "कृपया अपना पूरा नाम बताएं।",
        "contact_phone": "हम आपसे किस फ़ोन नंबर पर संपर्क करें?",
        "vehicle_registration": "आपकी गाड़ी का रजिस्ट्रेशन नंबर क्या है?",
        "incident_date": "यह घटना किस तारीख को हुई?",
        "incident_location": "यह कहाँ हुआ? सड़क और शहर बताना काफ़ी है।",
        "incident_type": "क्या यह टक्कर, चोरी, आग, बाढ़, तोड़फोड़ या शीशे का नुकसान था?",
        "narrative": "एक-दो वाक्यों में बताइए कि क्या हुआ?",
        "third_party_involved": "क्या कोई दूसरी गाड़ी या व्यक्ति शामिल था?",
        "third_party_plate": "क्या आपके पास दूसरी गाड़ी का नंबर है?",
        "injuries_reported": "क्या किसी को चोट लगी?",
    },
}


def follow_up_questions(missing: list[str], language: str = "en", limit: int = 3) -> list[str]:
    """Localised follow-up questions for the first `limit` missing fields.

    Languages without a template fall back to English; the agent instruction tells the
    model to translate them in its reply.
    """
    table = _QUESTIONS.get(language, _QUESTIONS["en"])
    return [table.get(f, _QUESTIONS["en"][f]) for f in missing[:limit]]


def merge_fnol(
    current: dict[str, Any] | None, updates: dict[str, Any], today: date
) -> tuple[FnolDraft, list[str]]:
    """Merge `updates` into the stored draft and validate the result.

    Fields that fail validation are dropped from the merged draft and reported back as
    human-readable errors, so one bad value never wipes out the rest of the claim.

    Returns:
        (draft, errors)
    """
    base = dict(current or {})
    clean = {k: v for k, v in updates.items() if v not in (None, "", [])}
    if "photo_refs" in clean:
        clean["photo_refs"] = sorted(set(base.get("photo_refs", [])) | set(clean["photo_refs"]))
    errors: list[str] = []
    if "incident_date" in clean:
        try:
            if date.fromisoformat(str(clean["incident_date"])) > today:
                errors.append("incident_date: the incident date is in the future")
                clean.pop("incident_date")
        except ValueError:
            pass  # reported by pydantic below

    candidate = {**base, **clean}
    candidate.setdefault("report_date", today.isoformat())
    for _ in range(len(clean) + 1):
        try:
            draft = FnolDraft.model_validate(candidate)
            break
        except ValidationError as exc:
            bad_fields = set()
            for err in exc.errors():
                loc = err["loc"][0] if err["loc"] else None
                msg = err["msg"].removeprefix("Value error, ")
                if loc and loc in clean:
                    bad_fields.add(loc)
                    errors.append(f"{loc}: {msg}")
                else:
                    # Cross-field error: blame the newly supplied date fields first.
                    for f in ("incident_date", "report_date"):
                        if f in clean:
                            bad_fields.add(f)
                    errors.append(msg)
            if not bad_fields:
                # Nothing from this update to drop; keep the previous draft.
                draft = FnolDraft.model_validate(base) if base else FnolDraft()
                break
            for f in bad_fields:
                candidate.pop(f, None)
                if f in base:
                    candidate[f] = base[f]
    else:  # pragma: no cover - defensive
        draft = FnolDraft()

    if draft.incident_date and draft.incident_date > today:
        errors.append("incident_date: the incident date is in the future")
        draft = draft.model_copy(update={"incident_date": None})
    return draft, sorted(set(errors), key=errors.index)
