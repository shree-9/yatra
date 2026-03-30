"""
AgentBase — Abstract base class for all agents in BrajYatra Multi-Agent System.

Implements the ReAct (Reasoning + Acting) loop:
  think → tool_call → observe → think → ... → final answer

Each agent has its own identity, system prompt, tools, and memory.
"""

import asyncio
import logging
from abc import ABC, abstractmethod
from typing import Any

from core.message_bus import get_message_bus, MessageBus
from core.tool_registry import get_tool_registry, ToolRegistry

logger = logging.getLogger(__name__)

MAX_REACT_ITERATIONS = 10  # Safety limit to prevent infinite loops


class AgentBase(ABC):
    """
    Abstract base class that all BrajYatra agents extend.
    
    Subclasses must define:
        - name: str
        - role: str  
        - system_prompt: str
        - tool_names: list[str]  (tools this agent can use from the registry)
    
    Subclasses may override:
        - post_process(result): to transform the final LLM output
        - handle_message(message): to handle inter-agent messages
    """

    name: str = "BaseAgent"
    role: str = "A generic agent"
    system_prompt: str = ""
    tool_names: list[str] = []

    def __init__(self):
        self.memory: list[dict] = []  # Per-agent conversation history
        self.bus: MessageBus = get_message_bus()
        self.registry: ToolRegistry = get_tool_registry()
        self._gemini_client = None

    @property
    def gemini(self):
        """Lazy-load the Gemini client to avoid circular imports."""
        if self._gemini_client is None:
            from llm.gemini_client import get_gemini_client
            self._gemini_client = get_gemini_client()
        return self._gemini_client

    async def run(self, message: str, context: dict | None = None) -> dict:
        """
        Main entry point. Runs the ReAct loop until the agent produces a final answer.
        
        Args:
            message: The user's message or task description from the supervisor
            context: Optional context dict (session_id, language, weather, etc.)
            
        Returns:
            dict with the agent's final result
        """
        context = context or {}

        # Build conversation for the LLM
        conversation = list(self.memory)  # Copy agent's memory
        conversation.append({"role": "user", "content": message})

        # Get the tool declarations this agent can use
        tool_declarations = self.registry.get_gemini_declarations(self.tool_names) if self.tool_names else []

        logger.info(f"[{self.name}] Starting ReAct loop with {len(tool_declarations)} tools")

        # ReAct loop
        for iteration in range(1, MAX_REACT_ITERATIONS + 1):
            # Think: send to LLM with tools
            think_result = await self.think(conversation, tool_declarations, context)

            if think_result is None:
                logger.warning(f"[{self.name}] Think returned None at iteration {iteration}")
                return {"success": False, "error": f"{self.name} failed to generate a response"}

            # Check if LLM wants to call a tool
            if think_result.get("type") == "function_call":
                tool_name = think_result["name"]
                tool_args = think_result.get("args", {})

                logger.info(f"[{self.name}] Tool call: {tool_name}({tool_args})")

                # Log in message bus for traceability
                self.bus.log_tool_call(self.name, tool_name, tool_args)

                # Execute the tool
                tool_result = await self.execute_tool(tool_name, tool_args)

                # Summarize result for trace (avoid huge data in trace)
                result_summary = self._summarize_result(tool_result)
                self.bus.log_tool_result(self.name, tool_name, result_summary)

                # Add tool call and result to conversation for next LLM turn
                conversation.append({
                    "role": "model",
                    "function_call": {"name": tool_name, "args": tool_args}
                })
                conversation.append({
                    "role": "function",
                    "name": tool_name,
                    "content": tool_result if isinstance(tool_result, str) else str(tool_result)
                })

                logger.info(f"[{self.name}] Tool result received, iteration {iteration}")
                continue

            # LLM returned a text answer — we're done
            if think_result.get("type") == "text":
                raw_result = think_result["content"]
                logger.info(f"[{self.name}] Final answer at iteration {iteration}")

                # Store in agent memory
                self.memory.append({"role": "user", "content": message})
                self.memory.append({"role": "model", "content": raw_result})

                # Trim memory to last 20 turns
                if len(self.memory) > 40:
                    self.memory = self.memory[-40:]

                # Post-process (subclass can override)
                return await self.post_process(raw_result, context)

            # Unknown result type
            logger.warning(f"[{self.name}] Unknown think result type: {think_result}")
            break

        # Exhausted iterations
        logger.warning(f"[{self.name}] Exhausted {MAX_REACT_ITERATIONS} ReAct iterations")
        return {"success": False, "error": f"{self.name} reached maximum iterations without a final answer"}

    async def think(self, conversation: list[dict], tool_declarations: list[dict], context: dict) -> dict | None:
        """
        Send the current conversation to Gemini with tools.
        
        Returns either:
            {"type": "function_call", "name": "...", "args": {...}}
            {"type": "text", "content": "..."}
            None on failure
        """
        try:
            result = await self.gemini.generate_with_tools(
                system_prompt=self.system_prompt,
                conversation=conversation,
                tools=tool_declarations,
            )
            return result
        except Exception as e:
            logger.error(f"[{self.name}] Think error: {e}")
            return None

    async def execute_tool(self, tool_name: str, args: dict) -> Any:
        """Execute a tool from the registry."""
        return await self.registry.execute(tool_name, args)

    async def post_process(self, raw_result: str, context: dict) -> dict:
        """
        Post-process the LLM's final text output into the expected response format.
        Subclasses should override this for custom formatting.
        
        Default: returns {"success": True, "text": raw_result, "source": "gemini"}
        """
        return {
            "success": True,
            "text": raw_result,
            "source": "gemini",
        }

    async def handle_message(self, message) -> Any:
        """
        Handle an incoming message from another agent via the MessageBus.
        Subclasses can override this for inter-agent collaboration.
        
        Default: runs the message content through the agent's run() method.
        """
        content = message.content
        if isinstance(content, dict):
            task = content.get("task", str(content))
            ctx = content.get("context", {})
        else:
            task = str(content)
            ctx = {}
        return await self.run(task, ctx)

    def send_message(self, to_agent: str, content: Any, msg_type: str = "request"):
        """Send a message to another agent via the MessageBus (async wrapper)."""
        return self.bus.publish(self.name, to_agent, content, msg_type)

    def _summarize_result(self, result: Any) -> str:
        """Create a short summary of a tool result for the trace."""
        if isinstance(result, str):
            return result[:200] + "..." if len(result) > 200 else result
        if isinstance(result, list):
            return f"[list of {len(result)} items]"
        if isinstance(result, dict):
            if "error" in result:
                return f"Error: {result['error']}"
            keys = list(result.keys())[:5]
            return f"{{keys: {keys}, ...}}"
        return str(result)[:200]

    def register_with_bus(self):
        """Register this agent's message handler with the MessageBus."""
        self.bus.subscribe(self.name, self.handle_message)

    def __repr__(self):
        return f"<{self.name} tools={self.tool_names}>"
