"""Interpret already scoped diagnostic records without accessing storage."""
from datetime import datetime
import re

from marionette.logs import tool_failures
from marionette.persistence.log_metadata import read_fields
from marionette.persistence.retention import failure_identity

# Definitions travel with the facts; the model need not infer units or boundaries.
FIELD_MEANINGS = {
    'processing': {
        'prompt_tokens': 'Input tokens for one model request, including history, instructions and tool results; not just the user message. Cached input is included.',
        'completion_tokens': 'Generated tokens for one request, including reasoning and any tool-call text; not just the visible answer.',
        'total_tokens': 'Prompt plus completion tokens for that request; not generated tokens.',
        'recorded_token_totals': 'Sums over available usage records only. Repeated history is counted again across requests; not unique context size or proof all requests were retained.',
        'processing_boundary_elapsed_ms': 'Elapsed between recorded application processing boundaries; includes tool work and overhead, not pure model generation time.',
        'tools': 'Explicit tool outcomes; completed message processing does not imply every tool succeeded. Unknown means no retained outcome.',
        'budgets': 'Configured allowances and prompt sizes, not actual generated usage.',
    },
    'delivery': {
        'timings_ms': 'All durations are milliseconds. Intervals overlap; do not add them.',
        'adapter_queue_ms': 'Time from Discord adapter receipt until its turn lock is acquired.',
        'main_queue_ms': 'Time waiting for the main application to handle the turn.',
        'processing_ms': 'Main application turn processing, including model requests and tools.',
        'local_response_ms': 'Local request round trip, including main queue and processing.',
        'receipt_to_delivery_ms': 'Discord adapter receipt through completed answer sending, including queueing and processing; not send-only time.',
        'receipt_to_failure_ms': 'Discord adapter receipt until the recorded failure; not successful delivery time.',
        'chunks_sent': 'Count of retained answer-chunk send records, not necessarily the full original count.',
    },
    'setup': {
        'fields': 'Dated startup observations, not current status. Use Weight precision for quantization. Model name is GGUF metadata and may include the source precision. Runtime version belongs to llama.cpp, not Vulkan. GPU layers describes offload count, not GPU utilization.',
        'Reasoning format': 'Wire format for separating reasoning from the answer; not the model family.',
    },
    'status': {'tools': 'Tools bound at the instant of this probe; the application may rebind tools for each contact turn.'},
    'errors': {
        'failures': 'Recognized events only. Several events can describe one failure. No matches does not prove success.',
        'tool_failures': 'Retained results by tool and action, grouped across actions on the same skill. '
                         'Only explicit changes count. Event IDs identify log records. Revision numbers are omitted.',
    },
}


_BOUNDARY = re.compile(
    r'========== MESSAGE (START|END) \| processing(?: \| (completed|cancelled|failed|interrupted))? ==========')
_BUDGET = re.compile(
    r'(?:Prompt budget|Tool-loop prompt budget): (\d+) tokens \+ (\d+) reply allowance < (\d+)'
    r'(?:; removed_exchanges=(\d+))?\.')
_TOOL_PREFIXES = ('Tool call identity: ', 'Tool summary: ', 'Tool result summary: ')


def _reference(row: dict) -> dict:
    return {'event_id': row['id'], 'recorded_at': row['recorded_at'], 'source': row['origin']}


def _diagnostic(raw: str, identifier: str) -> re.Match | None:
    return re.fullmatch(r'Client: \[message ' + re.escape(identifier) +
                        r'\] (?:\[request (\d+)\] )?(?:\[tool (\d+)\] )?(.*)', raw, re.S)


def _discord(raw: str, identifier: str, conversation: str) -> tuple[str, dict] | None:
    if raw.lstrip().startswith('{'):
        return None  # A transcript, even if its text contains a diagnostic-looking JSON object.
    match = re.fullmatch(r'\S+ (.*?) (\{.*\})', raw, re.S)
    if not match:
        return None
    fields = read_fields(match[2])
    if fields is None:
        raise ValueError('Malformed Discord record.')
    if fields.get('log_message_id') != identifier:
        return None
    if conversation != 'discord:' + str(fields.get('sender_id')):
        raise ValueError('Discord sender does not match conversation scope.')
    return match[1], fields


def _usage(text: str) -> dict:
    usage = read_fields(text.removeprefix('Runtime usage: '))
    if usage is None:
        raise ValueError('Malformed token usage.')
    counts = {key: usage.get(key) for key in ('prompt_tokens', 'completion_tokens', 'total_tokens')}
    if any(value is not None and (type(value) is not int or value < 0) for value in counts.values()):
        raise ValueError('Malformed token usage.')
    return counts


def _token_total(requests: list[dict], field: str) -> int | None:
    if not requests or any(request[field] is None for request in requests):
        return None
    return sum(request[field] for request in requests)


def _record_tool(tools: dict, request: str | None, number: str | None, text: str, ref: dict) -> None:
    """Join identity, action and outcome records by their request and tool ordinals."""
    identity = read_fields(text.split(': ', 1)[1])
    if not isinstance(identity, dict) or not isinstance(identity.get('name'), str):
        raise ValueError('Malformed tool identity.')
    item = tools.setdefault((request, number), {
        'request_number': request, 'tool_number': number, 'name': identity['name'],
        'protocol_tool_call_id': None, 'action': None, 'outcome': 'unknown', 'evidence': [], **ref,
    })
    if item['name'] != identity['name']:
        raise ValueError('Conflicting tool identity.')
    for key in ('protocol_tool_call_id', 'action', 'outcome'):
        if isinstance(identity.get(key), str):
            if item[key] not in (None, 'unknown', identity[key]):
                raise ValueError('Conflicting tool summary.')
            item[key] = identity[key]
    if text.startswith('Tool result summary: '):
        # Cite the actual outcome. The identity and start remain in the evidence list.
        item.update(ref)
        item.update(tool_failures.outcome_facts(identity))
    item['evidence'].append(ref)


def _processing(rows: list[dict], identifier: str, evidence: list, notes: list) -> dict:
    requests, budgets, tools = [], [], {}
    output = {
        'outcome': 'unknown', 'finish_reason': None, 'requests': requests, 'tools': [],
        'budgets': budgets, 'started_at': None, 'ended_at': None,
    }
    starts = ends = 0
    for row in rows:
        if row['stream'] != 'diagnostic':
            continue
        tag = _diagnostic(row['raw'].rstrip('\n'), identifier)
        if not tag:
            continue
        request, number, text = tag.groups()
        ref = _reference(row)
        if boundary := _BOUNDARY.fullmatch(text):
            if boundary[1] == 'START':
                starts += 1
                output['started_at'] = row['recorded_at']
            else:
                ends += 1
                output['ended_at'] = row['recorded_at']
                output['outcome'] = boundary[2] or 'unknown'
        elif text.startswith('Runtime usage: '):
            requests.append({'request_number': request, **_usage(text), **ref})
        elif text.startswith(_TOOL_PREFIXES):
            _record_tool(tools, request, number, text, ref)
        elif match := _BUDGET.fullmatch(text):
            budgets.append({
                'request_number': request, 'prompt_tokens': int(match[1]), 'reply_allowance': int(match[2]),
                'capacity': int(match[3]), 'removed_exchanges': int(match[4]) if match[4] else None, **ref,
            })
        elif text.startswith('Reply completed: finish_reason='):
            output['finish_reason'] = text.removeprefix('Reply completed: finish_reason=').removesuffix('.')
        else:
            continue
        evidence.append(ref)

    if starts > 1 or ends > 1:
        raise ValueError('Repeated message boundaries are ambiguous.')
    output['tools'] = list(tools.values())
    if starts != 1 or ends != 1:
        output['outcome'] = 'incomplete' if evidence else 'unknown'
        notes.append('Processing boundaries are incomplete; retained evidence may be missing.')
    elif output['started_at'] and output['ended_at']:
        started = datetime.fromisoformat(output['started_at'])
        ended = datetime.fromisoformat(output['ended_at'])
        elapsed_ms = (ended - started).total_seconds() * 1000
        output['processing_boundary_elapsed_ms'] = round(elapsed_ms, 3) if elapsed_ms >= 0 else None
    if len({entry['request_number'] for entry in requests}) != len(requests):
        raise ValueError('Repeated request usage is ambiguous.')
    output['recorded_token_totals'] = {
        'usage_records': len(requests),
        'input_tokens_summed': _token_total(requests, 'prompt_tokens'),
        'generated_tokens_including_reasoning': _token_total(requests, 'completion_tokens'),
    }
    notes.append('Token usage is per request; receipt time is not pure generation time.')
    return output


def _timings(title: str, fields: dict) -> dict:
    timings = {}
    for key in ('adapter_queue_ms', 'main_queue_ms', 'processing_ms', 'local_response_ms', 'total_ms'):
        value = fields.get(key)
        if type(value) not in (int, float) or not 0 <= value < float('inf'):
            continue
        if key == 'total_ms':
            # Only an explicit delivery or failure event identifies the timer's endpoint.
            if title == 'Discord answer delivered.':
                key = 'receipt_to_delivery_ms'
            elif title.startswith('Discord turn failed;'):
                key = 'receipt_to_failure_ms'
            else:
                continue
        timings[key] = value
    return timings


def _delivery(rows: list[dict], identifier: str, conversation: str, evidence: list) -> dict:
    output = {'outcome': 'unknown', 'chunks_sent': 0, 'timings_ms': {}}
    ends = 0
    for row in rows:
        if row['stream'] != 'discord':
            continue
        event = _discord(row['raw'].rstrip('\n'), identifier, conversation)
        if not event:
            continue
        title, fields = event
        timings = _timings(title, fields)
        if title == '========== MESSAGE END | Discord delivery ==========':
            ends += 1
            if fields.get('outcome') not in ('delivered', 'failed', 'interrupted', 'unsupported', 'ignored'):
                raise ValueError('Invalid delivery outcome.')
            output['outcome'] = fields['outcome']
        elif title == 'Discord chunk sent.' and fields.get('kind') == 'answer':
            output['chunks_sent'] += 1
        elif not timings:
            continue
        output['timings_ms'].update(timings)
        evidence.append(_reference(row))
    if ends > 1:
        raise ValueError('Repeated message boundaries are ambiguous.')
    return output


def _errors(rows: list[dict], identifier: str, conversation: str, evidence: list) -> dict:
    failures, calls = [], []
    for row in rows:
        raw = row['raw'].rstrip('\n')
        ref = _reference(row)
        if row['stream'] == 'diagnostic':
            tag = _diagnostic(raw, identifier)
            if not tag:
                continue
            request, number, text = tag.groups()
            if text.startswith('Tool result summary: '):
                result = read_fields(text.removeprefix('Tool result summary: '))
                if result is None:
                    raise ValueError('Malformed tool result summary.')
                calls.append((number, result, ref))
            failure = failure_identity('diagnostic', raw.encode())
            if failure:
                failures.append({'component': failure[-1], 'request_number': request,
                                 'tool_number': number, 'detail': text[:300], **ref})
            elif text.startswith(('Message interrupted:', 'Model Request interrupted:', 'Tool Call interrupted:')):
                failures.append({'component': 'interruption', 'detail': text[:300], **ref})
            else:
                continue
        elif row['stream'] == 'discord':
            event = _discord(raw, identifier, conversation)
            if not event or not event[0].startswith(('Discord turn failed;', 'Discord chunk failed.')):
                continue
            component = 'bridge' if event[1].get('phase') == 'local_response' else 'delivery'
            failures.append({'component': component, 'detail': event[0], **ref})
        else:
            continue
        evidence.append(ref)
    return {'failures': failures, 'tool_failures': tool_failures.summarize(calls, evidence)}


def extract(lookup: str, rows: list[dict], identifier: str, conversation: str) -> tuple[dict, list[dict], list[str]]:
    """Return only supported facts, references to contributing events and limitations."""
    evidence, notes = [], []
    complete = [row for row in rows if not row['truncated']]
    if len(complete) < len(rows):
        notes.append('Truncated protected evidence excluded.')
    if lookup == 'processing':
        output = _processing(complete, identifier, evidence, notes)
    elif lookup == 'delivery':
        output = _delivery(complete, identifier, conversation, evidence)
        notes.append('No delivery ending means unknown; timings overlap and must not be added.')
    elif lookup == 'errors':
        output = _errors(complete, identifier, conversation, evidence)
        notes.append('No matching recognized failures does not prove success; missing or expired evidence may be unavailable.')
    else:
        raise KeyError(lookup)
    return output, evidence, notes
