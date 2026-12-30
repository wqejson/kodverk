"""Notion through its official MCP server. Each client signs in by itself and keeps its own login."""

import json

URL = "https://mcp.notion.com/mcp"
TOOLS = "mcp__notion__"
READ = ("notion-search", "notion-fetch", "notion-get-comments", "notion-query-data-sources", "notion-list-page-backlinks",
        "notion-get-async-task", "notion-download-attachment", "notion-get-file-download-urls")
# Each of these takes the person's yes, every time.
WRITE = {"notion-create-pages": "Create pages", "notion-update-page": "Change a page", "notion-move-pages": "Move pages",
         "notion-create-comment": "Write a comment", "notion-create-database": "Create a database",
         "notion-update-data-source": "Change a database", "notion-create-view": "Create a database view",
         "notion-update-view": "Change a database view"}


def codex(use):
    """Options for one run of Codex. Nothing is saved in its settings, so Codex elsewhere stays as it is."""
    server = {"url": URL, "enabled": bool(use)}
    if use:
        server["enabled_tools"] = [*READ, *(WRITE if use == "write" else ())]
        server["default_tools_approval_mode"] = "prompt"
    options = [f"mcp_servers.notion.{key}={json.dumps(value)}" for key, value in server.items()]
    options += [f'mcp_servers.notion.tools.{name}.approval_mode="approve"' for name in (READ if use else ())]
    return [part for option in options for part in ("-c", option)]


def claude(use):
    """Options for one run of Claude Code, then what it may use without asking and what it may not use at all."""
    if not use:
        return [], [], ["mcp__notion", "mcp__claude_ai_Notion"]
    # The person's connector on claude.ai can open other workspaces, so only this connection counts.
    config = {"mcpServers": {"notion": {"type": "http", "url": URL}}}
    return ["--mcp-config", json.dumps(config)], [TOOLS + name for name in READ], ["mcp__claude_ai_Notion"]


def action(tool):
    """What a tool call would do, in the person's words."""
    name = tool.removeprefix(TOOLS)
    return WRITE.get(name, name.removeprefix("notion-").replace("-", " ").capitalize())


def details(given):
    """The content of a call, readable and complete enough to decide about."""
    lines = []

    def walk(value, depth):
        pad = "  " * depth
        for key, item in (value.items() if isinstance(value, dict) else enumerate(value, 1)):
            if isinstance(item, (dict, list)):
                lines.append(f"{pad}{key}:")
                walk(item, depth + 1)
            else:
                text = item if isinstance(item, str) else json.dumps(item)
                lines.append(f"{pad}{key}: " + text.replace("\n", "\n" + pad + "  "))
    walk(given or {}, 0)
    return "\n".join(lines)


def step(tool):
    """One finished or running call, for the log."""
    name = tool.removeprefix(TOOLS)
    if name in WRITE:
        return f"Notion: {WRITE[name]}"
    return "Searched Notion" if name == "notion-search" else "Read in Notion" if name in READ else f"Notion: {action(name)}"


# Connecting. This runs the clients' own sign-in to Notion, so Kodverk never handles a login.

def option():
    return ["-c", f"mcp_servers.notion.url={json.dumps(URL)}"]


def commands(client):
    """What to run in Kodverk's own folder: before signing in, to sign in, to check, and to sign out."""
    if client == "codex":
        return {"before": [], "in": ["mcp", "login", *option(), "notion"], "check": ["mcp", "list", *option(), "--json"],
                "out": [["mcp", "logout", *option(), "notion"]]}
    # Claude Code only signs in to a server it knows. "local" keeps that to Kodverk's folder.
    return {"before": ["mcp", "add", "--transport", "http", "--scope", "local", "notion", URL], "in": ["mcp", "login", "notion"],
            "check": ["mcp", "get", "notion"], "out": [["mcp", "logout", "notion"], ["mcp", "remove", "--scope", "local", "notion"]]}


def connected(client, code, text):
    """True or False, or None when the client could not tell."""
    if client == "codex":
        try:
            found = next(server for server in json.loads(text) if server["name"] == "notion")
        except (ValueError, KeyError, StopIteration, TypeError):
            return None
        return found.get("auth_status") == "o_auth"
    if code:
        return False  # It does not know the server, so nobody connected it.
    return True if URL in text and "Connected" in text else False if "Needs authentication" in text else None
