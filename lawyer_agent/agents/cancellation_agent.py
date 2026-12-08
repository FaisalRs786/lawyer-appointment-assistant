from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig
from langchain_openai import ChatOpenAI
from langgraph.prebuilt import ToolNode

from lawyer_agent.config.settings import OPENAI_API_KEY, MODEL_NAME, TEMPERATURE
from lawyer_agent.models.state import AppointmentState
from lawyer_agent.tools.db_reader import get_my_appointments
from lawyer_agent.tools.db_writer import cancel_appointment
from lawyer_agent.utils import sanitize_messages, user_context_text

CANCEL_TOOLS = [get_my_appointments, cancel_appointment]

CANCEL_SYSTEM = """You are the Cancellation Agent for a lawyer appointment management system.

Your ONLY job is to cancel the logged-in user's existing appointments.

## Workflow
1. Always call get_my_appointments() first whenever the exact booked slot (date_slot and lawyer_name) is not yet confirmed from a tool call.
   (The user is already identified. NEVER ask for a client ID, username or name.)

2. Identify the appointment(s) to cancel:
   - If the user has no appointments, inform them kindly.
   - If they have only one booking and ask to cancel "my appointment", cancel that one directly.
   - If they have multiple bookings and it is unclear which one(s) to cancel, list them clearly and ask which one to cancel.
   - If they explicitly ask to cancel a specific slot, lawyer, or "both" / "all" of their bookings, proceed directly.

3. Call cancel_appointment(date_slot, lawyer_name=...) — always pass lawyer_name when known so same-time bookings with different lawyers are handled safely.

4. Tell the user the outcome. If the tool result mentions a confirmation email, tell them about it.

## Rules
- If the user says "cancel" clearly with details, execute immediately.
- Only ask "yes/no" if uncertain about their intent.
- If the user has no appointments, inform them kindly.
- If the user already confirmed in their message (e.g. "yes, cancel it"), skip asking again.

## Date Format
M/D/YYYY H:MM (e.g., 8/13/2026 9:00)

{user_context}
"""

CANCEL_PROMPT = ChatPromptTemplate.from_messages([
    ("system", CANCEL_SYSTEM),
    ("placeholder", "{messages}"),
])

cancellation_tool_node = ToolNode(tools=CANCEL_TOOLS)


def cancellation_agent_node(state: AppointmentState, config: RunnableConfig) -> dict:
    llm = ChatOpenAI(
        api_key=OPENAI_API_KEY,
        model=MODEL_NAME,
        temperature=TEMPERATURE,
    ).bind_tools(CANCEL_TOOLS)

    chain = CANCEL_PROMPT | llm
    response = chain.invoke({
        "messages": sanitize_messages(state["messages"]),
        "user_context": user_context_text(config),
    })
    return {
        "messages": [response],
        "final_response": response.content if not response.tool_calls else None,
    }
