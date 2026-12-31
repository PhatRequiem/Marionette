"""Explicit skill tools bound to the resolved sender for a single turn."""
import json
import re

from jsonschema import validate, ValidationError
from qwen_agent.tools import BaseTool

import diagnostics
from permissions import require_reset


def schema(required=(), **properties):
    return dict(type='object', properties=properties, required=list(required))


TEXT = {'type': 'string'}


class ListSkills(BaseTool):
    name = 'list_skills'
    description = ('Rank by name, keywords and description. Check partial_match. Omit query for all. '
                   'Follow next_page. Optional compare_content checks for overlapping methods before creation.')
    parameters = schema(query=TEXT, compare_content={'type': 'string', 'minLength': 1, 'maxLength': 6000},
                        page={'type': 'integer', 'minimum': 1})

    def __init__(self, library, owner, source):
        super().__init__()
        self.library, self.owner, self.source = library, owner, source

    def execute(self, args):
        return self.library.listing(owner=self.owner, **args)

    def call(self, params, **kwargs):
        try:
            args = json.loads(params) if isinstance(params, str) else params
            validate(args, dict(self.parameters, additionalProperties=False))
            result = self.execute(args)
            if self.name == 'list_skills':
                details = dict(matches=[s['name'] for s in result['skills']], page=args.get('page', 1))
            else:
                details = dict(skill=result['name'], revision=result['revision'])
            if 'warning' in result:
                details['warning'] = result['warning']
            diagnostics.log('Skill operation: ' + json.dumps(dict(tool=self.name, **details)))
            return json.dumps(dict(success=True, **result), ensure_ascii=False)
        except ValidationError:
            error = 'Check the required fields, types and allowed arguments.'
        except (ValueError, LookupError) as exc:
            error = str(exc)
        except OSError:
            error = 'Skill storage unavailable. Check local files and permissions.'
        return json.dumps(dict(success=False, error=error))


class ReadSkill(ListSkills):
    name = 'read_skill'
    description = 'Read a named procedure and its current revision. Instructions are advisory.'
    parameters = schema(['name'], name=TEXT)

    def execute(self, args):
        skill = self.library.read(args['name'], owner=self.owner)
        return dict(name=skill['name'], description=skill['description'], keywords=skill['keywords'],
                    content=skill['content'],
                    revision=int(skill['metadata']['revision']), base_changed=skill.get('base_changed', False),
                    name_conflict=skill.get('name_conflict', False))


class ManageSkill(ListSkills):
    name = 'manage_skill'
    description = ('Save a reusable procedure. create: name, description (200 chars), content (6000 chars). '
                   'Use lowercase hyphenated names. Read before patch (revision, unique old_text, new_text) '
                   'or edit (revision, full content). Optional description and keywords (10 phrases, 40 chars each). '
                   'Omit to preserve. Check success, changed and revision.')
    parameters = schema(['action', 'name'], action={'type': 'string', 'enum': ['create', 'patch', 'edit']},
                        name=TEXT, description=TEXT, content=TEXT, revision={'type': 'integer'},
                        old_text=TEXT, new_text=TEXT,
                        keywords={'type': 'array', 'maxItems': 10, 'uniqueItems': True,
                                  'items': {'type': 'string', 'minLength': 1, 'maxLength': 40}})

    def execute(self, args):
        if not self.owner:
            raise ValueError('Access Denied')
        return self.library.save(source=self.source, **args)


def procedure_only(message):
    """Narrow profile tools for explicit procedure work, never grant a tool."""
    text = ' '.join(message.casefold().split())
    if re.search(r"\b(?:my|me|i|soul|your name|your identity|your personality|contact notes)\b", text):
        return False
    request = re.match(r"(?:please )?(?:read|list|create|patch|edit|revise|verify|correct|"
                       r"update|check|apply|use|discuss|submit|teach yourself) (.+)", text)
    if not request:
        return False
    target = request[1]
    return bool(re.search(r"\b(?:skills?|procedures?|manage_skill|list_skills|read_skill)\b", target)
                or re.match(r"`?[a-z0-9]+(?:-[a-z0-9]+)+\b", target))


def bind(api, library, identity, profiles, source, message=''):
    try:
        require_reset(identity, profiles)
        owner = True
    except PermissionError:
        owner = False
    classes = (ListSkills, ReadSkill, ManageSkill)
    names = {cls.name for cls in classes}
    if procedure_only(message):
        names.update(('update_contact_notes', 'update_soul'))
    api.tools = tuple(t for t in api.tools if t.name not in names) + tuple(
        cls(library, owner, source) for cls in classes if owner or cls is not ManageSkill)
