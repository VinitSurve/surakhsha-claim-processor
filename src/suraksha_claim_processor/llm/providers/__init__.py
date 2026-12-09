"""Native provider adapters implementing StructuredJsonClient."""

from suraksha_claim_processor.llm.providers.errors import (
    AdapterCallError,
    OutcomeCertainty,
    ProviderErrorCategory,
    classify_outcome_certainty,
    classify_provider_exception,
)
from suraksha_claim_processor.llm.providers.gemini import GeminiConfig, GeminiJsonAdapter
from suraksha_claim_processor.llm.providers.groq import GroqConfig, GroqJsonAdapter
from suraksha_claim_processor.llm.providers.ollama import OllamaJsonAdapter
from suraksha_claim_processor.llm.providers.schema_adapter import (
    PreparedProviderSchema,
    parse_and_validate_json,
    prepare_gemini_json_schema,
    prepare_groq_json_schema,
)

__all__ = [
    "AdapterCallError",
    "GeminiConfig",
    "GeminiJsonAdapter",
    "GroqConfig",
    "GroqJsonAdapter",
    "OllamaJsonAdapter",
    "OutcomeCertainty",
    "PreparedProviderSchema",
    "ProviderErrorCategory",
    "classify_outcome_certainty",
    "classify_provider_exception",
    "parse_and_validate_json",
    "prepare_gemini_json_schema",
    "prepare_groq_json_schema",
]
