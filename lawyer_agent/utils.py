from datetime import datetime
from typing import List, Optional
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)


def sanitize_messages(messages: List[BaseMessage]) -> List[BaseMessage]:
    """
    grok API rejects any message with empty/null content.
    Replace empty content (None, "", or []) with a single space so the API
    accepts the message while preserving all other metadata.
    """
    result = []
    for msg in messages:
        content = msg.content
        is_empty = content is None or content == "" or content == []
        if is_empty:
            if isinstance(msg, AIMessage):
                result.append(
                    AIMessage(
                        content=" ",
                        tool_calls=getattr(msg, "tool_calls", None),
                        id=getattr(msg, "id", None),
                        response_metadata=getattr(msg, "response_metadata", {}),
                        usage_metadata=getattr(msg, "usage_metadata", None),
                    )
                )
            elif isinstance(msg, HumanMessage):
                result.append(
                    HumanMessage(
                        content=" ",
                        id=getattr(msg, "id", None),
                        response_metadata=getattr(msg, "response_metadata", {}),
                        usage_metadata=getattr(msg, "usage_metadata", None),
                    )
                )
            elif isinstance(msg, SystemMessage):
                result.append(
                    SystemMessage(
                        content=" ",
                        id=getattr(msg, "id", None),
                        response_metadata=getattr(msg, "response_metadata", {}),
                        usage_metadata=getattr(msg, "usage_metadata", None),
                    )
                )
            elif isinstance(msg, ToolMessage):
                result.append(
                    ToolMessage(
                        content=" ",
                        tool_call_id=getattr(msg, "tool_call_id", None),
                        id=getattr(msg, "id", None),
                        response_metadata=getattr(msg, "response_metadata", {}),
                        usage_metadata=getattr(msg, "usage_metadata", None),
                    )
                )
            else:
                msg_type = type(msg)
                result.append(
                    msg_type(
                        content=" ",
                        **{k: v for k, v in msg.__dict__.items() if k != "content"},
                    )
                )
        else:
            result.append(msg)
    return result


def get_username(config) -> Optional[str]:
    """The logged-in user's username, passed in RunnableConfig['configurable']."""
    return ((config or {}).get("configurable") or {}).get("username")


def user_context_text(config) -> str:
    """Text added to every agent prompt so the bot already knows who it is talking to."""
    cfg = (config or {}).get("configurable") or {}
    username = cfg.get("username")
    today = datetime.now().strftime("%A, %d %B %Y")
    if not username:
        return f"Today's date is {today}. The user is NOT logged in."
    full_name = f"{cfg.get('first_name', '')} {cfg.get('last_name', '')}".strip() or username
    return (
        f"## Current user\n"
        f"The logged-in user is {full_name} (username: {username}). Today's date is {today}.\n"
        f"You already know who they are: NEVER ask for a client ID, username, name, email or any "
        f"identity detail. All bookings, cancellations and reschedules are automatically made for "
        f"this user only. Use the earlier conversation to stay consistent with what they said before."
    )
