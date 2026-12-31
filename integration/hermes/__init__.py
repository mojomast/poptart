"""Poptart native Hermes SDK plugin."""
from hermes_sdk import Plugin, ToolCall

from . import bridge
from . import hermes_adapter as _sdk

plugin = Plugin()
_sdk.activate(plugin)


@plugin.tool(toolset="poptart")
@_sdk.describe("poptart_studio", bridge.SCHEMA)
def poptart_studio(ctx: ToolCall, params) -> str:
    return _sdk.call_handler(bridge.invoke, ctx, params)


plugin.skill("strudel-studio", "skills/strudel-studio/SKILL.md")
