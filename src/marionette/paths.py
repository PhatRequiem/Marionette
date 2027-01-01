"""Checkout and shared-library paths. Read overrides when a path is requested."""
from enum import StrEnum
import json
import os
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
ROOT = PACKAGE.parents[1]
PROMPTS = ROOT / 'prompts'
FOUNDATIONS = ROOT / 'skills/foundational'
MANIFEST = ROOT / 'scripts/native-linux/downloads.json'


class Prompt(StrEnum):
    """Feature prompts in their stable system message order."""
    BROWSER = 'browser.md'
    BROWSER_RESULTS = 'browser-results.md'
    IDENTITY = 'identity.md'
    LOG_QUERIES = 'log-queries.md'
    LOG_RESULTS = 'log-results.md'
    SKILLS = 'skills.md'
    PROTOCOLS = 'protocols.md'


def data_dir():
    return Path(os.environ.get('MARIONETTE_DATA_DIR') or ROOT / 'data')


def log_dir():
    return Path(os.environ.get('MARIONETTE_LOG_DIR') or data_dir() / 'conversations')


def datasheet_path():
    return Path(os.environ.get('MARIONETTE_SETUP_DATASHEET_PATH') or data_dir() / 'setup-datasheet.md')


def environment_python(name, root=ROOT):
    return root / 'runtime' / name / 'bin/python'


def _library(variable, directory):
    location = os.environ.get(variable) or Path.home() / 'AI Infrastructure' / directory
    return Path(location).expanduser().resolve()


def models_dir():
    return _library('MARIONETTE_MODELS_DIR', 'AI Local Models')


def runtime_dir(spec):
    return _library('MARIONETTE_APPS_DIR', 'AI Apps') / spec['directory'] / spec['version']


def model_path(spec, root):
    return root / spec['directory'] / spec['filename']


def inference_paths():
    manifest = json.loads(MANIFEST.read_text(encoding='utf-8'))
    runtime = manifest['runtime']
    return runtime_dir(runtime) / runtime['executable'], model_path(manifest['model'], models_dir())


if __name__ == '__main__':
    print(*inference_paths(), sep='\n')
