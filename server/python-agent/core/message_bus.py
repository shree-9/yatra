"""
MessageBus — Inter-agent communication channel for BrajYatra Multi-Agent System.

Provides pub/sub messaging between agents with full trace logging.
Each request gets its own trace that can be returned in the API response
as proof of multi-agent communication.
"""

import time
from dataclasses import dataclass, field, asdict
from typing import Callable, Any


@dataclass
class Message:
    from_agent: str
    to_agent: str
    msg_type: str  # "request", "response", "tool_call", "tool_result"
    content: Any
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {
            "from": self.from_agent,
            "to": self.to_agent,
            "type": self.msg_type,
            "content": self.content if isinstance(self.content, (str, dict, list)) else str(self.content),
            "timestamp": round(self.timestamp, 3),
        }


class MessageBus:
    """
    Singleton-style pub/sub message bus for inter-agent communication.
    
    Usage:
        bus = MessageBus()
        bus.subscribe("WeatherAgent", weather_agent.handle_message)
        bus.publish("ItineraryAgent", "WeatherAgent", {"type": "request", "city": "Mathura"})
        trace = bus.get_trace()  # Full communication log
    """

    def __init__(self):
        self._subscribers: dict[str, Callable] = {}
        self._trace: list[Message] = []

    def subscribe(self, agent_name: str, handler: Callable):
        """Register an agent's message handler."""
        self._subscribers[agent_name] = handler

    def unsubscribe(self, agent_name: str):
        """Remove an agent's subscription."""
        self._subscribers.pop(agent_name, None)

    async def publish(self, from_agent: str, to_agent: str, content: Any, msg_type: str = "request") -> Any:
        """
        Send a message from one agent to another and return the response.
        The message is logged in the trace for explainability.
        """
        message = Message(
            from_agent=from_agent,
            to_agent=to_agent,
            msg_type=msg_type,
            content=content,
        )
        self._trace.append(message)

        handler = self._subscribers.get(to_agent)
        if handler is None:
            error_msg = Message(
                from_agent="MessageBus",
                to_agent=from_agent,
                msg_type="error",
                content=f"Agent '{to_agent}' not found or not registered",
            )
            self._trace.append(error_msg)
            return None

        # Call the target agent's handler
        result = await handler(message)

        # Log the response
        response_msg = Message(
            from_agent=to_agent,
            to_agent=from_agent,
            msg_type="response",
            content=result if isinstance(result, (str, dict, list)) else str(result),
        )
        self._trace.append(response_msg)

        return result

    def log_tool_call(self, agent_name: str, tool_name: str, args: dict):
        """Log a tool call in the trace (for explainability)."""
        self._trace.append(Message(
            from_agent=agent_name,
            to_agent="ToolRegistry",
            msg_type="tool_call",
            content={"tool": tool_name, "args": args},
        ))

    def log_tool_result(self, agent_name: str, tool_name: str, result_summary: str):
        """Log a tool result in the trace."""
        self._trace.append(Message(
            from_agent="ToolRegistry",
            to_agent=agent_name,
            msg_type="tool_result",
            content={"tool": tool_name, "result": result_summary},
        ))

    def get_trace(self) -> list[dict]:
        """Get the full message trace as serializable dicts."""
        return [msg.to_dict() for msg in self._trace]

    def clear(self):
        """Clear the trace. Call at the start of each new request."""
        self._trace.clear()

    def get_trace_summary(self) -> str:
        """Get a human-readable summary of the trace."""
        lines = []
        for msg in self._trace:
            if msg.msg_type == "tool_call":
                tool_info = msg.content if isinstance(msg.content, dict) else {}
                lines.append(f"  [{msg.from_agent}] → tool:{tool_info.get('tool', '?')}")
            elif msg.msg_type == "tool_result":
                tool_info = msg.content if isinstance(msg.content, dict) else {}
                lines.append(f"  tool:{tool_info.get('tool', '?')} → [{msg.to_agent}]")
            elif msg.msg_type in ("request", "response"):
                lines.append(f"  [{msg.from_agent}] → [{msg.to_agent}] ({msg.msg_type})")
        return "\n".join(lines)


# Global singleton instance
_bus_instance: MessageBus | None = None


def get_message_bus() -> MessageBus:
    """Get the global MessageBus singleton."""
    global _bus_instance
    if _bus_instance is None:
        _bus_instance = MessageBus()
    return _bus_instance
