# Contributing

## Set up and test

You need Python 3.11 or newer, and Node.js for the JavaScript tests. From this folder:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[test]"
.venv/bin/python -m unittest discover -s tests
node --test tests/*.test.js
```

Both test suites must pass. They need no running server, no network and no signed-in AI tool.

## The rules

Read [AGENTS.md](AGENTS.md) before you change code. Its rules hold for people and AI agents alike.

## Propose a change

- For anything larger than a fix, open an issue first and say what you want to change and why.
- Keep pull requests small: one change in each.
- New logic comes with a test in `tests/`.

## Try the app with demo data

This fills a new or empty folder outside the repository with an invented job search, without any request or AI call. It needs the test extra from the setup above:

```sh
.venv/bin/python scripts/demo_data.py /tmp/next-chapter-demo
```

The script does not start the app. It prints the command that does; put `PORT=5057` in front if port 5055 is in use. Your own data is not read or changed. **Run now** and **Refresh** there go to real sites. The dates are relative to the day you build it, so remove the folder and build it again when you want them current.
