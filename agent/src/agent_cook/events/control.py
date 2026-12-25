import asyncio
from time import monotonic



class RunControl:
    """One root run. Never insert a user message into a pending tool exchange."""

    def __init__(self):
        from agent_cook.state.session import Session

        self.history = Session()
        self.instructions = ""
        self.restricted = False
        self.protected_files: set[str] = set()
        self.local = None
        self.memory = None
        self.publication = None
        self.connectors = None
        self.workflow_file: bool | None = None
        self.budget: int | None = None
        self.pending: list[str] = []
        self.ready = asyncio.Event()
        self.ready.set()
        self.paused = False
        self.closed = False

    async def boundary(self, events):
        if not self.ready.is_set():
            self.paused = True
            events.emit("run.paused")
            await self.ready.wait()
            self.paused = False


class TextBuffer:
    def __init__(self, events, turn):
        self.events, self.turn = events, turn
        self.parts = []
        self.last = 0

    def write(self, value):
        self.parts.append(value)
        if monotonic() - self.last >= 0.08:
            self.flush()

    def flush(self):
        if self.parts:
            self.events.emit("message.delta", turn=self.turn, text="".join(self.parts))
            self.parts.clear()
            self.last = monotonic()
