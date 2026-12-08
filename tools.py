from __future__ import annotations

import inspect
import json
import types
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, Union, get_args, get_origin, get_type_hints

ToolResult = Union[str, list[dict[str, Any]]]
ToolHandler = Callable[[dict[str, Any]], Awaitable[ToolResult]]


@dataclass
class Tool:
    """An OpenAI function definition bundled with its implementation."""

    definition: dict[str, Any]
    handler: ToolHandler

    @property
    def name(self) -> str:
        return self.definition["name"]

    async def run(self, arguments: dict[str, Any]) -> ToolResult:
        print(f"[TOOL={self.name}] {json.dumps(arguments)}")
        result = await self.handler(arguments)

        if isinstance(result, str):
            preview = "\n".join(result.splitlines()[:5])
            print(f"[TOOL={self.name}] {preview}")
        else:
            for block in result:
                if block["type"] == "input_image":
                    print(f"[TOOL={self.name}] [image returned]")
                elif block["type"] == "input_text":
                    preview = "\n".join(block["text"].splitlines()[:5])
                    print(f"[TOOL={self.name}] {preview}")

        return result


def image(data_url: str) -> list[dict[str, Any]]:
    return [{"type": "input_image", "image_url": data_url}]


def tool(
    fn: Callable[..., Any] | str | None = None,
    *,
    name: str | None = None,
    description: str | None = None,
) -> Any:
    if isinstance(fn, str):
        description, fn = fn, None

    def wrap(func: Callable[..., Any]) -> Tool:
        return _build_tool(func, name=name, description=description)

    return wrap(fn) if fn is not None else wrap


_SCALARS: dict[Any, str] = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
}


def _build_tool(
    func: Callable[..., Any],
    *,
    name: str | None,
    description: str | None,
) -> Tool:
    tool_name = name or func.__name__
    hints = get_type_hints(func)
    signature = inspect.signature(func)
    properties: dict[str, Any] = {}
    defaults: dict[str, Any] = {}

    for param_name, param in signature.parameters.items():
        if param_name not in hints:
            raise TypeError(
                f"@tool {tool_name!r}: parameter {param_name!r} needs a type hint."
            )
        schema = _schema_for(hints[param_name], f"{tool_name}({param_name})")
        if param.default is not inspect.Parameter.empty:
            # Strict mode requires every property to be listed as required, so an
            # optional argument is expressed as "may be null" and filled in below.
            defaults[param_name] = param.default
            if not _is_nullable(schema):
                schema = {"anyOf": [schema, {"type": "null"}]}
        properties[param_name] = schema

    definition = {
        "type": "function",
        "name": tool_name,
        **({"description": description} if description else {}),
        "parameters": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
        "strict": True,
    }

    async def handler(arguments: dict[str, Any]) -> ToolResult:
        kwargs = {
            key: defaults[key] if value is None and key in defaults else value
            for key, value in arguments.items()
        }
        result = func(**kwargs)
        if inspect.isawaitable(result):
            result = await result
        return _to_tool_result(result)

    return Tool(definition=definition, handler=handler)


def _schema_for(annotation: Any, where: str) -> dict[str, Any]:
    if annotation in _SCALARS:
        return {"type": _SCALARS[annotation]}

    origin = get_origin(annotation)
    args = get_args(annotation)

    if origin in (Union, types.UnionType):
        members = [_schema_for(arg, where) for arg in args if arg is not type(None)]
        if len(members) == 1 and len(args) == 2:
            return {"anyOf": [members[0], {"type": "null"}]}
        return {"anyOf": members + ([{"type": "null"}] if type(None) in args else [])}
    if origin is Literal:
        values = list(args)
        kind = _SCALARS.get(type(values[0]), "string")
        return {"type": kind, "enum": values}
    if origin in (list, set, tuple) or annotation is list:
        item = args[0] if args else str
        return {"type": "array", "items": _schema_for(item, where)}

    raise TypeError(
        f"@tool {where}: unsupported type {annotation!r}. Use str, int, float, bool, "
        "list[...], Literal[...], or `X | None`. For anything fancier, build the "
        "Tool by hand."
    )


def _is_nullable(schema: dict[str, Any]) -> bool:
    return any(option == {"type": "null"} for option in schema.get("anyOf", []))


def _to_tool_result(value: Any) -> ToolResult:
    if isinstance(value, str):
        return value
    if (
        isinstance(value, list)
        and any(_is_block(item) for item in value)
        and all(_is_block(item) or isinstance(item, str) for item in value)
    ):
        return [
            item if _is_block(item) else {"type": "input_text", "text": item}
            for item in value
        ]
    return json.dumps(value, default=_json_default, ensure_ascii=False)


def _is_block(item: Any) -> bool:
    return isinstance(item, dict) and item.get("type") in {"input_text", "input_image"}


def _json_default(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if hasattr(value, "__dataclass_fields__"):
        return {key: getattr(value, key) for key in value.__dataclass_fields__}
    return str(value)
