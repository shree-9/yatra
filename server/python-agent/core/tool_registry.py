"""
ToolRegistry — Central registry of tools that agents can invoke.

Each tool is a declarative definition (name, description, JSON schema parameters, 
and an execute function). The registry converts these into Gemini function declarations
for LLM function calling.
"""

from dataclasses import dataclass, field
from typing import Callable, Any
import json


@dataclass
class ToolDef:
    """Definition of a tool that an agent can use."""
    name: str
    description: str
    parameters: dict  # JSON Schema for the tool's parameters
    fn: Callable      # The actual function to execute

    def to_gemini_declaration(self) -> dict:
        """Convert to Gemini function declaration format."""
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
        }


class ToolRegistry:
    """
    Central registry of all available tools.
    
    Usage:
        registry = ToolRegistry()
        registry.register(ToolDef(
            name="get_weather",
            description="Get current weather for a city",
            parameters={"type": "object", "properties": {"city": {"type": "string"}}},
            fn=fetch_weather
        ))
        
        result = await registry.execute("get_weather", {"city": "Mathura"})
        declarations = registry.get_gemini_declarations(["get_weather"])
    """

    def __init__(self):
        self._tools: dict[str, ToolDef] = {}

    def register(self, tool: ToolDef):
        """Register a tool definition."""
        self._tools[tool.name] = tool

    def register_many(self, tools: list[ToolDef]):
        """Register multiple tool definitions."""
        for tool in tools:
            self.register(tool)

    def get(self, name: str) -> ToolDef | None:
        """Get a tool definition by name."""
        return self._tools.get(name)

    def has(self, name: str) -> bool:
        """Check if a tool is registered."""
        return name in self._tools

    async def execute(self, name: str, args: dict) -> Any:
        """
        Execute a registered tool with the given arguments.
        Supports both sync and async tool functions.
        """
        tool = self._tools.get(name)
        if tool is None:
            return {"error": f"Tool '{name}' not found in registry"}

        try:
            import asyncio
            result = tool.fn(**args) if args else tool.fn()
            # If the tool function is async, await it
            if asyncio.iscoroutine(result):
                result = await result
            return result
        except Exception as e:
            return {"error": f"Tool '{name}' failed: {str(e)}"}

    def get_gemini_declarations(self, tool_names: list[str] | None = None) -> list[dict]:
        """
        Get Gemini-compatible function declarations for specified tools.
        If tool_names is None, returns declarations for all registered tools.
        """
        if tool_names is None:
            tools = list(self._tools.values())
        else:
            tools = [self._tools[name] for name in tool_names if name in self._tools]

        return [tool.to_gemini_declaration() for tool in tools]

    def get_tool_names(self) -> list[str]:
        """List all registered tool names."""
        return list(self._tools.keys())

    def get_tool_descriptions(self) -> str:
        """Get a formatted string of all tool names and descriptions."""
        lines = []
        for name, tool in self._tools.items():
            lines.append(f"- {name}: {tool.description}")
        return "\n".join(lines)


# Global singleton instance
_registry_instance: ToolRegistry | None = None


def get_tool_registry() -> ToolRegistry:
    """Get the global ToolRegistry singleton."""
    global _registry_instance
    if _registry_instance is None:
        _registry_instance = ToolRegistry()
    return _registry_instance
