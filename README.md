# Chess Trainer

Interactive chess training app — play through your analyzed games with Stockfish evaluation, tactical detection, and AI coaching feedback.

![Trainer view showing AI coach and a key mistake](screenshots/trainer-mistake.png)

## Features

**Game Browser**
- Grouped by month, week, or day with collapsible sections
- Stats per period: game count, W/L/D, avg accuracy, blunder count
- Filter by wins, losses, draws
- Download games directly from Chess.com
- Auto-analyze after download

**Trainer View**
- Interactive chess board — click pieces to move, try alternate lines
- Move list with color-coded quality dots (blunder, mistake, inaccuracy, miss, great, brilliant)
- Hover tooltips showing engine best move + eval + PV line
- ⚡ Next Blunder button jumps to your mistakes
- Keyboard navigation (← → arrow keys)
- Three color themes (dark, green, blue)

**Stockfish Analysis**
- MultiPV analysis (top 3 engine lines per position)
- Move quality classification: blunder, mistake, inaccuracy, miss, excellent, good, best
- Win-probability-based accuracy (Chess.com-style)
- Brilliant move detection (sacrifice heuristic)
- Great move detection (only-move-in-position)
- Deep re-analysis of critical mistakes at higher depth

**Tactical Detection**
- Missed captures, checks, hanging pieces
- Fork, pin, and skewer detection
- Positional analysis (material, mobility, king safety, center control, development, pawn structure)

**AI Coach**
- Per-game coaching summary via LLM
- Identifies recurring patterns across your mistakes
- Phase-based accuracy breakdown (opening / middlegame / endgame)
- Opening name resolution (ECO code → human name)
- "Miss" classification (walked past a winning tactic)
- Key moment highlighting (biggest evaluation swing)
- Summaries cached to disk for instant reload

## Setup

```bash
# Clone
git clone https://github.com/strand1/chess-trainer.git
cd chess-trainer

# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install flask python-chess requests

# Install Stockfish
brew install stockfish  # macOS
# or: apt install stockfish  # Linux

# Run
python app.py
```

Open http://127.0.0.1:8765

## Download Your Games

1. Click **↓ Download** in the game browser
2. Enter your Chess.com username
3. Select a preset (This Month, Last 7 Days, Today, Last N)
4. Click **Start Download**

Games download to `data/chesscom/` and analysis runs automatically in the background.

## AI Coach Configuration

The AI coach sends your bad moves (with engine analysis) to an LLM for pattern-based coaching. Configure it via environment variables:

**Local LM Studio (default)**
```bash
export AI_PROVIDER=local
export LM_STUDIO_URL=http://192.168.100.50:12800/v1
export LM_STUDIO_MODEL=qwen3.6-35b-a3b-mtp
```

**OpenRouter**
```bash
export AI_PROVIDER=openrouter
export OPENROUTER_API_KEY=sk-or-v1-...
export OPENROUTER_MODEL=google/gemma-4-31b-it:free
```

Or edit `config.py` directly. The endpoint uses the OpenAI-compatible `/chat/completions` API.

If no LLM is available, the AI Coach button will time out gracefully — the rest of the trainer works without it.

## Project Structure

```
chess-trainer/
├── app.py              # Flask server (all routes)
├── config.py           # Paths, Stockfish binary, LLM settings
├── engine.py           # Stockfish wrapper, tactical/positional analysis
├── analyze_game.py     # Offline batch analysis (depth 18)
├── eco_names.py        # ECO code → opening name mapping
├── static/
│   ├── trainer.js      # Frontend (vanilla JS, no framework)
│   └── style.css       # Dark theme with CSS variables
├── templates/
│   └── index.html      # Single-page HTML template
├── data/
│   ├── index.json      # Game index (metadata + PGN paths)
│   ├── analysis/       # Per-game Stockfish analysis JSON
│   └── chesscom/       # Downloaded PGN files
└── screenshots/
    └── trainer-mistake.png
```

## Data

Games are stored as:
- PGN files in `data/chesscom/`
- Analysis JSON in `data/analysis/` (one per game)
- Index at `data/index.json`

250+ games, all analysis data excluded from git. Your game data stays local.
