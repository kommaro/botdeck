# BotDeck

BotDeck is a local desktop control panel for Discord and Telegram bots. It is a
PySide6 application that discovers Python bot modules, runs every bot in its own
operating-system process, and lets one person start, stop, inspect and configure
those bots from a single window. There is no cloud component, no account system
and no telemetry.

The repository includes two offline demo bots that start without a token, and two
real reference bots based on the official **discord.py** and **aiogram** libraries.

## Features

- Bot dashboard with search, platform and status filters, pinning and autostart.
- Isolated execution: one spawned worker process per bot, so a crashed bot cannot
  freeze the GUI, and the GUI closing gracefully stops its workers.
- Bots can live in any folder: sibling modules and relative data files resolve from
  the bot's own directory, not from the BotDeck project root.
- Automatic restart after unexpected worker exits, with a bounded delay ladder.
- Discord guild browser: list guilds the bot can see and leave a guild.
- Telegram chat browser built from updates the bot has observed, with a leave
  action for groups and channels (private chats cannot be left).
- Command catalog per bot with per-cog, per-command and scoped enable/disable
  rules, plus per-chat handler filters.
- Read-only, filterable log console with pause and "open logs folder".
- GUI dependency installer for `requirements.txt`: streamed, masked pip output,
  cancellation, and a virtual-environment-only target.
- Russian and English interface, light/dark/system themes.
- Local JSON configuration with atomic writes, validation, backup recovery and
  preservation of unknown fields.
- XDG autostart entry for the GUI on Linux.

## Requirements

- Linux is the primary target (X11 or Wayland). Windows and macOS can run the GUI,
  but GUI autostart is implemented only through XDG on Linux.
- Python **3.11 or newer**.
- PySide6 6.5+, discord.py 2.3+, aiogram 3.4+.
- The built-in dependency installer requires BotDeck to run inside a virtual
  environment. It refuses to install into a system interpreter, including a
  PEP 668 protected one.
- No root privileges. The application writes only to the project directory, the
  selected logs directory, and the XDG autostart directory when enabled.
- A working desktop session with a system tray if you want the tray icon. On some
  minimalist Wayland compositors the tray is unavailable even though the rest of
  the application works.

## Quick start

Clone the repository and create an isolated environment:

```bash
git clone https://github.com/kommaro/botdeck.git
cd botdeck
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
cp config.example.json config.json
python main.py
```

Fish uses a different activation script; the remaining commands are identical:

```fish
source .venv/bin/activate.fish
```

On first launch BotDeck loads `config.json`, writes logs to `logs/botdeck.log`
and shows the two demo bots. Press **Start** on a demo bot: it runs offline, emits
log lines, and exposes fake guild/chat data in the Discord and Telegram tabs.
Nothing leaves the machine.

To run the test suite:

```bash
. .venv/bin/activate
python -m pytest -q
python -m compileall -q core ui bots examples main.py
```

Headless test environments usually need:

```bash
QT_QPA_PLATFORM=offscreen XDG_RUNTIME_DIR=/tmp python -m pytest -q
```

## Installing dependencies from the GUI

Open **Settings** and use the **Dependencies** group. The dialog starts at the
project-level `requirements.txt`; the path is editable and **Browse** can select
any other requirements file, for example one shipped next to a bot module.

The dialog shows the exact command before it runs and displays the interpreter
that will receive the packages. **Install** runs pip as a child process without a
shell:

```text
/path/to/botdeck/.venv/bin/python -m pip install --disable-pip-version-check \
    --no-input --no-color --progress-bar off -r /absolute/path/requirements.txt
```

Key behavior:

- Only the virtual environment that is running BotDeck is accepted. A system
  interpreter, a PEP 668 managed interpreter and a missing `pip` are refused with
  an explanatory error; BotDeck never uses `sudo` or
  `--break-system-packages`.
- stdout and stderr are merged and streamed into the console. Output is decoded
  incrementally as UTF-8 and passed through the same secret masking as the log
  console, so a token accidentally printed by a package build is masked.
- **Cancel** sends a termination request and force-kills pip after five seconds.
  Closing the dialog while pip is running asks for confirmation and stops the
  child process before the dialog disappears.
- Success means a normal exit with code 0. Cancellation and non-zero exits are
  reported distinctly, and the exit code is shown for failures.
- Package changes apply to newly started processes. Restart any running bots, and
  restart BotDeck after upgrading an already-imported package such as PySide6.

The installer is not a sandbox and does not verify hashes. A requirements file can
download arbitrary packages and trigger build backends, so install only files you
trust, preferably from a pinned lock file or a reviewed set of constraints.

## Real Discord bot

1. Open <https://discord.com/developers/applications>, create an application and
   add a bot.
2. On the **Bot** page enable **Message Content Intent** and **Server Members
   Intent**. The example uses both for prefix commands, the mention greeting and
   the member-join greeting.
3. Invite the bot with the `bot` and `applications.commands` scopes. For the
   moderation example it needs at least *Kick Members*, *Ban Members*,
   *Manage Messages* and *View Channels*. Grant only what you need.
4. In BotDeck press **Add**, choose **Discord**, select
   `examples/discord_example.py`, paste the token, and save.
5. Start the bot. Prefix commands use `!` by default; slash commands are synced on
   the first ready event. Try `!ping`, `!serverinfo`, `!kick @member reason`,
   `!ban @member reason` and `!purge 10`.

The token is stored in `config.json` with mode `0600` when the file is written by
BotDeck. It is never written to logs: BotDeck registers the token as a secret and
masks it in log messages and control errors. Prefer a dedicated test server and a
token you can rotate.

## Real Telegram bot

1. Create a bot with **@BotFather** and copy the HTTP API token.
2. Add the bot to a test group. For the admin example, promote it to administrator
   with the *Ban Users* permission.
3. In BotDeck press **Add**, choose **Telegram**, select
   `examples/telegram_example.py`, paste the token, and save.
4. Start the bot, then send `/start` or any message in the group. Telegram does not
   provide a complete chat list, so the **Telegram chats** tab fills in only after
   the bot receives an update from a chat.
5. Try `/ping`, `/id`, `/help` and, as an administrator, reply to a member with
   `/ban`.

The example uses long polling through the official Bot API. It does not use a
userbot or a self-bot. A bot cannot leave a private chat, so BotDeck reports that
case instead of pretending to remove it.

## Bots in their own folder

A bot does not have to live inside BotDeck's `bots/` directory. Select any `.py`
file in **Add**; when the file is outside the project, the absolute path is stored
in `config.json`. BotDeck then treats the entry file's folder as the bot's home:

- The worker prepends that folder to `sys.path`, so `import helper`,
  `from utils.text import clean` and similar imports find sibling modules before
  BotDeck's own modules.
- The worker changes its working directory to the same folder before importing the
  entry module. `Path("prompts/system.txt")`, `open("data/state.json")` and other
  relative paths therefore resolve exactly as they would if you ran
  `python main.py` from the bot folder.
- The metadata subprocess used by **Commands** applies the same rule, so command
  discovery sees the same sibling modules and files.
- The BotDeck project root stays importable, so `from core.base_bot import BaseBot`
  continues to work and the bot needs no changes.

Package-relative imports such as `from .helper import VALUE` still fail because the
entry file is loaded as a standalone module, not imported as part of a package.
Use `from helper import VALUE` or `from package.helper import VALUE` instead.

### A bot-local package named core

Some bots ship their own `core/` package next to the entry file. A plain
`sys.path` entry cannot replace a package that BotDeck already imported, so BotDeck
merges the bot folder into the existing package search path. A bot that does
`from core.voice import VoiceManager` now receives its own `core/voice.py` even
though BotDeck's `core` package was loaded first.

Two caveats apply:

- The bot-local `core/__init__.py` is not executed. Only modules that do not exist
  in BotDeck's `core` are taken from the bot. A BotDeck module with the same name,
  such as `core.base_bot` or `core.config`, always wins.
- A bot-local package is merged only when BotDeck has already imported a package
  with that name. Avoid reusing BotDeck's package names when possible; distinctive
  names are simpler to reason about.

The command override sidecar remains next to the entry file. A bot-specific
`requirements.txt` can also be selected from the dependency dialog.

Because the worker's working directory changes, relative paths in the bot refer to
its own folder, not to the BotDeck checkout. Use absolute paths for resources that
are shared by several bots.

## Standard discord.py and disnake bots

A BotDeck bot normally subclasses `core.base_bot.BaseBot`. BotDeck also recognises
a conventional `discord.Client`, `discord.ext.commands.Bot`, `disnake.Client` or
`disnake.ext.commands.Bot` subclass and wraps it in an adapter automatically. This
lets an existing bot run under BotDeck without editing its classes:

- The adapter creates the client without constructor arguments and calls
  `await client.start(token)`. The bot must accept a no-argument constructor and
  expose the usual `start()` and `close()` methods.
- The token comes from BotDeck: the value saved for the bot, or the environment
  variable named in its settings (`DISCORD_BOT_TOKEN` by default). If the bot is
  set to **The bot loads its own token**, BotDeck instead calls a provider exposed
  by the imported module (see below). The bot's own `main()`, `token.txt` and
  `setup_logging()` are still not executed. BotDeck owns logging, process
  isolation, restart and shutdown.
- **Commands** lists extensions/cogs and slash or prefix commands that the client
  exposes after construction. Commands from `application_commands` are grouped by
  their cog; extensions without commands still appear as cogs.
- **Discord guilds** and **Leave guild** work through the wrapped client.
  Telegram bots must use `BaseBot` because the adapter is Discord-specific.
- A `BaseBot` subclass exported by the entry file takes precedence over any
  conventional client class in the same module.

The adapter only covers the standard lifecycle. If the bot needs constructor
arguments, a custom event loop or a special startup sequence, write a small
`BaseBot` wrapper instead of relying on the adapter. A token loader is supported
through the provider hook described below.

If the entry module defines several `BaseBot` subclasses or several conventional
Discord clients, export the intended one as `BOT_CLASS`.

## Letting the bot load its own token

For a bot that already knows how to read its credential, enable **The bot loads
its own token** in the Add/Edit dialog. BotDeck then does not require a token
field or `token_env`, ignores any token saved for that bot, and asks the imported
bot code for the credential before starting it.

The first provider that returns a non-empty string wins:

1. `BOTDECK_TOKEN_PROVIDER` in the bot entry module;
2. `get_token()` or `load_token()` in the bot entry module;
3. `get_token()` or `load_token()` on the module's `config` object.

Providers must be synchronous and take no required arguments. BotDeck logs the
name of the provider, never the token. A provider that raises, requires an
argument, returns a non-string value or returns an awaitable is skipped with a
warning. The resolved value is registered as a secret, so it is masked in logs
just like a saved token.

Example for a disnake bot that keeps its token in `token.txt`:

```python
import disnake
from disnake.ext import commands
import config

def get_token():
    return config.load_token()

class MyBot(commands.Bot):
    ...
```

Declaring `BOTDECK_TOKEN_PROVIDER = config.load_token` works too and is slightly
more explicit. The provider is read from the entry module, so the bot must also
be importable without connecting to Discord. For the automatic adapter this is
enough: it calls `await client.start(token)` with the resolved value. A `BaseBot`
bot receives the token in its constructor and may still load it inside `run()`.

If no provider supplies a token, a `BaseBot` starts without one in bot mode and
is expected to handle that itself; the external adapter raises a clear error
instead of starting unauthenticated. BotDeck never guesses a file name: only the
bot's own loader reads `token.txt` or any other credential file. Keep that file
out of version control.

## Project layout

```text
botdeck/
├── main.py                     GUI entry point
├── config.example.json         complete example configuration
├── requirements.txt            runtime dependencies
├── requirements-dev.txt        runtime + pytest
├── pytest.ini
├── README.md
├── core/
│   ├── __init__.py
│   ├── autostart.py            XDG .desktop file management
│   ├── base_bot.py             BaseBot contract and control dispatch
│   ├── bot_loader.py           resolve a bot folder and load its .py entry file
│   ├── bot_token.py            resolve a token exported by the bot code itself
│   ├── bot_manager.py          QObject managing worker processes and IPC
│   ├── external_bot.py         adapter for plain discord.py/disnake clients
│   ├── command_overrides.py    override document + matching rules
│   ├── config.py               JSON configuration, validation, backup recovery
│   ├── dependency_installer.py pip child process, venv checks, cancellation
│   ├── i18n.py                 JSON translation catalogues
│   ├── introspection.py        describe a bot file in a subprocess from its folder
│   ├── logging_setup.py        rotating file logs + GUI callback
│   ├── process_worker.py       child process bootstrap and async control loop
│   └── security.py             secret registration and masking
├── bots/
│   ├── __init__.py
│   ├── dummy_discord.py        offline demo bot
│   └── dummy_telegram.py       offline demo bot
├── examples/
│   ├── discord_example.py      real discord.py reference bot
│   └── telegram_example.py     real aiogram reference bot
├── ui/
│   ├── __init__.py
│   ├── bot_card.py             card widget for one bot
│   ├── commands_page.py        catalog, scopes, chat filters
│   ├── dependencies_dialog.py  requirements installer dialog and output console
│   ├── dialogs.py              add/edit bot, scope rule, chat filter dialogs
│   ├── log_bridge.py           thread-safe Qt signal bridge for log records
│   ├── logs_page.py            log console
│   ├── main_window.py          main window, toolbar, tabs, tray wiring
│   ├── pages.py                bots page + Discord/Telegram platform page
│   ├── settings_page.py        application settings
│   ├── tasks.py                background bot introspection
│   ├── theme.py                QSS themes and colour-scheme detection
│   └── tray.py                 system tray icon and menu
├── i18n/
│   ├── en.json
│   └── ru.json
├── themes/
│   ├── light.qss
│   └── dark.qss
├── tests/
│   ├── conftest.py
│   ├── test_autostart.py
│   ├── test_bot_loader.py
│   ├── test_bot_manager.py
│   ├── test_bots.py
│   ├── test_command_overrides.py
│   ├── test_config.py
│   ├── test_dependency_installer.py
│   ├── test_examples.py
│   ├── test_i18n.py
│   ├── test_introspection.py
│   ├── test_process_worker.py
│   └── test_security.py
└── logs/                       created at runtime
    └── botdeck.log
```

## Architecture

```text
┌─────────────────────────────────────────────────────────────────────┐
│ main.py                                                             │
│  Translator · ConfigManager · logging · QApplication · theme        │
└───────────────────────────────┬─────────────────────────────────────┘
                                │
┌───────────────────────────────▼─────────────────────────────────────┐
│ MainWindow (GUI thread)                                             │
│  BotsPage · PlatformPage · CommandsPage · LogsPage · SettingsPage   │
│  SystemTray · IntrospectionService (QThreadPool)                    │
└───────────────┬─────────────────────────────────┬───────────────────┘
                │ Qt signals                      │ read/write JSON
┌───────────────▼──────────────────┐   ┌──────────▼───────────────────┐
│ BotManager (QObject)             │   │ ConfigManager                │
│  lifecycle, health, restart      │   │  atomic save, .bak recovery  │
│  event queue + log queue         │   │  command overrides sidecars  │
│  control/response pipes          │   └──────────────────────────────┘
└───────────────┬──────────────────┘
                │ multiprocessing spawn, one process per bot
┌───────────────▼─────────────────────────────────────────────────────┐
│ Worker process                                                      │
│  process_worker.worker_main                                         │
│   ├─ logging handler → log queue                                    │
│   ├─ asyncio task: bot.run()                                        │
│   └─ asyncio control loop: bot.handle_control() → response pipe     │
│        └─ user module: BaseBot, or discord.py/disnake adapter       │
└─────────────────────────────────────────────────────────────────────┘
```

The **Dependencies** dialog in `SettingsPage` is the only place that starts pip.
`DependencyInstaller` validates the requirements file and the running virtual
environment, builds an argument list without a shell, and owns a `QProcess` whose
merged output is decoded incrementally and masked. Cancellation and application
shutdown both stop the child process.

The GUI process never imports a user bot module. The worker loads the entry file,
and `IntrospectionService` asks a short-lived subprocess for the class metadata so
that an expensive import cannot block the interface. The worker and the
introspection subprocess both put the entry file's folder first on `sys.path` and
use it as the working directory. A bot-local package whose name BotDeck already
imported, such as `core`, is appended to that package's search path so its modules
remain reachable. Worker lifecycle events and log records travel over queues;
control requests and responses use two one-way pipes so a slow bot cannot block
the GUI.

Each worker sends a `ready` event followed by `running`. When the bot coroutine
finishes unexpectedly, the worker reports `crashed` and the manager may schedule a
restart. Import errors, syntax errors, missing tokens and authentication failures
are fatal and are not retried. A stop request waits for a graceful shutdown, then
terminates and finally kills the process if the configured timeout expires.

## Configuration reference

`config.json` is created from `config.example.json`. BotDeck validates values on
load, repairs out-of-range numbers, preserves unknown fields, and quarantines an
unreadable file as `config.json.corrupt-YYYYmmdd-HHMMSS-ffffff` before trying
`config.json.bak`. Writes are atomic: a temporary file in the same directory is
written, flushed, and moved into place with `os.replace`.

Top-level shape:

```json
{
  "version": 1,
  "app": { "...": "..." },
  "bots": []
}
```

Application settings:

| Key | Default | Meaning |
| --- | --- | --- |
| `language` | `"ru"` | `ru` or `en`; unknown values fall back to English. |
| `theme` | `"system"` | `system`, `light` or `dark`. |
| `close_to_tray` | `true` | Closing the window hides it instead of quitting. |
| `autostart_gui` | `false` | Install/remove the XDG autostart entry. |
| `autostart_bots` | `true` | Start bots marked `autostart` on launch. |
| `log_level` | `"INFO"` | Standard logging level. |
| `logs_dir` | `"logs"` | Relative to the project root, or absolute. |
| `health_check_interval` | `2` | Seconds between worker health checks. |
| `stop_timeout` | `5` | Seconds to wait for graceful stop before terminate. |
| `max_restart_attempts` | `3` | Consecutive automatic restarts; `0` disables them. |
| `restart_base_delay` | `5` | First delay in seconds; later delays scale from it. |

Bot entry:

| Key | Required | Meaning |
| --- | --- | --- |
| `id` | yes | Stable identifier; generated as a UUID when added. |
| `name` | yes | Display name, non-empty. |
| `platform` | yes | `discord` or `telegram`. |
| `file` | yes | Relative POSIX path or absolute path to a `.py` entry file. |
| `token` | no | Raw token. Prefer the environment variable instead. |
| `token_env` | no | Environment variable read when `token` is empty and `token_source` is `settings`. |
| `token_source` | no | `settings` (default) or `bot`; `bot` takes the token from the imported bot code and ignores the saved value and `token_env`. |
| `pinned` | no | Pinned cards sort first. |
| `autostart` | no | Start when the GUI starts (if `autostart_bots` is on). |
| `auto_restart` | no | Allow restarts after a crash (default `true`). |
| `history_limit` | no | Reserved per-bot log history preference; default `500`. |

The restart ladder uses `base`, `2 × base`, `6 × base`, then 60 seconds, with
every value clamped to 1–60 seconds. A bot that stays healthy for more than 60
seconds resets its restart counter. The delay is editable in **Settings**.

## Command overrides

The **Commands** tab reads class metadata from the bot and stores rules in a
sidecar next to the bot file: `<bot>.overrides.json`. Missing sidecar means
"everything enabled". A corrupt or unreadable sidecar is reported instead of being
silently replaced, so hand-written rules are not destroyed.

Document shape:

```json
{
  "version": 2,
  "cogs": {
    "General": {
      "enabled": true,
      "commands": {"ping": true, "serverinfo": false}
    }
  },
  "scopes": [
    {
      "id": "a1b2c3d4e5f6",
      "cog": "Moderation",
      "command": "ban",
      "guild_id": "123456789012345678",
      "channel_id": "",
      "role_id": "",
      "user_id": "",
      "enabled": false,
      "note": "No bans in the public channel"
    }
  ],
  "handlers": {"on_message": true},
  "chat_filters": [
    {"id": "0a1b2c3d4e5f", "chat_id": "-1001234567890", "enabled": false}
  ]
}
```

A scope rule with no guild/channel/role/user identifier is global. Otherwise all
identifiers present must match. Rules are applied in order and the last matching
rule wins. A scope may provide `role_ids` (every role the caller holds); a role
rule matches when any held role equals `role_id`. Discord examples map guild,
channel, user and held roles; Telegram examples map chat and user. Chat filters
apply to Telegram handlers by chat ID and ignore other handlers.

The GUI sends `reload_overrides` to a running bot after saving, so changes apply
without a restart. Bots that do not implement the control method keep running with
their previously loaded document; the built-in and example bots implement it.

## Logging and secrets

- File log: `logs/botdeck.log`, rotating at 1 MB with three backups.
- The GUI console keeps the latest 5,000 records in memory; pausing retains up to
  2,000 records until resumed.
- Worker logs arrive through a queue, so bot output cannot write into the GUI
  process directly.
- Tokens of length 6 or more are registered as secrets and replaced with a masked
  form in log text. Worker bot configs are passed with an empty token; the real
  token is supplied separately and the bot module must not log it. Tokens resolved
  from bot code are registered the same way, and only the provider name is logged.
- BotDeck configuration reads no application-wide environment variables except
  the per-bot `token_env` you configure. The dependency installer inherits the
  process environment but forces pip's own variables (`PIP_NO_INPUT`,
  `PIP_DISABLE_PIP_VERSION_CHECK`, `PIP_PROGRESS_BAR=off`, `PIP_NO_COLOR=1`) and
  a UTF-8, unbuffered Python environment.

## Autostart

When **Start BotDeck at login** is enabled, BotDeck writes
`$XDG_CONFIG_HOME/autostart/botdeck.desktop` (default
`~/.config/autostart/botdeck.desktop`) with the absolute Python executable and
`main.py` path, quoting for spaces and escaping `%`. Disabling removes the file.
No root access is required. On Windows and macOS this option is present but has no
effect; those platforms need their own login-item mechanism.

## Known limitations

- Telegram does not expose a full chat list. BotDeck can only show chats from
  updates the bot has already received. Restarting the bot clears that in-memory
  list until new updates arrive.
- A Telegram bot cannot leave a private chat; BotDeck reports this as an error.
- Discord guild listing and member/greeting features require the corresponding
  intents and permissions. Slash command sync is rate-limited by Discord.
- Demo bots are simulations. Leaving a demo guild or chat only changes in-memory
  state and resets on restart.
- Tokens are stored as plain text in a mode-`0600` JSON file. Anyone who can read
  your home directory as your user can read them. Use dedicated, rotatable test
  tokens.
- This is a single-user local application: no authentication, no remote access,
  no multi-user roles.
- Bots run with your user privileges. Process isolation protects the GUI from
  crashes; it is not a security sandbox. Only load bot files you trust.
- The tray icon depends on the desktop environment. If no tray is available,
  close-to-tray should be disabled or the window may be hard to restore.
- GUI autostart is Linux/XDG-only.
- The dependency installer only targets the virtual environment that runs
  BotDeck. It cannot install into another environment or a system interpreter.
- pip runs with your user privileges and network access and may execute build
  backends. Requirements files are not hash-verified by BotDeck.
- The dialog starts at the project `requirements.txt`; BotDeck does not
  automatically prompt for a bot-specific file. Use **Browse** to select one.
- A bot is loaded as a standalone module, so package-relative imports such as
  `from .helper import VALUE` are not supported.
- A bot-local package that reuses a BotDeck package name is merged into the existing
  package, not imported as an independent package. Its `__init__.py` is skipped and
  BotDeck modules win name conflicts; see **A bot-local package named core**.
- The automatic adapter covers basic discord.py/disnake clients only. Bots that need
  constructor arguments or a custom startup sequence must wrap themselves in
  `BaseBot`. A bot-code token provider works with the adapter only if it is exposed
  by the imported entry module (or its `config`); loaders that run exclusively
  inside `main()` are not called.
- The worker's working directory is the bot folder. Relative paths in bot code do
  not resolve against the BotDeck checkout; use absolute paths for shared files.
- Log history is bounded in memory; use the log file for long-term retention.

## Manual QA checklist

1. Fresh checkout: create the virtual environment, install requirements, copy
   `config.example.json` to `config.json`, run `python main.py`.
2. Confirm the window opens with two demo cards, Russian text by default, and the
   Bots tab selected.
3. Start **Demo Discord**: status becomes running, the card shows details, and log
   lines appear in the Logs tab within a few seconds.
4. Stop it: status becomes stopped, no orphan process remains (`pgrep -af
   process_worker` is empty for that bot).
5. Start **Demo Telegram**, open the Telegram tab, press refresh, and confirm the
   three demo chats appear. Selecting a public/group row enables **Leave**.
6. Leave a demo group: the row disappears, the action is logged, and no error dialog
   appears. Restart the bot and confirm the demo chat list resets.
7. Open the Discord tab with **Demo Discord** running: three fake guilds appear;
   leave one and confirm it disappears from the table.
8. Add a bot with an empty name and confirm validation blocks saving. Add a bot
   with a missing file and confirm the file error is shown.
9. Add `examples/discord_example.py` with a real token, start it, and check
   `!ping`, `!serverinfo`, slash `/ping`, and the guild list. Verify leaving a
   test guild requires confirmation.
10. Add `examples/telegram_example.py` with a real token. Send `/start` in a test
    group, refresh the Telegram tab, and confirm the observed chat appears.
11. Try leaving a private chat in Telegram and confirm the explanatory error.
12. Open **Commands**, select a running bot, toggle a cog or command, add a scoped
    rule, save, and confirm the bot logs an override reload. Run the disabled
    command and confirm it is refused.
13. Corrupt a `.overrides.json` file by hand and reopen the Commands tab. Confirm
    the error is reported and saving is blocked instead of overwriting the file.
14. Restart a bot from the card and from the toolbar; confirm the log shows a clean
    stop and start, and the card has no stale status.
15. Enable **Auto-restart** on a demo bot, kill its worker PID from a terminal, and
    confirm the GUI reports a crash and restarts it after the configured delay.
16. Disable auto-restart and repeat: the bot stays stopped after the crash.
17. Pin a bot and confirm it sorts first. Delete a pinned bot and confirm the extra
    confirmation appears.
18. In **Settings**, switch to English and dark theme. Confirm all tabs, dialogs,
    tooltips, status labels and the tray menu update immediately without a restart.
19. Change the log level, restart delays, health interval and logs directory. Save,
    reopen Settings, and confirm values persist. Restart BotDeck and confirm they
    still persist.
20. Enable **Start BotDeck at login**, check that
    `~/.config/autostart/botdeck.desktop` exists with a correct `Exec=` and
    `Path=`, then disable it and confirm the file is removed.
21. Close the window with close-to-tray enabled: the window hides and the tray icon
    remains. Use the tray menu to show the window, start all, stop all, and quit.
22. Quit with bots running: confirm all workers stop within the configured timeout
    and no Python worker process remains.
23. Pause the log console, confirm new lines are buffered, resume, and confirm the
    buffered lines appear once. Clear the console and confirm only the file log is
    retained.
24. Copy a bot entry file and a sibling helper module to a folder outside BotDeck,
    for example `~/botdeck-qa/main.py` with `helper.py` and `data.txt`. Add `main.py`
    with **Browse**, confirm **Commands** loads its metadata, start it, and verify
    that `import helper` and `Path("data.txt")` both work. Stop it and confirm the
    GUI remains responsive.
25. Create a bot folder with its own `core/voice.py` and an entry file that imports
    both `core.voice` and `core.base_bot`. Add it, confirm **Commands** loads without
    an import error, start it, and confirm it uses the local module while still
    subclassing BotDeck's `BaseBot`.
26. Add a plain disnake or discord.py bot that defines a client subclass and no
    `BaseBot`. Confirm **Commands** lists its cogs/commands, start it with a test
    token, check the guild list, leave a test guild, and stop it cleanly.
27. Edit the plain disnake/discord.py bot from the previous step, enable **The bot
    loads its own token**, and declare `BOTDECK_TOKEN_PROVIDER = config.load_token`
    or a no-argument `get_token()`. Remove the token from its settings, start it,
    and confirm it logs in. Temporarily break the provider and confirm BotDeck
    logs a masked warning instead of a raw traceback or token value.
28. Run `python -m pytest -q` and `python -m compileall -q core ui bots examples
    main.py`; both must finish without failures.

### Dependency installation checks

1. Open **Settings** and confirm the **Dependencies** group and button are
   translated in both Russian and English.
2. Open the dialog and confirm the default path points at the project
   `requirements.txt`, the interpreter field shows `.venv/bin/python`, and the
   command preview matches the environment.
3. Install a small, already-present package such as `packaging` from a temporary
   requirements file. Confirm streamed output, the progress indicator, and a
   success status with no error dialog.
4. Point the path at a missing file and confirm the translated error appears
   before any process starts.
5. Start an installation and press **Cancel**. Confirm the status becomes
   cancelled, pip stops within the grace period, and no orphan pip process remains.
6. Close the dialog during an installation and confirm the confirmation prompt
   stops the child process.
7. After installing, restart a bot and confirm it starts with the updated
   environment. Restart BotDeck after upgrading PySide6 or another imported
   package.

## Live-testing data

No production credentials are included in this repository, and none should be
committed. To repeat the live checks you need:

- **Discord:** an application/bot token, a private test guild, the bot invited with
  `bot` and `applications.commands`, Message Content and Server Members intents
  enabled, and a member you are allowed to kick/ban in that test guild.
- **Telegram:** a BotFather token, a private test group where the bot is an
  administrator with *Ban Users*, and a second test account to be banned or removed.
- **Local data:** a disposable user account or VM is recommended. BotDeck stores
  the token in `config.json`; revoke/rotate it after testing.

Set tokens either in the Add/Edit dialog or in the environment before launching:

```bash
export DISCORD_BOT_TOKEN='...'
export TELEGRAM_BOT_TOKEN='...'
python main.py
```

The corresponding `token_env` values are `DISCORD_BOT_TOKEN` and
`TELEGRAM_BOT_TOKEN`. Leave the bot token field empty to use them, or enable
**The bot loads its own token** and let the bot code read a file or keyring entry.
That mode ignores both the saved token and `token_env`, so no credential needs to
be duplicated in `config.json`.

## License

MIT. See [LICENSE](LICENSE).