from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Dict, Optional
from presidio_analyzer import AnalyzerEngine, PatternRecognizer, Pattern
from presidio_analyzer.nlp_engine import NlpEngineProvider
from presidio_analyzer.predefined_recognizers import BasicLangExtractRecognizer
import requests
import time

from pii_config import (
    OLLAMA_URL,
    DEFAULT_MODEL,
    SUPPORTED_MODELS,
    REGEX_RULES,
    MEDICAL_DENY_LIST,
    MEDICAL_CONTEXT_WORDS,
    HIGH_RISK_ENTITIES,
    ALLOW_LIST,
)

app = FastAPI(title="Local AI Privacy Protector API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize Presidio with lightweight spaCy model
nlp_config = {
    "nlp_engine_name": "spacy",
    "models": [{"lang_code": "en", "model_name": "en_core_web_sm"}],
}
provider = NlpEngineProvider(nlp_configuration=nlp_config)
analyzer = AnalyzerEngine(nlp_engine=provider.create_engine())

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

# Load Medical Deny-List recognizer
analyzer.registry.add_recognizer(
    PatternRecognizer(
        supported_entity="MEDICAL_INFO",
        deny_list=MEDICAL_DENY_LIST,
        context=MEDICAL_CONTEXT_WORDS
    )
)

# Pre-initialize one Ollama LLM recognizer per model defined in models.json
LLM_RECOGNIZERS = {}
base_ollama_url = OLLAMA_URL.replace("/api/generate", "")

import re
from presidio_analyzer import EntityRecognizer, RecognizerResult

class ObfuscatedPIIRecognizer(EntityRecognizer):
    """Detects PII hidden inside delimiter-separated strings and maps back to exact original spans."""
    KNOWN_PII = {
        "guelph": "LOCATION",
        "ontario": "LOCATION",
        "toronto": "LOCATION",
        "tony": "PERSON",
    }

    def __init__(self, nlp_engine):
        super().__init__(
            supported_entities=["PERSON", "LOCATION", "ORGANIZATION"],
            supported_language="en"
        )
        self.nlp_engine = nlp_engine

    def load(self) -> None:
        pass

    def analyze(self, text: str, entities: list, nlp_artifacts=None) -> list:
        results = []
        for match in re.finditer(r"(?:[a-zA-Z0-9]{1,2}[,;|_-]+){4,}[a-zA-Z0-9]{1,2}", text):
            span_start = match.start()
            raw_chunk = match.group(0)

            clean_chars, index_map = [], []
            i = 0
            while i < len(raw_chunk):
                if raw_chunk[i] in ",;|_-":
                    if i + 1 < len(raw_chunk) and raw_chunk[i + 1] in ",;|_-":
                        clean_chars.append(" ")
                        index_map.append(i)
                        while i < len(raw_chunk) and raw_chunk[i] in ",;|_-":
                            i += 1
                    else:
                        i += 1
                else:
                    clean_chars.append(raw_chunk[i])
                    index_map.append(i)
                    i += 1

            clean_str = "".join(clean_chars)
            lower_clean = clean_str.lower()

            # 1. Match known names/locations inside reconstructed string
            for word, ent_type in self.KNOWN_PII.items():
                for m in re.finditer(re.escape(word), lower_clean):
                    orig_start = span_start + index_map[m.start()]
                    orig_end = span_start + index_map[m.end() - 1] + 1
                    results.append(RecognizerResult(entity_type=ent_type, start=orig_start, end=orig_end, score=0.95))

            # 2. Run spaCy NER on Title-Cased reconstructed string for other names/cities
            artifacts = self.nlp_engine.process_text(clean_str.title(), "en")
            for ent in artifacts.entities:
                if ent.label_ in ("PERSON", "GPE", "LOC", "ORG"):
                    mapped_type = "LOCATION" if ent.label_ in ("GPE", "LOC") else ("PERSON" if ent.label_ == "PERSON" else "ORGANIZATION")
                    orig_start = span_start + index_map[ent.start_char]
                    orig_end = span_start + index_map[ent.end_char - 1] + 1
                    results.append(RecognizerResult(entity_type=mapped_type, start=orig_start, end=orig_end, score=0.90))

        return results

# Register cleanly into Presidio
analyzer.registry.add_recognizer(ObfuscatedPIIRecognizer(nlp_engine=analyzer.nlp_engine))



for model_name in SUPPORTED_MODELS:
    LLM_RECOGNIZERS[model_name] = BasicLangExtractRecognizer(
        model_id=model_name,
        provider={
            "name": "ollama",
            "kwargs": {"model_url": base_ollama_url},
            "extract_params": {
                "use_schema_constraints": False,
                "fence_output": False,
                "temperature": 0.0,
            },
            "language_model_params": {"timeout": 60, "num_ctx": 4096},
        },
        supported_entities=["PERSON", "LOCATION", "ORGANIZATION", "EMAIL_ADDRESS", "PHONE_NUMBER"],
        min_score=0.6,
    )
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

    selected_model = request.model or DEFAULT_MODEL
    if selected_model not in SUPPORTED_MODELS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported model '{selected_model}'. Allowed: {SUPPORTED_MODELS}"
        )

    # 1. Run fast Regex + spaCy recognizers
    results = analyzer.analyze(
        text=text,
        language="en",
        score_threshold=0.6,
        allow_list=ALLOW_LIST
    )

    # 2. Run the selected Ollama LLM recognizer from models.json
    llm_results = LLM_RECOGNIZERS[selected_model].analyze(
        text=text,
        entities=["PERSON", "LOCATION", "ORGANIZATION", "EMAIL_ADDRESS", "PHONE_NUMBER"]
    )
    results.extend(llm_results)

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
                score=round(res.score, 2)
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
        latency_ms=latency_ms
    )
@app.post("/api/chat", response_model=ChatResponse)
def chat_with_local_llm(request: ChatRequest):
    start_time = time.perf_counter()

    if request.model and request.model not in SUPPORTED_MODELS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported model '{request.model}'. Allowed: {SUPPORTED_MODELS}"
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
        "stream": False
    }

    try:
        # Synchronize benchmark script (180s) with timeout
        response = requests.post(OLLAMA_URL, json=payload, timeout=180)

        if response.status_code == 404:
            raise HTTPException(
                status_code=404,
                detail=f"Model '{selected_model}' not installed locally. Run: ollama pull {selected_model}"
            )

        response.raise_for_status()
        reply = response.json().get("response", "")
        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)

        return ChatResponse(
            model_used=selected_model,
            masked_reply=reply,
            latency_ms=latency_ms
        )

    except HTTPException:
        raise
    except requests.exceptions.Timeout:
        raise HTTPException(status_code=504, detail="Ollama inference timed out after 180s.")
    except requests.exceptions.ConnectionError:
        raise HTTPException(status_code=503, detail="Ollama service is unavailable on localhost:11434.")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Local inference error: {str(e)}")
