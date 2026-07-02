"""Flask web server for the chess trainer.

Loads precomputed analysis data and provides an interactive board
where users can play through their games and try alternate moves.
"""

import json
import os
import re
import time
from datetime import datetime, timezone
import chess
from flask import Flask, render_template, request, jsonify
from engine import get_engine, quit as shutdown_engine, detect_threats
from config import ANALYSIS_DIR, INDEX_FILE, HOST, PORT, DEBUG, MOVE_EVAL_DEPTH

# Chess.com API
CHESS_COM_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_8) AppleWebKit/537.36",
}
ARCHIVES_URL = "https://api.chess.com/pub/player/{}/games/archives"
MONTH_URL = "https://api.chess.com/pub/player/{}/games/{}/{:02d}"

# Where downloaded PGNs go
CHESSCOM_DIR = os.path.join(os.path.dirname(__file__), "data", "chesscom")


app = Flask(__name__)


def load_index():
    """Load the game index from data/index.json."""
    if not os.path.exists(INDEX_FILE):
        return {}
    with open(INDEX_FILE, "r") as f:
        try:
            return json.load(f)
        except json.JSONDecodeError:
            return {}


def load_analysis(game_id):
    """Load precomputed analysis for a game."""
    path = os.path.join(ANALYSIS_DIR, f"{game_id}.json")
    if not os.path.exists(path):
        return None
    with open(path, "r") as f:
        return json.load(f)


def load_pgn(game_id):
    """Load the PGN game object for a given game ID."""
    import chess.pgn
    from io import StringIO

    index = load_index()
    if game_id not in index:
        return None

    pgn_path = index[game_id].get("pgn_path", "")
    if not os.path.exists(pgn_path):
        return None

    with open(pgn_path, "r", encoding="utf-8") as f:
        game = chess.pgn.read_game(f)
    return game


# ─── Chess.com Download Helpers ─────────────────────────────────────

def _safe_filename(s):
    """Make a string safe for filenames."""
    return re.sub(r'[<>:"/\\|?*]', "_", s)[:80]


def fetch_archives(username):
    """Return list of monthly archive URLs for the given player."""
    url = ARCHIVES_URL.format(username)
    import requests
    resp = requests.get(url, headers=CHESS_COM_HEADERS, timeout=30)
    resp.raise_for_status()
    return resp.json()["archives"]


def fetch_month_games(username, year, month):
    """Return raw game dicts for a specific month."""
    url = MONTH_URL.format(username, year, month)
    import requests
    resp = requests.get(url, headers=CHESS_COM_HEADERS, timeout=30)
    resp.raise_for_status()
    return resp.json().get("games", [])


def save_game_pgn(game, output_dir):
    """Save a single Chess.com game dict as a PGN file. Returns (filepath, game_id).

    If the file already exists, returns (existing_path, existing_game_id)
    instead of creating a duplicate.
    """
    pgn_raw = game.get("pgn", "")
    if not pgn_raw:
        return None, None

    # Build filename from game metadata
    white = _safe_filename(game.get("white", {}).get("username", "unknown"))
    black = _safe_filename(game.get("black", {}).get("username", "unknown"))
    utc_ts = game.get("end_time", 0)
    utc_date = datetime.fromtimestamp(utc_ts, tz=timezone.utc).strftime("%Y-%m-%d")
    time_class = game.get("time_class", "")

    fname = f"{white}_vs_{black}_{utc_date}_{time_class}.pgn"
    fpath = os.path.join(output_dir, fname)

    # If the file already exists, return it instead of creating a duplicate
    if os.path.exists(fpath):
        game_id = os.path.splitext(fname)[0]
        return fpath, game_id

    with open(fpath, "w", encoding="utf-8") as f:
        f.write(pgn_raw)

    # Build a game_id from the filename
    game_id = os.path.splitext(os.path.basename(fpath))[0]

    return fpath, game_id


def update_index_with_game(index_file, game_id, pgn_path):
    """Add or update a single game in the index."""
    if os.path.exists(index_file):
        with open(index_file, "r") as f:
            try:
                index = json.load(f)
            except json.JSONDecodeError:
                index = {}
    else:
        index = {}

    if game_id in index:
        return False  # Already in index

    try:
        import chess.pgn
        with open(pgn_path, "r", encoding="utf-8") as f:
            game = chess.pgn.read_game(f)
        if game:
            # Check if game has moves
            move_count = sum(1 for _ in game.mainline_moves())
            no_moves = move_count == 0

            tc = game.headers.get("TimeControl", "")
            time_control = ""
            if tc and tc != "?":
                raw = tc.split("/")[0]
                parts = raw.split("+")
                try:
                    secs = int(parts[0])
                    mins = secs // 60
                    inc = int(parts[1]) if len(parts) > 1 and parts[1].lstrip("-").isdigit() else 0
                    time_control = f"{mins}+{inc}" if inc else f"{mins}+0"
                except (ValueError, IndexError):
                    time_control = tc

            index[game_id] = {
                "pgn_path": pgn_path,
                "date": game.headers.get("Date", ""),
                "white": game.headers.get("White", ""),
                "black": game.headers.get("Black", ""),
                "result": game.headers.get("Result", "*"),
                "time_class": "",
                "time_control": time_control,
                "eco": game.headers.get("ECO", ""),
                "has_analysis": False,
                "no_moves": no_moves,
            }
    except Exception:
        index[game_id] = {
            "pgn_path": pgn_path,
            "has_analysis": False,
        }

    with open(index_file, "w") as f:
        json.dump(index, f, indent=2)

    return True


def _games_in_archive_range(archives, start_ts, end_ts):
    """Filter archive URLs that fall within [start_ts, end_ts]."""
    import requests

    result = []
    for archive_url in archives:
        parts = archive_url.rstrip("/").split("/")
        year = int(parts[-2])
        month = int(parts[-1])
        # Approximate: use first day of month
        archive_start = datetime(year, month, 1, tzinfo=timezone.utc).timestamp()
        # Last day of month
        if month == 12:
            archive_end = datetime(year + 1, 1, 1, tzinfo=timezone.utc).timestamp()
        else:
            archive_end = datetime(year, month + 1, 1, tzinfo=timezone.utc).timestamp()
        if archive_end > start_ts and archive_start < end_ts:
            result.append(archive_url)
    return result


def download_games_by_date_range(username, start_ts, end_ts):
    """Download all games from a player within a date range.

    Returns dict with:
      - games: list of newly downloaded game metadata
      - total_fetched: total games fetched from API
      - months_checked: number of months we had to check
    """
    import requests

    os.makedirs(CHESSCOM_DIR, exist_ok=True)

    archives = fetch_archives(username)
    if not archives:
        return {"games": [], "total_fetched": 0, "months_checked": 0, "error": "No archives found for this user"}

    # Filter archives to relevant months
    relevant_archives = _games_in_archive_range(archives, start_ts, end_ts)

    games_collected = []
    months_checked = 0
    total_fetched = 0

    for archive_url in relevant_archives:
        parts = archive_url.rstrip("/").split("/")
        year = int(parts[-2])
        month = int(parts[-1])

        try:
            raw_games = fetch_month_games(username, year, month)
        except requests.RequestException:
            continue

        months_checked += 1
        total_fetched += len(raw_games)

        for game in raw_games:
            utc_ts = game.get("end_time", 0)
            if utc_ts < start_ts or utc_ts > end_ts:
                continue

            fpath, game_id = save_game_pgn(game, CHESSCOM_DIR)
            if fpath and game_id:
                added = update_index_with_game(INDEX_FILE, game_id, fpath)
                if added:
                    utc_date = datetime.fromtimestamp(utc_ts, tz=timezone.utc).strftime("%Y-%m-%d")
                    games_collected.append({
                        "id": game_id,
                        "date": utc_date,
                        "white": _safe_filename(game.get("white", {}).get("username", "")),
                        "black": _safe_filename(game.get("black", {}).get("username", "")),
                        "result": game.get("result", "*"),
                        "time_class": game.get("time_class", ""),
                        "eco": game.get("eco", ""),
                        "has_analysis": False,
                    })

    # Sort newest first
    games_collected.sort(key=lambda g: g["date"], reverse=True)

    return {
        "games": games_collected,
        "total_fetched": total_fetched,
        "months_checked": months_checked,
    }


def download_last_n_games(username, count):
    """Download the last N NEW games from Chess.com.

    Fetches months from newest to oldest, collecting games until we have
    `count` new (non-duplicate) games. Stops early once we reach the count.

    Returns dict with:
      - games: list of newly downloaded game metadata
      - total_fetched: total games fetched from API
      - months_checked: number of months we had to check
    """
    import requests

    os.makedirs(CHESSCOM_DIR, exist_ok=True)

    archives = fetch_archives(username)
    if not archives:
        return {"games": [], "total_fetched": 0, "months_checked": 0, "error": "No archives found for this user"}

    # Load existing index to check for duplicates efficiently
    index = load_index()

    # Sort archives newest first
    archive_month = []
    for url in archives:
        parts = url.rstrip("/").split("/")
        year, month = int(parts[-2]), int(parts[-1])
        archive_month.append((year, month, url))
    archive_month.sort(reverse=True)

    games_collected = []
    months_checked = 0
    total_fetched = 0

    for year, month, archive_url in archive_month:
        if len(games_collected) >= count:
            break

        try:
            raw_games = fetch_month_games(username, year, month)
        except requests.RequestException:
            continue

        months_checked += 1
        total_fetched += len(raw_games)

        # Sort games within the month by end_time descending (newest first)
        raw_games.sort(key=lambda g: g.get("end_time", 0), reverse=True)

        for game in raw_games:
            if len(games_collected) >= count:
                break

            fpath, game_id = save_game_pgn(game, CHESSCOM_DIR)
            if fpath and game_id and game_id not in index:
                added = update_index_with_game(INDEX_FILE, game_id, fpath)
                if added:
                    utc_ts = game.get("end_time", 0)
                    utc_date = datetime.fromtimestamp(utc_ts, tz=timezone.utc).strftime("%Y-%m-%d")
                    games_collected.append({
                        "id": game_id,
                        "date": utc_date,
                        "white": _safe_filename(game.get("white", {}).get("username", "")),
                        "black": _safe_filename(game.get("black", {}).get("username", "")),
                        "result": game.get("result", "*"),
                        "time_class": game.get("time_class", ""),
                        "eco": game.get("eco", ""),
                        "has_analysis": False,
                    })
                    index[game_id] = True  # Mark as seen

    games_collected.sort(key=lambda g: g["date"], reverse=True)

    return {
        "games": games_collected,
        "total_fetched": total_fetched,
        "months_checked": months_checked,
    }


from datetime import datetime

def month_name(m):
    if not (1 <= m <= 12):
        return str(m)
    return ["January", "February", "March", "April", "May", "June",
            "July", "August", "September", "October", "November", "December"][m - 1]

def iso_week_key(date_str):
    try:
        parts = date_str.split(".")
        y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
        dt = datetime(y, m, d)
        wk_start = dt - datetime.timedelta(days=dt.weekday())
        return f"{wk_start.year}-{month_name(wk_start.month)[:3]} {wk_start.day:02d}"
    except Exception:
        return "unknown"

def format_date_label(date_str):
    try:
        parts = date_str.split(".")
        y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
        m_name = month_name(m)[:3]
        return f"{m_name} {d}, {y}"
    except Exception:
        return date_str


@app.route("/")
def index():
    """Main page — shows the game browser."""
    username = os.environ.get("CHESS_TRAINER_USERNAME", "dstrand17")
    return render_template("index.html", username=username)


@app.route("/api/games")
def api_games():
    """Return games grouped by month, week, or day.

    Query params:
      group=month|week|day  (default: month)
      include_abandoned=1   (default: 0 — hide 0-move games)
    """
    index = load_index()
    username = os.environ.get("CHESS_TRAINER_USERNAME", "dstrand17")

    # Users to recognize as "us"
    our_usernames = {username, "d_flat"}

    group_mode = request.args.get("group", "month")
    include_abandoned = request.args.get("include_abandoned", "0") == "1"

    games = []
    for gid, meta in index.items():
        if not include_abandoned and meta.get("no_moves"):
            continue

        blunder_count = 0
        miss_count = 0
        mistake_count = 0
        inaccuracy_count = 0
        avg_accuracy = None
        time_class = meta.get("time_class", "")
        total_moves = meta.get("total_moves", 0)

        if meta.get("has_analysis"):
            analysis = load_analysis(gid)
            if analysis:
                moves = analysis.get("moves", [])
                if moves:
                    for m in moves:
                        q = m.get("quality", "")
                        if q == "blunder":
                            blunder_count += 1
                        elif q == "miss":
                            miss_count += 1
                        elif q == "mistake":
                            mistake_count += 1
                        elif q == "inaccuracy":
                            inaccuracy_count += 1
                    accuracies = [m["accuracy"] for m in moves if "accuracy" in m]
                    if accuracies:
                        avg_accuracy = round(sum(accuracies) / len(accuracies), 1)
                    tc = analysis.get("metadata", {}).get("time_class", "")
                    if tc:
                        time_class = tc
                    tm = analysis.get("metadata", {}).get("total_moves", 0)
                    if tm:
                        total_moves = tm

        # Determine if user won/lost
        is_user_white = meta.get("white") in our_usernames
        is_user_black = meta.get("black") in our_usernames
        result = meta.get("result", "*")
        user_won = (is_user_white and result == "1-0") or (is_user_black and result == "0-1")
        user_lost = (is_user_white and result == "0-1") or (is_user_black and result == "1-0")
        user_drew = result == "1/2-1/2"

        games.append({
            "id": gid,
            "date": meta.get("date", ""),
            "white": meta.get("white", ""),
            "black": meta.get("black", ""),
            "result": result,
            "time_control": meta.get("time_control", time_class),
            "time_class": time_class,
            "eco": meta.get("eco", ""),
            "total_moves": total_moves,
            "has_analysis": meta.get("has_analysis", False),
            "no_moves": meta.get("no_moves", False),
            "blunders": blunder_count,
            "misses": miss_count,
            "mistakes": mistake_count,
            "inaccuracies": inaccuracy_count,
            "accuracy": avg_accuracy,
            "user_won": user_won,
            "user_lost": user_lost,
            "user_drew": user_drew,
        })

    # Sort by date descending
    games.sort(key=lambda g: g["date"], reverse=True)

    # Group by date key
    groups = []
    for g in games:
        d = g["date"]
        if group_mode == "month" and d and "." in d:
            parts = d.split(".")
            key = f"{parts[0]}.{parts[1]}"
            label = f"{month_name(int(parts[1]))} {parts[0]}"
        elif group_mode == "week":
            # Simple week grouping: all games in the same ISO week
            key = iso_week_key(d) if d else "unknown"
            label = f"Week of {key}" if key != "unknown" else "Unknown"
        elif group_mode == "day":
            key = d if d else "unknown"
            label = format_date_label(d) if d else "Unknown"
        else:
            key = "all"
            label = "All Games"

        if not groups or groups[-1]["key"] != key:
            groups.append({
                "key": key,
                "label": label,
                "games": 0,
                "wins": 0,
                "losses": 0,
                "draws": 0,
                "total_blunders": 0,
                "total_misses": 0,
                "avg_accuracy": None,
                "games_list": [],
            })

        grp = groups[-1]
        grp["games"] += 1
        if g["user_won"]:
            grp["wins"] += 1
        elif g["user_lost"]:
            grp["losses"] += 1
        elif g["user_drew"]:
            grp["draws"] += 1
        grp["total_blunders"] += g["blunders"]
        grp["total_misses"] += g["misses"]
        if g["accuracy"] is not None:
            if grp["avg_accuracy"] is None:
                grp["acc_sum"] = g["accuracy"]
                grp["acc_count"] = 1
            else:
                grp["acc_sum"] += g["accuracy"]
                grp["acc_count"] += 1
        grp["games_list"].append(g)

    # Compute avg accuracy per group
    for grp in groups:
        if grp.get("acc_count", 0) > 0:
            grp["avg_accuracy"] = round(grp["acc_sum"] / grp["acc_count"], 1)
        grp.pop("acc_sum", None)
        grp.pop("acc_count", None)

    return jsonify({
        "group_mode": group_mode,
        "our_usernames": sorted(our_usernames),
        "groups": groups,
        "total_games": len(games),
    })


@app.route("/api/download-games", methods=["POST"])
def api_download_games():
    """Download games from Chess.com.

    Request body:
      {
        "username": "dstrand17",
        "preset": "this_month" | "last_7_days" | "today" | "last_n"
        "count": 20              # only used with preset="last_n"
      }

    Response:
      {
        "status": "ok",
        "message": "Downloaded N new games from Chess.com",
        "downloaded": N,
        "total": N,
        "new_count": N,
        "games": [...]
      }
    """
    data = request.json
    username = data.get("username", "dstrand17")
    preset = data.get("preset", "last_n")

    now = datetime.now(tz=timezone.utc)

    if preset == "today":
        start_ts = datetime(now.year, now.month, now.day, tzinfo=timezone.utc).timestamp()
        end_ts = start_ts + 86400
        result = download_games_by_date_range(username, start_ts, end_ts)
    elif preset == "last_7_days":
        start_ts = (now.replace(hour=0, minute=0, second=0, microsecond=0)).timestamp() - 7 * 86400
        end_ts = now.timestamp()
        result = download_games_by_date_range(username, start_ts, end_ts)
    elif preset == "this_month":
        start_ts = datetime(now.year, now.month, 1, tzinfo=timezone.utc).timestamp()
        end_ts = now.timestamp()
        result = download_games_by_date_range(username, start_ts, end_ts)
    elif preset == "last_n":
        try:
            count = int(data.get("count", 20))
        except (ValueError, TypeError):
            return jsonify({"status": "error", "error": "count must be an integer"}), 400
        if count < 1:
            return jsonify({"status": "error", "error": "count must be >= 1"}), 400
        if count > 500:
            return jsonify({"status": "error", "error": "count must be <= 500"}), 400
        result = download_last_n_games(username, count)
    else:
        return jsonify({"status": "error", "error": f"Unknown preset: {preset}"}), 400

    if not isinstance(result, dict):
        return jsonify({"status": "error", "error": "Unexpected response"}), 500

    if "error" in result and result["error"]:
        return jsonify({"status": "error", "error": result["error"]}), 500

    games = result.get("games", [])
    downloaded = len(games)
    total_fetched = result.get("total_fetched", 0)
    months_checked = result.get("months_checked", 0)

    # Count total games in index after download
    index = load_index()
    new_count = len(index)

    return jsonify({
        "status": "ok",
        "message": f"Downloaded {downloaded} new game(s) from Chess.com (checked {months_checked} months, {total_fetched} total)",
        "downloaded": downloaded,
        "total": total_fetched,
        "new_count": new_count,
        "months_checked": months_checked,
        "games": games,
    })


@app.route("/api/analyze-games", methods=["POST"])
def api_analyze_games():
    """Analyze PGN files in the chesscom directory with Stockfish.

    Request body:
      {
        "dir": "data/chesscom",   # optional, defaults to CHESSCOM_DIR
        "depth": 12                # optional, defaults to 12 (faster than offline depth 18)
      }

    Response:
      {
        "analyzed": 15,           # number of games analyzed
        "skipped": 3,             # already analyzed
        "errors": 0,              # number of errors
        "game_ids": [...]         # list of newly analyzed game IDs
      }
    """
    import subprocess
    import sys

    data = request.json or {}
    target_dir = data.get("dir", CHESSCOM_DIR)
    depth = data.get("depth", 12)

    # Check if there are PGN files to analyze
    if not os.path.exists(target_dir):
        return jsonify({"error": f"Directory not found: {target_dir}"}), 404

    pgn_files = [f for f in os.listdir(target_dir) if f.endswith(".pgn")]
    if not pgn_files:
        return jsonify({"analyzed": 0, "skipped": 0, "errors": 0, "game_ids": [], "message": "No PGN files found"})

    # Run analyze_game.py in batch mode
    script_dir = os.path.dirname(__file__)
    analyze_script = os.path.join(script_dir, "analyze_game.py")

    cmd = [sys.executable, analyze_script, "--dir", target_dir]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600, cwd=script_dir)

    # Parse output to count analyzed games
    output = proc.stdout + proc.stderr
    analyzed_count = output.count("Written:")
    error_count = output.count("ERROR")

    # Count newly analyzed game IDs from output
    import re
    game_ids = re.findall(r'Written: (.+?\.json)', output)

    return jsonify({
        "analyzed": analyzed_count,
        "skipped": len(pgn_files) - analyzed_count,
        "errors": error_count,
        "game_ids": game_ids,
        "total_files": len(pgn_files)
    })


@app.route("/api/analyze-game/<game_id>", methods=["POST"])
def api_analyze_game(game_id):
    """Analyze a single game with Stockfish (runs in background thread).

    Request body:
      {
        "depth": 8                # optional, defaults to 8 (fast)
      }

    Returns immediately; analysis runs asynchronously.
    The frontend should reload games list after a short wait.
    """
    import subprocess
    import sys
    import threading

    data = request.json or {}
    depth = data.get("depth", 8)

    # Find the PGN file for this game
    index = load_index()
    if game_id not in index:
        return jsonify({"success": False, "error": f"Game not found in index: {game_id}"}), 404

    pgn_path = index[game_id].get("pgn_path", "")
    if not pgn_path or not os.path.exists(pgn_path):
        return jsonify({"success": False, "error": f"PGN file not found: {pgn_path}"}), 404

    # Check if the game actually has moves
    try:
        with open(pgn_path) as f:
            raw = f.read()
        if raw.strip().endswith("0-1") or raw.strip().endswith("1-0") or raw.strip().endswith("1/2-1/2"):
            # Count moves by looking for move numbers
            import re
            move_count = len(re.findall(r'\d+\.\s*\{', raw))
            if move_count == 0:
                # Try counting SAN moves (no clock tags)
                move_count = len(re.findall(r'\d+\.\s*[KQRBNOa-h]', raw))
            if move_count == 0:
                return jsonify({"success": False, "error": "Game has no moves (abandoned)"}), 400
    except Exception:
        pass

    # Run analysis in background thread so we return immediately
    def run_analysis():
        script_dir = os.path.dirname(__file__)
        analyze_script = os.path.join(script_dir, "analyze_game.py")
        cmd = [sys.executable, analyze_script, "--file", pgn_path, "--depth", str(depth)]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600, cwd=script_dir)
            analyzed = "Written:" in (proc.stdout + proc.stderr)
            if analyzed:
                # Update index
                if os.path.exists(INDEX_FILE):
                    with open(INDEX_FILE, "r") as f:
                        idx = json.load(f)
                else:
                    idx = {}
                if game_id in idx:
                    idx[game_id]["has_analysis"] = True
                    with open(INDEX_FILE, "w") as f:
                        json.dump(idx, f, indent=2)
        except Exception as e:
            print(f"Analysis failed for {game_id}: {e}")

    thread = threading.Thread(target=run_analysis, daemon=True)
    thread.start()

    return jsonify({
        "success": True,
        "game_id": game_id,
        "status": "started",
        "message": f"Analysis started at depth {depth}"
    })


@app.route("/api/game/<game_id>")
def api_game(game_id):
    """Load a specific game with its precomputed analysis."""
    # Load PGN to get the starting FEN and move list
    game = load_pgn(game_id)
    if game is None:
        return jsonify({"error": f"Game not found: {game_id}"}), 404

    # Load precomputed analysis
    analysis = load_analysis(game_id)
    if analysis is None:
        return jsonify({
            "error": f"No analysis found for game: {game_id}",
            "hint": "Run: python analyze_game.py <pgn_file>"
        }), 404

    moves = analysis.get("moves", [])
    if len(moves) == 0:
        return jsonify({
            "error": f"Analysis for {game_id} is empty/corrupted.",
            "hint": "Re-run: python analyze_game.py <pgn_file>"
        }), 404

    # Build response
    meta = analysis.get("metadata", {})
    moves = analysis.get("moves", [])

    # Build response — determine which color the user played
    username = os.environ.get("CHESS_TRAINER_USERNAME", "dstrand17")
    if meta.get("white") == username:
        user_color = "w"
    elif meta.get("black") == username:
        user_color = "b"
    else:
        user_color = None  # User wasn't in this game

    return jsonify({
        "game": {
            "id": game_id,
            "date": meta.get("date", ""),
            "white": meta.get("white", ""),
            "black": meta.get("black", ""),
            "result": meta.get("result", "*"),
            "time_class": meta.get("time_class", ""),
            "eco": meta.get("eco", ""),
            "total_moves": meta.get("total_moves", 0),
            "user_color": user_color
        },
        "moves": moves,
        "fen_start": game.board().fen()
    })


@app.route("/api/move", methods=["POST"])
def api_move():
    """Accept a user move, validate it, and evaluate the result.

    Request body:
      {
        "fen": "<current FEN>",
        "move_uci": "<user's move in UCI format>",
        "is_game_move": false,          # frontend's best guess
        "game_id": "<optional game id>", # for server-side verification
        "move_index": 0                  # index in-game move array
      }

    Response includes:
      - valid: bool
      - fen_after: new position FEN
      - is_game_move: server-verified whether this matches the game
      - eval_before_cp / eval_after_cp: evaluation scores (centipawns)
      - quality: "blunder", "mistake", "inaccuracy", or null
      - mover_cost: centipawns lost from the mover's perspective
    """
    data = request.json
    fen = data.get("fen")
    move_uci = data.get("move_uci")

    if not fen or not move_uci:
        return jsonify({"error": "Missing 'fen' or 'move_uci'"}), 400

    # Parse board and validate move
    try:
        board = chess.Board(fen)
        move = chess.Move.from_uci(move_uci)
    except (ValueError, KeyError):
        return jsonify({"valid": False, "error": f"Invalid UCI move: {move_uci}"}), 400

    if move not in board.legal_moves:
        return jsonify({
            "valid": False,
            "error": f"Illegal move: {move_uci} is not legal"
        }), 400

    # Get SAN notation and color BEFORE pushing
    move_notation = board.san(move)
    mover_color = "white" if board.turn == chess.WHITE else "black"

    # Evaluate position BEFORE the move
    engine = get_engine()
    limit = chess.engine.Limit(depth=MOVE_EVAL_DEPTH)
    info_before = engine.analyse(board, limit)
    eval_before_cp = (info_before.get("score").white().score() or 0) if "score" in info_before else 0

    # Make the move
    board.push(move)
    fen_after = board.fen()

    # Evaluate position AFTER the move
    info_after = engine.analyse(board, limit)
    eval_after_cp = (info_after.get("score").white().score() or 0) if "score" in info_after else 0

    # Server-side game move verification
    is_game_move = data.get("is_game_move", False)
    game_id = data.get("game_id", "")
    if game_id:
        analysis = load_analysis(game_id)
        if analysis:
            move_idx = data.get("move_index", -1)
            moves_data = analysis.get("moves", [])
            if 0 <= move_idx < len(moves_data):
                game_move = moves_data[move_idx]
                is_game_move = (game_move.get("uci") == move_uci)

    # Compute mover cost
    if mover_color == "white":
        mover_cost = max(0, eval_before_cp - eval_after_cp)
    else:
        mover_cost = max(0, eval_after_cp - eval_before_cp)

    # Quality classification
    quality = None
    if mover_cost >= 300:
        quality = "blunder"
    elif mover_cost >= 200:
        quality = "mistake"
    elif mover_cost >= 100:
        quality = "inaccuracy"

    # Tactical detection for bad moves
    tactical_findings = []
    if quality is not None:
        # Find the engine's best move for comparison
        limit = chess.engine.Limit(depth=MOVE_EVAL_DEPTH)
        best_info = engine.analyse(chess.Board(fen), limit)
        best_move = best_info.get("pv", [None])[0] if best_info.get("pv") else None
        if best_move:
            tactical_findings = detect_threats(
                chess.Board(fen), board, move, best_move
            )

    return jsonify({
        "valid": True,
        "fen_after": fen_after,
        "move_notation": move_notation,
        "mover_color": mover_color,
        "eval_before_cp": eval_before_cp,
        "eval_after_cp": eval_after_cp,
        "mover_cost": round(mover_cost),
        "quality": quality,
        "tactical": tactical_findings,
        "is_game_move": is_game_move,
        "diverged": not is_game_move,
        "game_over": bool(board.is_game_over())
    })


@app.route("/api/position/<int:move_number>")
def api_position(move_number):
    """Jump to a specific position in the game by move number.

    Returns FEN and analysis data for that position.
    Move numbers are 1-indexed (0 = starting position).
    """
    # This will need context about which game we're looking at
    # For now, return a placeholder
    return jsonify({"message": "Position lookup — needs game context", "move_number": move_number})


@app.route("/api/engine-respond", methods=["POST"])
def api_engine_respond():
    """Get the engine's best move in a position (for alternate line play).

    Request:
      {"fen": "<current FEN>"}

    Response:
      {
        "move_uci": "e7e5",
        "move_san": "e5",
        "fen_after": "...",
        "eval_cp": 20,
        "game_over": false
      }
    """
    data = request.json
    fen = data.get("fen", "")

    if not fen:
        return jsonify({"error": "Missing 'fen'"}), 400

    try:
        board = chess.Board(fen)
    except ValueError:
        return jsonify({"error": "Invalid FEN"}), 400

    engine = get_engine()
    limit = chess.engine.Limit(depth=14)
    info = engine.analyse(board, limit)

    # Get best move
    if "pv" not in info or not info["pv"]:
        return jsonify({"error": "Engine returned no move"}), 500

    best_move = info["pv"][0]
    move_san = board.san(best_move)
    board.push(best_move)
    score_cp = info["score"].white().score() or 0

    return jsonify({
        "move_uci": best_move.uci(),
        "move_san": move_san,
        "fen_after": board.fen(),
        "eval_cp": score_cp,
        "game_over": bool(board.is_game_over())
    })


@app.route("/api/summary/<game_id>", methods=["GET", "POST"])
def api_summary(game_id):
    """Get or generate AI commentary for a game.

    GET: returns cached summary if available
    POST: generates new summary via LLM, caches it
    """
    import requests as http_requests
    from config import LLM_API_URL, LLM_MODEL, LLM_API_KEY
    from eco_names import ECO_NAMES

    summary_path = os.path.join(ANALYSIS_DIR, f"{game_id}_summary.json")

    # GET: return cached summary
    if request.method == "GET":
        if os.path.exists(summary_path):
            with open(summary_path) as f:
                cached = json.load(f)
            return jsonify(cached)
        return jsonify({"summary": ""})

    # POST: generate coaching summary
    analysis = load_analysis(game_id)
    if analysis is None:
        return jsonify({"error": f"No analysis found for game: {game_id}"}), 404

    meta = analysis.get("metadata", {})
    moves = analysis.get("moves", [])

    username = os.environ.get("CHESS_TRAINER_USERNAME", "dstrand17")
    user_is_white = meta.get("white") == username
    user_color_name = "White" if user_is_white else "Black"
    user_color_letter = "white" if user_is_white else "black"

    # Filter to only the user's bad moves (inaccuracies, mistakes, blunders)
    user_bad_moves = [
        m for m in moves
        if m.get("color") == user_color_letter
        and m.get("quality") in ("inaccuracy", "mistake", "blunder", "miss")
    ]

    if not user_bad_moves:
        return jsonify({"summary": "No mistakes found in this game — great job!"})

    # Sort by severity (blunders first, then by eval cost)
    severity_order = {"blunder": 0, "miss": 1, "mistake": 2, "inaccuracy": 3}
    user_bad_moves.sort(key=lambda m: (
        severity_order.get(m.get("quality", ""), 3),
        -abs(m.get("delta_cp", 0))
    ))

    # Build rich prompt with per-move analysis
    avg_acc = round(sum(m.get('accuracy', 0) for m in moves) / max(len(moves), 1), 1)
    total_moves = meta.get("total_moves", len(moves) // 2)
    opening_end = 12
    endgame_start = max(13, (total_moves // 2) - 15)
    opening_moves = [m for m in moves if m["move_number"] <= opening_end]
    endgame_moves = [m for m in moves if m["move_number"] >= endgame_start]
    middlegame_moves = [m for m in moves if 13 <= m["move_number"] < endgame_start]

    def phase_accuracy(phase_moves):
        if not phase_moves:
            return "N/A"
        return f"{round(sum(m.get('accuracy', 0) for m in phase_moves) / len(phase_moves), 1)}%"

    eco = meta.get("eco", "")
    opening_name = ECO_NAMES.get(eco, "") if eco else ""
    opening_line = f"Opening: {opening_name} ({eco})" if opening_name else f"Opening: {eco}" if eco else ""

    prompt_parts = [
        f"Game: {meta.get('white')} vs {meta.get('black')}",
        f"Result: {meta.get('result')}  |  Date: {meta.get('date')}",
        f"{username} (user) played: {user_color_name}",
        f"Accuracy: {avg_acc}%  |  Opening: {phase_accuracy(opening_moves)}  |  Middlegame: {phase_accuracy(middlegame_moves)}  |  Endgame: {phase_accuracy(endgame_moves)}",
        opening_line,
        f"Total bad moves: {len(user_bad_moves)} ({sum(1 for m in user_bad_moves if m.get('quality')=='blunder')} blunders, {sum(1 for m in user_bad_moves if m.get('quality')=='miss')} misses, {sum(1 for m in user_bad_moves if m.get('quality')=='mistake')} mistakes, {sum(1 for m in user_bad_moves if m.get('quality')=='inaccuracy')} inaccuracies)",
        "",
    ]

    # Key moment: the single biggest swing in the user's game
    if user_bad_moves:
        key = max(user_bad_moves, key=lambda m: abs(m.get("delta_cp", 0)))
        key_cost = abs(key.get("delta_cp", 0)) / 100
        key_num = key["move_number"]
        key_not = key["notation"]
        if key["color"] == "white":
            key_header = f"Move {key_num}. {key_not}"
        else:
            key_header = f"Move {key_num}... {key_not}"
        prompt_parts.append(f"⚠ KEY MOMENT: {key_header} — the game's biggest swing ({key_cost:.2f} pawns)")
        prompt_parts.append("")

    prompt_parts.extend([
        "--- YOUR KEY MOMENTS ---",
        "",
    ])

    for m in user_bad_moves:
        q = m.get("quality", "?").upper()
        cost = abs(m.get("delta_cp", 0)) / 100
        move_num = m["move_number"]
        notation = m["notation"]
        best = m.get("best_move_san", "?")
        cpl = m.get("cpl", 0)

        # Missed opportunity: show potential gain, not cost
        if q == "MISS":
            missed_gain = cpl / 100
            if m["color"] == "white":
                header = f"Move {move_num}. {notation}  [MISS — missed +{missed_gain:.2f} pawn gain, {m.get('accuracy', 0):.0f}% accuracy]"
            else:
                header = f"Move {move_num}... {notation}  [MISS — missed +{missed_gain:.2f} pawn gain, {m.get('accuracy', 0):.0f}% accuracy]"
        else:
            if m["color"] == "white":
                header = f"Move {move_num}. {notation}  [{q} — cost {cost:.2f} pawns, {m.get('accuracy', 0):.0f}% accuracy]"
            else:
                header = f"Move {move_num}... {notation}  [{q} — cost {cost:.2f} pawns, {m.get('accuracy', 0):.0f}% accuracy]"
        prompt_parts.append(header)
        prompt_parts.append(f"  You played: {notation}")
        prompt_parts.append(f"  Best move: {best}")

        # Tactical findings
        tactical = m.get("tactical", [])
        if tactical:
            prompt_parts.append(f"  ⚠ What you missed: {', '.join(tactical)}")

        # Positional analysis
        positional = m.get("positional", [])
        if positional:
            prompt_parts.append(f"  ✓ Why {best} is better: {', '.join(positional[:4])}")

        # Top alternatives from MultiPV
        mpv = m.get("multipv", [])
        if mpv:
            alts = [f"{p['move']} ({p['eval_cp']/100:+.2f})" for p in mpv[:3]]
            prompt_parts.append(f"  Alternatives: {', '.join(alts)}")

        # PV continuation — show follow-up moves for the best line
        if mpv and mpv[0].get("pv_san"):
            pv_line = " ".join(mpv[0]["pv_san"][:6])
            prompt_parts.append(f"  Continuation: {best} {pv_line}")

        prompt_parts.append("")

    prompt_parts.extend([
        "---",
        "",
        "Based on these moments from your game, act as my chess coach.",
        "Identify 2–3 recurring patterns or themes across my mistakes.",
        "Give me specific, actionable advice on what to work on.",
        "Keep it concise — 2-3 short paragraphs. No markdown. Plain English.",
    ])

    prompt = "\n".join(prompt_parts)

    system_msg = (
        f"You are a chess coach helping a player improve. "
        f"The student just played the following game as {user_color_name}. "
        "Review their key mistakes below. A 'Continuation' line shows the engine's follow-up — "
        "use it to explain WHY the best move works. "
        "Focus on patterns: are they missing simple captures? hanging pieces? not developing? "
        "Use move numbers when referencing specific moments. "
        "Keep it concise — 2-3 paragraphs max."
    )

    try:
        headers = {"Content-Type": "application/json"}
        if LLM_API_KEY:
            headers["Authorization"] = f"Bearer {LLM_API_KEY}"

        resp = http_requests.post(
            f"{LLM_API_URL}/chat/completions",
            headers=headers,
            json={
                "model": LLM_MODEL,
                "messages": [
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": prompt},
                ],
                "max_tokens": 5000,
                "temperature": 0.7,
            },
            timeout=200,
        )
        resp.raise_for_status()
        result = resp.json()
        content = result["choices"][0]["message"].get("content", "")
        reasoning = result["choices"][0]["message"].get("reasoning_content", "")

        if not content.strip():
            return jsonify({
                "summary": "",
                "reasoning": reasoning[:500] if reasoning else ""
            })

        summary = content.strip()

        # Cache to disk
        with open(summary_path, "w") as f:
            json.dump({"summary": summary}, f)

        return jsonify({"summary": summary})

    except Exception as e:
        return jsonify({"error": f"LLM request failed: {str(e)}"}), 500


@app.teardown_appcontext
def cleanup(exception):
    """Clean up on app teardown."""
    pass  # Engine stays alive for the lifetime of the Flask process


if __name__ == "__main__":
    print("Starting Chess Trainer...")
    print(f"Stockfish: {os.environ.get('STOCKFISH_BINARY', '/opt/homebrew/bin/stockfish')}")
    print(f"Analysis dir: {ANALYSIS_DIR}")
    print(f"Index file: {INDEX_FILE}")

    # Verify index exists
    if not os.path.exists(INDEX_FILE):
        print("\nNo game index found. Run analyze_game.py first:")
        print("  python analyze_game.py --dir /Users/dstrand/code/chess-analyze-update/analyzed/")

    app.run(host=HOST, port=PORT, debug=DEBUG)
