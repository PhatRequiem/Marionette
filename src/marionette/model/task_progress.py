"""Turn-local observations for research. No tool policy or automatic completion decisions."""
import re


def words(text):
    return {word for word in re.findall(r'[^\W_]+', text.casefold()) if len(word) > 1}


def subjects(request):
    """Look for a short list of named topics. The full request always takes precedence."""
    cue = re.search(r'\b(?:research|investigate|compare|look up|search for|learn about|find out about)\b',
                    request, re.I)
    if not cue:
        return {}
    clause = re.split(r'[.!?;\n]', request[cue.end():cue.end()+512], maxsplit=1)[0]
    topics = {}
    for item in re.split(r',|\band\b|\bversus\b|\bvs\b', clause, flags=re.I):
        label = item.strip(' :\t"')
        # Count distinct words. A shared word in two multi-word titles is a weak signal.
        terms = words(label) - {'in', 'on', 'for', 'from', 'by', 'of', 'the', 'about', 'please', 'me'}
        if terms and len(label) <= 80:
            # For 'character from work', matching the work alone isn't enough.
            subject, *work = re.split(r'\bfrom\b', label, maxsplit=1, flags=re.I)
            anchor = words(subject) & terms if work else set()
            topics[label] = (terms, anchor)
        if len(topics) == 6:
            break
    return topics


class TaskProgress:
    def __init__(self, content=''):
        if content.startswith('Sender metadata (provided by Marionette):\n'):
            content = content.partition('\n\nMessage:\n')[2]
        self.topics = subjects(content)
        self.matches = {}
        self.local = {}
        if re.search(r'\bskills?\b', content, re.I):
            self.local['read_skill'] = 'No read observed'
        if re.search(r'\b(?:your (?:own )?(?:capabilities|tools|setup)|diagnostics|logs)\b', content, re.I):
            self.local['query_logs'] = 'No lookup observed'
        self.focus = ''
        self.signal = ''
        self.unproductive = 0

    def observe(self, name, args, data, outcome):
        if name != 'browser':
            if (name == 'update_scratchpad' and data.get('success') and args.get('pad') == 'focus'
                    and data.get('scope', args.get('scope', 'contact')) == 'contact'):
                self.focus = str(args.get('content', ''))[:160]
            if name in ('list_skills', 'read_skill', 'query_logs', 'manage_skill', 'update_soul'):
                self.local[name] = outcome
            return

        # Only hints. Search snippets, navigation and failures cannot establish a claim.
        action = data.get('origin_action', args.get('action'))
        if outcome != 'Success':
            self.signal = 'No new browser evidence. Check the error or choose a different source.'
        elif args.get('action') in ('history', 'check'):
            self.signal = 'Navigation or connectivity only.'
        elif not data.get('new_information', True):
            self.signal = 'Repeated material. Review earlier findings or pursue an unresolved question.'
        elif action in ('search', 'news'):
            self.signal = 'Search leads only. Verify the intended subject on an opened page.'
        else:
            terms = words(str(data.get('title', '')) + ' ' + str(data.get('text', '')))
            hits = [label for label, (topic, anchor) in self.topics.items()
                    if (not anchor or anchor & terms) and len(topic & terms) >= min(2, len(topic))]
            if self.topics and not hits:
                self.signal = 'Weak topic overlap. Check for a namesake or unrelated result before following links.'
            else:
                for label in hits:
                    visit = data.get('visit')
                    self.matches[label] = visit if type(visit) is int else 'possible match'
                self.signal = 'Compare page evidence with the original request before accepting any claim.'
                self.unproductive = 0
                return
        self.unproductive += 1

    def report(self):
        if not self.signal:
            return {}
        result = {'browser_observation': self.signal}
        if self.topics:
            result['possible_topic_visits'] = {label: self.matches.get(label) for label in self.topics}
        if self.local:
            result['local_outcomes'] = self.local
        if self.focus:
            result['focus_excerpt'] = self.focus
        if self.unproductive:
            result['browser_steps_without_clear_evidence'] = self.unproductive
        return result
