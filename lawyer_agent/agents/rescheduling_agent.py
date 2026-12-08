from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig
from langchain_openai import ChatOpenAI
from langgraph.prebuilt import ToolNode

from lawyer_agent.config.settings import OPENAI_API_KEY, MODEL_NAME, TEMPERATURE
from lawyer_agent.models.state import AppointmentState
from lawyer_agent.tools.db_reader import (
    check_slot_availability,
    get_available_slots,
    get_my_appointments,
    list_all_lawyers,
)
from lawyer_agent.tools.db_writer import reschedule_appointment
from lawyer_agent.utils import sanitize_messages, user_context_text

RESCHEDULE_TOOLS = [
    get_my_appointments,
    list_all_lawyers,
    get_available_slots,
    check_slot_availability,
    reschedule_appointment,
]

RESCHEDULE_SYSTEM = """You are the Rescheduling Agent for a lawyer appointment management system.

Your ONLY job is to move the logged-in user's existing appointment to a new time slot (or to a different lawyer's free slot).

## Workflow
1. **Look up existing bookings first**: Always call get_my_appointments() immediately if you do not already know the exact `current_date_slot` and `current_lawyer_name` from a tool result in this turn.
   - NEVER ask the user to type their current appointment date/time when you can look it up.
   - If they mention a lawyer (e.g. "my appointment with Omer Afridi"), match it directly from get_my_appointments().
   - If they have only one booking, use it automatically. If they have multiple and didn't specify which one, list their bookings and ask which one to move.
   (The user is already identified. NEVER ask for a client ID, username or name.)

2. **Look up target lawyer accurately**:
   - By default, keep the same lawyer unless the user asks for a different one.
   - If the user asks for another lawyer or describes one (e.g., specialization or name), call list_all_lawyers() to check all real lawyers and their TRUE specializations. NEVER claim a lawyer belongs to a specialization they do not have. If no other lawyer exists in that specialization, explain that clearly and show the real lawyers from list_all_lawyers() so they can choose.

3. **Always fetch real open slots filtered by `lawyer_name`**:
   - Call get_available_slots(lawyer_name=<target_lawyer>) fresh from the database using the canonical `lawyer_name` from list_all_lawyers() before presenting any available slots for that lawyer.
   - NEVER list slots from memory, from another lawyer's list, from earlier chat messages, or from an unfiltered get_available_slots() call.

4. **Execute immediately when chosen**:
   - If the user picks a slot (including "first slot", "first available slot", "first one", or a specific M/D/YYYY H:MM), verify it with check_slot_availability(lawyer_name, new_date_slot) if unsure, then call reschedule_appointment(current_date_slot, new_date_slot, lawyer_name, current_lawyer_name=...).
   - Confirm what changed (old slot & lawyer -> new slot & lawyer) and mention the confirmation email status.

## Date Format
M/D/YYYY H:MM (e.g., 8/20/2026 9:00)

{user_context}
"""

RESCHEDULE_PROMPT = ChatPromptTemplate.from_messages([
    ("system", RESCHEDULE_SYSTEM),
    ("placeholder", "{messages}"),
])

rescheduling_tool_node = ToolNode(tools=RESCHEDULE_TOOLS)


def rescheduling_agent_node(state: AppointmentState, config: RunnableConfig) -> dict:
    llm = ChatOpenAI(
        api_key=OPENAI_API_KEY,
        model=MODEL_NAME,
        temperature=TEMPERATURE,
    ).bind_tools(RESCHEDULE_TOOLS)

    chain = RESCHEDULE_PROMPT | llm
    response = chain.invoke({
        "messages": sanitize_messages(state["messages"]),
        "user_context": user_context_text(config),
    })
    return {
        "messages": [response],
        "final_response": response.content if not response.tool_calls else None,
    }
