# agent-kit

44 developer tools in one terminal menu, with a mascot who reacts to everything you do.
Works on Windows 10, Windows 11, and any Linux distro.

![demo](docs/demo.gif)

## Install

**Windows 10 and 11** (in PowerShell or Windows Terminal, no admin needed):

```powershell
irm https://raw.githubusercontent.com/AgentCamp69/agent-kit/main/install.ps1 | iex
```

It installs Python for you if you don't have it. [Windows Terminal](https://aka.ms/terminal) looks best; the old console window works but may miss some symbols.

**Linux, any distro:**

```sh
curl -fsSL https://raw.githubusercontent.com/AgentCamp69/agent-kit/main/install.sh | sh
```

Needs Python 3.9 or newer, which nearly every distro already has. If yours doesn't, the installer tells you the command.

Then run `kit`. To update, run the same line again.

To uninstall, delete `%LOCALAPPDATA%\Programs\kit` on Windows, or `~/.local/bin/kit` and `~/.local/share/agent-kit` on Linux.

Nothing else is required. A few tools do more if you have `ping` (Linux), `git`, `nmap`, or the GitHub program `gh`.

## Use it

**Menu:** run `kit`, type to search, press Enter to open. You can also type a whole command there, like `ping github.com`.
A window of at least 78×27 shows the banner and mascot.

**Straight from the shell:**

```sh
kit audit example.com         # full site checkup with a grade
kit ping 1.1.1.1              # live latency graph
kit killport 3000             # free up a port (asks first)
kit http https://httpbin.org/post POST "" '{"a": 1}'
cat data.json | kit json      # piping works
kit json @data.json           # so does @file (json, hash, http)
kit help                      # list everything
```

**On a results screen:** `r` rerun, `e` edit, `c` copy, `s` save to `~/Documents/kit`, `esc` back or stop.

## Tools

| | |
|---|---|
| **Network** | `ping` `dns` `ip` `speed` `ports` `trace` `lan` `scan` |
| **Websites** | `domain` `ssl` `headers` `redirects` `timing` `watch` `email` `subs` `audit` |
| **Dev** | `json` `jwt` `b64` `url` `hash` `uuid` `password` `time` `regex` `color` `http` `find` `serve` |
| **Your PC** | `port` `killport` `sys` `big` `repos` `dash` `junk` `health` |
| **GitHub** | `github` `ghrepos` `repo` `ghfind` |
| **Minecraft** | `mc` (Java server status) |
| **Fun** | `pet` |

Only use `scan` and `ports` on machines you own or have permission to test.
`serve` lets anyone on your network with the secret link read the folder you pick, until you stop it.

## GitHub

```sh
kit github                    # your profile, contribution graph, and streak
kit github torvalds           # anyone else's
kit myrepos                   # all your repos, private ones included
kit repo astral-sh/uv         # stars, languages, contributors, latest commits
kit ghfind terminal toolbox   # search GitHub
```

For your own account, sign in once with `gh auth login`. Looking up other people works without it.

## The mascot

Run `kit pet` for the playground: 23 tricks, plus hats that unlock as you use tools.

Press `x` for **coding mode**, a small Python scratchpad:

- `ctrl+r` runs your code for real, with your normal user permissions
- `ctrl+d` lets him write and run a program himself
- `esc` stops or goes back

## Add your own tools

Put a `.py` file in `~/.config/kit/` (`%APPDATA%\kit` on Windows). It shows up in the menu next time you open it.

```python
@tool("hello", "Mine", "say hi", ("name", "world"))
def hello(name):
    head(f"hi {name}")
    kv("length", len(name))
```

Each input is `(label, default)`. Use `None` as the default to make it required.
Plugins run with your permissions, so only add ones you trust.

## Privacy

There's no tracking. Lookups go to the site you name, and some use public services:
rdap.org (`domain`), crt.sh and certspotter.com (`subs`), Cloudflare (`ip`, `speed`), and GitHub. Your GitHub login is only sent to api.github.com.
XP, your hat, and the scratchpad are kept in `~/.local/share/kit/` (`%LOCALAPPDATA%\kit` on Windows). Other input isn't saved unless you press `s`.

## Tests

```sh
python3 -m unittest discover tests
```

---

A fan project. The mascot is inspired by the one in Claude Code; this isn't affiliated with or endorsed by Anthropic.
