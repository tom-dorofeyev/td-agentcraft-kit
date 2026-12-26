import asyncio
import json
import re
import subprocess


MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@#+-]*")
TIMEOUT_SECONDS = 25

PICKERS = {
    "codex": "Open the Codex model selector (CLI: /model).",
    "copilot": "In the signed-in Copilot CLI, open /model.",
    "copilot-ide": "Open the model picker in your signed-in Copilot IDE.",
    "opencode": "In OpenCode, connect your provider and open /models.",
}

COPILOT_LIST_MODELS = """
const { CopilotClient } = await import("@microsoft/copilot-sdk")
    .catch(() => import("@github/copilot-sdk"));
const client = new CopilotClient({ mode: "coding-agent" });
let models;
try {
    await client.start();
    if (!(await client.getAuthStatus()).isAuthenticated) process.exitCode = 1;
    else models = await client.listModels();
} finally {
    await client.stop();
}
if (models) console.log(JSON.stringify(models));
"""


class CatalogUnavailable(Exception):
    pass


class CodexCatalog:
    def __init__(self, process):
        self.process = process
        self.request_id = 0

    async def send(self, message):
        self.process.stdin.write((json.dumps(message) + "\n").encode())
        await self.process.stdin.drain()

    async def request(self, method, params):
        self.request_id += 1
        await self.send({"id": self.request_id, "method": method, "params": params})
        while line := await self.process.stdout.readline():
            response = json.loads(line)
            if response.get("id") == self.request_id:
                if "error" in response:
                    raise CatalogUnavailable
                return response["result"]
        raise CatalogUnavailable

    async def models(self):
        await self.request("initialize", {
            "clientInfo": {"name": "agentcraft_configure_models", "version": "1"}
        })
        await self.send({"method": "initialized"})
        account = await self.request("account/read", {"refreshToken": False})
        if account["requiresOpenaiAuth"] and not account.get("account"):
            raise CatalogUnavailable
        return await self.visible_models()

    async def visible_models(self):
        models = []
        cursors = set()
        params = {"includeHidden": False}
        while True:
            page = await self.request("model/list", params)
            models.extend(row["model"] for row in page["data"] if not row.get("hidden"))
            cursor = page.get("nextCursor")
            if not cursor:
                return models
            if cursor in cursors:
                raise CatalogUnavailable
            cursors.add(cursor)
            params["cursor"] = cursor


async def codex_models():
    process = await asyncio.create_subprocess_exec(
        "codex", "app-server",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, limit=2**20,
    )
    try:
        return await asyncio.wait_for(CodexCatalog(process).models(), TIMEOUT_SECONDS)
    finally:
        if process.returncode is None:
            process.kill()
        await process.communicate()


def command_output(*args):
    return subprocess.run(
        args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=TIMEOUT_SECONDS, check=True, text=True, encoding="utf-8",
    ).stdout


def copilot_models():
    output = command_output("node", "--input-type=module", "-e", COPILOT_LIST_MODELS)
    rows = json.loads(output.splitlines()[-1])
    return [row["id"] for row in rows if row.get("policy", {}).get("state") != "disabled"]


def opencode_models():
    output = command_output("opencode", "models", "--refresh")
    uncolored = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", output)
    return [line.strip() for line in uncolored.splitlines() if "/" in line]


def discover_models(harness):
    readers = {
        "codex": lambda: asyncio.run(codex_models()),
        "copilot": copilot_models,
        "opencode": opencode_models,
    }
    if harness not in readers:
        return []
    try:
        return sorted({model for model in readers[harness]() if MODEL_ID.fullmatch(model)})
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError,
            subprocess.SubprocessError, CatalogUnavailable):
        return []
