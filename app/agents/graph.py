"""
LangGraph workflow for the booking conversation.

New LLM-driven flow:
    START -> chat_node -> (tools_condition) -> ToolNode(TOOLS) -> chat_node -> ... -> END

chat_node calls the Groq chat model bound to TOOLS (parallel tool calls disabled).
The ToolNode applies Command state updates returned by the tools.
Tool-call loops are capped at 6 per user turn; if exceeded, the turn ends with an
apology message.
"""
from typing import Optional

from langgraph.graph import StateGraph, START, END
from langgraph.graph.state import CompiledStateGraph
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.prebuilt import ToolNode, tools_condition
from langchain_core.messages import SystemMessage, AIMessage, ToolMessage
from langgraph.types import Command

from app.agents.state import BookingConversationState
from app.tools.booking_tools import TOOLS
from app.prompts.booking import build_system_prompt
from app.observability.logging_config import get_logger

logger = get_logger(__name__)

# Global variable to hold the compiled graph (initialized at startup)
booking_graph: CompiledStateGraph | None = None

MAX_TOOL_CALLS_PER_TURN = 6


def _build_messages(state: BookingConversationState) -> list[SystemMessage | AIMessage | ToolMessage]:
    """Build the message list: system prompt + trimmed conversation history.

    Trims to the last ~12 messages, never splitting an AI tool call from its
    ToolMessage(s). The system prompt is always included.
    Ensures the trimmed history never starts with a ToolMessage.
    """
    system_prompt = build_system_prompt(state, state.channel)
    messages: list = [SystemMessage(content=system_prompt)]

    # Take the last 12 messages from history, but ensure we don't split a
    # tool-call / ToolMessage pair. Walk backward from the end.
    history = list(state.messages)
    trimmed: list = []
    i = len(history) - 1
    count = 0
    # Track indices of messages we've already included (to avoid duplicates)
    included_indices: set = set()
    
    while i >= 0 and count < 12:
        # Skip if already included via ToolMessage lookback
        if i in included_indices:
            i -= 1
            continue
            
        msg = history[i]
        trimmed.insert(0, msg)
        included_indices.add(i)
        count += 1
        
        # If this message is a ToolMessage, make sure its preceding tool-call
        # AIMessage is also included (look backward for it).
        if isinstance(msg, ToolMessage):
            j = i - 1
            while j >= 0 and count < 12:
                if j in included_indices:
                    j -= 1
                    continue
                prev = history[j]
                if isinstance(prev, AIMessage) and getattr(prev, "tool_calls", None):
                    trimmed.insert(0, prev)
                    included_indices.add(j)
                    count += 1
                    break
                j -= 1
        i -= 1

    # Ensure trimmed history doesn't start with a ToolMessage.
    # If it does, drop leading ToolMessages until we hit a non-ToolMessage.
    while trimmed and isinstance(trimmed[0], ToolMessage):
        trimmed.pop(0)

    messages.extend(trimmed)
    return messages


async def chat_node(state: BookingConversationState) -> Command:
    """Chat node: LLM with bound tools decides to call a tool or reply to user."""
    logger.info(f"chat_node: turn={state.turn_count}, messages={len(state.messages)}")

    from app.services.llm.client import get_llm_client

    llm_client = get_llm_client()

    # Cap tool-call loops at MAX_TOOL_CALLS_PER_TURN per user turn.
    # Count tool calls made by the AI in the CURRENT turn only.
    # We track the last user message index, then count AI tool calls after it.
    tool_calls_made = 0
    tool_names_called = []
    
    # Find the last user message (HumanMessage) - everything after it is current turn
    last_user_idx = -1
    for i, msg in enumerate(state.messages):
        if msg.__class__.__name__ == "HumanMessage":
            last_user_idx = i
    
    # Count tool calls in AI messages after the last user message
    for msg in state.messages[last_user_idx + 1:]:
        if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
            tool_calls_made += len(msg.tool_calls)
            for tc in msg.tool_calls:
                tool_names_called.append(tc.get("name", "unknown"))

    if tool_calls_made >= MAX_TOOL_CALLS_PER_TURN:
        logger.warning(
            f"Tool call cap reached ({tool_calls_made}), ending turn. Tools called: {tool_names_called}"
        )
        return Command(
            goto=END,
            update={
                "messages": [
                    AIMessage(
                        content="Sorry, something went wrong. Please try again."
                    )
                ],
            },
        )

    messages = _build_messages(state)

    try:
        response = await llm_client.ainvoke_with_tools(messages)
    except Exception as e:
        # Log full exception details: type, status code, message, traceback
        error_msg = str(e).lower()
        is_rate_limit = any(
            kw in error_msg
            for kw in [
                "429",
                "rate limit",
                "too many requests",
                "timeout",
                "timed out",
            ]
        )
        # Extract status code if available (Groq exceptions have .status_code or .code)
        status_code = getattr(e, "status_code", None) or getattr(e, "code", None)
        logger.exception(
            f"chat_node LLM error: type={type(e).__name__}, status_code={status_code}, is_rate_limit={is_rate_limit}, message={e}"
        )
        if is_rate_limit:
            raise
        # For non-rate-limit errors, re-raise so they become proper HTTP errors (503/500)
        # instead of returning "Sorry..." as HTTP 200.
        # The checkpointer has already saved state from any tools that ran this turn.
        raise

    return Command(goto=END, update={"messages": [response]})


def create_booking_graph(checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    """Create and compile the LLM-driven booking conversation graph.

    Flow: START -> chat_node -> (tools_condition) -> ToolNode -> chat_node -> ... -> END
    """
    global booking_graph
    builder = StateGraph(BookingConversationState)

    builder.add_node("chat_node", chat_node)
    builder.add_node("tools", ToolNode(TOOLS))

    builder.add_edge(START, "chat_node")

    # After chat_node, either go to tools (if it made tool calls) or END.
    builder.add_conditional_edges(
        "chat_node",
        tools_condition,
        {
            "tools": "tools",
            "__end__": END,
        },
    )

    # After tools, loop back to chat_node.
    builder.add_edge("tools", "chat_node")

    booking_graph = builder.compile(checkpointer=checkpointer)
    return booking_graph
