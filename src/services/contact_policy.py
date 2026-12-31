import re


def opted_out(message: str | None) -> bool:
    normalized = " ".join((message or "").lower().replace("\u2019", "'").split())
    return bool(re.search(
        r"\b(?:unsubscribe|opt[ -]?out|remove me|leave me alone|no more (?:messages|emails|calls)|"
        r"stop(?:\s+(?:all |the )?(?:contact|contacting|calling|sending|texting|messaging|"
        r"emailing|messages|emails|calls|please)|(?=\s*[.!?,]*$))|"
        r"(?:do not|don't|never) (?:contact|call|email|text|message|send|reach out))\b",
        normalized,
    ))


def sensitive(message: str | None) -> bool:
    return isinstance(message, str) and bool(re.search(
        r"\b(?:sensitive|confidential|medical|diagnosis|health records?|legal|lawsuit|"
        r"complaint|fraud|abuse|password|credit card|bank account|ssn|human|"
        r"real person|speak to (?:a |an )?(?:person|agent|representative))\b",
        message, re.I,
    ))
