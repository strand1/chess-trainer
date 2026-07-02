#!/usr/bin/env python3
"""Offline analysis script for chess games.

Loads PGN files, runs Stockfish with MultiPV=3 at depth 8 on each position,
detects great moves and brilliancies, and writes precomputed analysis JSON files.

Usage:
    # Single game
    python analyze_game.py /path/to/game.pgn

    # Batch: all games in a directory
    python analyze_game.py --dir /Users/dstrand/code/chess-analyze-update/analyzed/2026_06/

    # Skip already analyzed
    python analyze_game.py --dir /Users/dstrand/code/chess-analyze-update/analyzed/ --skip-existing
"""

import argparse
import io
import json
import os
import re
import sys
from datetime import datetime, timezone

import chess
import chess.pgn
from engine import analyze_multipv, is_sacrifice, detect_threats, explain_position


# ─── PGN cleaning ────────────────────────────────────────

def strip_clock_tags(pgn_text):
    """Remove {[%clk H:MM:SS.m]} tags from PGN text and fix multi-tag lines."""
    text = re.sub(r'\{\[%clk[^}]*\]\}', '', pgn_text)

    def fix_multi_tags(match):
        full_line = match.group(0)
        tags = re.findall(r'\[[^\]]+\]', full_line)
        return '\n'.join(tags)

    text = re.sub(r'^.*\[[A-Za-z].*\].*?\[.*?$', fix_multi_tags, text, flags=re.MULTILINE)
    return text


def extract_game_id(pgn_filename):
    """Extract a clean game ID from the PGN filename."""
    base = os.path.basename(pgn_filename)
    name = os.path.splitext(base)[0]
    for suffix in ["_analyzed", "_chesscom", "_rated", "_unknown"]:
        if name.endswith(suffix):
            name = name[:-len(suffix)]
    return name


def extract_metadata(game):
    """Extract metadata from a PGN game object."""
    tc = game.headers.get("TimeControl", "")
    time_class = ""
    if tc:
        parts = tc.split("+")
        minutes = int(parts[0]) if parts[0].isdigit() else 0
        if minutes < 5:
            time_class = "blitz"
        elif minutes < 25:
            time_class = "rapid"
        else:
            time_class = "classical"

    return {
        "date": game.headers.get("Date", ""),
        "white": game.headers.get("White", ""),
        "black": game.headers.get("Black", ""),
        "result": game.headers.get("Result", "*"),
        "time_class": time_class,
        "eco": game.headers.get("ECO", ""),
    }


# ─── Great/Brilliant Detection ───────────────────────────

def detect_great_move(multipv_results, player_move_uci):
    """Check if a move is 'great' — best move and significantly better than alternatives.

    A great move is:
      - The engine's #1 choice (player's move matches PV[0])
      - Gap between PV[0] and PV[1] >= 50 centipawns (or PV[1+] are much worse)
    """
    if not multipv_results or len(multipv_results) < 2:
        return False

    pv0 = multipv_results[0]
    pv1 = multipv_results[1]

    # Check if the player's move matches the top PV
    if pv0["move_uci"] != player_move_uci:
        return False

    # Gap between #1 and #2 must be at least 50 centipawns
    gap = abs(pv0["score_cp"] - pv1["score_cp"])
    return gap >= 50


def detect_brilliant(board_before, move, multipv_results):
    """Check if a move is 'brilliant' — best move + piece sacrifice.

    Two criteria:
      1. Player's move is the engine's #1 choice
      2. The move is a sacrifice (piece left en prise without compensation)
    """
    if not multipv_results:
        return False

    pv0 = multipv_results[0]
    if pv0["move_uci"] != move.uci():
        return False

    if not is_sacrifice(board_before, move):
        return False

    return True


# ─── Main Analysis ───────────────────────────────────────

def analyze_game(pgn_path, output_dir, depth=8):
    """Analyze a single PGN file and write analysis JSON.

    Uses MultiPV=3 Stockfish at each position to detect great/brilliant moves.
    """
    print(f"Analyzing: {os.path.basename(pgn_path)}")

    # Load PGN (strip clock tags that confuse python-chess)
    try:
        with open(pgn_path, "r", encoding="utf-8") as f:
            raw = f.read()
        cleaned = strip_clock_tags(raw)
        game = chess.pgn.read_game(io.StringIO(cleaned))
    except Exception as e:
        print(f"  ERROR loading PGN: {e}")
        return None

    if game is None:
        print(f"  WARNING: No game found in file")
        return None

    # Skip games with no moves (abandoned)
    move_count = sum(1 for _ in game.mainline_moves())
    if move_count == 0:
        print(f"  SKIPPING: No moves in this game (abandoned)")
        return None

    # Extract metadata and ID
    game_id = extract_game_id(pgn_path)
    metadata = extract_metadata(game)

    # Analyze each position
    moves_data = []
    board = chess.Board()
    move_number = 0
    color_turn = chess.WHITE

    for move in game.mainline_moves():
        fen_before = board.fen()

        # Verify the move is legal before analyzing
        if not board.is_legal(move):
            print(f"  WARNING: Illegal move {move.uci()} at position {fen_before}")
            break

        # Get SAN notation BEFORE pushing
        notation = board.san(move)

        # Analyze current position with MultiPV=3
        multipv_results = analyze_multipv(fen_before, depth=depth, multipv=3)

        # Determine best move from MultiPV
        best_move_uci = multipv_results[0]["move_uci"] if multipv_results else ""
        eval_before_cp = multipv_results[0]["score_cp"] if multipv_results else 0
        is_best = (move.uci() == best_move_uci)

        # Detect great & brilliant
        is_great = detect_great_move(multipv_results, move.uci())
        is_brilliant = detect_brilliant(board, move, multipv_results)

        # Build PV list from MultiPV results
        pv_list = []
        best_move_san = ""
        for i, pv in enumerate(multipv_results[:3]):
            if i == 0:
                best_move_san = pv["move_san"]
            pv_list.append({
                "move": pv["move_san"],
                "move_uci": pv["move_uci"],
                "eval_cp": pv["score_cp"],
                "pv_san": pv.get("pv_san", []),
                "pv_uci": pv.get("pv_uci", []),
            })

        # Make the move on the board
        board.push(move)
        fen_after = board.fen()

        moves_data.append({
            "move_number": move_number + 1,
            "color": "white" if color_turn == chess.WHITE else "black",
            "notation": notation,
            "uci": move.uci(),
            "fen_before": fen_before,
            "fen_after": fen_after,
            "eval_before_cp": eval_before_cp,
            "best_move_uci": best_move_uci,
            "best_move_san": best_move_san,
            "is_best_move": is_best,
            "is_great": is_great,
            "is_brilliant": is_brilliant,
            "multipv": pv_list,
        })

        # Update for next iteration
        color_turn = 1 - color_turn
        if color_turn == chess.WHITE:
            move_number += 1

    # Second pass: compute eval_after and delta for each move
    # Also compute win probability and accuracy
    for i, move_data in enumerate(moves_data):
        if i + 1 < len(moves_data):
            eval_after = moves_data[i + 1]["eval_before_cp"]
        else:
            # Last position — analyze final board
            final_mpv = analyze_multipv(board.fen(), depth=depth, multipv=1)
            eval_after = final_mpv[0]["score_cp"] if final_mpv else 0

        move_data["eval_after_cp"] = eval_after
        delta = eval_after - move_data["eval_before_cp"]
        move_data["delta_cp"] = delta
        move_data["is_great"] = move_data.get("is_great", False)
        move_data["is_brilliant"] = move_data.get("is_brilliant", False)

        # Compute win probability and accuracy from mover's perspective
        color = move_data["color"]
        eval_before = move_data["eval_before_cp"]
        eval_after_val = move_data["eval_after_cp"]

        # Convert to mover's POV (positive = good for the player who made the move)
        if color == "white":
            mover_before = eval_before
            mover_after = eval_after_val
        else:
            mover_before = -eval_before
            mover_after = -eval_after_val

        # Win probability using Lichess-style logistic
        def _wp(cp):
            cp = max(-2000, min(2000, cp))
            return 50.0 + 50.0 * (2.0 / (1.0 + __import__("math").exp(-0.00368208 * cp)) - 1.0)

        win_before = _wp(mover_before)
        win_after = _wp(mover_after)
        drop = max(0.0, win_before - win_after)

        # Move accuracy (Chess.com-style approximation)
        acc = 103.1668 * __import__("math").exp(-0.04354 * drop) - 3.1669
        move_data["accuracy"] = round(max(0.0, min(100.0, acc)), 1)

        # Centipawn loss: how much worse this move was vs the best move
        # Best move's eval from mover's POV
        mpv = move_data.get("multipv", [])
        if mpv:
            best_score = mpv[0]["eval_cp"]
            if color == "black":
                best_score = -best_score
            # Estimate CPL: best move's score (mover POV) minus what we actually got
            # This approximates how much better the best move would have been
            actual_score = mover_after
            cpl = max(0, best_score - actual_score)
        else:
            cpl = abs(delta)

        move_data["cpl"] = round(cpl, 0)

        # Quality classification
        # Skip for game-ending moves
        final_board = chess.Board(move_data["fen_after"])
        is_game_end = final_board.is_game_over()
        if is_game_end:
            move_data["quality"] = None
        else:
            # Determine if this was close to the best move
            is_best = move_data.get("is_best_move", False)
            is_near_best = is_best or cpl <= 10

            if is_near_best:
                move_data["quality"] = "best"
            elif drop >= 30 or cpl >= 300:
                move_data["quality"] = "blunder"
            elif drop >= 20 or cpl >= 200:
                # If cpl is high but drop is low, it's a missed opportunity not a mistake
                if cpl >= 200 and drop < 20:
                    move_data["quality"] = "miss"
                else:
                    move_data["quality"] = "mistake"
            elif drop >= 10 or cpl >= 100:
                move_data["quality"] = "inaccuracy"
            elif cpl <= 20:
                move_data["quality"] = "excellent"
            else:
                move_data["quality"] = "good"

            # Tactical detection for non-best moves
            q = move_data.get("quality")
            move_data["tactical"] = []
            move_data["positional"] = []
            if q not in (None, "best") and move_data.get("best_move_uci"):
                try:
                    board_before = chess.Board(move_data["fen_before"])
                    played_move = chess.Move.from_uci(move_data["uci"])
                    best_move = chess.Move.from_uci(move_data["best_move_uci"])
                    move_data["tactical"] = detect_threats(board_before, final_board, played_move, best_move)
                    move_data["positional"] = explain_position(board_before, played_move, best_move)
                except Exception:
                    pass

    # Third pass: deep re-analysis of blunders and mistakes at higher depth
    deep_depth = min(depth + 6, 20)
    for move_data in moves_data:
        q = move_data.get("quality")
        if q in ("blunder", "mistake", "miss"):
            try:
                fen = move_data["fen_before"]
                deep_results = analyze_multipv(fen, depth=deep_depth, multipv=3)
                if deep_results:
                    # Update eval_before with deeper analysis
                    move_data["eval_before_cp"] = deep_results[0]["score_cp"]
                    # Update best move
                    if deep_results[0]["move_uci"] != move_data["best_move_uci"]:
                        move_data["best_move_uci"] = deep_results[0]["move_uci"]
                        move_data["best_move_san"] = deep_results[0]["move_san"]
                    # Update PV list with deeper results
                    deep_pv = []
                    for i, pv in enumerate(deep_results[:3]):
                        if i == 0:
                            move_data["best_move_san"] = pv["move_san"]
                        deep_pv.append({
                            "move": pv["move_san"],
                            "move_uci": pv["move_uci"],
                            "eval_cp": pv["score_cp"],
                        })
                    move_data["multipv"] = deep_pv
                    move_data["deep_analyzed"] = True
            except Exception:
                pass

    # Build final analysis structure
    analysis_result = {
        "game_id": game_id,
        "metadata": metadata | {
            "total_moves": len(moves_data),
            "analyzed_at": datetime.now(timezone.utc).isoformat()
        },
        "moves": moves_data
    }

    # Write analysis JSON
    output_path = os.path.join(output_dir, f"{game_id}.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(analysis_result, f, indent=2)

    # Stats
    great_count = sum(1 for m in moves_data if m.get("is_great"))
    brilliant_count = sum(1 for m in moves_data if m.get("is_brilliant"))
    print(f"  Written: {output_path}")
    print(f"  {len(moves_data)} moves, {great_count} great, {brilliant_count} brilliant")
    return {"game_id": game_id, "moves_analyzed": len(moves_data)}


def update_index(index_file, game_id, pgn_path):
    """Update the game index file with a new entry."""
    if os.path.exists(index_file):
        with open(index_file, "r") as f:
            try:
                index = json.load(f)
            except json.JSONDecodeError:
                index = {}
    else:
        index = {}

    try:
        with open(pgn_path, "r", encoding="utf-8") as f:
            game = chess.pgn.read_game(f)
        if game:
            meta = extract_metadata(game)
            meta["pgn_path"] = pgn_path
            meta["has_analysis"] = True
            index[game_id] = meta
    except Exception as e:
        print(f"  WARNING: Could not read metadata from {pgn_path}: {e}")
        if game_id not in index:
            index[game_id] = {
                "pgn_path": pgn_path,
                "has_analysis": True
            }

    with open(index_file, "w") as f:
        json.dump(index, f, indent=2)


def main():
    parser = argparse.ArgumentParser(description="Analyze chess games with Stockfish (MultiPV=3)")
    parser.add_argument("pgn_path", nargs="?", help="Path to a single PGN file")
    parser.add_argument("--dir", "-d", help="Directory containing PGN files (batch mode)")
    parser.add_argument("--file", "-f", help="Path to a single PGN file (alias for positional arg)")
    parser.add_argument("--skip-existing", action="store_true", help="Skip games that already have analysis")
    parser.add_argument("--depth", type=int, default=8, help="Analysis depth (default: 8)")
    args = parser.parse_args()

    pgn_path = args.pgn_path or args.file
    if not pgn_path and not args.dir:
        print("Usage: python analyze_game.py <pgn_file> or --dir <directory>")
        sys.exit(1)

    from config import ANALYSIS_DIR, INDEX_FILE
    os.makedirs(ANALYSIS_DIR, exist_ok=True)

    if pgn_path:
        result = analyze_game(pgn_path, ANALYSIS_DIR, depth=args.depth)
        if result:
            update_index(INDEX_FILE, result["game_id"], pgn_path)
            print(f"Done. Analyzed {result['moves_analyzed']} moves.")

    elif args.dir:
        pgn_files = sorted([
            os.path.join(args.dir, f)
            for f in os.listdir(args.dir)
            if f.endswith(".pgn")
        ])

        if not pgn_files:
            print(f"No PGN files found in {args.dir}")
            sys.exit(1)

        print(f"Found {len(pgn_files)} PGN file(s) in {args.dir}\n")

        for pgn_file in pgn_files:
            game_id = extract_game_id(pgn_file)

            analysis_path = os.path.join(ANALYSIS_DIR, f"{game_id}.json")
            if args.skip_existing and os.path.exists(analysis_path):
                print(f"Skipping (already analyzed): {os.path.basename(pgn_file)}")
                continue

            result = analyze_game(pgn_file, ANALYSIS_DIR, depth=args.depth)
            if result:
                update_index(INDEX_FILE, result["game_id"], pgn_file)
                print()

        print(f"\nBatch complete.")


if __name__ == "__main__":
    main()
