# AI settings

Next Chapter talks to AI only through command-line tools that you installed and signed in to on this computer. Each tool is an **account**, and each task uses one account.

| Task | What it does |
| --- | --- |
| `generation` | Résumé, cover letter, answers, interview packs, Prep lessons and the draft of your fact sheet |
| `audit` | Checks a draft against your own facts |
| `ranking` | Judges how well a job fits |

Every AI task runs on the account you chose for it, and on the fallback order when you switched fallback on. Only the set-up page picks an account by itself, and only when the chosen one cannot work.

When the tool set for `generation`, shown as Writing, is not ready and another one is, the set-up page sets all tasks to the first tool that is ready, in the order of the rows. The AI tab of Settings changes nothing by itself: it says so and shows a button such as **Use Codex for all tasks**, and only a press of that button saves the change. A check that failed or timed out shows "Could not be checked", and then nothing is switched or offered.

The choices are saved in `data/ai-providers.json`. Until you save a choice, every task is set to the built-in Claude Code account and fallback is off.

## Privacy

1. **The app holds no API keys.** A tool uses its own sign-in. Do not put a key into a custom command either: its arguments are saved as plain text and shown in the settings.
2. **What a task needs is sent to the tool you chose.** That can be your career facts, your preferences, your writing rules, your name, the text of your CV with any contact details written in it, job postings, pages of the company's website, and earlier drafts and answers. The tool may pass it on to its own provider, under that provider's terms. With fallback on, the next accounts in the order may receive the same text.

## Kinds of account

| Kind | Tool | Sign in |
| --- | --- | --- |
| `claude` | Claude Code, the `claude` command | `claude auth login` |
| `codex` | Codex, the `codex` command | `codex login` |
| `custom` | Any command that follows the contract below | Up to the command |

The built-in accounts are `claude` and `codex`, in this order. They always exist, also when the saved file does not name them. There can be up to 6 other accounts.

## Signing in from the app

A tool that is on this computer and not signed in has a **Sign in** button. It starts the command of the table above, for a Codex account with its own login folder in that folder, and the tool opens your browser. **Cancel** stops it. After 5 minutes, or when the app ends, the app asks the tool to stop, and ends it 5 seconds later if it has not stopped. While it runs, the page asks for the status again every 3 seconds.

The app never sees your sign-in: the command gets no input, and what it prints is thrown away, because it can hold a sign-in link with a code. When it ends and the tool is still not signed in, the page shows the command, so that you can run it in a terminal.

A tool that is not on this computer has a link to its own page about installing it.

## Fields of an account

| Field | Value |
| --- | --- |
| `label` | The name shown in the app, 1 to 60 characters. |
| `kind` | `claude`, `codex` or `custom`. |
| `enabled` | `true` or `false`. A task cannot use an account that is switched off. |
| `home` | Codex only: a login folder of its own, such as `~/.codex-work`. A path that this computer cannot use is refused. Sign in with `CODEX_HOME=~/.codex-work codex login`. Empty means the normal login. |
| `model` | Up to 60 characters: letters, digits and `. _ : / @ -`, not starting with `-`. Empty means the tool's own default. |
| `effort` | The thinking level: empty, `low`, `medium`, `high`, `xhigh` or `max`. Empty means the tool's own default. |
| `command` | Custom only: a list of 1 to 20 arguments, each up to 300 characters. The first is the program. |

`claude` starts with model `sonnet` and effort `medium`. `codex` starts with an empty model and effort `medium`. The environment variable `JOB_CODEX_MODEL` replaces the model of every Codex account while it is set. A custom command ignores `home`, `model` and `effort`.

`tasks` names the account of each task. `fallback` has `enabled` and `order`. With fallback on, a usage limit, a missing sign-in or a tool that is not on this computer moves the task to the next account in the order. Any other failure stops there, also a tool that is there and cannot start.

## Routes

| Method | Path | Result |
| --- | --- | --- |
| GET | `/api/ai/providers` | `config` with `accounts`, `tasks` and `fallback`; the names of the tasks in `tasks`; `custom`, which is true when choices are saved. |
| PUT | `/api/ai/providers` | Takes the whole `config` object, saves it and returns the same answer as GET. Invalid input returns 400 with one sentence in `error`, and the saved file stays as it was. |
| GET | `/api/ai/status` | `accounts`, with the fields below for each account id. |
| POST | `/api/ai/providers/<id>/test` | Checks the sign-in of one account and returns `ok` and `detail`. With `{"live": true}` it also sends one very small request to that account, which must answer `{"ok": true}`. An unknown id returns 404. |
| POST | `/api/ai/providers/<id>/sign-in` | Starts the tool's own sign-in and returns `{"signing_in": true}`. While one runs for that account, it starts no second one. An unknown id returns 404. A custom command, a tool that is not on this computer and a sign-in that cannot start return 400 with one sentence in `error`. |
| DELETE | `/api/ai/providers/<id>/sign-in` | Stops it, if it runs, and returns `{"signing_in": false}`. An unknown id returns 404 and a custom command 400. |

| Status field | Meaning |
| --- | --- |
| `found` | The program is on the PATH. Claude Code is also looked for in `~/.local/bin`. |
| `version` | The first line of `<program> --version`, up to 80 characters. Empty when that fails or takes more than 10 seconds, and always empty for a custom command. |
| `signed_in` | `true` or `false`; `null` for a custom command, because the app cannot check it. |
| `detail` | One sentence for the user. A problem with one account appears here and does not hide the other accounts. |
| `signing_in` | `true` while a sign-in that the app started runs. |
| `sign_in_failed` | `true` when the last one ended and the account is not signed in. A new start, **Cancel** or a sign-in by any way ends it. |
| `sign_in_command` | The command that signs in from a terminal, such as `codex login`. Empty for a custom command. |

The status route makes no model call and never runs a custom command. The app answers only to `localhost` and `127.0.0.1`: a request with any other `Host` gets 400. A write from a page of another site gets 403, and one that is not sent as JSON gets 400, so no other site can start a sign-in.

## The contract of a custom command

- The command runs without a shell, so `~`, `$HOME`, pipes and quotes have no special meaning. Name a program on the PATH or give its full path.
- It runs in an empty temporary folder that is deleted afterwards, so give full paths to your own files too.
- The prompt arrives on standard input as UTF-8 text.
- The JSON schema of the answer is in a file. An argument that is exactly `{schema}` is replaced by the path of that file. Without such an argument, the schema is added to the end of the prompt.
- Standard output must be one JSON object with every key that the schema requires at its top level, and nothing else. Write notes and progress to standard error.
- Exit code 0 means success. For any other exit code, a line on standard error that starts with `ERROR:` helps the app to name the problem: `ERROR: usage limit` and `ERROR: not logged in` also let fallback move on.
- The app stops the program after 300 seconds. It does not stop other programs that the command started.

A failure shows the label of the account, the exit code and a category: `model`, `usage`, `auth`, `schema`, `connection` or `other`. The prompt and the output of the command are never shown.

### Example

This script follows the contract. As it stands it calls no AI and answers only the connection test.

```python
#!/usr/bin/env python3
import json
import sys

schema = json.load(open(sys.argv[1], encoding='utf-8'))
prompt = sys.stdin.read()


def ask(prompt, schema):
    # Replace this line with a call to your own tool that returns an object matching the schema.
    return {'ok': True}


answer = ask(prompt, schema)
missing = [key for key in schema.get('required', []) if key not in answer]
if missing:
    sys.exit('ERROR: schema keys are missing: ' + ', '.join(missing))
print(json.dumps(answer))
```

Save it as `/opt/tools/my-tool.py`, make it executable with `chmod +x`, and add this account:

```json
{
  "label": "My tool",
  "kind": "custom",
  "enabled": true,
  "command": ["/opt/tools/my-tool.py", "{schema}"]
}
```
