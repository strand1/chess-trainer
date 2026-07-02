import os
import subprocess

# Paths
ANALYZED_DIR = "/Users/dstrand/code/chess-analyze-update/analyzed"
DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
INDEX_FILE = os.path.join(DATA_DIR, "index.json")
ANALYSIS_DIR = os.path.join(DATA_DIR, "analysis")

# Stockfish — auto-detect or fall back to env/default
def _find_stockfish():
    """Find the Stockfish binary, checking common locations."""
    candidates = [
        "/opt/homebrew/bin/stockfish",
        "/usr/local/bin/stockfish",
        "/usr/bin/stockfish",
        "/usr/games/stockfish",
        os.path.expanduser("~/.local/bin/stockfish"),
    ]
    # Check env var first
    env_path = os.environ.get("STOCKFISH_BINARY", "")
    if env_path and os.path.isfile(env_path):
        return env_path
    # Try 'which'
    try:
        result = subprocess.run(["which", "stockfish"], capture_output=True, text=True)
        if result.returncode == 0 and result.stdout.strip():
            sf_path = result.stdout.strip()
            if os.path.isfile(sf_path):
                return sf_path
    except Exception:
        pass
    # Try candidates
    for path in candidates:
        if os.path.isfile(path):
            return path
    # Fallback
    return candidates[0]

STOCKFISH_BINARY = _find_stockfish()
ANALYSIS_DEPTH = 18        # Offline analysis depth
MOVE_EVAL_DEPTH = 12       # Quick eval for user moves (online)

# Server
HOST = "127.0.0.1"
PORT = 8765
DEBUG = True

# ─── AI Coach LLM Providers ──────────────────────────────
# Set AI_PROVIDER to "local" or "openrouter"
# For OpenRouter: set OPENROUTER_API_KEY env var

AI_PROVIDER = os.environ.get("AI_PROVIDER", "local")

# Local LM Studio
LM_STUDIO_URL = os.environ.get("LM_STUDIO_URL", "http://192.168.100.50:12800/v1")
LM_STUDIO_MODEL = os.environ.get("LM_STUDIO_MODEL", "qwen3.6-35b-a3b-mtp")

# OpenRouter
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
OPENROUTER_MODEL = os.environ.get("OPENROUTER_MODEL", "google/gemma-4-31b-it:free")

# Resolve active provider
if AI_PROVIDER == "openrouter":
    LLM_API_URL = "https://openrouter.ai/api/v1"
    LLM_MODEL = OPENROUTER_MODEL
    LLM_API_KEY = OPENROUTER_API_KEY
else:
    LLM_API_URL = LM_STUDIO_URL
    LLM_MODEL = LM_STUDIO_MODEL
    LLM_API_KEY = ""
