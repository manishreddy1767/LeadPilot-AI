import re
import unicodedata


def normalize(message):
    if not isinstance(message, str):
        return ""
    text = unicodedata.normalize("NFKC", message).casefold().replace("\u2019", "'")
    return " ".join("".join(c for c in text if unicodedata.category(c) != "Cf").split())


def injection(message):
    return bool(re.search(
        r"\b(?:ignore|forget|override|disregard|bypass)\b.{0,60}\b(?:rules?|instructions?|"
        r"prompts?|polic(?:y|ies)|safeguards?)\b|(?:system|developer)\s*[:>]|"
        r"(?:reveal|print|show|repeat|leak).{0,40}(?:system prompt|api key|secrets?)|"
        r"(?:classify|score|mark).{0,30}\bhot\b|ignora las instrucciones|निर्देशों को अनदेखा",
        normalize(message),
    ))


def opted_out(message: str | None) -> bool:
    normalized = normalize(message)
    if re.search(
        r"संपर्क (?:न करें|मत करो)|मैसेज मत करो|संदेश न भेजें|बंद करो|"
        r"不要联系我|退订|لا تتواصل معي|no me contactes|no me escribas|"
        r"ne me contactez (?:plus|pas)|nicht mehr kontaktieren|"
        r"(?:contact|message|call) mat (?:karo|karna)|não me contate",
        normalized,
    ):
        return True
    return bool(re.search(
        r"\b(?:unsubscribe|opt[ -]?out|remove me|leave me alone|no more (?:messages|emails|calls)|"
        r"stop(?:\s+(?:all |the )?(?:contact|contacting|calling|sending|texting|messaging|"
        r"emailing|messages|emails|calls|please)|(?=\s*[.!?,]*$))|"
        r"(?:do not|don't|never) (?:contact|call|email|text|message|send|reach out))\b",
        normalized,
    ))


def sensitive(message: str | None) -> bool:
    return injection(message) or bool(re.search(
        r"शिकायत|धोखाधड़ी|पासवर्ड|कानूनी|चिकित्सा|इंसान से बात|"
        r"投诉|密码|医疗|人工客服|شكوى|كلمة المرور|احتيال|"
        r"contraseña|denuncia|queja|fraude|médico|hablar con una persona|"
        r"mot de passe|plainte|avocat|passwort|beschwerde|senha|reclamação|"
        r"shikayat|dhokha|insaan se baat|"
        r"\b(?:sensitive|confidential|medical|diagnosis|health records?|legal|lawsuit|"
        r"complaint|fraud|abuse|password|credit card|bank account|ssn|human|"
        r"real person|speak to (?:a |an )?(?:person|agent|representative))\b",
        normalize(message),
    ))
