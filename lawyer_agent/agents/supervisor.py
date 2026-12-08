from langchain_openai import ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field
from lawyer_agent.config.settings import OPENAI_API_KEY, MODEL_NAME, TEMPERATURE
from lawyer_agent.models.state import AppointmentState, RouteTarget
from lawyer_agent.utils import sanitize_messages


class SupervisorDecision(BaseModel):
    """Routing decision produced by the supervisor."""
    intent: str = Field(
        description="Classified intent. One of: get_info, book, cancel, reschedule, unknown, end."
    )
    next_agent: RouteTarget = Field(
        description=(
            "The agent to route to. One of: info_agent, booking_agent, "
            "cancellation_agent, rescheduling_agent, end. Do not route to supervisor."
        )
    )
    reasoning: str = Field(description="Brief explanation of the routing decision.")


SUPERVISOR_SYSTEM = """You are the supervisor and router for a lawyer appointment management system.

Your ONLY job is to analyze the conversation and route to the correct specialist agent.

## Routing Rules
- If the last message is from a human user:
  - get_info      → info_agent          : Greetings (hi, hello, hey), or queries about available slots, lawyers, specializations, or the user's own appointments.
  - book          → booking_agent       : User wants to create / make / schedule a NEW appointment (or confirms picking a slot to book).
  - cancel        → cancellation_agent  : User wants to cancel / remove an existing appointment.
  - reschedule    → rescheduling_agent  : User wants to move / change / switch an existing appointment to a different time or lawyer.
  - end           → end                 : Explicit farewell or closing (bye, goodbye, exit, "thanks, I'm done", "no more help needed"). Do NOT classify greetings like "hi" or "hello" as end.
  - unknown       → info_agent          : Ambiguous or off-topic queries (e.g., general knowledge, trivia, coding, unrelated topics); route to info_agent so it can politely redirect to lawyer appointments.
- If the last message is from an AI agent (continuing conversation), route to "end" to wait for user input.

## Important
- NEVER route to "supervisor" - only route to the agent names or "end" listed above.
- Do NOT answer the user directly. Only classify and route.
- Consider the full conversation history for context.

Output ONLY valid JSON matching the SupervisorDecision schema.
"""

SUPERVISOR_PROMPT = ChatPromptTemplate.from_messages([
    ("system", SUPERVISOR_SYSTEM),
    ("placeholder", "{messages}"),
])


def supervisor_node(state: AppointmentState) -> dict:
    messages = state["messages"]
    
    # If the last message is from AI (agent response), end the turn to wait for user input
    if messages and hasattr(messages[-1], 'type') and messages[-1].type == 'ai':
        return {"next_agent": "end"}
    
    # For human messages, use LLM to analyze intent and route properly
    llm = ChatOpenAI(
        api_key=OPENAI_API_KEY,
        model=MODEL_NAME,
        temperature=TEMPERATURE,
    ).bind_tools([SupervisorDecision], tool_choice="SupervisorDecision")
    
    chain = SUPERVISOR_PROMPT | llm
    response = chain.invoke({"messages": sanitize_messages(state["messages"])})
    
    # Extract the structured decision
    if response.tool_calls:
        tool_call = response.tool_calls[0]
        decision = tool_call["args"]
        return {
            "intent": decision.get("intent", "unknown"),
            "next_agent": decision.get("next_agent", "info_agent"),
        }
    
    # Fallback to info_agent if no tool call
    return {
        "intent": "unknown",
        "next_agent": "info_agent",
    }
