"""On-demand diagnostic extraction. Deliberately not registered as a model tool."""
import argparse
from datetime import datetime, timezone
from heapq import merge
from itertools import groupby
import json
import math
from operator import itemgetter
from pathlib import Path
import re
import sqlite3

from marionette.logs.diagnostics import message_id as validate_id

HEADER = re.compile(r'^\[event (\d+)\] \[([^\]]+)\](.*)\n$')
BUDGET = re.compile(r'^(?:Prompt budget|Tool-loop prompt budget): (\d+) tokens \+ (\d+) reply allowance < (\d+)(?:; removed_exchanges=(\d+))?\.$')
BOUNDARY = re.compile(r'^========== MESSAGE (START|END) \| (processing|cache preparation)(?: \| (completed|cancelled|failed|interrupted|finished))? ==========$')
CALL_TAGS = re.compile(r'^(?:\[request (\d+)\] )?(?:\[tool (\d+)\] )?')
OPERATION = re.compile(r'^---------- (MODEL REQUEST|TOOL CALL) (START|END)(?: \| (completed|returned|cancelled|failed|interrupted))? ----------$')
ERROR_PREFIXES = ('Message failed:', 'Message interrupted:', 'Discord local request failed:',
                  'Rollover preparation failed;', 'Model Request failed:', 'Tool Call failed:',
                  'Model Request interrupted:', 'Tool Call interrupted:')
WARNING_PREFIXES = ('Input-time rollover:', 'Rollover preparation stopped',
                    'Contact notes update rejected:', 'Character update rejected:')
CACHE_PREFIXES = ('Rollover preparation ', 'Prepared cache timings:', 'Preparation wait after input:')
REPORT_PREFIXES = ('========== MESSAGE', 'Conversation selected: ', 'Tool call identity: ',
                   'Prompt budget:', 'Tool-loop prompt budget:', 'Runtime usage: ',
                   'Reply completed: finish_reason=', *ERROR_PREFIXES, *WARNING_PREFIXES, *CACHE_PREFIXES)
FAILED_TOOL = 'Tool result summary: Failed'
MAX_SCAN = 512 * 1024 * 1024
MAX_EVENT = 4 * 1024 * 1024
MAX_MATCHES = 256
MAX_REPORT = 128 * 1024


def bounded_lines(path):
    """Read only the file length observed on opening; never follow a live writer."""
    with path.open('rb') as stream:
        size = stream.seek(0, 2)
        if size > MAX_SCAN:
            raise ValueError(f'Log exceeds {MAX_SCAN} byte scan limit: {path.name}')
        stream.seek(0)
        while stream.tell() < size:
            line = stream.readline(min(size - stream.tell(), MAX_EVENT + 1))
            if not line:
                raise ValueError('Log shrank during the read; retry with stable files.')
            if len(line) > MAX_EVENT:
                raise ValueError('Log row exceeds the event size limit.')
            yield line.decode('utf-8', errors='strict')


def decode_rows(rows):
    # Decode only the router's escapes, not Python/JSON escape syntax.
    text = ''.join(rows)
    return re.sub(r'\\(\\|x[0-9a-f]{2})',
                  lambda m: '\\' if m[1] == '\\' else chr(int(m[1][1:], 16)), text)


def diagnostic_events(path, issues):
    header, rows, length, damaged = None, [], 0, False
    # Server exports interleave two cursors. RAM diagnostics reserve ID blocks
    # independently of Discord's persisted events.
    previous = {'diagnostic': 0, 'discord': 0}
    server = path.name.endswith('-server.txt')

    def event():
        if header is None:
            return None
        number = int(header[1])
        discord = server and rows and rows[0].startswith('Discord: ')
        stream = 'discord' if discord else 'diagnostic'
        if number <= previous[stream]:
            raise ValueError('Diagnostic event numbers must increase within each stream.')
        previous[stream] = number
        if damaged or (not rows and '[blank line]' not in header[3]):
            if len(issues) >= MAX_MATCHES:
                raise ValueError('Too many damaged log events.')
            issues.append(f'{path.name}: incomplete event {header[1]} ignored')
            return None
        stamp = datetime.fromisoformat(header[2])
        if stamp.utcoffset() is None:
            raise ValueError('Log timestamps must include a UTC offset.')
        if discord:
            return None  # Delivery fields come only from the separate, sender-checked log.
        return number, header[2], decode_rows(rows), f'{path.name}:event {number}'
    for line in bounded_lines(path):
        match = HEADER.fullmatch(line)
        if match:
            item = event()
            if item:
                yield item
            header, rows, length, damaged = match, [], 0, False
        elif header is not None:
            if not line.startswith('    | ') or not line.endswith('\n'):
                damaged = True
                continue
            length += len(line.encode('utf-8'))
            if length > MAX_EVENT:
                raise ValueError('Log event exceeds the size limit.')
            rows.append(line[6:-1])
        elif line.strip():
            raise ValueError('Unsupported diagnostic format; message-ID logs are required.')
    item = event()
    if item:
        yield item


def validate_scope(identifier, conversation_id):
    if identifier is None:
        raise ValueError('An explicit message ID is required.')
    validate_id(identifier)
    if not isinstance(conversation_id, str) or not conversation_id:
        raise ValueError('An explicit conversation ID is required.')


def snapshot(paths, identifier, conversation_id, *, discord_paths=()):
    """Return a new plain dict; no cache, writes, model calls, or history changes.

    Paths and conversation scope are operator-supplied here. A future tool must
    bind both itself, rather than accepting arbitrary model-selected files/scope.
    """
    validate_scope(identifier, conversation_id)
    paths = [Path(p) for p in paths]
    stems = {re.sub(r'-(?:server|model)\.txt$', '', p.name) for p in paths}
    if not paths or len(paths) > 2 or len(stems) != 1 or any(
            not re.search(r'-(?:server|model)\.txt$', p.name) for p in paths):
        raise ValueError('Supply one session’s server/model log files only.')
    if len(set(p.resolve() for p in paths)) != len(paths):
        raise ValueError('Supply distinct diagnostic files.')
    if len({p.resolve().parent for p in paths}) != 1:
        raise ValueError('Session files must come from the same directory.')
    issues = []
    events = merge(*(diagnostic_events(path, issues) for path in paths), key=itemgetter(0))
    records = collect_records(events, identifier)
    result = build_snapshot(records, identifier, conversation_id, next(iter(stems)), issues)
    add_discord(result, discord_paths)
    check_size(result)
    return result


def collect_records(events, identifier):
    """Compare adjacent copies before filtering, then count only report evidence."""
    prefix = f'Client: [message {identifier}] '
    tagged = (event for event in events if event[2].startswith(prefix))
    records = []
    for _, copies in groupby(tagged, key=itemgetter(0)):
        _, stamp, text, source = next(copies)
        sources = [source]
        for _, other_stamp, other_text, other_source in copies:
            if (stamp, text) != (other_stamp, other_text):
                raise ValueError('Conflicting copies of the same diagnostic event.')
            sources.append(other_source)
        body = text[len(prefix):]
        tags = CALL_TAGS.match(body)
        body = body[tags.end():]
        name = None
        if body.startswith('Tool result summary: '):
            summary = json.loads(body.removeprefix('Tool result summary: '))
            if not isinstance(summary, dict) or not isinstance(summary.get('outcome'), str):
                raise ValueError('Malformed tool result summary.')
            if summary['outcome'] != 'Failed':
                continue
            body = FAILED_TOOL
            name = summary.get('name')
            if name is not None and not isinstance(name, str):
                raise ValueError('Malformed tool result name.')
        elif not (body.startswith(REPORT_PREFIXES) or OPERATION.fullmatch(body)):
            continue
        records.append({'at': stamp, 'text': body, 'request': tags[1], 'tool': tags[2],
                        'sources': sources, 'name': name})
        if len(records) > MAX_MATCHES:
            raise ValueError('Message exceeds the diagnostic event limit.')
    return records


def build_snapshot(records, identifier, conversation_id, session, issues, verified_scope=None):
    scopes = {r['text'][len('Conversation selected: '):-1] for r in records
              if r['text'].startswith('Conversation selected: ') and r['text'].endswith('.')}
    if not records:
        raise LookupError('No diagnostic evidence for this message ID in the supplied session logs.')
    if not scopes and verified_scope == conversation_id:
        scopes = {verified_scope}
        issues.append('Conversation scope verified from stored messages; its diagnostic marker was rolled out.')
    if scopes != {conversation_id}:
        raise ValueError('Message conversation is missing, ambiguous, or outside the requested scope.')

    report = {
        'schema_version': 2, 'captured_at': datetime.now(timezone.utc).isoformat(),
        'session': session, 'message_id': identifier, 'conversation_id': conversation_id,
        'processing': {'status': 'unavailable', 'started_at': None, 'ended_at': None,
                       'elapsed_receipt_ms': None, 'finish_reason': None},
        'context': {'capacity_tokens': None, 'prompt_tokens': None,
                    'remaining_before_generation_tokens': None, 'reply_allowance_tokens': None,
                    'headroom_after_reply_allowance_tokens': None, 'removed_exchanges': None},
        'model': {'name': None, 'weight_precision': None, 'runtime_version': None, 'reasoning_enabled': None},
        'connections': {'model_server': None, 'transport': None},
        'model_requests': [], 'operations': [],
        'timing': {'time_to_first_token_ms': None, 'time_to_first_answer_ms': None,
                   'generation_tokens_per_second': None},
        'cache_preparation': {'status': 'unavailable', 'details': []},
        'delivery': {'status': 'unavailable', 'timings_ms': {}},
        'errors': [], 'warnings': [], 'evidence': [], 'limitations': issues,
    }
    report['limitations'].extend([
        'Only explicitly message-tagged records are attributed; raw runtime lines are excluded.',
        'null means unavailable. Empty errors/warnings mean none found in the supplied tagged records.',
        'Live files are read to their observed lengths; this is not an atomic view across files.',
    ])
    # A raised call can emit both a Failed summary and a more specific exception.
    raised_tools = {(r['request'], r['tool']) for r in records
                    if r['tool'] is not None and r['text'].startswith('Tool Call failed:')}
    starts, ends = 0, 0
    for record in records:
        text = record['text']
        detail = {'at': record['at'], 'sources': record['sources']}
        if record['request'] is not None:
            detail['model_request_id'] = f"{identifier}/request-{int(record['request']):02d}"
        if record['tool'] is not None:
            detail['tool_call_id'] = f"{identifier}/tool-{int(record['tool']):02d}"
        if match := OPERATION.fullmatch(text):
            kind, edge, outcome = match.groups()
            report['operations'].append(dict(detail, kind=kind, event=edge, outcome=outcome))
        elif text.startswith('Tool call identity: '):
            identity = json.loads(text.removeprefix('Tool call identity: '))
            if not isinstance(identity, dict):
                raise ValueError('Malformed tool call identity.')
            report['operations'].append(dict(detail, kind='TOOL CALL', event='identity',
                name=identity.get('name'), protocol_tool_call_id=identity.get('protocol_tool_call_id')))
        elif text == FAILED_TOOL:
            if (record['request'], record['tool']) not in raised_tools:
                report['errors'].append(dict(detail, message=text, name=record['name'], truncated=False))
        elif match := BOUNDARY.fullmatch(text):
            edge, phase, outcome = match.groups()
            if (edge == 'START' and outcome is not None) or (edge == 'END' and outcome is None):
                raise ValueError('Malformed message boundary.')
            if phase == 'processing':
                if edge == 'START' and ends:
                    raise ValueError('Processing boundaries are out of order.')
                starts += edge == 'START'
                ends += edge == 'END'
                report['processing']['started_at' if edge == 'START' else 'ended_at'] = record['at']
                report['processing']['status'] = 'incomplete' if edge == 'START' else outcome
            else:
                report['cache_preparation']['status'] = 'incomplete' if edge == 'START' else outcome
        elif text.startswith('========== MESSAGE'):
            raise ValueError('Malformed message boundary.')
        elif text.startswith('Conversation selected: '):
            pass  # Already checked above; retain provenance for the scope.
        elif match := BUDGET.fullmatch(text):
            prompt, reserve, capacity = map(int, match.groups()[:3])
            if prompt + reserve >= capacity:
                raise ValueError('Recorded prompt budget does not fit the context capacity.')
            report['context'].update(capacity_tokens=capacity, prompt_tokens=prompt,
                remaining_before_generation_tokens=capacity - prompt,
                reply_allowance_tokens=reserve,
                headroom_after_reply_allowance_tokens=capacity - prompt - reserve - 1)
            if match[4] is not None:
                report['context']['removed_exchanges'] = int(match[4])
        elif text.startswith(('Prompt budget:', 'Tool-loop prompt budget:')):
            raise ValueError('Malformed prompt budget.')
        elif text.startswith('Runtime usage: '):
            usage = json.loads(text.removeprefix('Runtime usage: '))
            if not isinstance(usage, dict):
                raise ValueError('Malformed runtime usage.')
            request = {name: usage.get(name) for name in ('prompt_tokens', 'completion_tokens', 'total_tokens')}
            token_details = usage.get('completion_tokens_details') or {}
            request['reasoning_tokens'] = token_details.get('reasoning_tokens') if isinstance(token_details, dict) else None
            for value in request.values():
                if value is not None and (type(value) is not int or value < 0):
                    raise ValueError('Malformed runtime token count.')
            request['answer_tokens'] = None  # Completion can include tool syntax; do not infer.
            request['budget'] = report['context'].copy()
            request.update(detail)
            report['model_requests'].append(request)
        elif text.startswith('Reply completed: finish_reason='):
            reason = text.removeprefix('Reply completed: finish_reason=').removesuffix('.')
            report['processing']['finish_reason'] = reason
            if reason == 'length':
                report['warnings'].append(dict(detail, message='Generation allowance reached.'))
        elif text.startswith(ERROR_PREFIXES):
            report['errors'].append(dict(detail, message=text[:1500], truncated=len(text) > 1500))
        elif text.startswith(WARNING_PREFIXES):
            report['warnings'].append(dict(detail, message=text[:1500], truncated=len(text) > 1500))
        elif text.startswith(CACHE_PREFIXES):
            report['cache_preparation']['details'].append(dict(detail, message=text[:1500]))
        report['evidence'].append(detail)
    if starts > 1 or ends > 1:
        raise ValueError('Message ID has multiple processing attempts; attribution is ambiguous.')
    processing = report['processing']
    if not starts or not ends:
        processing['status'] = 'incomplete'
        issues.append('Processing start/end pair is incomplete; failure or completion cannot be assumed.')
    if starts and ends:
        elapsed = (datetime.fromisoformat(processing['ended_at']) - datetime.fromisoformat(processing['started_at'])).total_seconds() * 1000
        if elapsed >= 0:
            processing['elapsed_receipt_ms'] = round(elapsed, 3)
        else:
            issues.append('Receipt clock moved backwards; elapsed time is unavailable.')
    # A budget describes the last formatted prompt, not the post-generation context.
    issues.append('Context is the last recorded prompt budget before generation; usage is listed per model call, not summed.')
    check_size(report)
    return report


def check_size(report):
    if len(json.dumps(report, ensure_ascii=True, allow_nan=False).encode()) > MAX_REPORT:
        raise ValueError('Snapshot exceeds the report size limit.')


def add_discord(report, paths):
    count = 0
    paths = [Path(p) for p in paths]
    if len(paths) > 8 or len(set(p.resolve() for p in paths)) != len(paths):
        raise ValueError('Supply at most eight distinct Discord logs.')
    for path in paths:
        for line_number, line in enumerate(bounded_lines(path), 1):
            if not line.endswith('\n'):
                report['limitations'].append(f'{path.name}: incomplete final line ignored')
                continue
            if line.lstrip().startswith('{'):
                continue  # Conversation transcripts are not diagnostic evidence.
            stamp, _, rest = line.partition(' ')
            title, separator, payload = rest.partition(' {')
            if not separator:
                continue  # Includes JSON conversation transcripts, deliberately excluded.
            try:
                fields = json.loads('{' + payload)
            except ValueError:
                continue
            if not isinstance(fields, dict) or fields.get('log_message_id') != report['message_id']:
                continue
            if 'discord:' + str(fields.get('sender_id')) != report['conversation_id']:
                raise ValueError('Discord sender does not match the requested conversation.')
            count += 1
            if count > MAX_MATCHES:
                raise ValueError('Message exceeds the Discord event limit.')
            detail = {'at': stamp, 'sources': [f'{path.name}:line {line_number}']}
            if title == '========== MESSAGE END | Discord delivery ==========':
                if report['delivery']['status'] != 'unavailable':
                    raise ValueError('Multiple Discord delivery endings are ambiguous.')
                outcome = fields.get('outcome')
                if outcome not in ('delivered', 'failed', 'interrupted', 'unsupported', 'ignored'):
                    raise ValueError('Malformed delivery outcome.')
                report['delivery']['status'] = outcome
            for key in ('adapter_queue_ms', 'main_queue_ms', 'processing_ms', 'local_response_ms', 'total_ms'):
                value = fields.get(key)
                if type(value) in (int, float) and math.isfinite(value) and value >= 0:
                    report['delivery']['timings_ms'][key] = value
            if title.startswith(('Discord turn failed;', 'Discord chunk failed.')):
                report['errors'].append(dict(detail, message=title,
                    **{key: fields[key] for key in ('phase', 'error_type', 'http_status', 'discord_code', 'confirmed_chunks') if key in fields}))
            report['evidence'].append(detail)


def database_events(db, path, session, identifier, issues):
    scope = "WHERE session_id=? AND message_id=? AND stream='diagnostic' AND category <> 'reasoning'"
    version = db.execute('PRAGMA user_version').fetchone()[0]
    if version >= 5:
        # Unindexed and older records still go through the same text selection.
        scope += (" AND (event_type IS NULL OR event_type NOT IN ('reasoning_delta','reasoning',"
                  "'message_input','contact_notes_supplied','sender_identity','tool_summary','connection_event'))")
    payload = "CASE WHEN length(raw)<=? THEN raw END AS raw"
    query = f"SELECT id,recorded_at,{payload},0 AS truncated,'events' AS origin FROM events {scope}"
    args = [MAX_EVENT, session, identifier]
    if version >= 2:
        query += f" UNION ALL SELECT event_id,recorded_at,{payload},truncated,'error_evidence' FROM error_evidence {scope}"
        args *= 2
    for row in db.execute(query + ' ORDER BY id', args):
        if row['truncated'] or row['raw'] is None:
            issues.append(f"Retained event {row['id']} was truncated or exceeds the reader size limit; excluded from field extraction.")
            continue
        text = row['raw'].removesuffix(b'\n').decode('utf-8', errors='replace')
        yield row['id'], row['recorded_at'], text, f"{Path(path).name}:{row['origin']}:{row['id']}"


def database_snapshot(path, session, identifier, conversation_id):
    """Read current and retained diagnostic evidence in one SQLite read snapshot."""
    from contextlib import closing
    from marionette.persistence.storage import open_read
    validate_scope(identifier, conversation_id)
    issues = ['Diagnostic history may have rolled out; retained error windows are partial evidence.']
    with closing(open_read(path)) as db:
        db.execute('BEGIN')
        records = collect_records(database_events(db, path, session, identifier, issues), identifier)
        scopes = {row[0] for row in db.execute('SELECT DISTINCT conversation_id FROM messages WHERE session_id=? AND message_id=?', (session,identifier))}
        verified = next(iter(scopes)) if len(scopes) == 1 else None
        if scopes and scopes != {conversation_id}:
            raise ValueError('Message is outside the requested conversation scope.')
    result = build_snapshot(records, identifier, conversation_id, session, issues, verified)
    result['limitations'] = [x for x in result['limitations'] if not x.startswith('Live files are read')]
    result['limitations'].append('Database fields were read in one consistent read transaction; Discord delivery is available via retained error inspection or text exports.')
    check_size(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--message-id', required=True)
    parser.add_argument('--conversation-id', required=True)
    parser.add_argument('--discord-log', action='append', default=[])
    parser.add_argument('--database')
    parser.add_argument('--session')
    parser.add_argument('logs', nargs='*')
    args = parser.parse_args()
    try:
        if args.database:
            if not args.session or args.logs or args.discord_log:
                raise ValueError('Database mode needs --session and cannot be mixed with text files.')
            result = database_snapshot(args.database, args.session, args.message_id, args.conversation_id)
        else:
            if args.session:
                raise ValueError('--session requires --database.')
            result = snapshot(args.logs, args.message_id, args.conversation_id, discord_paths=args.discord_log)
    except (ValueError, LookupError, OSError, sqlite3.Error) as error:
        parser.exit(1, f'Snapshot unavailable: {error}\n')
    print(json.dumps(result, ensure_ascii=True, indent=2, allow_nan=False))
