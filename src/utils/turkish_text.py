"""Turkish-safe text normalization, shared by the classifiers compared for
issue #20 (rule_based_classifier.py, tfidf_classifier.py).

str.lower() alone gets Turkish's dotted/dotless I wrong: it maps 'İ' to a
combining-dot 'i' sequence and 'I' to plain 'i', silently merging it with
dotless 'ı' -- so "İSKİ" and a hypothetical "Işık" would collide, and "IBAN"
would lowercase to "iban" instead of "ıban". Both letters are fixed up
before the regular lower() pass, which already handles the rest of the
Turkish alphabet (ç, ş, ğ, ö, ü) correctly.
"""


def normalize(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower()
