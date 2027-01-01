"""Explicit skill tools bound to the resolved sender for a single turn."""
import json

from jsonschema import validate, ValidationError
from qwen_agent.tools import BaseTool

from marionette.logs import diagnostics
from marionette.skills.validation import CONTENT_LIMIT, DESCRIPTION_LIMIT, KEYWORD_COUNT, KEYWORD_LIMIT


def schema(required=(), **properties):
    return dict(type='object', properties=properties, required=list(required))


TEXT = {'type': 'string'}
GUEST_SCOPE = ('Only public foundations are accessible. Owner skills are private. '
               'Searching again cannot reveal or confirm them. For private requests, explain this to the sender.')


class ListSkills(BaseTool):
    name = 'list_skills'
    description = ('Rank by name, keywords and description. Check partial_match. Omit query for all. '
                   'Follow next_page. Optional compare_content checks for overlapping methods before creation.')
    parameters = schema(query=TEXT, compare_content={'type': 'string', 'minLength': 1, 'maxLength': CONTENT_LIMIT},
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
            if not self.owner and self.name == 'list_skills':
                result['scope'] = GUEST_SCOPE
            return json.dumps(dict(success=True, **result), ensure_ascii=False)
        except ValidationError:
            error = 'Check the required fields, types and allowed arguments.'
        except (ValueError, LookupError) as exc:
            error = str(exc)
        except OSError:
            error = 'Skill storage unavailable. Check local files and permissions.'
        if not self.owner and self.name in ('list_skills', 'read_skill'):
            return json.dumps(dict(success=False, error=error, scope=GUEST_SCOPE))
        return json.dumps(dict(success=False, error=error))


class ReadSkill(ListSkills):
    name = 'read_skill'
    description = ('Read a named procedure and its current revision. Owners may supply a prior revision '
                   'to compare an archived snapshot. Procedures are advisory.')
    parameters = schema(['name'], name=TEXT, revision={'type': 'integer', 'minimum': 1})

    def execute(self, args):
        if 'revision' in args:
            if not self.owner:
                raise ValueError('Access Denied')
            skill = self.library.archived(args['name'], args['revision'])
        else:
            skill = self.library.read(args['name'], owner=self.owner)
        return dict(name=skill['name'], description=skill['description'], keywords=skill['keywords'],
                    content=skill['content'], private=skill['metadata']['origin'] != 'foundational',
                    revision=int(skill['metadata']['revision']), base_changed=skill.get('base_changed', False),
                    name_conflict=skill.get('name_conflict', False))


class ManageSkill(ListSkills):
    name = 'manage_skill'
    description = ('Save a reusable procedure. create: name, '
                   f'description ({DESCRIPTION_LIMIT} chars), content ({CONTENT_LIMIT} chars). '
                   'Use lowercase hyphenated names. Read before patch (revision, unique old_text, new_text) '
                   'or edit (revision, full content). Optional description and keywords '
                   f'({KEYWORD_COUNT} phrases, {KEYWORD_LIMIT} chars each). '
                   'Omit to preserve. For restore, provide revision (current) and restore_revision (earlier) '
                   'to reapply a snapshot as a new revision. Check success, changed and revision.')
    parameters = schema(['action', 'name'], action={'type': 'string', 'enum': ['create', 'patch', 'edit', 'restore']},
                        name=TEXT, description=TEXT, content=TEXT, revision={'type': 'integer'},
                        restore_revision={'type': 'integer', 'minimum': 1}, old_text=TEXT, new_text=TEXT,
                        keywords={'type': 'array', 'maxItems': KEYWORD_COUNT, 'uniqueItems': True,
                                  'items': {'type': 'string', 'minLength': 1, 'maxLength': KEYWORD_LIMIT}})

    def execute(self, args):
        if not self.owner:
            raise ValueError('Access Denied')
        if args['action'] == 'restore':
            if set(args) != {'action', 'name', 'revision', 'restore_revision'}:
                raise ValueError('Restore requires only name, revision and restore_revision.')
            return self.library.restore(args['name'], args['restore_revision'],
                                        expected=args['revision'], source=self.source)
        return self.library.save(source=self.source, **args)
