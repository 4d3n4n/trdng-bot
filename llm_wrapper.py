from openai import OpenAI
from config import Config
from loguru import logger

# Singleton client — created once, reused for all calls
_client = None

def _get_client():
    """Lazy-init the OpenAI client (singleton)."""
    global _client
    if _client is None and Config.AI_API_KEY:
        _client = OpenAI(
            base_url="https://integrate.api.nvidia.com/v1",
            api_key=Config.AI_API_KEY
        )
    return _client

def query_llm(system_prompt: str, user_prompt: str) -> str:
    """
    Isolated snippet to query the LLM.
    You can update this function if you change the AI provider or model.
    """
    if not Config.AI_API_KEY:
        logger.warning("AI_API_KEY is missing. Returning empty string.")
        return ""

    try:
        client = _get_client()
        if client is None:
            return ""

        completion = client.chat.completions.create(
            model="deepseek-ai/deepseek-r1", # Updated to a valid model identifier for Nvidia. Please verify the actual model name if needed
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            temperature=0.2,     # Low temperature for deterministic financial decisions
            top_p=0.95,
            max_tokens=2048,     # Adjusted max tokens for typical sentiment analysis limits
            extra_body={"chat_template_kwargs": {"thinking": False}},
            stream=True
        )

        full_response = ""
        for chunk in completion:
            if not getattr(chunk, "choices", None):
                continue
            if chunk.choices and chunk.choices[0].delta.content is not None:
                content = chunk.choices[0].delta.content
                full_response += content

        return full_response

    except Exception as e:
        logger.error(f"LLM API Error: {e}")
        return ""
