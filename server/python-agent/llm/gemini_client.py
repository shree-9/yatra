"""
GeminiClient — Wrapper for Google Generative AI Python SDK.

Provides three main methods:
  - generate_response(): simple text generation
  - generate_json(): text generation with JSON parsing
  - generate_with_tools(): function calling for the ReAct loop (KEY for multi-agent)
"""

import json
import logging
import os
import re

import google.generativeai as genai
from google.generativeai.types import GenerationConfig

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-2.5-flash-preview-05-20"


class GeminiClient:
    """
    Wrapper around the Google Generative AI SDK.
    Supports text generation, JSON generation, and tool/function calling.
    """

    def __init__(self, api_key: str | None = None, model_name: str | None = None):
        self.api_key = api_key or os.getenv("GEMINI_API_KEY", "")
        self.model_name = model_name or os.getenv("GEMINI_MODEL", DEFAULT_MODEL)

        if not self.api_key:
            raise ValueError("GEMINI_API_KEY is required. Set it in .env or pass it directly.")

        genai.configure(api_key=self.api_key)
        logger.info(f"[Gemini] Configured with model: {self.model_name}")

    def _get_model(self, system_instruction: str | None = None, tools=None, json_mode: bool = False):
        """Create a GenerativeModel instance with optional system prompt and tools."""
        config = {}
        if json_mode:
            config["response_mime_type"] = "application/json"

        kwargs = {"model_name": self.model_name}
        if system_instruction:
            kwargs["system_instruction"] = system_instruction
        if tools:
            kwargs["tools"] = tools
        if config:
            kwargs["generation_config"] = GenerationConfig(**config)

        return genai.GenerativeModel(**kwargs)

    async def generate_response(
        self,
        system_prompt: str,
        user_message: str,
        history: list[dict] | None = None,
    ) -> dict:
        """
        Generate a text response.

        Returns: {"success": True, "text": "...", "source": "gemini"} or
                 {"success": False, "error": "..."}
        """
        try:
            model = self._get_model(system_instruction=system_prompt)

            # Build contents from history + user message
            contents = self._build_contents(history, user_message)

            response = model.generate_content(contents)

            if response and response.text:
                return {"success": True, "text": response.text, "source": "gemini"}
            else:
                return {"success": False, "error": "Empty response from Gemini"}

        except Exception as e:
            logger.error(f"[Gemini] generate_response error: {e}")
            return {"success": False, "error": str(e)}

    async def generate_json(
        self,
        system_prompt: str,
        user_message: str,
    ) -> dict:
        """
        Generate a JSON response. Tries JSON mode first, falls back to regex parsing.

        Returns: {"success": True, "data": {...}, "source": "gemini"} or
                 {"success": False, "error": "..."}
        """
        try:
            # Try with JSON mode
            model = self._get_model(system_instruction=system_prompt, json_mode=True)
            response = model.generate_content(user_message)

            if response and response.text:
                data = json.loads(response.text)
                return {"success": True, "data": data, "source": "gemini"}

        except json.JSONDecodeError:
            # Try to extract JSON from the response text
            if response and response.text:
                extracted = self._extract_json(response.text)
                if extracted is not None:
                    return {"success": True, "data": extracted, "source": "gemini"}
            logger.warning("[Gemini] JSON parse failed, trying without JSON mode")
        except Exception as e:
            logger.warning(f"[Gemini] JSON mode failed: {e}, trying without JSON mode")

        # Fallback: generate without JSON mode and extract
        try:
            model = self._get_model(system_instruction=system_prompt)
            response = model.generate_content(user_message)
            if response and response.text:
                extracted = self._extract_json(response.text)
                if extracted is not None:
                    return {"success": True, "data": extracted, "source": "gemini"}
                return {"success": False, "error": "Could not parse JSON from response"}
            return {"success": False, "error": "Empty response from Gemini"}
        except Exception as e:
            logger.error(f"[Gemini] generate_json fallback error: {e}")
            return {"success": False, "error": str(e)}

    async def generate_with_tools(
        self,
        system_prompt: str,
        conversation: list[dict],
        tools: list[dict],
    ) -> dict | None:
        """
        Generate a response with function calling support.
        This is the KEY method for the multi-agent ReAct loop.

        Args:
            system_prompt: Agent's system prompt
            conversation: List of conversation turns
            tools: List of Gemini function declarations

        Returns:
            {"type": "function_call", "name": "...", "args": {...}} — agent wants to call a tool
            {"type": "text", "content": "..."} — agent produced a final answer
            None — on failure
        """
        try:
            # Build Gemini tools format
            gemini_tools = None
            if tools:
                gemini_tools = [genai.protos.Tool(
                    function_declarations=[
                        genai.protos.FunctionDeclaration(
                            name=t["name"],
                            description=t["description"],
                            parameters=self._schema_to_proto(t.get("parameters", {})),
                        )
                        for t in tools
                    ]
                )]

            model = self._get_model(
                system_instruction=system_prompt,
                tools=gemini_tools,
            )

            # Build contents
            contents = self._build_tool_contents(conversation)

            response = model.generate_content(contents)

            if not response or not response.candidates:
                return None

            candidate = response.candidates[0]
            part = candidate.content.parts[0]

            # Check if it's a function call
            if part.function_call and part.function_call.name:
                fc = part.function_call
                args = {}
                if fc.args:
                    # Convert MapComposite to dict
                    for key, value in fc.args.items():
                        args[key] = self._proto_value_to_python(value)
                return {
                    "type": "function_call",
                    "name": fc.name,
                    "args": args,
                }

            # It's a text response
            if part.text:
                return {"type": "text", "content": part.text}

            return None

        except Exception as e:
            logger.error(f"[Gemini] generate_with_tools error: {e}")
            return None

    async def generate_with_search(
        self,
        system_prompt: str,
        user_message: str,
    ) -> dict:
        """
        Generate with Google Search grounding enabled.
        Used by the SearchAgent for live web results.
        """
        try:
            model = self._get_model(
                system_instruction=system_prompt,
                tools="google_search_retrieval",
            )
            response = model.generate_content(user_message)

            if response and response.text:
                grounding_metadata = None
                if hasattr(response, 'candidates') and response.candidates:
                    candidate = response.candidates[0]
                    if hasattr(candidate, 'grounding_metadata'):
                        grounding_metadata = str(candidate.grounding_metadata)

                return {
                    "success": True,
                    "text": response.text,
                    "source": "gemini-search",
                    "groundingMetadata": grounding_metadata,
                }
            return {"success": False, "error": "Empty search response"}

        except Exception as e:
            logger.error(f"[Gemini] generate_with_search error: {e}")
            return {"success": False, "error": str(e)}

    async def health_check(self) -> bool:
        """Quick health check — can we reach Gemini?"""
        try:
            model = self._get_model()
            response = model.generate_content("Say 'ok'")
            return bool(response and response.text)
        except Exception:
            return False

    # ── Helper methods ──

    def _build_contents(self, history: list[dict] | None, user_message: str) -> list:
        """Build Gemini contents from history + user message."""
        contents = []
        if history:
            for msg in history:
                role = msg.get("role", "user")
                content = msg.get("content", "")
                if role in ("user", "model"):
                    contents.append({"role": role, "parts": [content]})
                elif role == "assistant":
                    contents.append({"role": "model", "parts": [content]})
        contents.append({"role": "user", "parts": [user_message]})
        return contents

    def _build_tool_contents(self, conversation: list[dict]) -> list:
        """Build Gemini contents from a conversation with possible function calls/results."""
        contents = []
        for msg in conversation:
            role = msg.get("role", "user")

            if role == "function":
                # Function result
                contents.append(genai.protos.Content(
                    parts=[genai.protos.Part(
                        function_response=genai.protos.FunctionResponse(
                            name=msg.get("name", "unknown"),
                            response={"result": msg.get("content", "")},
                        )
                    )],
                    role="function",
                ))
            elif role == "model" and "function_call" in msg:
                # Model's function call
                fc = msg["function_call"]
                contents.append(genai.protos.Content(
                    parts=[genai.protos.Part(
                        function_call=genai.protos.FunctionCall(
                            name=fc["name"],
                            args=fc.get("args", {}),
                        )
                    )],
                    role="model",
                ))
            elif role in ("user", "model"):
                contents.append({"role": role, "parts": [msg.get("content", "")]})
            elif role == "assistant":
                contents.append({"role": "model", "parts": [msg.get("content", "")]})

        return contents

    def _schema_to_proto(self, schema: dict):
        """Convert JSON schema dict to Gemini Schema proto."""
        if not schema:
            return None
        return genai.protos.Schema(
            type=self._map_type(schema.get("type", "object")),
            properties={
                k: genai.protos.Schema(
                    type=self._map_type(v.get("type", "string")),
                    description=v.get("description", ""),
                )
                for k, v in schema.get("properties", {}).items()
            } if schema.get("properties") else None,
            required=schema.get("required"),
            description=schema.get("description", ""),
        )

    def _map_type(self, type_str: str):
        """Map JSON schema type string to Gemini Type enum."""
        type_map = {
            "string": genai.protos.Type.STRING,
            "number": genai.protos.Type.NUMBER,
            "integer": genai.protos.Type.INTEGER,
            "boolean": genai.protos.Type.BOOLEAN,
            "array": genai.protos.Type.ARRAY,
            "object": genai.protos.Type.OBJECT,
        }
        return type_map.get(type_str, genai.protos.Type.STRING)

    def _proto_value_to_python(self, value) -> any:
        """Convert a protobuf value to a Python native type."""
        if isinstance(value, (str, int, float, bool)):
            return value
        if isinstance(value, list):
            return [self._proto_value_to_python(v) for v in value]
        if isinstance(value, dict):
            return {k: self._proto_value_to_python(v) for k, v in value.items()}
        # Try to convert MapComposite-like objects
        try:
            return dict(value)
        except (TypeError, ValueError):
            return str(value)

    def _extract_json(self, text: str) -> dict | list | None:
        """Try to extract JSON from text that might contain markdown code blocks."""
        # Try the raw text first
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # Try to find JSON in code blocks
        patterns = [
            r'```json\s*\n(.*?)```',
            r'```\s*\n(.*?)```',
            r'\{[\s\S]*\}',
            r'\[[\s\S]*\]',
        ]
        for pattern in patterns:
            match = re.search(pattern, text, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group(1) if match.lastindex else match.group(0))
                except (json.JSONDecodeError, IndexError):
                    continue
        return None


# Global singleton
_client_instance: GeminiClient | None = None


def get_gemini_client() -> GeminiClient:
    """Get the global GeminiClient singleton."""
    global _client_instance
    if _client_instance is None:
        _client_instance = GeminiClient()
    return _client_instance
