"""Adapt OpenAI's two async streams to the existing turn decoders."""
from types import SimpleNamespace as Record


async def chat_response(stream, emit):
    text, refusal, annotations, details = [], [], [], []
    calls = {}
    usage = finish = None
    async with stream:
        async for chunk in stream:
            usage = getattr(chunk, "usage", None) or usage
            for choice in chunk.choices:
                if choice.index != 0:
                    continue
                finish = choice.finish_reason or finish
                delta = choice.delta
                if delta.content:
                    emit(delta.content)
                    text.append(delta.content)
                refusal.append(getattr(delta, "refusal", None) or "")
                annotations.extend(getattr(delta, "annotations", None) or ())
                details.extend(getattr(delta, "reasoning_details", None) or ())
                for part in delta.tool_calls or ():
                    call = calls.setdefault(part.index, Record(
                        id="", type="function", function=Record(name="", arguments=""),
                    ))
                    if part.type and part.type != "function":
                        raise ValueError("Unsupported streamed tool type.")
                    call.id += part.id or ""
                    if part.function:
                        call.function.name += part.function.name or ""
                        call.function.arguments += part.function.arguments or ""
    if not finish:
        raise ValueError("Incomplete model stream.")
    message = Record(
        content="".join(text), refusal="".join(refusal) or None, annotations=annotations,
        reasoning_details=details or None, tool_calls=[calls[i] for i in sorted(calls)],
    )
    return Record(choices=[Record(message=message, finish_reason=finish)], usage=usage)


async def responses_response(stream, emit):
    async with stream:
        async for event in stream:
            if event.type == "response.output_text.delta":
                emit(event.delta)
            elif event.type in ("response.completed", "response.incomplete", "response.failed"):
                return event.response
    raise ValueError("Incomplete model stream.")
