"""TokenRouter REST API client for Lumen (backed by OpenAICompatClient)."""
from openai_compat import OpenAICompatClient

_CLIENT = OpenAICompatClient(
    provider="TokenRouter",
    host="api.tokenrouter.com",
    default_model="deepseek/deepseek-v4.1-flash-1214-free",
    vault_kind="tokenrouter_key",
    env_var="TOKENROUTER_API_KEY",
)
HOST = _CLIENT.host
DEFAULT_MODEL = _CLIENT.DEFAULT_MODEL
save_api_key = _CLIENT.save_api_key
clear_api_key = _CLIENT.clear_api_key
get_api_key = _CLIENT.get_api_key
key_status = _CLIENT.key_status
list_models = _CLIENT.list_models
generate = _CLIENT.generate
generate_stream = _CLIENT.generate_stream
chat_tools = _CLIENT.chat_tools
supports_vision = _CLIENT.supports_vision
