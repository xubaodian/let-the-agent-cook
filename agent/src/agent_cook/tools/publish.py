"""The model can prepare a delivery, never grant public access."""
from agent_cook.publishing.bundle import Bundle
from agent_cook.publishing.prepare import prepare
from agent_cook.tools.spec import ToolDefinition, ToolError, ToolResult

PATH = {"type": "string", "minLength": 1, "maxLength": 1024}
DEFINITION = ToolDefinition(
    "publish_artifact",
    "Prepare a local static publication draft. No uploads. Submit the returned .publish.zip via submit_results "
    "for host review. Choose an HTML or PPTX entry, explicit workspace asset paths below the HTML directory, "
    "and optionally a screenshot. Include the original PPTX only on explicit request.",
    {"type": "object", "properties": {
        "entry": PATH, "kind": {"enum": ["website", "game", "slides"]},
        "slug": {"type": "string", "pattern": "^[a-z0-9]+(-[a-z0-9]+)*$", "maxLength": 40},
        "title": {"type": "string", "minLength": 1, "maxLength": 100},
        "summary": {"type": "string", "minLength": 1, "maxLength": 300},
        "assets": {"type": "array", "items": PATH, "maxItems": 255, "uniqueItems": True},
        "cover": PATH, "include_original": {"type": "boolean"},
    }, "required": ["entry", "kind", "slug", "title", "summary"], "additionalProperties": False},
)


async def draft(arguments, context):
    sandbox = await context.get_sandbox()
    try:
        bundle = await prepare(sandbox, **arguments)
        archive = bundle.encode()
        Bundle.decode(archive)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    path = bundle.slug + ".publish.zip"
    await sandbox.put_file(path, archive, overwrite=True)
    return ToolResult(f"Local draft only. Submit {path} with submit_results. The owner must confirm publishing.")


def register_publish_tool(registry):
    registry.register(DEFINITION, draft)
    return DEFINITION.name
