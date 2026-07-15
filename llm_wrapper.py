"""CrewAI-native model configuration used across My Desk AI."""

from typing import Optional

from crewai import LLM


class LiteLLMWrapper:
    """Keep the app's stable constructor while using CrewAI's supported LLM.

    Older versions adapted LiteLLM through LangChain. CrewAI now requires its
    own ``BaseLLM`` implementation, so the compatibility layer only translates
    the historical ``model_name`` and ``api_base`` argument names.
    """

    def __new__(
        cls,
        model_name: str = "gpt-3.5-turbo",
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        api_base: Optional[str] = None,
        api_key: Optional[str] = None,
    ) -> LLM:
        return LLM(
            model=model_name,
            temperature=temperature,
            max_tokens=max_tokens,
            api_base=api_base,
            api_key=api_key,
        )
