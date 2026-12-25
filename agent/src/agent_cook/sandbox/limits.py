WORKSPACE_ROOT = "/workspace"
WORKER_PYTHON = "/usr/local/bin/python"
WORKER_MODULE = "agent_cook.sandbox.worker"
WORKER_VERSION = 1

MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_TRANSFER_BYTES = 32 * 1024 * 1024
MAX_RPC_BYTES = 24 * 1024 * 1024
MAX_TEXT_FILE_BYTES = 1024 * 1024
MAX_WRITE_BYTES = 256 * 1024
MAX_READ_CHARS = 12_000
MAX_COMMAND_OUTPUT = 16 * 1024
DEFAULT_COMMAND_SECONDS = 180
MAX_COMMAND_SECONDS = 300
MAX_FIND_RESULTS = 200
MAX_SCAN_ENTRIES = 8_000

# Separate site package budget. Keep generated image, text and RPC limits independent.
MIB = 1024 * 1024
MAX_SITE_ASSET = 25 * MIB
MAX_SITE_ARCHIVE = 128 * MIB
MAX_SITE_EXPANDED = 192 * MIB
MAX_SITE_FILES = 1024
CHUNK_BYTES = 8 * MIB
SCENE_EXTENSIONS = (".glb", ".gltf", ".bin", ".ktx2", ".hdr", ".exr", ".basis", ".wasm",
                    ".webp", ".jpg", ".jpeg", ".png", ".avif", ".mp4", ".webm", ".ogg", ".mp3", ".wav")


def file_limit(path: str) -> int:
    if path.lower().endswith(".publish.zip"):
        return MAX_SITE_ARCHIVE
    if path.lower().endswith(SCENE_EXTENSIONS):
        return MAX_SITE_ASSET
    return MAX_FILE_BYTES


class TransferBudget:
    """Keep ordinary files within the original aggregate quota."""

    def __init__(self):
        self.files = MAX_TRANSFER_BYTES
        self.archives = MAX_SITE_ARCHIVE

    def available(self, name: str) -> int:
        return min(file_limit(name), self.archives if name.lower().endswith(".publish.zip") else self.files)

    def accept(self, name: str, size: int) -> bool:
        if not 0 <= size <= self.available(name):
            return False
        if name.lower().endswith(".publish.zip"):
            self.archives -= size
        else:
            self.files -= size
        return True
