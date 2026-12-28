"""AI accounts the tracker may use, and which task uses which.

An account is a command-line tool the user has installed and signed in to:
Claude Code, Codex, or a command of the user's own (kind ``custom``).
Every task uses Claude by default, with fallback off. A Codex account may keep its
own login folder (CODEX_HOME), so signing in to it never replaces another account's
login. The app can start a tool's own sign-in, and never sees what it prints.
Choices are stored in ``data/ai-providers.json`` (or the path in
JOB_PROVIDERS_FILE). See docs/ai-settings.md.
"""
import atexit
import copy
import json
import os
import re
import shlex
import subprocess
import shutil
import threading
from pathlib import Path

from next_chapter import ROOT
from next_chapter.online_io import write_json

DEFAULT_PATH = ROOT / 'data' / 'ai-providers.json'
TASKS = {'generation': 'Résumé, cover letter and answers', 'audit': 'Factual source audit', 'ranking': 'Optional job ranking'}
KINDS = ('claude', 'codex', 'custom')
RETIRED = 'antigravity'  # A tool the app had before. A saved file may still name it.
SIGN_IN = {'claude': ('claude', 'auth', 'login'), 'codex': ('codex', 'login')}
SIGN_IN_SECONDS = 300
EFFORTS = ('', 'low', 'medium', 'high', 'xhigh', 'max')

DEFAULTS = {
    'accounts': {
        'claude': {'label': 'Claude Code', 'kind': 'claude', 'home': '', 'enabled': True, 'model': 'sonnet', 'effort': 'medium'},
        'codex': {'label': 'Codex', 'kind': 'codex', 'home': '', 'enabled': True, 'model': '', 'effort': 'medium'},
    },
    'tasks': {'generation': 'claude', 'audit': 'claude', 'ranking': 'claude'},
    'fallback': {'enabled': False, 'order': ['claude', 'codex']},
}


def with_defaults(name, account):
    """The account with every field: a field that is absent gets the default of the account's kind."""
    known = DEFAULTS['accounts'].get(name, {})
    kind = account.get('kind', known.get('kind', 'codex'))
    base = DEFAULTS['accounts'].get(kind, {'home': '', 'enabled': True, 'model': '', 'effort': ''})
    return {**base, 'label': known.get('label', name), 'kind': kind, **account}


def with_built_ins(accounts):
    """The built-in tools first, also those that are not in ``accounts``, then the others."""
    return {name: with_defaults(name, account) for name, account in {**DEFAULTS['accounts'], **accounts}.items()}


def path():
    return Path(os.environ.get('JOB_PROVIDERS_FILE') or DEFAULT_PATH)


def without_retired(saved):
    """The saved choices without the retired tool's accounts, and the tasks that pointed to one."""
    if not isinstance(saved, dict) or not all(isinstance(value, dict) for value in saved.values()):
        return saved, []  # validate says what is wrong.
    accounts = saved.get('accounts', {})
    # An account with no kind is of the retired one when it has the old built-in name.
    gone = [name for name, account in {RETIRED: {}, **accounts}.items()
            if isinstance(account, dict) and account.get('kind', name) == RETIRED]
    saved = dict(saved)
    left = {name: account for name, account in accounts.items() if name not in gone}
    if left:
        saved['accounts'] = left
    elif accounts:
        del saved['accounts']
    moved = [task for task, name in saved.get('tasks', {}).items() if task in TASKS and name in gone]
    if moved:
        saved['tasks'] = {task: name for task, name in saved['tasks'].items() if task not in moved}
    fallback = saved.get('fallback', {})
    if isinstance(fallback.get('order'), list):
        saved['fallback'] = {**fallback, 'order': [name for name in fallback['order'] if name not in gone]}
    return saved, moved


def load():
    config = copy.deepcopy(DEFAULTS)
    file = path()
    if file.exists():
        try:
            saved, moved = without_retired(json.loads(file.read_text(encoding='utf-8')))
            validate(saved)
            for key in ('accounts', 'tasks', 'fallback'):
                if key in saved:
                    config[key] = {**config[key], **saved[key]} if key != 'accounts' else with_built_ins(saved[key])
            # Like the settings page for a removed tool: the first one that is on, by the fallback order, then by the list.
            accounts = config['accounts']
            spare = next((name for name in [*config['fallback']['order'], *accounts] if accounts.get(name, {}).get('enabled')), next(iter(accounts)))
            config['tasks'].update(dict.fromkeys(moved, spare))
        except (ValueError, OSError):
            return copy.deepcopy(DEFAULTS)
    return config


def validate(data):
    if not isinstance(data, dict) or set(data) - {'accounts', 'tasks', 'fallback'}:
        raise ValueError('Provider settings may only contain accounts, tasks and fallback.')
    for key, value in data.items():
        if not isinstance(value, dict):
            raise ValueError(f'{key.capitalize()} must be an object.')
    accounts = data.get('accounts')
    if accounts is not None:
        # The built-in tools do not count: they join every saved file, also one that is full already.
        if not accounts or len(set(accounts) - set(DEFAULTS['accounts'])) > 6:
            raise ValueError('Accounts must be an object with at least 1 entry, and at most 6 besides the built-in tools.')
        for name, account in accounts.items():
            if not name.replace('-', '').replace('_', '').isalnum():
                raise ValueError('Account ids may use letters, numbers, - and _ only.')
            if not isinstance(account, dict):
                raise ValueError(f'Account {name} must be an object.')
            if account.get('kind', 'codex') not in KINDS:
                raise ValueError(f'Account {name}: kind must be claude, codex or custom.')
            if 'home' in account and not isinstance(account['home'], str):
                raise ValueError(f'Account {name}: home must be a folder path.')
            if 'enabled' in account and type(account['enabled']) is not bool:
                raise ValueError(f'Account {name}: enabled must be true or false.')
            if 'label' in account and (not isinstance(account['label'], str) or not account['label'].strip() or len(account['label']) > 60):
                raise ValueError(f'Account {name}: label must be 1 to 60 characters.')
            model = account.get('model', '')
            if not isinstance(model, str) or not re.fullmatch(r'(?!-)[A-Za-z0-9._:/@-]{0,60}', model):
                raise ValueError(f'Account {name}: model must be at most 60 characters, only letters, digits and . _ : / @ -, and must not start with -.')
            if account.get('effort', '') not in EFFORTS:
                raise ValueError(f'Account {name}: effort must be empty, low, medium, high, xhigh or max.')
            if account.get('kind') == 'custom':
                command = account.get('command')
                if not isinstance(command, list) or not 1 <= len(command) <= 20:
                    raise ValueError(f'Account {name}: command must be a list of 1 to 20 arguments.')
                if any(not isinstance(part, str) or len(part) > 300 or '\0' in part for part in command):
                    raise ValueError(f'Account {name}: every command argument must be text of at most 300 characters.')
                if not command[0].strip():
                    raise ValueError(f'Account {name}: command must start with a program.')
    known = [*DEFAULTS['accounts'], *(accounts or {})]
    for task, account in data.get('tasks', {}).items():
        if task not in TASKS:
            raise ValueError('Unknown task: ' + task)
        if account not in known:
            raise ValueError(f'Task {task} points to an unknown account: {account}')
    fallback = data.get('fallback')
    if fallback is not None:
        if set(fallback) - {'enabled', 'order'}:
            raise ValueError('Fallback may only contain enabled and order.')
        if 'enabled' in fallback and type(fallback['enabled']) is not bool:
            raise ValueError('Fallback enabled must be true or false.')
        order = fallback.get('order', [])
        if not isinstance(order, list):
            raise ValueError('Fallback order must be a list of account ids.')
        if any(item not in known for item in order):
            raise ValueError('Fallback order lists an unknown account.')


def save(data):
    validate(data)
    merged = copy.deepcopy(DEFAULTS)
    if 'accounts' in data:
        merged['accounts'] = with_built_ins(data['accounts'])
    for key in ('tasks', 'fallback'):
        merged[key] = {**merged[key], **data.get(key, {})}
    # Every chosen account must exist and be switched on. With every account off there is none to choose.
    any_on = any(account.get('enabled', True) for account in merged['accounts'].values())
    for task, account in merged['tasks'].items():
        if account not in merged['accounts']:
            raise ValueError(f'Task {task} points to an unknown account: {account}')
        if any_on and not merged['accounts'][account].get('enabled', True):
            raise ValueError(f'Task {task} uses {merged["accounts"][account].get("label", account)}, which is switched off.')
    # Checked here and not in validate: a saved file with one such account must still load, or every choice is lost.
    for name, account in merged['accounts'].items():
        for field, value in account.items():
            try:
                json.dumps({field: value}, ensure_ascii=False).encode('utf-8')
            except UnicodeEncodeError:
                raise ValueError(f'Account {name}: {field} contains a character that cannot be saved.') from None
        try:
            login_folder(account)
        except ValueError as exc:
            raise ValueError(f'Account {name}: {exc}') from None
    file = path()
    if file.exists():
        shutil.copyfile(file, file.with_name(file.name + '.bak'))
    write_json(file, merged)
    return merged


def task_for(stage):
    stage = (stage or '').lower()
    if 'audit' in stage:
        return 'audit'
    if 'rank' in stage:
        return 'ranking'
    return 'generation'


def route(task, config=None):
    """Accounts to try for a task: the chosen one, then fallbacks when enabled."""
    config = config or load()
    chosen = config['tasks'].get(task) or config['tasks']['generation']
    order = [chosen]
    if config['fallback'].get('enabled'):
        order += [a for a in config['fallback'].get('order', []) if a != chosen and config['accounts'].get(a, {}).get('enabled', True)]
    return [(name, config['accounts'][name]) for name in order if config['accounts'].get(name, {'enabled': False}).get('enabled', True)]


def login_folder(account):
    """The account's own login folder, or None for the normal login. ValueError when no such path can exist."""
    home = (account.get('home') or '').strip()
    if not home:
        return None
    try:
        folder = Path(home).expanduser()
        if b'\0' in os.fsencode(folder):
            raise ValueError
    except (RuntimeError, ValueError):
        raise ValueError(f'home {home!r} is not a folder path this computer can use.') from None
    return folder


def account_env(account):
    """Environment for one Codex account. None keeps the normal login untouched."""
    folder = None if account.get('kind') == 'claude' else login_folder(account)
    return dict(os.environ, CODEX_HOME=str(folder)) if folder else None


def program(account):
    """Full path of the account's command-line tool, or None when it is not installed."""
    if account['kind'] == 'custom':
        found = shutil.which(account['command'][0])
        # The command runs in another folder, where a relative path would point elsewhere.
        return found and os.path.abspath(found)
    if account['kind'] == 'claude':
        return shutil.which('claude', path=os.environ.get('PATH', '') + os.pathsep + str(Path.home()/'.local/bin'))
    return shutil.which('codex')


def sign_in_command(account):
    """What the user can type in a terminal to sign in, or empty text when there is no such command."""
    if account['kind'] == 'custom':
        return ''
    try:
        folder = login_folder(account) if account['kind'] == 'codex' else None
    except ValueError:
        return ''
    home = (account.get('home') or '').strip()
    if folder and re.search(r'[^\w@%+=:,./~-]', home):
        home = shlex.quote(str(folder))  # The shell would split or run what is in the name.
    return (f'CODEX_HOME={home} ' if folder else '') + ' '.join(SIGN_IN[account['kind']])


def login_status(account):
    """Free check of which login an account's folder holds (no model call)."""
    executable = program(account)
    if account['kind'] == 'custom':
        return dict(ok=bool(executable), detail='The program was found; the app cannot check the sign-in of a custom command.'
                    if executable else 'The program of this custom command was not found on the server PATH.')
    if account['kind'] == 'claude':
        if not executable:
            return dict(ok=False, detail='Claude Code CLI is not installed or not on the server PATH.')
        try:
            process = subprocess.run([executable, 'auth', 'status'], capture_output=True, text=True, timeout=20)
        except (subprocess.TimeoutExpired, OSError):
            return dict(ok=False, detail='claude auth status did not respond.')
        try:
            status = json.loads(process.stdout)
        except ValueError:
            status = {}
        if process.returncode == 0 and isinstance(status, dict) and status.get('loggedIn'):
            return dict(ok=True, detail=f"Signed in ({status.get('authMethod', 'claude')}).")
        return dict(ok=False, detail='Claude is not signed in; run claude in a terminal and use /login.')
    if not executable:
        return dict(ok=False, detail='Codex CLI is not on the server PATH.')
    try:
        folder = login_folder(account)
    except ValueError as exc:
        return dict(ok=False, detail=f'This account cannot be used: {exc}')
    home = account['home'].strip()
    login = sign_in_command(account)
    if folder and not folder.exists():
        return dict(ok=False, detail=f'Login folder {home} does not exist yet; run {login} in a terminal.')
    try:
        process = subprocess.run([executable, 'login', 'status'], capture_output=True, text=True, timeout=20, env=account_env(account))
    except (subprocess.TimeoutExpired, OSError):
        return dict(ok=False, detail='Codex login status did not respond.')
    if process.returncode or 'not logged' in ((process.stdout or '') + (process.stderr or '')).lower():
        return dict(ok=False, detail=f'Codex is not signed in; run {login} in a terminal.')
    return dict(ok=True, detail='Signed in.')


def installed_version(executable):
    """First line of ``<program> --version``, or empty text when that fails."""
    try:
        process = subprocess.run([executable, '--version'], stdin=subprocess.DEVNULL, capture_output=True,
                                 encoding='utf-8', errors='replace', timeout=10)
    except (subprocess.TimeoutExpired, OSError):
        return ''
    return '' if process.returncode else process.stdout.strip().partition('\n')[0].strip()[:80]


def account_status(account):
    """What is installed for one account (no model call)."""
    executable = program(account)
    login = login_status(account)
    if account['kind'] == 'custom':
        # Not even its version: a script that ignores --version would do its normal work.
        return dict(found=bool(executable), version='', signed_in=None, detail=login['detail'])
    return dict(found=bool(executable), version=installed_version(executable) if executable else '',
                signed_in=login['ok'], detail=login['detail'])


class SignIns:
    """The tools' own sign-ins that the app started, at most one for each account."""

    def __init__(self):
        self.processes, self.lock = {}, threading.Lock()
        atexit.register(self.stop_all)

    def start(self, name, account, executable):
        """Start one unless it runs already. ValueError or OSError when it cannot start."""
        with self.lock:
            if self.running(name):
                return
            env = account_env(account)
            if env:
                Path(env['CODEX_HOME']).mkdir(parents=True, exist_ok=True)  # Codex refuses a folder that is not there.
            # The output is thrown away: a sign-in link can carry a code. In a session of its own the tool cannot reach the terminal either.
            process = subprocess.Popen([executable, *SIGN_IN[account['kind']][1:]], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, env=env, start_new_session=True)
            self.processes[name] = process
        timer = threading.Timer(SIGN_IN_SECONDS, self.stop, [process])
        timer.daemon = True
        timer.start()

    def running(self, name):
        process = self.processes.get(name)
        return process is not None and process.poll() is None

    @staticmethod
    def stop(process):
        # The tool alone and not its group: a browser that it opened can be in there.
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()

    def cancel(self, name):
        with self.lock:
            process = self.processes.pop(name, None)
            if process:
                self.stop(process)

    def stop_all(self):
        for name in list(self.processes):
            self.cancel(name)

    def failed(self, name, signed_in):
        """Whether the last one ended without a sign-in. A sign-in since then, by any way, settles that."""
        with self.lock:
            if name not in self.processes or self.running(name):
                return False
            if signed_in:
                del self.processes[name]
            return not signed_in


def register(app):
    from fastapi import Request, Response
    from next_chapter.web.answers import LOGGER, answer, json_body, refused
    sign_ins = SignIns()

    def view():
        # Not with answer(), which sorts by name: the page shows the accounts in their own order.
        return Response(json.dumps(dict(config=load(), tasks=TASKS, custom=path().exists())), media_type='application/json')

    @app.get('/api/ai/providers')
    def get_providers():
        return view()

    @app.get('/api/ai/status')
    def get_status():
        accounts = {}
        for name, account in load()['accounts'].items():
            signing_in = sign_ins.running(name)  # Asked first: one that ends during the check may have worked.
            try:
                state = account_status(account)
            except Exception:  # One broken account must not hide the others.
                LOGGER.exception('Could not check the AI account %s', name)
                state = dict(found=False, version='', signed_in=None if account['kind'] == 'custom' else False,
                             detail='This account could not be checked.')
            accounts[name] = dict(state, signing_in=signing_in, sign_in_failed=not signing_in and sign_ins.failed(name, state['signed_in']),
                                  sign_in_command=sign_in_command(account))
        return answer(dict(accounts=accounts))

    @app.post('/api/ai/providers/{account_id}/sign-in')
    @app.delete('/api/ai/providers/{account_id}/sign-in')
    def sign_in(account_id, request: Request):
        account = load()['accounts'].get(account_id)
        if not account:
            return refused('Unknown account.', 404)
        if account['kind'] == 'custom':
            return refused('The app cannot sign in to a command of your own. Sign in to its tool yourself.', 400)
        if request.method == 'DELETE':
            sign_ins.cancel(account_id)
            return answer(dict(signing_in=False))
        executable = program(account)
        if not executable:
            return refused(f'{account["label"]} is not on this computer. Install it first.', 400)
        try:
            sign_ins.start(account_id, account, executable)
        except ValueError as exc:
            return refused(f'This account cannot be used: {exc}', 400)
        except OSError:
            return refused(f'The sign-in could not start. Run {sign_in_command(account)} in a terminal.', 400)
        return answer(dict(signing_in=True))

    @app.put('/api/ai/providers')
    def put_providers(request: Request):
        payload = json_body(request)
        try:
            save(payload)
        except ValueError as exc:
            return refused(str(exc), 400)
        return view()

    @app.post('/api/ai/providers/{account_id}/test')
    def test_provider(account_id, request: Request):
        account = load()['accounts'].get(account_id)
        if not account:
            return refused('Unknown account.', 404)
        result = login_status(account)
        payload = json_body(request) or {}
        if payload.get('live') is True and result['ok']:
            # Optional real request: uses a very small amount of this account's allowance.
            # It runs this account and no other, also while the account is switched off.
            from next_chapter.ai.codex_runner import run_account
            try:
                reply = run_account('Return {"ok": true}.', {'type': 'object', 'properties': {'ok': {'type': 'boolean'}}, 'required': ['ok'], 'additionalProperties': False},
                                    ROOT, 'Connection test', account)
                ok = reply.get('ok') is True
                result = dict(ok=ok, detail='Live request succeeded.' if ok else 'Live request returned an unexpected answer.')
            except RuntimeError as exc:
                result = dict(ok=False, detail=str(exc)[:300])
        return answer(result)
