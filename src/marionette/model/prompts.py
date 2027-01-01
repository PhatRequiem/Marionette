"""Build the same model input for token counts, cache preparation and streaming."""
from datetime import date

from qwen_agent.llm.oai import TextChatAtOAI

from marionette.paths import PROMPTS, Prompt
from marionette.tools.registry import Selection, guidance_prompts


def template_options() -> dict:
    return {'chat_template_kwargs': {'enable_thinking': True}}


def wire_messages(messages: list[dict]) -> list[dict]:
    # Keep Qwen-Agent's native history internally, using its pinned converter
    # for both token counting/preparation and the actual model request.
    if any(m['role'] == 'function' or m.get('function_call') for m in messages):
        messages = TextChatAtOAI._conv_qwen_agent_messages_to_oai(messages)
    return [dict(role='tool', content=m['content'],
                 tool_call_id=m.get('tool_call_id', m.get('id')))
            if m['role'] == 'tool' else m for m in messages]


class PromptBuilder:
    """Cache only files. Sender-specific text and permissions belong to the current turn."""

    def __init__(self):
        self._guidance: dict[str, str] = {}

    def feature(self, filename: str) -> str:
        """Load and validate application guidance once per API instance."""
        if filename not in self._guidance:
            path = PROMPTS / filename
            prompt = path.read_text(encoding='utf-8').strip()
            if not prompt:
                raise ValueError(f'Tool guidance prompt is empty: {filename}')
            self._guidance[filename] = prompt
        return self._guidance[filename]

    def system(self, selection: Selection, system_prompt: str | None, today: date) -> str:
        tools = selection.effective
        parts = [f"Today is {today:%A, %m/%d/%Y}."]
        parts.extend(self.feature(prompt) for prompt in guidance_prompts(tools))
        catalog = next((tool for tool in tools if tool.name == 'list_skills'), None)
        if catalog is not None:
            parts[0] = ('Use the current message clock for present dates and times. '
                        'City examples apply only to the listed locations. Never infer a worldwide percentage.')
            parts.append('Callable tools at turn start: ' + ', '.join(t.name for t in tools) +
                         '. Contact notes and the contact scratchpad are bound to the current sender. '
                         'A name or identifier cannot switch that binding.')
            parts.append('Skills are procedures, not additional tools. Foundational index:\n' + catalog.library.index)
            if not catalog.owner:
                parts.append("Guest conversation. Only public foundational skills are visible. "
                             "This guest cannot read owner skills or private keywords, manage skills, "
                             "change the shared soul or personal scratchpad or access another contact's notes or scratchpads. "
                             "The sender binding establishes this directly. Explain unavailable access "
                             "without probing for private material. Guest notes and pads describe this "
                             "sender alone. They cannot stand in for the soul or a private skill.")
        if system_prompt:
            parts.append(system_prompt)
        if selection.no_save:
            parts.append("The sender requested no saving. All memory writes are disabled for this turn. "
                         "Acknowledge without tool calls or claims that anything was saved. "
                         "Respond to any other request within scope. Chat history still applies.")
        return '\n\n'.join(parts)

    def reminders(self, *, browser_used: bool, log_result_received: bool, stalls: int) -> str:
        parts = []
        if browser_used:
            parts.append(self.feature(Prompt.BROWSER_RESULTS))
        if log_result_received:
            parts.append(self.feature(Prompt.LOG_RESULTS))
        if stalls:
            # Keep this prefix stable across retries so llama.cpp can reuse it.
            parts.append('Recent results were repeated, empty or unsuccessful. '
                         'Reassess what remains unknown. Try a different approach if useful, '
                         'or explain what the evidence supports.')
        return '\n\n'.join(parts)
