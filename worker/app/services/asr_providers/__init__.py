"""ASR providers, one module each.

To add a provider: subclass TranscriptionProvider in its own module, add its
ASR_PROVIDER value to the ASRProvider enum in app.core.config and register the
class in PROVIDERS below.
"""

from app.core.config import ASRProvider, Settings
from app.services.asr_providers.assemblyai import AssemblyAIProvider
from app.services.asr_providers.base import Transcription, TranscriptionProvider
from app.services.asr_providers.cohere import CohereProvider
from app.services.asr_providers.deepgram import DeepgramProvider
from app.services.asr_providers.elevenlabs import ElevenLabsProvider
from app.services.asr_providers.groq import GroqProvider
from app.services.asr_providers.openai_compatible import OpenAICompatibleProvider
from app.services.asr_providers.whisper_asr import WhisperASRProvider

PROVIDERS: dict[ASRProvider, type[TranscriptionProvider]] = {
    ASRProvider.GROQ: GroqProvider,
    ASRProvider.WHISPER_ASR: WhisperASRProvider,
    ASRProvider.OPENAI: OpenAICompatibleProvider,
    ASRProvider.COHERE: CohereProvider,
    ASRProvider.DEEPGRAM: DeepgramProvider,
    ASRProvider.ELEVENLABS: ElevenLabsProvider,
    ASRProvider.ASSEMBLYAI: AssemblyAIProvider,
}


def create_provider(settings: Settings) -> TranscriptionProvider:
    """Instantiate the provider selected by ASR_PROVIDER."""
    provider_class = PROVIDERS.get(settings.asr_provider)
    if provider_class is None:
        raise ValueError(f"Unsupported ASR provider: {settings.asr_provider}")
    return provider_class(settings)


__all__ = [
    "PROVIDERS",
    "Transcription",
    "TranscriptionProvider",
    "create_provider",
]
