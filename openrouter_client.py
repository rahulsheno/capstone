"""OpenRouter REST API client for Lumen (backed by OpenAICompatClient)."""
from openai_compat import OpenAICompatClient

_CLIENT = OpenAICompatClient(
    provider="OpenRouter",
    host="openrouter.ai",
    default_model="particle-ai/particle-1:free",
    vault_kind="openrouter_key",
    env_var="OPENROUTER_API_KEY",
    base_path="/api/v1",
)
HOST = _CLIENT.host
DEFAULT_MODEL = _CLIENT.DEFAULT_MODEL
supports_vision = _CLIENT.supports_vision
save_api_key = _CLIENT.save_api_key
clear_api_key = _CLIENT.clear_api_key
get_api_key = _CLIENT.get_api_key
key_status = _CLIENT.key_status
list_models = _CLIENT.list_models
generate = _CLIENT.generate
generate_stream = _CLIENT.generate_stream
chat_tools = _CLIENT.chat_tools
