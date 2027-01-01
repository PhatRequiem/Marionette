"""Explicit production tool definitions and per-turn selection.

Factories import the model adapters lazily. Startup checks, operator scripts and
the separate Discord environment can inspect the catalog without Qwen-Agent.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import KW_ONLY, dataclass, replace
import os
from typing import TYPE_CHECKING

from marionette import paths
from marionette.paths import Prompt

if TYPE_CHECKING:
    from qwen_agent.tools import BaseTool
    from marionette.chat.conversation import Conversation
    from marionette.memory.scratchpads import Scratchpads


@dataclass(frozen=True, slots=True)
class ToolContext:
    conversation: Conversation
    identity: dict | None
    request_identity: dict | None
    owner: bool
    identifier: str | None
    message: str
    notes: str | None
    soul: dict | None
    pads: Scratchpads | None
    personal_pads: Scratchpads | None
    database: str | None
    tool_names: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ToolSpec:
    factory: Callable[[ToolContext], BaseTool]
    requires: Callable[[ToolContext], bool]
    skill: str
    purpose: str
    _: KW_ONLY
    owner_only: bool
    writes: bool
    external: bool
    prompts: tuple[Prompt, ...] = ()
    action: tuple[str, tuple[str, ...]] | None = None
    status_result: bool = False


def _notes(ctx):
    from marionette.memory.contact_notes import UpdateContactNotes
    return UpdateContactNotes(ctx.conversation.contact_notes, ctx.identity, ctx.notes, message=ctx.message)


def _soul(ctx):
    from marionette.memory.soul import UpdateSoul
    return UpdateSoul(ctx.conversation.soul, ctx.soul)


def _read_pads(ctx):
    from marionette.memory.scratchpads import ReadScratchpads
    return ReadScratchpads(ctx.pads, ctx.personal_pads)


def _update_pad(ctx):
    from marionette.memory.scratchpads import UpdateScratchpad
    return UpdateScratchpad(ctx.pads, ctx.personal_pads, owner=ctx.owner, message_id=ctx.identifier)


def _list_skills(ctx):
    from marionette.skills.tools import ListSkills
    return ListSkills(ctx.conversation.skills, ctx.owner, ctx.identifier)


def _read_skill(ctx):
    from marionette.skills.tools import ReadSkill
    return ReadSkill(ctx.conversation.skills, ctx.owner, ctx.identifier)


def _manage_skill(ctx):
    from marionette.skills.tools import ManageSkill
    return ManageSkill(ctx.conversation.skills, ctx.owner, ctx.identifier)


def _logs(ctx):
    from marionette.logs.tool import QueryLogs
    chat = ctx.conversation
    return QueryLogs(database=ctx.database, session=chat.session_id, conversation=chat.key,
                     before_message_id=ctx.identifier, datasheet=paths.datasheet_path(),
                     socket_path=os.environ.get('MARIONETTE_SESSION_SOCKET'), tool_names=ctx.tool_names)


def _browser(ctx):
    from marionette.browser.tool import Browser
    chat = ctx.conversation
    history = (m['content'] for m in chat.history if m['role'] == 'user') if ctx.message else ()
    return Browser(ctx.message, chat.browser_mode, chat.api.is_set, identity=ctx.request_identity, history=history)


# Declaration order is the schema order. Requirements concern initialized local
# components. Only the saved owner mapping can grant owner access.
REGISTRY = {
    'update_contact_notes': ToolSpec(
        _notes, lambda ctx: ctx.identity is not None and ctx.conversation.contact_notes is not None,
        'contact-management', 'Edit notes for the current contact',
        owner_only=False, writes=True, external=False,
        prompts=(Prompt.IDENTITY,), action=('action', ('add', 'patch', 'remove'))),
    'update_soul': ToolSpec(
        _soul, lambda ctx: ctx.soul is not None,
        'soul-management', 'Edit persistent self name and description',
        owner_only=True, writes=True, external=False,
        prompts=(Prompt.IDENTITY,)),
    'read_scratchpads': ToolSpec(
        _read_pads, lambda ctx: ctx.pads is not None,
        'scratchpad-management', 'Read the current contact’s or Marionette’s shared working notes',
        owner_only=False, writes=False, external=False),
    'update_scratchpad': ToolSpec(
        _update_pad, lambda ctx: ctx.pads is not None,
        'scratchpad-management', 'Edit the current contact’s working notes or, on owner turns, Marionette’s',
        owner_only=False, writes=True, external=False,
        action=('pad', ('focus', 'working_space', 'intentions'))),
    'list_skills': ToolSpec(
        _list_skills, lambda ctx: ctx.conversation.skills is not None,
        'skill-management', 'Discover visible procedures',
        owner_only=False, writes=False, external=False, prompts=(Prompt.SKILLS, Prompt.PROTOCOLS)),
    'read_skill': ToolSpec(
        _read_skill, lambda ctx: ctx.conversation.skills is not None,
        'skill-management', 'Read a procedure by name',
        owner_only=False, writes=False, external=False),
    'manage_skill': ToolSpec(
        _manage_skill, lambda ctx: ctx.conversation.skills is not None,
        'skill-management', 'Create or revise procedures (owner conversations only)',
        owner_only=True, writes=True, external=False, action=('action', ('create', 'patch', 'edit', 'restore'))),
    'query_logs': ToolSpec(
        _logs, lambda ctx: bool(ctx.database and ctx.conversation.session_id),
        'log-querying', 'Read setup, status and current-conversation diagnostics',
        owner_only=False, writes=False, external=False, prompts=(Prompt.LOG_QUERIES,), status_result=True,
        action=('lookup', ('setup', 'status', 'processing', 'delivery', 'errors'))),
    'browser': ToolSpec(
        _browser, lambda ctx: ctx.conversation.browser_mode in ('headless', 'visible'),
        'chromium-browser', 'Read public HTTPS sources (owner only)',
        owner_only=True, writes=False, external=True,
        prompts=(Prompt.BROWSER,), status_result=True,
        action=('action', ('check', 'search', 'news', 'open', 'follow', 'more', 'find', 'history', 'revisit'))),
}

WRITE_TOOLS = frozenset(name for name, spec in REGISTRY.items() if spec.writes)


@dataclass(frozen=True, slots=True)
class Selection:
    """A single published snapshot. Only effective instances may reach the model."""
    bound: tuple[BaseTool, ...] = ()
    effective: tuple[BaseTool, ...] = ()
    no_save: bool = False

    def schemas(self):
        return [{'type': 'function', 'function': tool.function} for tool in self.effective]


def _exclusions(message):
    if not message:
        return frozenset()
    from marionette.memory.contact_notes import NoSaveRequested, UnsupportedNote, check_note_source
    try:
        check_note_source(message, {})
    except NoSaveRequested:
        return WRITE_TOOLS
    except UnsupportedNote:
        return frozenset({'update_contact_notes'})
    return frozenset()


def select(ctx: ToolContext) -> Selection:
    eligible = {name: spec for name, spec in REGISTRY.items()
                if (ctx.owner or not spec.owner_only) and spec.requires(ctx)}
    excluded = _exclusions(ctx.message)
    # Resolve names first so query_logs gets exactly this turn's capabilities,
    # even without a live operator socket or while the setup sheet is older.
    names = tuple(name for name in eligible if name not in excluded)
    ctx = replace(ctx, tool_names=names)
    bound = {}
    for name, spec in eligible.items():
        tool = spec.factory(ctx)
        if tool.name != name:
            raise ValueError(f'Tool factory for {name} returned {tool.name}.')
        bound[name] = tool
    return Selection(tuple(bound.values()), tuple(bound[name] for name in names), excluded == WRITE_TOOLS)


def effective_tools(api):
    """Read the current selection, including on simple transports without exclusions."""
    tools = getattr(api, 'turn_tools', None)
    return tools if isinstance(tools, (tuple, list)) else api.tools


def guidance_prompts(tools):
    """Deduplicate shared guidance and preserve the system prompt's stable order."""
    selected = {prompt for tool in tools if tool.name in REGISTRY for prompt in REGISTRY[tool.name].prompts}
    return tuple(prompt for prompt in Prompt if prompt in selected)
