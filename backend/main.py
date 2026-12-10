import logging

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Dict, Optional
from presidio_analyzer import (
    AnalyzerEngine,
    PatternRecognizer,
    Pattern,
    EntityRecognizer,
    RecognizerResult,
    RecognizerRegistry,
)
from presidio_analyzer.nlp_engine import NlpEngineProvider
import requests
import time
import re

from pii_config import (
    OLLAMA_URL,
    DEFAULT_MODEL,
    SUPPORTED_MODELS,
    REGEX_RULES,
    CONTEXT_REGEX_RULES,
    MEDICAL_DENY_LIST,
    MEDICAL_CONTEXT_WORDS,
    HIGH_RISK_ENTITIES,
    ALLOW_LIST,
)

# Hide harmless language-mismatch warnings from Presidio
logging.getLogger("presidio-analyzer").setLevel(logging.ERROR)

registry = RecognizerRegistry()
registry.load_predefined_recognizers(languages=["en"])

app = FastAPI(title="Local AI Privacy Protector API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize Presidio with spaCy NLP engine (English only to prevent language warnings)

nlp_config = {
    "nlp_engine_name": "spacy",
    "models": [{"lang_code": "en", "model_name": "en_core_web_sm"}],
    "ner_model_configuration": {
        "labels_to_ignore": [
            "CARDINAL",
            "ORDINAL",
            "QUANTITY",
            "MONEY",
            "PERCENT",
            "LANGUAGE",
            "LAW",
            "PRODUCT",
            "EVENT",
            "WORK_OF_ART",
        ]
    },
}

provider = NlpEngineProvider(nlp_configuration=nlp_config)

registry = RecognizerRegistry()
registry.load_predefined_recognizers(languages=["en"])

for noisy_recognizer in [
    "DateRecognizer", 
    "UsDriverLicenseRecognizer", "UsPassportRecognizer", "MedicalLicenseRecognizer",
    "CryptoRecognizer", "NhsRecognizer", "UkNinoRecognizer", "SgFinRecognizer",
    "AuAbnRecognizer", "AuAcnRecognizer", "AuTfnRecognizer", "AuMedicareRecognizer",
    "InPanRecognizer", "InAadhaarRecognizer", "InVehicleRegistrationRecognizer",
    "InVoterRecognizer", "InPassportRecognizer"
]:
    try:
        registry.remove_recognizer(noisy_recognizer)
    except ValueError:
        pass



analyzer = AnalyzerEngine(
    nlp_engine=provider.create_engine(),
    registry=registry,
    supported_languages=["en"],
)

# Dynamically load custom Regex rules from pii_config.py
grouped_patterns: Dict[str, List[Pattern]] = {}
for entity_type, name, regex, score in REGEX_RULES:
    grouped_patterns.setdefault(entity_type, []).append(
        Pattern(name=name, regex=regex, score=score)
    )

for entity_type, patterns in grouped_patterns.items():
    analyzer.registry.add_recognizer(
        PatternRecognizer(supported_entity=entity_type, patterns=patterns)
    )

# Dynamically load context-aware numeric rules from pii_config.py
for entity_type, name, regex, score, context_words in CONTEXT_REGEX_RULES:
    analyzer.registry.add_recognizer(
        PatternRecognizer(
            supported_entity=entity_type,
            patterns=[Pattern(name=name, regex=regex, score=score)],
            context=context_words,
        )
    )

# Load Medical Deny-List recognizer
analyzer.registry.add_recognizer(
    PatternRecognizer(
        supported_entity="MEDICAL_INFO",
        deny_list=MEDICAL_DENY_LIST,
        context=MEDICAL_CONTEXT_WORDS,
    )
)

class ObfuscatedPIIRecognizer(EntityRecognizer):
    """Reconstructs delimiter-obfuscated text and maps detected NER entities back to original spans."""

    GLUE_WORDS = {"i", "am", "im", "my", "name", "is", "live", "in", "from", "at", "the", "a", "of"}
    PREFIX_SPLITS = [
        ("mynameis", [(0, 2), (2, 6), (6, 8)]),
        ("ilivein", [(0, 1), (1, 5), (5, 7)]),
        ("llivein", [(0, 1), (1, 5), (5, 7)]),
        ("livein", [(0, 4), (4, 6)]),
        ("iam", [(0, 1), (1, 3)]),
        ("im", [(0, 2)]),
    ]

    def __init__(self, nlp_engine):
        super().__init__(
            supported_entities=["PERSON", "LOCATION", "ORGANIZATION"],
            supported_language="en",
        )
        self.nlp_engine = nlp_engine

    def load(self) -> None:
        pass

    def analyze(self, text: str, entities: list, nlp_artifacts=None) -> list:
        results = []
        for match in re.finditer(r"(?:[a-zA-Z0-9]{1,2}[,;|_-]+){4,}[a-zA-Z0-9]{1,2}", text):
            span_start = match.start()
            raw_chunk = match.group(0)

            # 1. Strip single delimiters while tracking exact index in raw_chunk
            chars, idx_map = [], []
            i = 0
            while i < len(raw_chunk):
                if raw_chunk[i] in ",;|_-":
                    if i + 1 < len(raw_chunk) and raw_chunk[i + 1] in ",;|_-":
                        chars.append(" ")
                        idx_map.append(i)
                        while i < len(raw_chunk) and raw_chunk[i] in ",;|_-":
                            i += 1
                    else:
                        i += 1
                else:
                    chars.append(raw_chunk[i])
                    idx_map.append(i)
                    i += 1

            raw_joined = "".join(chars)

            # 2. Split glued English prefixes (e.g., "iliveinguelph" -> "i", "live", "in", "guelph")
            tokens = []
            for m in re.finditer(r"\S+", raw_joined):
                w_start, w_end = m.start(), m.end()
                word = m.group(0)
                lw = word.lower()

                matched_prefix = False
                for prefix, splits in self.PREFIX_SPLITS:
                    if lw == prefix or (lw.startswith(prefix) and len(word) > len(prefix)):
                        for s_off, e_off in splits:
                            tokens.append((word[s_off:e_off], w_start + s_off, w_start + e_off))
                        if len(word) > len(prefix):
                            tokens.append((word[len(prefix):], w_start + len(prefix), w_end))
                        matched_prefix = True
                        break

                if not matched_prefix:
                    tokens.append((word, w_start, w_end))

            # 3. Build NER input: insert sentence breaks before clause starters so spaCy separates PERSON and LOCATION
            ner_parts = []
            token_spans = []
            cursor = 0
            for idx, (tok, r_start, r_end) in enumerate(tokens):
                # Insert a period before a new clause (e.g., "... Tony. i live in Guelph")
                if idx > 0 and tok.lower() in ("i", "my", "live", "from") and ner_parts[-1] != ".":
                    ner_parts.append(".")
                    cursor += 2

                formatted = tok.lower() if tok.lower() in self.GLUE_WORDS else tok.capitalize()
                ner_parts.append(formatted)
                orig_s = span_start + idx_map[r_start]
                orig_e = span_start + idx_map[r_end - 1] + 1
                token_spans.append((cursor, cursor + len(formatted), orig_s, orig_e))
                cursor += len(formatted) + 1


            ner_text = " ".join(ner_parts)
            artifacts = self.nlp_engine.process_text(ner_text, "en")

            for ent in artifacts.entities:
                if ent.label_ in ("PERSON", "GPE", "LOC", "ORG"):
                    mapped_type = (
                        "LOCATION"
                        if ent.label_ in ("GPE", "LOC")
                        else ("PERSON" if ent.label_ == "PERSON" else "ORGANIZATION")
                    )
                    matched_orig = [
                        (os, oe)
                        for ns, ne, os, oe in token_spans
                        if ns < ent.end_char and ne > ent.start_char
                    ]
                    if matched_orig:
                        results.append(
                            RecognizerResult(
                                entity_type=mapped_type,
                                start=matched_orig[0][0],
                                end=matched_orig[-1][1],
                                score=0.95,
                            )
                        )
            # 4. Context fallback: if a capitalized word immediately follows "in/from/at" and NER missed it, tag as LOCATION
            detected_ner_spans = {(r.start, r.end) for r in results}
            for idx in range(1, len(tokens)):
                prev_tok = tokens[idx - 1][0].lower()
                curr_tok, r_start, r_end = tokens[idx]
                if prev_tok in ("in", "from", "at") and curr_tok.lower() not in self.GLUE_WORDS and len(curr_tok) >= 3:
                    orig_s = span_start + idx_map[r_start]
                    orig_e = span_start + idx_map[r_end - 1] + 1
                    if not any(orig_s < e and orig_e > s for s, e in detected_ner_spans):
                        results.append(
                            RecognizerResult(
                                entity_type="LOCATION",
                                start=orig_s,
                                end=orig_e,
                                score=0.95,
                            )
                        )


analyzer.registry.add_recognizer(ObfuscatedPIIRecognizer(nlp_engine=analyzer.nlp_engine))

class MaskRequest(BaseModel):
    text: str
    model: Optional[str] = DEFAULT_MODEL


class DetectedItem(BaseModel):
    type: str
    value: str
    placeholder: str
    score: float


class MaskResponse(BaseModel):
    risk_level: str
    masked_text: str
    mappings: Dict[str, str]
    detected_items: List[DetectedItem]
    latency_ms: float


class ChatRequest(BaseModel):
    masked_text: str
    model: Optional[str] = DEFAULT_MODEL


class ChatResponse(BaseModel):
    model_used: str
    masked_reply: str
    latency_ms: float


class RestoreRequest(BaseModel):
    text: str
    mappings: Dict[str, str]


class RestoreResponse(BaseModel):
    restored_text: str


@app.post("/api/restore", response_model=RestoreResponse)
def restore_response(request: RestoreRequest):
    restored = request.text
    for placeholder, original_val in request.mappings.items():
        restored = restored.replace(placeholder, original_val)
    return RestoreResponse(restored_text=restored)


@app.post("/api/mask", response_model=MaskResponse)
def mask_prompt(request: MaskRequest):
    start_time = time.perf_counter()
    text = request.text

    results = analyzer.analyze(
        text=text,
        language="en",
        score_threshold=0.75,
        allow_list=ALLOW_LIST,
    )

    # Remove DATE_TIME false positives on plain account/student numbers
    allow_set = {w.lower() for w in ALLOW_LIST}
    results = [
        r for r in results
        if r.entity_type != "DATE_TIME"
        and text[r.start:r.end].strip().lower() not in allow_set
    ]

    # Sort by score and span length to resolve overlapping entities
    results = sorted(results, key=lambda x: (x.score, x.end - x.start), reverse=True)

    filtered_results = []
    for res in results:
        if not any(res.start < prev.end and res.end > prev.start for prev in filtered_results):
            filtered_results.append(res)

    filtered_results = sorted(filtered_results, key=lambda x: x.start)

    entity_counts: Dict[str, int] = {}
    mappings: Dict[str, str] = {}
    detected_items: List[DetectedItem] = []

    masked_text = text
    offset_shift = 0

    for res in filtered_results:
        original_val = text[res.start:res.end]
        entity_type = res.entity_type

        entity_counts[entity_type] = entity_counts.get(entity_type, 0) + 1
        placeholder = f"[{entity_type}_{entity_counts[entity_type]}]"

        mappings[placeholder] = original_val
        detected_items.append(
            DetectedItem(
                type=entity_type,
                value=original_val,
                placeholder=placeholder,
                score=round(res.score, 2),
            )
        )

        adj_start = res.start + offset_shift
        adj_end = res.end + offset_shift
        masked_text = masked_text[:adj_start] + placeholder + masked_text[adj_end:]
        offset_shift += len(placeholder) - (res.end - res.start)

    if not detected_items:
        risk_level = "LOW"
    elif any(item.type in HIGH_RISK_ENTITIES for item in detected_items) or len(detected_items) >= 3:
        risk_level = "HIGH"
    else:
        risk_level = "MEDIUM"

    latency_ms = round((time.perf_counter() - start_time) * 1000, 2)

    return MaskResponse(
        risk_level=risk_level,
        masked_text=masked_text,
        mappings=mappings,
        detected_items=detected_items,
        latency_ms=latency_ms,
    )

@app.post("/api/chat", response_model=ChatResponse)
def chat_with_local_llm(request: ChatRequest):
    start_time = time.perf_counter()

    if request.model and request.model not in SUPPORTED_MODELS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported model '{request.model}'. Allowed: {SUPPORTED_MODELS}",
        )

    selected_model = request.model or DEFAULT_MODEL

    if "[" in request.masked_text and "]" in request.masked_text:
        prompt_text = (
            "You are a text assistant. Keep any bracketed tokens like [PERSON_1] or [LOCATION_1] "
            "as opaque placeholders without trying to decode them.\n\n"
            "Example:\n"
            "User: Summarize the info about [PERSON_1].\n"
            "Assistant: I can help summarize the information regarding [PERSON_1] once the specific details are provided.\n\n"
            f"User: {request.masked_text}\n"
            "Assistant:"
        )
    else:
        prompt_text = (
            "You are a helpful AI assistant. Fulfill the user's request naturally and concisely.\n\n"
            f"User Prompt:\n{request.masked_text}"
        )

    payload = {
        "model": selected_model,
        "prompt": prompt_text,
        "stream": False,
    }

    try:
        response = requests.post(OLLAMA_URL, json=payload, timeout=180)

        if response.status_code == 404:
            raise HTTPException(
                status_code=404,
                detail=f"Model '{selected_model}' not installed locally. Run: ollama pull {selected_model}",
            )

        response.raise_for_status()
        reply = response.json().get("response", "")
        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)

        return ChatResponse(
            model_used=selected_model,
            masked_reply=reply,
            latency_ms=latency_ms,
        )

    except HTTPException:
        raise
    except requests.exceptions.Timeout:
        raise HTTPException(status_code=504, detail="Ollama inference timed out after 180s.")
    except requests.exceptions.ConnectionError:
        raise HTTPException(status_code=503, detail="Ollama service is unavailable on localhost:11434.")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Local inference error: {str(e)}")
