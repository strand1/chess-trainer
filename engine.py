"""Persistent Stockfish UCI engine wrapper.

Single engine instance reused for all analysis requests.
MultiPV analysis uses python-chess's built-in multipv support.
"""

import copy
import chess
import chess.engine
from config import STOCKFISH_BINARY


_engine = None


def get_engine():
    """Return the persistent Stockfish engine instance."""
    global _engine
    if _engine is None:
        _engine = chess.engine.SimpleEngine.popen_uci(STOCKFISH_BINARY)
    return _engine


def analyze_position(board, depth=12):
    """Quick analysis of current position."""
    engine = get_engine()
    limit = chess.engine.Limit(depth=depth)
    info = engine.analyse(board, limit)

    score_cp = 0
    if "score" in info:
        score_cp = info["score"].white().score() or 0

    pv_uci = []
    pv_san = []
    work_board = copy.deepcopy(board)
    for m in info.get("pv", []):
        if not work_board.is_legal(m):
            break
        try:
            san_str = work_board.san(m)
        except Exception:
            break
        pv_san.append(san_str)
        pv_uci.append(m.uci())
        work_board.push(m)

    return {
        "score_cp": score_cp,
        "depth": info.get("depth"),
        "nodes": info.get("nodes"),
        "pv_uci": pv_uci,
        "pv_san": pv_san
    }


def analyze_game_position(board, depth=18):
    """Full analysis for offline game processing."""
    return analyze_position(board, depth=depth)


def analyze_multipv(fen, depth=8, multipv=3):
    """Analyze a position with MultiPV using python-chess engine.

    Returns list of dicts (best first):
      - move_uci: str (first move in UCI)
      - move_san: str (first move in SAN)
      - score_cp: int (centipawns from White's perspective)
      - pv_uci: list[str]
      - pv_san: list[str]
    """
    engine = get_engine()
    board = chess.Board(fen)
    limit = chess.engine.Limit(depth=depth)

    try:
        multi = engine.analyse(board, limit, multipv=multipv)
    except Exception:
        # Fallback to single-PV if multipv fails
        info = engine.analyse(board, limit)
        multi = [info]

    results = []
    for info in multi:
        score_cp = 0
        if "score" in info:
            score_cp = info["score"].white().score() or 0

        pv_uci = []
        pv_san = []
        work_board = copy.deepcopy(board)
        for m in info.get("pv", []):
            if m not in work_board.legal_moves:
                break
            try:
                pv_san.append(work_board.san(m))
            except Exception:
                break
            pv_uci.append(m.uci())
            work_board.push(m)

        results.append({
            "move_uci": pv_uci[0] if pv_uci else "",
            "move_san": pv_san[0] if pv_san else "",
            "score_cp": score_cp,
            "pv_uci": pv_uci,
            "pv_san": pv_san,
        })

    return results


# ─── Sacrifice Detection ─────────────────────────────────

def is_sacrifice(board, move):
    """Check if a move is a sacrifice (piece left en prise without compensation).

    Returns True if:
      - The moved piece is attacked on its destination square
      - There aren't enough defenders to make it a safe trade
    """
    to_sq = move.to_square
    piece = board.piece_at(to_sq)
    if piece is None:
        return False

    opponent = not board.turn

    if not board.is_attacked_by(opponent, to_sq):
        return False

    attackers = list(board.attackers(opponent, to_sq))
    defenders = list(board.attackers(board.turn, to_sq))

    if not attackers:
        return False

    if len(attackers) > len(defenders):
        return True

    captured = board.piece_at(move.to_square)
    if captured is not None and len(attackers) == len(defenders):
        piece_values = {
            chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
            chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100,
        }
        moved_val = piece_values.get(piece.piece_type, 0)
        captured_val = piece_values.get(captured.piece_type, 0)
        if moved_val > captured_val:
            return True

    return False


# ─── Tactical Pattern Detection ─────────────────────────
# Inspired by chessdoctor and chess_tutor's tactical recognition systems.

def detect_missed_captures(board, played_move, best_move):
    """Check if the player missed a safe capture.

    Returns a description string, or None if no missed capture found.
    """
    # Only flag missed captures when the best move itself is a capture
    if board.is_capture(best_move):
        captured = board.piece_at(best_move.to_square)
        if captured:
            pv = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
                  chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"}
            piece_name = pv.get(captured.piece_type, "piece")
            return f"missed a free {piece_name} capture"

    return None


def detect_missed_checks(board, played_move, best_move):
    """Check if the player missed giving check."""
    test_board = board.copy()
    test_board.push(best_move)
    best_gives_check = test_board.is_check()

    test_board2 = board.copy()
    test_board2.push(played_move)
    played_gives_check = test_board2.is_check()

    if best_gives_check and not played_gives_check:
        return "missed giving check"

    return None


def detect_hanging_pieces(board, move):
    """Check if the move leaves a piece hanging (undefended and attacked).

    Returns a piece name string, or None.
    """
    test_board = board.copy()
    test_board.push(move)
    mover = board.turn

    for sq in chess.SQUARES:
        piece = test_board.piece_at(sq)
        if piece and piece.color == mover:
            if test_board.is_attacked_by(not mover, sq):
                if not test_board.attackers(mover, sq):
                    pv = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
                          chess.ROOK: "rook", chess.QUEEN: "queen"}
                    return pv.get(piece.piece_type, "piece")

    return None


def detect_fork(board, best_move):
    """Check if the best move forks two or more pieces of value."""
    test_board = board.copy()
    test_board.push(best_move)
    mover = board.turn  # the side that just moved

    piece_values = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
                    chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}
    attacked = []
    for sq in chess.SQUARES:
        piece = test_board.piece_at(sq)
        if piece and piece.color != mover and piece.piece_type != chess.PAWN:
            if test_board.is_attacked_by(mover, sq):
                attacked.append((piece, sq))

    # Fork: same piece attacking multiple valuable targets
    # Check if the moved piece is attacking 2+ pieces worth >= 3
    to_sq = best_move.to_square
    moved_piece = test_board.piece_at(to_sq)
    if moved_piece:
        targets = [(p, s) for p, s in attacked if test_board.attackers(mover, s) == {to_sq}
                   or to_sq in test_board.attackers(mover, s)]
        valuable = [(p, s) for p, s in targets if piece_values.get(p.piece_type, 0) >= 3]
        if len(valuable) >= 2:
            names = [piece_values.get(p.piece_type, 0) for p, _ in valuable]
            return f"missed a fork winning {' and '.join([str(n) for n in names[:2]])} points of material"

    return None


def detect_pin(board, best_move):
    """Check if the best move pins an opponent piece to a more valuable one."""
    test_board = board.copy()
    test_board.push(best_move)
    mover = board.turn

    # Check if any opponent piece is pinned
    opponent = not mover
    for sq in chess.SQUARES:
        piece = test_board.piece_at(sq)
        if piece and piece.color == opponent:
            if test_board.is_pinned(opponent, sq):
                return "missed pinning an opponent piece"

    return None


def detect_skewer(board, best_move):
    """Check if the best move sets up a skewer (more valuable piece in front)."""
    test_board = board.copy()
    test_board.push(best_move)
    mover = board.turn
    opponent = not mover

    piece_values = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
                    chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}

    # Simple skewer detection: sliding piece attacks a line with two enemy pieces
    # where the front piece is more valuable than the rear
    to_sq = best_move.to_square
    moved_piece = test_board.piece_at(to_sq)
    if moved_piece and moved_piece.piece_type in (chess.BISHOP, chess.ROOK, chess.QUEEN):
        # Check each direction from the moved piece
        directions = []
        if moved_piece.piece_type in (chess.BISHOP, chess.QUEEN):
            directions.extend([(-1, -1), (-1, 1), (1, -1), (1, 1)])
        if moved_piece.piece_type in (chess.ROOK, chess.QUEEN):
            directions.extend([(-1, 0), (1, 0), (0, -1), (0, 1)])

        for dr, dc in directions:
            pieces_on_line = []
            r, c = chess.square_rank(to_sq), chess.square_file(to_sq)
            for i in range(1, 8):
                nr, nc = r + dr * i, c + dc * i
                if 0 <= nr < 8 and 0 <= nc < 8:
                    sq2 = chess.square(nc, nr)
                    p = test_board.piece_at(sq2)
                    if p:
                        if p.color == opponent:
                            pieces_on_line.append(p)
                        else:
                            break  # blocked by own piece
                else:
                    break
            if len(pieces_on_line) >= 2:
                front_val = piece_values.get(pieces_on_line[0].piece_type, 0)
                rear_val = piece_values.get(pieces_on_line[1].piece_type, 0)
                if front_val > rear_val:
                    return "missed a skewer"

    return None


def detect_threats(board_before, board_after, played_move, best_move):
    """Detect tactical patterns in a position after a move.

    Returns a list of human-readable threat descriptions.
    """
    findings = []

    # Missed captures
    cap = detect_missed_captures(board_before, played_move, best_move)
    if cap:
        findings.append(cap)

    # Missed checks
    chk = detect_missed_checks(board_before, played_move, best_move)
    if chk:
        findings.append(chk)

    # Hanging piece (left after the played move)
    hang = detect_hanging_pieces(board_before, played_move)
    if hang:
        findings.append(f"left a {hang} hanging")

    # Fork/Pin/Skewer — check what the best move would have achieved
    fork = detect_fork(board_before, best_move)
    if fork:
        findings.append(fork)
    pin = detect_pin(board_before, best_move)
    if pin:
        findings.append(pin)
    skewer = detect_skewer(board_before, best_move)
    if skewer:
        findings.append(skewer)

    return findings


# ─── Positional Explanation ────────────────────────────
# Inspired by chessdoctor's rich positional analysis engine.

def _count_pawn_weaknesses(board, color):
    """Count doubled and isolated pawns for a color."""
    pawns = [s for s, p in board.piece_map().items()
             if p.piece_type == chess.PAWN and p.color == color]
    if not pawns:
        return 0, 0
    files = [chess.square_file(s) for s in pawns]
    doubled = len(files) - len(set(files))
    isolated = 0
    for f in set(files):
        neighbors = sum(1 for pf in files if pf in (f - 1, f + 1))
        if neighbors == 0:
            isolated += 1
    return doubled, isolated


def _count_developed(board, color):
    """Count developed pieces (non-pawns off home rank, excluding king)."""
    home_rank = 0 if color == chess.WHITE else 7
    count = 0
    for sq, p in board.piece_map().items():
        if (p.color == color and p.piece_type not in (chess.PAWN, chess.KING)
                and chess.square_rank(sq) != home_rank):
            count += 1
    return count


def _king_safety_score(board, color):
    """Simple king safety metric: 10 minus threats near king."""
    ks = board.king(color)
    if ks is None:
        return 0
    score = 10
    if board.is_check():
        score -= 3
    enemy = not color
    for offset in (-9, -8, -7, -1, 1, 7, 8, 9):
        sq = ks + offset
        if 0 <= sq < 64:
            if board.is_attacked_by(enemy, sq):
                score -= 1
    return max(0, score)


def _mobility(board, color):
    """Count legal moves for a color (measures piece activity)."""
    # Push a null move to evaluate opponent's mobility
    test = board.copy()
    if test.turn != color:
        # Swap turn via null move
        try:
            test.push(chess.Move.null())
        except Exception:
            pass
    return len(list(test.legal_moves))


def _center_control(board, color):
    """Count center squares controlled (d4,d5,e4,e5)."""
    center = [chess.parse_square(s) for s in ("d4", "d5", "e4", "e5")]
    return sum(1 for s in center if board.is_attacked_by(color, s))


def explain_position(board_before, played_move, best_move):
    """Compare position after played_move vs best_move and explain the difference.

    Returns a list of human-readable positional observations.
    """
    board_played = board_before.copy()
    board_played.push(played_move)
    board_best = board_before.copy()
    board_best.push(best_move)
    mover = board_before.turn

    reasons = []

    # 1. Material comparison
    played_mat = sum(1 for sq, p in board_played.piece_map().items() if p.color != mover)
    best_mat = sum(1 for sq, p in board_best.piece_map().items() if p.color != mover)
    if best_mat < played_mat:
        reasons.append("wins material")
    elif best_mat > played_mat:
        reasons.append("loses less material")

    # 2. Pawn structure
    pd, pi = _count_pawn_weaknesses(board_played, mover)
    bd, bi = _count_pawn_weaknesses(board_best, mover)
    if bd + bi < pd + pi:
        reasons.append("avoids pawn weaknesses")
    elif bd + bi > pd + pi:
        reasons.append("creates pawn weaknesses")

    # 3. Development
    if _count_developed(board_best, mover) > _count_developed(board_played, mover):
        reasons.append("improves piece development")

    # 4. King safety
    ks_played = _king_safety_score(board_played, mover)
    ks_best = _king_safety_score(board_best, mover)
    if ks_best > ks_played + 1:
        reasons.append("improves king safety")
    opponent = not mover
    ks_opp_played = _king_safety_score(board_played, opponent)
    ks_opp_best = _king_safety_score(board_best, opponent)
    if ks_opp_best < ks_opp_played - 1:
        reasons.append("weakens opponent's king")

    # 5. Mobility
    mob_played = _mobility(board_played, mover)
    mob_best = _mobility(board_best, mover)
    if mob_best > mob_played + 2:
        reasons.append("increases mobility")
    mob_opp_diff = (_mobility(board_played, opponent) - _mobility(board_best, opponent))
    if mob_opp_diff > 2:
        reasons.append("restricts opponent's options")

    # 6. Center control
    cc_played = _center_control(board_played, mover)
    cc_best = _center_control(board_best, mover)
    if cc_best > cc_played:
        reasons.append("controls more center squares")

    # 7. Specific move-type observations
    if board_before.is_capture(best_move) and not board_before.is_capture(played_move):
        cap = board_before.piece_at(best_move.to_square)
        if cap:
            names = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
                     chess.ROOK: "rook", chess.QUEEN: "queen"}
            reasons.append(f"captures a {names.get(cap.piece_type, 'piece')}")
    elif board_before.is_castling(best_move):
        reasons.append("castles to safety")

    if board_best.is_check():
        reasons.append("gives check")

    return reasons


def quit():
    """Clean shutdown of the Stockfish engine."""
    global _engine
    if _engine:
        try:
            _engine.quit()
        except Exception:
            pass
        _engine = None
