"""Preserve source quotes; use canonical timing only for deterministic scoring."""
import re


NEAR = (
    r"today|tomorrow|this week|next week|this month|next month|asap|urgent|immediately|"
    r"hoy|mañana|esta semana|la próxima semana|el próximo mes|"
    r"aujourd['’]hui|demain|cette semaine|la semaine prochaine|le mois prochain|"
    r"hoje|amanhã|heute|morgen|आज|तुरंत|今天|明天"
)
UNITS = {
    "day": r"days?|d[ií]as?|jours?|tage[n]?|tag|दिन",
    "week": r"weeks?|semanas?|semaines?|wochen?|सप्ताह",
    "month": r"months?|mes(?:es)?|mois|monate[n]?|monat|महीने",
    "year": r"years?|años?|ans?|années?|jahre[n]?|jahr|साल",
}
DURATION = r"(?:[1-9]\d{0,3}\s*(?:-|to)\s*)?[1-9]\d{0,3}\s+(?:" + "|".join(UNITS.values()) + ")"
TIMING = re.compile(rf"(?<![\w.-])(?:{NEAR}|{DURATION})(?!\w)", re.I)
UNCERTAIN = re.compile(
    r"\b(?:maybe|possibly|unsure|uncertain|never|perhaps|might|not sure|not decided|"
    r"quizás|tal vez|peut-être|pas sûr|vielleicht|शायद)\b", re.I
)
LOW_INTENT = re.compile(
    r"\b(?:just browsing|only browsing|browsing only|just looking|no (?:current )?need|"
    r"no interest(?! rates?)|not interested|not looking to buy|no plans to buy|solo mirando|"
    r"sin interés|pas intéressé[e]?|je regarde seulement)\b", re.I
)


def low_intent(text):
    return isinstance(text, str) and bool(LOW_INTENT.search(text) or
                                         text.strip(" .!").casefold() == "browsing")


def canonical_time(text):
    if re.fullmatch(NEAR, text, re.I):
        return "urgent"
    text = re.sub(r"^(?:in|within|en|dans|dentro de|d'ici) ", "", text)
    for unit, pattern in UNITS.items():
        match = re.fullmatch(rf"(.+?) (?:{pattern})", text, re.I)
        if match:
            return f"{match[1]} {unit}"
    return text


def refine_timing(facts, message):
    matches = list(TIMING.finditer(message))
    if UNCERTAIN.search(message) or len(matches) > 1:
        facts.pop("timeline", None)
        return
    if not matches:
        return
    match = matches[0]
    prefix = message[:match.start()].lower()
    if re.search(r"\b(?:not|no|pas|nicht|yesterday|for the last|por la|de la|esta)\s*$", prefix):
        facts.pop("timeline", None)
        return
    quote = match[0]
    existing = facts.get("timeline")
    if existing and quote not in existing and existing not in quote:
        return
    # A bare duration can describe a contract term, experience or a price.
    if not existing:
        anchored = re.search(r"\b(?:in|within|en|dans|by|dentro de)\s+$", prefix)
        requested = re.search(
            r"\b(?:start|begin|launch|need|want|necesito|souhaite|deadline)\b[^.?!]{0,50}$",
            prefix,
        )
        if quote[0].isdigit() and not anchored:
            return
        if not (anchored or requested or re.fullmatch(NEAR, message.strip(" .!?"), re.I)):
            return
    if re.search(r"\b(?:of experience|ago|de experiencia|d'expérience)\b", message[match.end():], re.I):
        facts.pop("timeline", None)
        return
    facts["timeline"] = existing if existing and existing.lower() == "in " + quote.lower() else quote


def refine(facts, message):
    refine_timing(facts, message)
    if UNCERTAIN.search(message):
        return facts
    # Preserve explicit negatives even when a model omitted the negation.
    for field, pattern in {
        "need": LOW_INTENT,
        "timeline": re.compile(r"\b(?:no timeline|no plans|not planning to buy)\b", re.I),
        "budget": re.compile(r"\b(?:no budget|zero budget)\b", re.I),
        "decision_maker": re.compile(r"\bnot the decision[- ]maker\b", re.I),
    }.items():
        match = pattern.search(message)
        if match:
            facts[field] = match[0]

    need = facts.get("need")
    if need and not low_intent(need):
        # Remove request framing only from a positive quote, never from negation.
        short = re.sub(
            r"^(?:(?:I |we )?(?:need|want|looking for|interested in|please send|please arrange|"
            r"necesito|busco|je souhaite) )(?:an? |une? )?", "", need, flags=re.I,
        )
        timing = facts.get("timeline")
        if timing and short.endswith(" " + timing):
            short = re.sub(r"\s+(in|within|en|dans)$", "", short[:-len(timing)].strip(), flags=re.I)
        short = re.split(r"\s+(?:for|pour|por) (?=[$€£]\d)", short)[0]
        if short and short != need and not re.search(r"\b(?:not|never|no)\b", need, re.I):
            facts["need"] = short
    return facts
