---
description: Frequently asked questions about qaechi-parser.
comments: true
---

# FAQ

??? question "Does qaechi-parser need an OpenAI key?"
    No. Parser plugins never call an LLM, and with no key the LLM route falls back to stub
    mode, which returns `null`s with the reason in `notes`.

??? question "Why did a value come back as `null`?"
    qaechi-parser prefers `null` to a guess. Check `notes` and `quoteCheck.notInSource`
    in the result for the reason.

??? question "Can it read scanned PDFs?"
    Not directly. Pages without a text layer are reported as `no text on N page(s)`.
    Put an OCR step in front.

??? question "Which version am I reading?"
    The version switcher in the header shows it. `latest` is the newest release,
    `dev` tracks the `main` branch.
