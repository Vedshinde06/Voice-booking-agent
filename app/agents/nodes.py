"""
LangGraph nodes for the booking conversation.

Only the ToolNode remains here; chat_node lives in app/agents/graph.py.
All hard-coded step nodes have been removed — the LLM drives the conversation
via the five tools in app/tools/booking_tools.py.
"""
from langgraph.prebuilt import ToolNode

from app.tools.booking_tools import TOOLS

tool_node = ToolNode(TOOLS)
