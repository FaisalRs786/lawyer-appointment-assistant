"""
One chat turn for a logged-in user, shared by the Streamlit app and the CLI.

* The user's identity is passed to the agents through the LangGraph config
  (never typed by the user, never chosen by the model).
* The conversation is loaded from PostgreSQL before every turn, so the bot "remembers"
  earlier chats even after logout / restart, and the new messages are saved afterwards.
"""
from typing import List

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from lawyer_agent.chat_history import load_history, save_message

# How many past messages the model sees as context (the full history stays in the database)
CONTEXT_MESSAGES = 20


def graph_config(user: dict) -> dict:
    return {
        "recursion_limit": 25,
        "configurable": {
            "username": user["username"],
            "first_name": user.get("first_name", ""),
            "last_name": user.get("last_name", ""),
        },
    }


def _as_text(content) -> str:
    """Message content can be a string or a list of parts, so always return plain text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part.get("text", "") if isinstance(part, dict) else str(part) for part in content
        )
    return str(content or "")


def load_context(username: str) -> List[BaseMessage]:
    messages: List[BaseMessage] = []
    for row in load_history(username, limit=CONTEXT_MESSAGES):
        cls = HumanMessage if row["role"] == "user" else AIMessage
        messages.append(cls(content=row["content"]))
    return messages


def chat_turn(user: dict, user_input: str) -> str:
    """Send one message to the agents and return the assistant's reply (also saved to the DB)."""
    from lawyer_agent.workflows.graph import lawyer_graph  # imported lazily: heavy

    messages = load_context(user["username"]) + [HumanMessage(content=user_input)]

    final_state: dict = {}
    final_messages: List[BaseMessage] = []
    for state in lawyer_graph.stream(
        {"messages": messages}, config=graph_config(user), stream_mode="values"
    ):
        final_state = state
        final_messages = state.get("messages", final_messages)

    # Inspect only messages generated during this turn so we never replay an older reply.
    turn_messages = final_messages[len(messages):]
    reply = ""
    for msg in reversed(turn_messages):
        if isinstance(msg, AIMessage) and not msg.tool_calls and _as_text(msg.content).strip():
            reply = _as_text(msg.content).strip()
            break
    if not reply:
        if final_state.get("next_agent") == "end":
            first_name = user.get("first_name", "").strip()
            suffix = f", {first_name}" if first_name else ""
            reply = f"You're welcome{suffix}! Let me know anytime if you need help with appointments."
        else:
            reply = "Done. Is there anything else I can help you with?"

    save_message(user["username"], "user", user_input)
    save_message(user["username"], "assistant", reply)
    return reply
