# agent-kit

40 developer tools in one terminal menu, with a mascot who reacts to everything you do.
One Python file. Nothing else to install.

![demo](docs/demo.gif)

## Install

You need Linux and Python 3.12 or newer.

```sh
mkdir -p ~/.local/bin
curl -fsSL https://raw.githubusercontent.com/AgentCamp69/agent-kit/main/kit.py -o ~/.local/bin/kit
chmod +x ~/.local/bin/kit
kit
```

If your shell says `kit` isn't found, add `~/.local/bin` to your PATH.
To update, run the `curl` line again. To uninstall, delete `~/.local/bin/kit`.

Some tools use common system programs: `ping`, `dig`, `curl`, `ip`, `ss`, `git`, `journalctl`. `scan` needs `nmap`.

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
| **Minecraft** | `mc` (Java server status) |
| **Fun** | `pet` |

Only use `scan` and `ports` on machines you own or have permission to test.
`serve` lets anyone on your network with the secret link read the folder you pick, until you stop it.

## The mascot

Run `kit pet` for the playground: 23 tricks, plus hats that unlock as you use tools.

Press `x` for **coding mode**, a small Python scratchpad:

- `ctrl+r` runs your code for real, with your normal user permissions
- `ctrl+d` lets him write and run a program himself
- `esc` stops or goes back

## Add your own tools

Put a `.py` file in `~/.config/kit/`. It shows up in the menu next time you open it.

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
rdap.org (`domain`), crt.sh and certspotter.com (`subs`), and Cloudflare (`ip`, `speed`).
XP, your hat, and the scratchpad are kept in `~/.local/share/kit/`. Other input isn't saved unless you press `s`.

## Tests

```sh
python3 test_kit.py
```

---

A fan project. The mascot is inspired by the one in Claude Code; this isn't affiliated with or endorsed by Anthropic.
