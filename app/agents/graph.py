"""
LangGraph workflow for the booking conversation.

Compiles the state graph with nodes and edges using tool-calling architecture.

Architecture:
- chat_node: LLM with bound tools, decides to call tool or respond
- tools: ToolNode with all booking tools
- Routing: START -> chat_node -> tools_condition -> (tools -> chat_node | END)
"""
from langgraph.graph import StateGraph, START, END
from langgraph.graph.state import CompiledStateGraph
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.prebuilt import tools_condition

from app.agents.state import BookingConversationState
from app.agents.nodes import chat_node, tool_node


# Global variable to hold the compiled graph (initialized at startup)
booking_graph: CompiledStateGraph | None = None


def create_booking_graph(checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    """
    Create and compile the booking conversation graph using tool-calling architecture.

    Flow:
    START -> chat_node -> tools_condition
                    -> tools -> chat_node (if tool calls)
                    -> END (if no tool calls, direct response)

    The LLM in chat_node decides which tool to call based on conversation state.
    Tools handle all backend operations (availability, booking, etc.).

    Args:
        checkpointer: BaseCheckpointSaver for conversation persistence.
    """
    global booking_graph
    builder = StateGraph(BookingConversationState)

    # Add nodes
    builder.add_node("chat_node", chat_node)
    builder.add_node("tools", tool_node)

    # Define edges
    builder.add_edge(START, "chat_node")

    # Conditional routing: if LLM made tool calls -> tools, else -> END
    builder.add_conditional_edges("chat_node", tools_condition)
    
    # After tools execute, go back to chat_node for next decision
    builder.add_edge("tools", "chat_node")

    booking_graph = builder.compile(checkpointer=checkpointer)
    return booking_graph