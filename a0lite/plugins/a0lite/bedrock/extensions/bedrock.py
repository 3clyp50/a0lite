"""Amazon Bedrock Runtime over Chat Completions."""

from core.extensions import Call, before
from extensions import llm


llm.PRESETS["bedrock"] = {
    "title": "Amazon Bedrock",
    "description": "Set the AWS region in the URL, then enter a Bedrock API key",
    "url": "https://bedrock-runtime.eu-north-1.amazonaws.com/openai/v1",
    "ask": ["url"],
}


@before("extensions.llm.models")
def models(call: Call) -> None:
    """Bedrock Runtime has no GET /models. Other IDs can be typed."""
    if call.args[0].name == "bedrock":
        call.result = ["openai.gpt-oss-120b-1:0", "openai.gpt-oss-20b-1:0"]
