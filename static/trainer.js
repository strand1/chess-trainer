/* Chess Trainer — Single-page app */

// ─── State ──────────────────────────────────────────────

let games = [];
let currentGame = null;
let analysisData = null;
let moves = [];
let currentMoveIndex = -1;
let isDiverged = false;
let divergedFen = null;
let divergedMoveIndex = -1;
let selectedSquare = null;
let boardState = null;
let flipped = false;
let currentTab = 'play';
let isAlternateLine = false;  // True when playing through an engine-suggested line
let lastGameIndex = -1;       // The game move index we diverged from

// ─── Init ───────────────────────────────────────────────

document.addEventListener('DOMContentLoaded', () => {
    // Restore saved theme
    const savedTheme = localStorage.getItem('chess-trainer-theme') || 'theme-dark';
    document.body.classList.add(savedTheme);
    document.querySelectorAll('.theme-dot').forEach(dot => {
        dot.classList.toggle('active', dot.dataset.theme === savedTheme);
        dot.addEventListener('click', () => {
            document.body.className = dot.dataset.theme;
            document.querySelectorAll('.theme-dot').forEach(d => d.classList.remove('active'));
            dot.classList.add('active');
            localStorage.setItem('chess-trainer-theme', dot.dataset.theme);
        });
    });

    setupDownloadUI();
    setupGameBrowser();
    setupTrainerUI();
    setupTabSwitching();
});

// ─── Tab Switching (single tab now, kept for init compatibility) ─────

function setupTabSwitching() {
    // Only one tab (Play Through), no switching needed
}

function switchTab(tab) {
    // Not used with single tab
}

// ─── Game Browser ───────────────────────────────────────

// State
let gameFilter = 'all';
let groupMode = 'month';
let includeAbandoned = false;
let ourUsernames = [];
let groups = [];
let collapsedGroups = {};

function setupGameBrowser() {
    loadGamesList();

    document.getElementById('btn-refresh-games').addEventListener('click', loadGamesList);

    document.getElementById('game-filter').addEventListener('change', function() {
        gameFilter = this.value;
        renderGamesList();
    });

    document.getElementById('group-mode').addEventListener('change', function() {
        groupMode = this.value;
        loadGamesList();
    });

    document.getElementById('toggle-abandoned').addEventListener('change', function() {
        includeAbandoned = this.checked;
        loadGamesList();
    });

    document.getElementById('games-list').addEventListener('click', (e) => {
        const analyzeBtn = e.target.closest('.btn-analyze');
        if (analyzeBtn) {
            const gameId = analyzeBtn.dataset.gameId;
            if (gameId) analyzeGame(gameId);
            return;
        }
        const row = e.target.closest('tr[data-game-id]');
        if (!row) return;
        openTrainer(row.dataset.gameId);
    });

    document.getElementById('games-list').addEventListener('click', (e) => {
        const header = e.target.closest('.group-header');
        if (!header) return;
        const key = header.dataset.groupKey;
        collapsedGroups[key] = !collapsedGroups[key];
        renderGamesList();
    });
}

function loadGamesList() {
    var url = '/api/games?group=' + groupMode;
    if (includeAbandoned) url += '&include_abandoned=1';

    fetch(url)
        .then(r => r.json())
        .then(data => {
            ourUsernames = data.our_usernames || [];
            groups = data.groups || [];
            collapsedGroups = {};
            renderGamesList();
        })
        .catch(err => {
            console.error('Failed to load games:', err);
            document.getElementById('no-games-msg').style.display = 'block';
        });
}

function renderGamesList() {
    const $list = document.getElementById('games-list');

    if (!groups.length) {
        $list.innerHTML = '';
        document.getElementById('no-games-msg').style.display = 'block';
        return;
    }
    document.getElementById('no-games-msg').style.display = 'none';

    var visibleGroups = [];
    groups.forEach(function(grp) {
        var filtered = grp.games_list || [];
        if (gameFilter !== 'all') {
            filtered = filtered.filter(function(g) {
                if (gameFilter === 'wins') return g.user_won;
                if (gameFilter === 'losses') return g.user_lost;
                if (gameFilter === 'draws') return g.user_drew;
                return true;
            });
        }
        if (filtered.length) {
            var accValue = null;
            if (filtered.length === grp.games_list.length) {
                accValue = grp.avg_accuracy;
            } else {
                var accs = filtered.filter(function(g) { return g.accuracy != null; }).map(function(g) { return g.accuracy; });
                if (accs.length) accValue = (accs.reduce(function(a,b) { return a+b; }, 0) / accs.length).toFixed(1);
            }
            visibleGroups.push({
                key: grp.key,
                label: grp.label,
                games: filtered.length,
                wins: filtered.filter(function(g) { return g.user_won; }).length,
                losses: filtered.filter(function(g) { return g.user_lost; }).length,
                draws: filtered.filter(function(g) { return g.user_drew; }).length,
                avg_accuracy: accValue,
                total_blunders: filtered.reduce(function(s, g) { return s + (g.blunders || 0); }, 0),
                games_list: filtered,
            });
        }
    });

    if (!visibleGroups.length) {
        $list.innerHTML = '<p style="color:#888; padding:20px; text-align:center;">No games match the current filter.</p>';
        return;
    }

    var html = '';
    visibleGroups.forEach(function(grp) {
        var collapsed = collapsedGroups[grp.key];
        var accStr = grp.avg_accuracy != null ? grp.avg_accuracy + '%' : '--';
        var accColor = grp.avg_accuracy >= 85 ? '#4ade80' : grp.avg_accuracy >= 70 ? '#facc15' : '#f87171';

        html += '<div class="game-group">';
        html += '<div class="group-header" data-group-key="' + grp.key + '">';
        html += '<span class="group-toggle">' + (collapsed ? '▶' : '▼') + '</span> ';
        html += '<strong>' + escapeHtml(grp.label) + '</strong> ';
        html += '<span class="group-badge">' + grp.games + ' games</span> ';
        html += '<span style="color:#4ade80;">W:' + grp.wins + '</span> ';
        html += '<span style="color:#f87171;">L:' + grp.losses + '</span> ';
        html += '<span style="color:#facc15;">D:' + grp.draws + '</span> ';
        html += '<span style="color:' + accColor + '; margin-left:8px;">' + accStr + '</span> ';
        if (grp.total_blunders > 0) {
            html += '<span style="color:#f87171; margin-left:4px;">(' + grp.total_blunders + ' blunders)</span>';
        }
        html += '</div>';

        if (!collapsed) {
            html += '<table class="games-table"><thead><tr>' +
                '<th>White</th><th>Black</th><th>Res</th><th>Date</th>' +
                '<th>Time</th><th>Acc</th><th>Blunders</th><th></th></tr></thead><tbody>';

            grp.games_list.forEach(function(game) {
                var isUserWhite = ourUsernames.indexOf(game.white) >= 0;
                var isUserBlack = ourUsernames.indexOf(game.black) >= 0;
                var userResultClass = '';
                if (isUserWhite && game.result === '1-0') userResultClass = 'user-wins';
                else if (isUserWhite && game.result === '0-1') userResultClass = 'user-loses';
                else if (isUserBlack && game.result === '0-1') userResultClass = 'user-wins';
                else if (isUserBlack && game.result === '1-0') userResultClass = 'user-loses';
                var analyzed = game.has_analysis;

                var accHtml = '--';
                if (analyzed && game.accuracy != null) {
                    var acc = game.accuracy;
                    var aColor = acc >= 85 ? '#4ade80' : acc >= 70 ? '#facc15' : '#f87171';
                    accHtml = '<span style="color:' + aColor + ';font-weight:600;">' + acc + '%</span>';
                }

                var blunderHtml = '--';
                if (analyzed && game.blunders != null) {
                    var b = game.blunders;
                    blunderHtml = b > 0 ? '<span style="color:#f87171;font-weight:600;">' + b + '</span>' : '<span style="color:#4ade80;">0</span>';
                }

                var btnHtml = analyzed
                    ? '<span class="analyzed-badge" title="Analyzed">&#10003;</span>'
                    : game.no_moves
                        ? '<span class="no-moves-badge" title="Abandoned">--</span>'
                        : '<button class="btn-analyze btn btn-small" data-game-id="' + game.id + '"><span class="btn-label">Analyze</span></button>';

                html += '<tr data-game-id="' + game.id + '">' +
                    '<td>' + escapeHtml(game.white) + '</td>' +
                    '<td>' + escapeHtml(game.black) + '</td>' +
                    '<td class="result ' + userResultClass + '">' + game.result + '</td>' +
                    '<td>' + formatDate(game.date) + '</td>' +
                    '<td>' + (game.time_control || game.time_class || '?') + '</td>' +
                    '<td class="col-acc">' + accHtml + '</td>' +
                    '<td class="col-blunders">' + blunderHtml + '</td>' +
                    '<td class="col-analyze">' + btnHtml + '</td>' +
                    '</tr>';
            });

            html += '</tbody></table>';
        }

        html += '</div>';
    });

    $list.innerHTML = html;
}

// ─── Download UI ────────────────────────────────────────

function setupDownloadUI() {
    document.getElementById('btn-download-toggle').addEventListener('click', () => {
        const sec = document.getElementById('download-section');
        sec.style.display = sec.style.display === 'none' ? 'block' : 'none';
    });

    document.querySelectorAll('.preset-btn').forEach(btn => {
        btn.addEventListener('click', () => {
            document.querySelectorAll('.preset-btn').forEach(b => b.classList.remove('preset-selected'));
            btn.classList.add('preset-selected');
            document.getElementById('last-n-input').style.display =
                btn.dataset.preset === 'last_n' ? 'flex' : 'none';
        });
    });

    document.getElementById('btn-download-start').addEventListener('click', startDownload);
}

async function startDownload() {
    const username = document.getElementById('download-username').value.trim();
    const preset = document.querySelector('.preset-btn.preset-selected')?.dataset.preset || 'last_n';
    const count = parseInt(document.getElementById('download-count').value) || 20;

    const progressEl = document.getElementById('download-progress');
    const statusEl = document.getElementById('download-status');
    const countEl = document.getElementById('download-count-display');
    const barEl = document.getElementById('download-bar');
    const resultEl = document.getElementById('download-result');

    progressEl.style.display = 'block';
    resultEl.style.display = 'none';
    barEl.style.width = '0%';

    const presets = {
        this_month: { preset: 'this_month' },
        last_7_days: { preset: 'last_7_days' },
        today: { preset: 'today' },
        last_n: { preset: 'last_n', count }
    };

    const params = { username, ...presets[preset] };

    try {
        const response = await fetch('/api/download-games', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(params)
        });

        const data = await response.json();

        if (data.status === 'ok') {
            statusEl.textContent = data.message;
            countEl.textContent = `${data.downloaded}/${data.total} games`;
            barEl.style.width = data.total > 0 ? `${(data.downloaded / data.total) * 100}%` : '100%';
            resultEl.style.display = 'block';
            resultEl.innerHTML = `✅ ${data.message}<br>` +
                (data.new_count ? `Total games now: ${data.new_count}` : '');
            loadGamesList();
            // Auto-analyze newly downloaded games
            if (data.games && data.games.length > 0) {
                data.games.forEach(function(g) {
                    analyzeGame(g.id);
                });
            }
        } else {
            statusEl.textContent = 'Error';
            resultEl.style.display = 'block';
            resultEl.style.color = '#e94560';
            resultEl.textContent = data.error || 'Download failed';
        }
    } catch (err) {
        statusEl.textContent = 'Error';
        resultEl.style.display = 'block';
        resultEl.style.color = '#e94560';
        resultEl.textContent = err.message;
    }
}

// ─── Analyze a Single Game ──────────────────────────────

async function analyzeGame(gameId) {
    const btn = document.querySelector(`.btn-analyze[data-game-id="${gameId}"]`);
    if (btn) {
        btn.disabled = true;
        const label = btn.querySelector('.btn-label');
        if (label) label.textContent = '';
        btn.classList.add('analyzing');
    }

    try {
        const resp = await fetch(`/api/analyze-game/${gameId}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: '{}'
        });
        const data = await resp.json();
        if (data.success) {
            // Analysis started in background
            if (btn) {
                btn.classList.remove('analyzing');
                btn.disabled = true;
                const label = btn.querySelector('.btn-label');
                if (label) label.textContent = '...Analyzing';
            }
            // Poll for completion
            const poll = setInterval(async () => {
                const g = await fetch('/api/games?group=month').then(r => r.json());
                // Search all groups for the updated game
                let updated = null;
                for (const grp of (g.groups || [])) {
                    updated = (grp.games_list || []).find(gg => gg.id === gameId);
                    if (updated) break;
                }
                if (updated && updated.has_analysis) {
                    clearInterval(poll);
                    renderGamesList();
                }
            }, 10000);
            // Stop polling after 5 minutes
            setTimeout(() => clearInterval(poll), 300000);
        } else {
            console.error('Analysis failed:', data);
            const errMsg = data.error || data.statusText || 'Failed';
            if (btn) {
                btn.disabled = true;
                btn.classList.remove('analyzing');
                const label = btn.querySelector('.btn-label');
                if (label) label.textContent = errMsg.length > 20 ? errMsg.slice(0, 20) + '...' : errMsg;
            }
        }
    } catch (err) {
        console.error('Analysis error:', err);
        if (btn) {
            btn.disabled = true;
            btn.classList.remove('analyzing');
            const label = btn.querySelector('.btn-label');
            if (label) label.textContent = 'Error';
        }
    }
}

// ─── Trainer View ───────────────────────────────────────

function setupTrainerUI() {
    document.getElementById('btn-back').addEventListener('click', () => {
        showView('game-browser');
    });
    document.getElementById('btn-flip-board').addEventListener('click', () => {
        flipped = !flipped;
        renderBoard();
    });
    document.getElementById('btn-first').addEventListener('click', goToFirstMove);
    document.getElementById('btn-prev').addEventListener('click', goToPrevMove);
    document.getElementById('btn-next').addEventListener('click', goToNextMove);
    document.getElementById('btn-last').addEventListener('click', goToLastMove);
    document.getElementById('btn-next-blunder').addEventListener('click', goToNextBlunder);
    document.getElementById('btn-continue-line').addEventListener('click', continueAlternateLine);
    document.getElementById('btn-back-to-game').addEventListener('click', backToGameMove);

    // AI Coach button
    document.getElementById('btn-ai-summary').addEventListener('click', generateAiSummary);

    // Keyboard navigation: left/right arrows in trainer view
    document.addEventListener('keydown', (e) => {
        const trainerView = document.getElementById('trainer-view');
        if (!trainerView.classList.contains('active')) return;
        if (e.key === 'ArrowLeft') { goToPrevMove(); e.preventDefault(); }
        if (e.key === 'ArrowRight') { goToNextMove(); e.preventDefault(); }
    });
}

function openTrainer(gameId) {
    showView('trainer-view');
    resetState();

    fetch(`/api/game/${gameId}`)
        .then(r => r.json())
        .then(data => {
            currentGame = data.game;
            analysisData = data;
            moves = data.moves;
            boardState = data.fen_start;

            // Setup game info
            const $info = document.getElementById('game-info');
            $info.innerHTML = `${currentGame.white} vs ${currentGame.black} · ${currentGame.result}`;

            // Default flip: if user played black, show board from black's perspective
            if (currentGame.user_color === 'b') {
                flipped = true;
            }

            renderBoard();
            renderMoveList();
            updateCommentary(null, 0);

            // Check for cached AI summary
            fetch(`/api/summary/${gameId}`)
                .then(r => r.json())
                .then(data => {
                    if (data.summary) {
                        document.getElementById('summary-ai-text').textContent = data.summary;
                        document.getElementById('summary-ai-text').className = 'summary-ai-text';
                        document.getElementById('summary-ai').style.display = 'block';
                    }
                })
                .catch(() => {});
        })
        .catch(err => {
            console.error('Failed to load game:', err);
            document.getElementById('summary-ai').style.display = 'none';
            document.getElementById('summary-ai-text').textContent = '';
            alert('Failed to load game. Check console.');
        });
}

function showView(viewId) {
    document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
    document.getElementById(viewId).classList.add('active');
}

function resetState() {
    currentGame = null;
    analysisData = null;
    moves = [];
    currentMoveIndex = -1;
    isDiverged = false;
    divergedFen = null;
    divergedMoveIndex = -1;
    selectedSquare = null;
    flipped = false;
    document.getElementById('divergence-actions').style.display = 'none';
    // Clear any stale AI summary from a previous game
    document.getElementById('summary-ai').style.display = 'none';
    document.getElementById('summary-ai-text').textContent = '';
    isAlternateLine = false;
    lastGameIndex = -1;
}

// ─── Board Rendering ────────────────────────────────────

const PIECES = {
    'K': '♔', 'Q': '♕', 'R': '♖', 'B': '♗', 'N': '♘', 'P': '♙',
    'k': '♚', 'q': '♛', 'r': '♜', 'b': '♝', 'n': '♞', 'p': '♟'
};

function renderBoard() {
    const $board = document.getElementById('board-grid');
    const board = parseFen(boardState);
    let html = '';

    for (let r = 0; r < 8; r++) {
        for (let f = 0; f < 8; f++) {
            // Map visual position to standard chess square
            const stdF = flipped ? 7 - f : f;
            const stdR = flipped ? 7 - r : r;
            const stdSquare = 'abcdefgh'[stdF] + '87654321'[stdR];
            const isLight = (f + r) % 2 === 0;
            const piece = board[stdSquare] || '';
            const pieceClass = piece ? (piece === piece.toUpperCase() ? 'piece-white' : 'piece-black') : '';
            const lightClass = isLight ? 'light' : 'dark';
            const isSelected = stdSquare === selectedSquare;
            const selClass = isSelected ? 'highlight-selected' : '';

            html += `<div class="square ${lightClass} ${selClass}" data-square="${stdSquare}">`;
            if (piece) html += `<span class="${pieceClass}">${PIECES[piece]}</span>`;
            html += '</div>';
        }
    }

    $board.innerHTML = html;

    // Add click handlers
    $board.querySelectorAll('.square').forEach(sq => {
        sq.addEventListener('click', () => handleSquareClick(sq.dataset.square));
    });
    clearArrows();
}

function parseFen(fen) {
    const board = {};
    const parts = fen.split(' ');
    const rows = parts[0].split('/');

    for (let r = 0; r < 8; r++) {
        let file = 0;
        for (const ch of rows[r]) {
            if (ch >= '1' && ch <= '8') {
                file += parseInt(ch);
            } else {
                board['abcdefgh'[file] + '87654321'[r]] = ch;
                file++;
            }
        }
    }
    return board;
}

// ─── Board Arrows ──────────────────────────────────────

function squareToPixel(square) {
    const SQ = 60;
    const file = square.charCodeAt(0) - 97;
    const rank = square.charCodeAt(1) - 49;
    if (flipped) {
        return { x: (7 - file) * SQ + SQ / 2, y: rank * SQ + SQ / 2 };
    }
    return { x: file * SQ + SQ / 2, y: (7 - rank) * SQ + SQ / 2 };
}

function drawArrow(fromSquare, toSquare, color) {
    const svg = document.getElementById('arrows-svg');
    if (!svg) return;
    const from = squareToPixel(fromSquare);
    const to = squareToPixel(toSquare);
    const dx = to.x - from.x;
    const dy = to.y - from.y;
    const len = Math.sqrt(dx * dx + dy * dy);
    const shorten = 14;
    if (len < shorten) return;
    const r2 = 1 - shorten / len;
    const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
    line.setAttribute('x1', from.x);
    line.setAttribute('y1', from.y);
    line.setAttribute('x2', from.x + dx * r2);
    line.setAttribute('y2', from.y + dy * r2);
    line.setAttribute('stroke', color === 'blue' ? 'rgba(59,130,246,0.8)' : 'rgba(34,197,94,0.8)');
    line.setAttribute('stroke-width', '4');
    line.setAttribute('stroke-linecap', 'round');
    line.setAttribute('marker-end', color === 'blue' ? 'url(#arrow-blue)' : 'url(#arrow-green)');
    svg.appendChild(line);
}

function clearArrows() {
    const svg = document.getElementById('arrows-svg');
    if (!svg) return;
    svg.querySelectorAll('line').forEach(l => l.remove());
}

function showArrowsForMove(moveData) {
    clearArrows();
    if (!moveData) return;
    if (moveData.uci && moveData.uci.length >= 4) {
        drawArrow(moveData.uci.slice(0, 2), moveData.uci.slice(2, 4), 'blue');
    }
    let bestUci = '';
    if (moveData.multipv && moveData.multipv.length > 0 && moveData.multipv[0].move_uci) {
        bestUci = moveData.multipv[0].move_uci;
    } else if (moveData.best_move_uci) {
        bestUci = moveData.best_move_uci;
    }
    if (bestUci && bestUci !== moveData.uci && bestUci.length >= 4) {
        drawArrow(bestUci.slice(0, 2), bestUci.slice(2, 4), 'green');
    }
}

// ─── Board Interaction ──────────────────────────────────

function handleSquareClick(square) {
    // Block clicks only while showing the divergence prompt, not during active alternate line play
    const divActions = document.getElementById('divergence-actions');
    if (divActions && divActions.style.display !== 'none' && isDiverged) return;

    if (selectedSquare) {
        // Click same piece again to deselect
        if (square === selectedSquare) {
            selectedSquare = null;
            renderBoard();
            return;
        }
        // Try to make a move
        const from = selectedSquare;
        const to = square;
        const move_uci = from + to;

        // Check if this is a legal move by promoting
        const board = parseFen(boardState);
        const piece = board[from];
        if (!piece) { selectedSquare = square; renderBoard(); return; }

        // Simple: just try to make the move
        sendMove(move_uci);
    } else {
        // Select a piece
        const piece = boardState.split(' ')[0];
        const parsed = parseFen(boardState);
        if (parsed[square]) {
            selectedSquare = square;
            renderBoard();
        }
    }
}

function sendMove(move_uci) {
    // Determine if this is the game's move or a divergence
    // currentMoveIndex is the last move shown. The next game move is at index+1.
    let isGameMove = false;
    const nextIdx = currentMoveIndex + 1;
    if (nextIdx >= 0 && nextIdx < moves.length) {
        const gameMove = moves[nextIdx];
        isGameMove = (gameMove.uci === move_uci);
    }

    fetch('/api/move', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            fen: boardState,
            move_uci,
            is_game_move: isGameMove,
            game_id: currentGame ? currentGame.id : '',
            move_index: nextIdx
        })
    })
    .then(r => r.json())
    .then(result => {
        if (!result.valid) {
            alert('Illegal move: ' + (result.error || ''));
            return;
        }

        boardState = result.fen_after;
        currentMoveIndex++;
        renderBoard();
        clearHighlights();
        selectedSquare = null;

        if (result.diverged) {
            lastGameIndex = currentMoveIndex;
            handleDivergence(result);
        } else {
            isDiverged = false;
            divergedFen = null;
            updateCommentary(null, result.eval_after_cp || 0);
        }

        renderMoveList();
    })
    .catch(err => {
        console.error('Error sending move:', err);
        alert('Failed to process move. Check console.');
    });
}

function clearHighlights() {
    document.querySelectorAll('.square.highlight-selected').forEach(sq => {
        sq.classList.remove('highlight-selected');
    });
}

function handleDivergence(result) {
    isDiverged = true;
    divergedFen = boardState;
    divergedMoveIndex = currentMoveIndex;

    // Only show the divergence prompt on the FIRST move off the game line
    if (!isAlternateLine) {
        document.getElementById('divergence-actions').style.display = 'flex';
    }
    updateCommentaryWithDivergence(result);

    // Use server-provided quality (computed from mover's perspective)
    let qualityText = '';
    if (result.quality === 'blunder') qualityText = 'Blunder';
    else if (result.quality === 'mistake') qualityText = 'Mistake';
    else if (result.quality === 'inaccuracy') qualityText = 'Inaccuracy';
    else if (result.mover_cost <= 10 && result.is_best_move) qualityText = 'Best!';

    // Auto-respond with engine's best move
    setTimeout(() => {
        fetch('/api/engine-respond', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ fen: boardState })
        })
        .then(r => r.json())
        .then(engineResp => {
            if (engineResp.error) return;
            boardState = engineResp.fen_after;
            renderBoard();
            renderMoveList();
            const textEl = document.getElementById('commentary-text');
            const evalStr = (engineResp.eval_cp / 100).toFixed(2);
            if (engineResp.game_over) {
                textEl.textContent = 'Game over.';
                document.getElementById('divergence-actions').style.display = 'none';
            } else {
                const prefix = isAlternateLine ? '' : 'Continue my line to keep playing.\n\n';
                var msg = `${prefix}Your move: ${result.move_notation} ${qualityText ? '(' + qualityText + ')' : ''}\nOpponent: ${engineResp.move_san} (${evalStr})`;
                // Show tactical findings from server
                if (result.tactical && result.tactical.length > 0) {
                    msg += '\n\n⚠ ' + result.tactical.map(function(f) { return '• ' + f; }).join('\n');
                }
                msg += '\n\nYour turn.';
                textEl.textContent = msg;
            }
        })
        .catch(() => {});
    }, 300);
}

function continueAlternateLine() {
    isAlternateLine = true;
    isDiverged = true;
    document.getElementById('divergence-actions').style.display = 'none';
}

function backToGameMove() {
    // Reset to the game position at the point of divergence
    if (lastGameIndex >= 0 && lastGameIndex < moves.length) {
        currentMoveIndex = lastGameIndex;
        boardState = moves[lastGameIndex].fen_before || moves[lastGameIndex].fen_after;
    } else if (moves.length > 0) {
        currentMoveIndex = 0;
        boardState = moves[0].fen_before;
    }
    isDiverged = false;
    isAlternateLine = false;
    divergedFen = null;
    lastGameIndex = -1;
    document.getElementById('divergence-actions').style.display = 'none';
    renderBoard();
    renderMoveList();
    if (currentMoveIndex >= 0) {
        updateCommentary(moves[currentMoveIndex], moves[currentMoveIndex].eval_after_cp || 0);
    } else {
        updateCommentary(null, 0);
    }
}

// ─── Navigation ─────────────────────────────────────────

function goToFirstMove() {
    if (moves.length === 0) return;
    currentMoveIndex = -1;
    isDiverged = false;
    divergedFen = null;
    boardState = moves[0].fen_before;
    renderBoard();
    renderMoveList();
    updateCommentary(null, moves[0].eval_before_cp || 0);
}

function goToPrevMove() {
    if (currentMoveIndex <= -1) return;
    currentMoveIndex--;
    isDiverged = false;
    divergedFen = null;

    const fen = currentMoveIndex >= 0 ? moves[currentMoveIndex].fen_after : moves[0].fen_before;
    boardState = fen;
    renderBoard();
    renderMoveList();

    if (currentMoveIndex >= 0) {
        updateCommentary(null, moves[currentMoveIndex].eval_after_cp || 0);
    } else {
        updateCommentary(null, 0);
    }
}

function goToNextMove() {
    if (!moves.length || currentMoveIndex >= moves.length - 1) return;
    currentMoveIndex++;
    isDiverged = false;
    divergedFen = null;

    const fen = moves[currentMoveIndex].fen_after;
    boardState = fen;
    renderBoard();
    renderMoveList();

    updateCommentary(moves[currentMoveIndex], moves[currentMoveIndex].eval_after_cp || 0);
}

function goToLastMove() {
    if (moves.length === 0) return;
    currentMoveIndex = moves.length - 1;
    isDiverged = false;
    divergedFen = null;

    boardState = moves[currentMoveIndex].fen_after;
    renderBoard();
    renderMoveList();
    updateCommentary(moves[currentMoveIndex], moves[currentMoveIndex].eval_after_cp || 0);
}

function goToNextBlunder() {
    // Jump to the next blunder or mistake after current position
    if (moves.length === 0) return;
    for (var i = currentMoveIndex + 1; i < moves.length; i++) {
        var q = moves[i].quality;
        if (q === 'blunder' || q === 'mistake' || q === 'inaccuracy') {
            currentMoveIndex = i;
            isDiverged = false;
            divergedFen = null;
            boardState = moves[i].fen_after;
            renderBoard();
            renderMoveList();
            updateCommentary(moves[i], moves[i].eval_after_cp || 0);
            // Scroll the move into view
            var entry = document.querySelector('.move-entry[data-index="' + i + '"]');
            if (entry) entry.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
            return;
        }
    }
    // No more blunders found — wrap around
    for (var i = 0; i <= currentMoveIndex; i++) {
        var q = moves[i].quality;
        if (q === 'blunder' || q === 'mistake' || q === 'inaccuracy') {
            currentMoveIndex = i;
            isDiverged = false;
            divergedFen = null;
            boardState = moves[i].fen_after;
            renderBoard();
            renderMoveList();
            updateCommentary(moves[i], moves[i].eval_after_cp || 0);
            return;
        }
    }
}

function resetToGameMoves() {
    currentMoveIndex = -1;
    isDiverged = false;
    divergedFen = null;
    document.getElementById('divergence-actions').style.display = 'none';

    if (moves.length > 0) {
        boardState = moves[0].fen_before;
        renderBoard();
        renderMoveList();
        updateCommentary(null, moves[0].eval_before_cp || 0);
    }
}

// ─── Move List Rendering (with tooltips) ───────────────

function renderMoveList() {
    const $list = document.getElementById('move-list');
    let html = '';

    for (let i = 0; i < moves.length; i++) {
        const move = moves[i];
        const isCurrent = i === currentMoveIndex;
        const q = move.quality;
        // Only highlight notable moves (not best/good/none)
        const qualityClass = (q && q !== 'best' && q !== 'good' && q !== 'excellent') ? `quality-${q}` :
                             (q === 'excellent') ? 'quality-excellent' :
                             move.is_brilliant ? 'quality-brilliant' :
                             move.is_great ? 'quality-great' : '';
        const currentClass = isCurrent ? 'current' : '';

        if (i % 2 === 0) {
            html += `<div class="move-number">${Math.floor(i / 2) + 1}.</div>`;
            html += renderMoveEntry(move, i, qualityClass, currentClass);

            if (i + 1 < moves.length && moves[i + 1].color === 'black') {
                const nextMove = moves[i + 1];
                const nq = nextMove.quality;
                const nextQuality = (nq && nq !== 'best' && nq !== 'good' && nq !== 'excellent') ? `quality-${nq}` :
                                    (nq === 'excellent') ? 'quality-excellent' :
                                    nextMove.is_brilliant ? 'quality-brilliant' :
                                    nextMove.is_great ? 'quality-great' : '';
                const nextCurrent = (i + 1) === currentMoveIndex ? 'current' : '';
                html += renderMoveEntry(nextMove, i + 1, nextQuality, nextCurrent);
            } else {
                html += '<div></div>';
            }
        }
    }

    $list.innerHTML = html;

    // Attach tooltip events
    $list.querySelectorAll('.move-entry').forEach(entry => {
        const idx = parseInt(entry.dataset.index);
        entry.addEventListener('mouseenter', (e) => showMoveTooltip(e, idx));
        entry.addEventListener('mouseleave', () => hideMoveTooltip());
        entry.addEventListener('click', () => jumpToMove(idx));
    });
}

function renderMoveEntry(move, index, qualityClass, currentClass) {
    const classes = ['move-entry', qualityClass, currentClass].filter(Boolean).join(' ');
    const showDot = move.quality && move.quality !== 'best' && move.quality !== 'good' ||
                    move.is_great || move.is_brilliant;
    const qDot = showDot ? `<span class="q-dot"></span>` : '';
    return `<div class="${classes}" data-index="${index}">${qDot}${escapeHtml(move.notation)}</div>`;
}

function showMoveTooltip(event, index) {
    hideMoveTooltip(); // Remove any existing tooltip

    const move = moves[index];
    if (!move) return;

    // Only show tooltip for non-best moves
    if (move.is_best_move) return;

    const tooltip = document.createElement('div');
    tooltip.className = 'move-tooltip';

    const delta = move.delta_cp || 0;
    const deltaStr = delta > 0 ? `+${(delta / 100).toFixed(2)}` : (delta / 100).toFixed(2);

    // Get best move from PV SAN (more reliable)
    let bestMove = '?';
    if (move.pv && move.pv.length > 0) {
        bestMove = move.pv[0].move;
    } else if (move.best_move_san) {
        bestMove = move.best_move_san;
    } else if (move.best_move_uci) {
        bestMove = sanFromUci(move.best_move_uci);
    }

    let html = `<div class="tt-label">Engine's best move</div>`;
    html += `<div class="tt-best">${bestMove}</div>`;
    html += `<div class="tt-label" style="margin-top:6px;">Your move</div>`;
    html += `<div class="tt-actual">${move.notation}</div>`;
    html += `<div class="tt-label" style="margin-top:6px;">Eval change</div>`;
    html += `<div class="tt-delta">${deltaStr}</div>`;

    if (move.pv && move.pv.length > 0) {
        const pvMoves = move.pv.slice(0, 5).map(p => p.move).join(' ');
        html += `<div class="tt-line" style="margin-top:6px;">Best line: ${pvMoves}</div>`;
    }

    // Show alternative moves from MultiPV
    if (move.multipv && move.multipv.length >= 2) {
        html += `<div class="tt-label" style="margin-top:8px;">Top alternatives</div>`;
        for (let i = 0; i < Math.min(move.multipv.length, 3); i++) {
            const alt = move.multipv[i];
            const isBest = i === 0;
            html += `<div style="font-size:0.78rem;${isBest?'color:#4ade80;':'color:#aaa;'}">${i+1}. ${alt.move} (${(alt.eval_cp/100).toFixed(2)})</div>`;
        }
    }

    // Show positional analysis
    if (move.positional && move.positional.length > 0) {
        html += '<div class="tt-label" style="margin-top:8px;">Why the best move is better</div>';
        html += '<div style="font-size:0.75rem;color:#93c5fd;">' + move.positional.map(function(r) { return '\u2713 ' + r; }).join('<br>') + '</div>';
    }

    // Show tactical findings
    if (move.tactical && move.tactical.length > 0) {
        html += '<div class="tt-label" style="margin-top:8px;">Missed tactics</div>';
        html += '<div style="font-size:0.75rem;color:#fca5a5;">' + move.tactical.map(function(t) { return '\u26a0 ' + t; }).join('<br>') + '</div>';
    }

    // Deep analysis badge
    if (move.deep_analyzed) {
        html += '<div style="margin-top:6px;font-size:0.7rem;color:#6ee7b7;">Deep analysis (depth 14+)</div>';
    }

    // Show arrows on hover
    showArrowsForMove(move);

    tooltip.innerHTML = html;

    // Position tooltip
    const rect = event.currentTarget.getBoundingClientRect();
    const listRect = event.currentTarget.closest('.move-list').getBoundingClientRect();
    tooltip.style.left = '100%';
    tooltip.style.top = '0';

    event.currentTarget.appendChild(tooltip);

    // Adjust if tooltip goes off-screen
    requestAnimationFrame(() => {
        const tRect = tooltip.getBoundingClientRect();
        if (tRect.right > listRect.right + 100) {
            tooltip.style.left = 'auto';
            tooltip.style.right = '100%';
        }
        if (tRect.bottom > listRect.bottom) {
            tooltip.style.top = 'auto';
            tooltip.style.bottom = '0';
        }
    });
}

function hideMoveTooltip() {
    const existing = document.querySelector('.move-tooltip');
    if (existing) existing.remove();
    // Clear arrows when tooltip closes (if not on a current move)
    if (currentMoveIndex < 0) {
        clearArrows();
    }
}

function sanFromUci(uci) {
    // Fast UCI to algebraic notation conversion for display.
    // Handles promotions and basic formatting. Full SAN (with disambiguation)
    // requires board context — use pv[].move instead when available.
    if (!uci || uci.length < 4) return '?';
    var from = uci.slice(0, 2);
    var to = uci.slice(2, 4);
    var promo = uci.length > 4 ? '=' + uci[4].toUpperCase() : '';
    return from + '-' + to + promo;
}

function jumpToMove(index) {
    currentMoveIndex = index;
    isDiverged = false;
    divergedFen = null;

    const fen = moves[index].fen_after;
    boardState = fen;
    renderBoard();
    renderMoveList();
    updateCommentary(moves[index], moves[index].eval_after_cp || 0);

    // Scroll the move into view
    const entry = document.querySelector(`.move-entry[data-index="${index}"]`);
    if (entry) entry.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}

// ─── Commentary ─────────────────────────────────────────

function updateCommentary(moveData, evalCp) {
    const formatted = formatEval(evalCp);
    document.getElementById('eval-score').textContent = formatted;

    // Show arrows on the board
    showArrowsForMove(moveData);

    // Quality badge
    let qualityLabel = '';
    let qualityClass = '';

    if (moveData && moveData.is_brilliant) {
        qualityLabel = 'Brilliant!';
        qualityClass = 'quality-brilliant';
    } else if (moveData && moveData.is_great) {
        qualityLabel = 'Great!';
        qualityClass = 'quality-great';
    } else if (moveData && moveData.quality === 'blunder') {
        qualityLabel = 'Blunder';
        qualityClass = 'quality-blunder';
    } else if (moveData && moveData.quality === 'mistake') {
        qualityLabel = 'Mistake';
        qualityClass = 'quality-mistake';
    } else if (moveData && moveData.quality === 'inaccuracy') {
        qualityLabel = 'Inaccuracy';
        qualityClass = 'quality-inaccuracy';
    } else if (moveData && moveData.quality === 'excellent') {
        qualityLabel = 'Excellent!';
        qualityClass = 'quality-excellent';
    }

    document.getElementById('eval-quality').textContent = qualityLabel;
    document.getElementById('eval-quality').className = qualityClass;

    // Show commentary for notable moves (mistakes + great + brilliant)
    let text = '';
    if (currentMoveIndex === -1) {
        text = 'Starting position. Click ▶ or use → arrow key to begin playing through the game.';
    } else if (moveData && moveData.is_brilliant) {
        const mpv = moveData.multipv || [];
        const gap = mpv.length >= 2 ? ((mpv[0].eval_cp - mpv[1].eval_cp) / 100).toFixed(2) : '?';
        text += `!! BRILLIANT!\n\n`;
        text += `${moveData.notation} — a stunning piece sacrifice!\n`;
        text += `The engine confirms this is the best move by ${gap}.\n`;
        if (mpv.length >= 2) {
            text += `\nAlternatives: ${mpv.slice(0, 3).map(p => `${p.move} (${(p.eval_cp/100).toFixed(2)})`).join(', ')}`;
        }
    } else if (moveData && moveData.is_great) {
        const mpv = moveData.multipv || [];
        text += `★ GREAT!\n\n`;
        text += `${moveData.notation} — the only good move in this position.\n`;
        if (mpv.length >= 2) {
            text += `\nAlternatives: ${mpv.slice(0, 3).map(p => `${p.move} (${(p.eval_cp/100).toFixed(2)})`).join(', ')}`;
        }
    } else if (moveData && moveData.quality && moveData.quality !== 'best' && moveData.quality !== 'good' && moveData.quality !== 'excellent') {
        const q = moveData.quality;
        const delta = moveData.delta_cp || 0;
        const deltaStr = delta > 0 ? `+${(delta / 100).toFixed(2)}` : (delta / 100).toFixed(2);

        let bestMove = '?';
        if (moveData.pv && moveData.pv.length > 0) {
            bestMove = moveData.pv[0].move;
        } else if (moveData.best_move_san) {
            bestMove = moveData.best_move_san;
        } else if (moveData.best_move_uci) {
            bestMove = sanFromUci(moveData.best_move_uci);
        }

        text += `⚠ ${q.toUpperCase()}\n\n`;
        text += `Your move: ${moveData.notation}\n`;
        text += `Engine: ${bestMove}\n`;
        text += `Cost: ${deltaStr}\n\n`;

        if (moveData.pv && moveData.pv.length > 0) {
            const pvMoves = moveData.pv.slice(0, 3).map(p => p.move).join(' ');
            text += 'Best line: ' + pvMoves;
        }

        // Show positional analysis
        if (moveData.positional && moveData.positional.length > 0) {
            text += '\n\nWhy ' + bestMove + ' is better:\n';
            text += moveData.positional.map(function(r) { return '\u2713 ' + r; }).join('\n');
        }

        // Show tactical findings
        if (moveData.tactical && moveData.tactical.length > 0) {
            text += '\n\nWhat you missed:\n';
            text += moveData.tactical.map(function(t) { return '\u26a0 ' + t; }).join('\n');
        }

        // Deep analysis indicator
        if (moveData.deep_analyzed) {
            text += '\n\n[Deep analysis at depth 14+]';
        }
    }
    // Normal moves: no commentary

    document.getElementById('commentary-text').textContent = text;
}

function updateCommentaryWithDivergence(result) {
    const formatted = formatEval(result.eval_after_your_move_cp || result.eval_after_cp || 0);
    document.getElementById('eval-score').textContent = formatted;

    let qualityText = '';
    if (result.your_eval_delta_cp) {
        const absDelta = Math.abs(result.your_eval_delta_cp);
        if (absDelta > 200) qualityText = 'Blunder';
        else if (absDelta > 100) qualityText = 'Mistake';
        else if (absDelta > 50) qualityText = 'Inaccuracy';
    }

    document.getElementById('eval-quality').textContent = qualityText;
    document.getElementById('eval-quality').className = qualityText ? `quality-${qualityText.toLowerCase()}` : '';

    let text = '';
    if (result.game_move_uci && result.your_move_uci) {
        const gameMoveNotation = moves[currentMoveIndex]?.notation || '???';
        text += `Game played: ${gameMoveNotation}\n`;
        text += `You played: ${result.your_move_san || '?'}\n\n`;

        if (result.eval_after_game_move_cp !== undefined) {
            text += `Game move eval: ${formatEval(result.eval_after_game_move_cp)}\n`;
            text += `Your move eval: ${formatted}\n`;
            text += `Delta: ${formatEval(result.your_eval_delta_cp || 0)}\n\n`;
        }

        if (qualityText) {
            text += `This was a ${qualityText.toLowerCase()}. The game's move maintained a better position.`;
        } else {
            text += 'Interesting choice — let\'s see how it plays out.';
        }
    }

    document.getElementById('commentary-text').textContent = text;
}

// ─── Game Summary ───────────────────────────────────────

function renderGameSummary() {
    if (!analysisData) return;

    const moves = analysisData.moves;
    const meta = analysisData.metadata;

    // Count qualities
    let blunders = 0, mistakes = 0, inaccuracies = 0, best = 0;
    const badMoves = [];

    moves.forEach(m => {
        if (m.is_best_move) {
            best++;
        } else if (m.quality === 'blunder') {
            blunders++;
            badMoves.push({ ...m, rank: 'blunder' });
        } else if (m.quality === 'mistake') {
            mistakes++;
            badMoves.push({ ...m, rank: 'mistake' });
        } else if (m.quality === 'inaccuracy') {
            inaccuracies++;
            badMoves.push({ ...m, rank: 'inaccuracy' });
        }
    });

    // Sort bad moves by absolute delta (worst first)
    badMoves.sort((a, b) => Math.abs(b.delta_cp) - Math.abs(a.delta_cp));

    // Stats cards
    const totalMoves = moves.length;
    const accuracy = totalMoves > 0 ? Math.round((best / totalMoves) * 100) : 0;
    const userColor = analysisData.game.user_color;
    const wasUser = userColor === 'w' ? meta.white : (userColor === 'b' ? meta.black : null);

    document.getElementById('summary-stats').innerHTML = `
        <div class="stat-card ${accuracy >= 70 ? 'good' : 'bad'}">
            <div class="stat-value">${accuracy}%</div>
            <div class="stat-label">Accuracy</div>
        </div>
        <div class="stat-card ${blunders > 0 ? 'bad' : 'good'}">
            <div class="stat-value">${blunders}</div>
            <div class="stat-label">Blunders</div>
        </div>
        <div class="stat-card ${mistakes > 0 ? 'bad' : 'good'}">
            <div class="stat-value">${mistakes}</div>
            <div class="stat-label">Mistakes</div>
        </div>
        <div class="stat-card ${inaccuracies > 0 ? 'bad' : 'good'}">
            <div class="stat-value">${inaccuracies}</div>
            <div class="stat-label">Inaccuracies</div>
        </div>
        <div class="stat-card good">
            <div class="stat-value">${best}</div>
            <div class="stat-label">Best Moves</div>
        </div>
        <div class="stat-card">
            <div class="stat-value">${totalMoves}</div>
            <div class="stat-label">Total Moves</div>
        </div>
    `;

    // Eval chart
    renderEvalChart(moves);

    // Mistakes list (top 10 worst)
    const topMistakes = badMoves.slice(0, 10);
    let mistakesHtml = `<h3>Biggest Mistakes (click to navigate)</h3>`;

    if (topMistakes.length === 0) {
        mistakesHtml += '<p style="color:#4ade80;">No mistakes detected! Great game.</p>';
    } else {
    topMistakes.forEach(m => {
        const deltaStr = m.delta_cp > 0 ? `+${(m.delta_cp / 100).toFixed(2)}` : (m.delta_cp / 100).toFixed(2);

        // Get best move from PV SAN (more reliable)
        let bestMove = '?';
        if (m.pv && m.pv.length > 0) {
            bestMove = m.pv[0].move;
        } else if (m.best_move_uci) {
            bestMove = sanFromUci(m.best_move_uci);
        }

        // Generate a human-readable explanation
        let explanation = '';
        if (m.quality === 'blunder') {
            explanation = `This blunder cost ${deltaStr} pawns of advantage. `;
        } else if (m.quality === 'mistake') {
            explanation = `This mistake cost ${deltaStr} pawns of advantage. `;
        } else {
            explanation = `This inaccuracy cost ${deltaStr} pawns of advantage. `;
        }

        mistakesHtml += `
            <div class="mistake-item" data-move-index="${moves.indexOf(m)}">
                <div class="mistake-header">
                    <span class="mistake-move">Move ${m.move_number}. ${m.notation}</span>
                    <span class="mistake-quality quality-${m.quality}">${m.quality}</span>
                </div>
                <div class="mistake-explanation">${explanation}</div>
                <div class="mistake-alternative">✦ Engine recommends: ${bestMove}</div>
            </div>
        `;
    });
    }

    document.getElementById('summary-mistakes').innerHTML = mistakesHtml;

    // Attach click handlers to mistake items
    document.querySelectorAll('.mistake-item').forEach(item => {
        item.addEventListener('click', () => {
            const idx = parseInt(item.dataset.moveIndex);
            // Switch to play tab and jump to that move
            switchTab('play');
            currentMoveIndex = idx;
            boardState = moves[idx].fen_after;
            renderBoard();
            renderMoveList();
            updateCommentary(moves[idx], moves[idx].eval_after_cp || 0);
        });
    });

    // Restore AI summary if already generated
    const aiText = document.getElementById('summary-ai-text');
    if (aiText && aiText.textContent && !aiText.textContent.includes('Analyzing the game')) {
        document.getElementById('summary-ai').style.display = 'block';
    }
}

function renderEvalChart(moves) {
    const canvas = document.getElementById('eval-chart');
    if (!canvas) return;

    const ctx = canvas.getContext('2d');
    const dpr = window.devicePixelRatio || 1;

    // Set actual canvas size (2x for retina)
    const rect = canvas.parentElement.getBoundingClientRect();
    canvas.width = rect.width * dpr - 64 * dpr; // subtract padding
    canvas.height = 200 * dpr;
    canvas.style.width = (rect.width - 32) + 'px';
    canvas.style.height = '200px';

    ctx.scale(dpr, dpr);
    const W = canvas.width / dpr;
    const H = canvas.height / dpr;

    // Clear
    ctx.clearRect(0, 0, W, H);

    // Extract eval points (eval_after for each move)
    const points = moves.map((m, i) => ({
        x: i,
        y: m.eval_after_cp || 0
    }));

    if (points.length === 0) return;

    // Find eval range
    let minEval = Infinity, maxEval = -Infinity;
    points.forEach(p => {
        if (p.y < minEval) minEval = p.y;
        if (p.y > maxEval) maxEval = p.y;
    });

    // Add padding
    const range = maxEval - minEval || 1;
    minEval -= range * 0.1;
    maxEval += range * 0.1;

    const padding = { top: 20, bottom: 30, left: 50, right: 20 };
    const chartW = W - padding.left - padding.right;
    const chartH = H - padding.top - padding.bottom;

    // Draw zero line
    const zeroY = padding.top + chartH * (1 - (0 - minEval) / (maxEval - minEval));
    ctx.strokeStyle = '#333';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padding.left, zeroY);
    ctx.lineTo(W - padding.right, zeroY);
    ctx.stroke();

    // Draw eval line
    const getX = (i) => padding.left + (i / (points.length - 1 || 1)) * chartW;
    const getY = (y) => padding.top + chartH * (1 - (y - minEval) / (maxEval - minEval));

    // Fill area under curve
    ctx.beginPath();
    ctx.moveTo(getX(0), zeroY);
    points.forEach((p, i) => ctx.lineTo(getX(p.x), getY(p.y)));
    ctx.lineTo(getX(points.length - 1), zeroY);
    ctx.closePath();

    const grad = ctx.createLinearGradient(0, 0, 0, H);
    grad.addColorStop(0, 'rgba(233, 69, 96, 0.3)');
    grad.addColorStop(0.5, 'rgba(255, 255, 255, 0.05)');
    grad.addColorStop(1, 'rgba(74, 222, 128, 0.3)');
    ctx.fillStyle = grad;
    ctx.fill();

    // Draw line
    ctx.beginPath();
    points.forEach((p, i) => {
        if (i === 0) ctx.moveTo(getX(p.x), getY(p.y));
        else ctx.lineTo(getX(p.x), getY(p.y));
    });
    ctx.strokeStyle = '#e94560';
    ctx.lineWidth = 2;
    ctx.stroke();

    // Draw dots at bad moves
    points.forEach((p, i) => {
        const m = moves[i];
        if (m && m.quality) {
            const color = m.quality === 'blunder' ? '#ff4444' :
                          m.quality === 'mistake' ? '#ff8800' : '#ffaa00';
            ctx.beginPath();
            ctx.arc(getX(p.x), getY(p.y), 4, 0, Math.PI * 2);
            ctx.fillStyle = color;
            ctx.fill();
            ctx.strokeStyle = '#000';
            ctx.lineWidth = 1;
            ctx.stroke();
        }
    });

    // Y-axis labels
    ctx.fillStyle = '#888';
    ctx.font = '11px monospace';
    ctx.textAlign = 'right';

    const steps = 5;
    for (let i = 0; i <= steps; i++) {
        const val = minEval + (maxEval - minEval) * (1 - i / steps);
        const y = padding.top + (chartH * i / steps);
        ctx.fillText((val / 100).toFixed(1), padding.left - 5, y + 4);

        ctx.strokeStyle = '#222';
        ctx.lineWidth = 0.5;
        ctx.beginPath();
        ctx.moveTo(padding.left, y);
        ctx.lineTo(W - padding.right, y);
        ctx.stroke();
    }

    // X-axis labels (every 10 moves)
    ctx.textAlign = 'center';
    for (let i = 0; i < points.length; i += 10) {
        const x = getX(i);
        ctx.fillText(`M${i + 1}`, x, H - 5);
    }

    // Title
    ctx.fillStyle = '#666';
    ctx.font = '10px sans-serif';
    ctx.textAlign = 'left';
    ctx.fillText('Evaluation over game', padding.left, 12);
}

// ─── AI Coach ─────────────────────────────────────────

async function generateAiSummary() {
    const btn = document.getElementById('btn-ai-summary');
    const textEl = document.getElementById('summary-ai-text');
    const boxEl = document.getElementById('summary-ai');
    const gameId = analysisData?.game?.id;
    if (!gameId) return;

    btn.disabled = true;
    btn.textContent = 'Thinking...';
    boxEl.style.display = 'block';
    textEl.textContent = 'Analyzing the game...';
    textEl.className = 'summary-ai-text loading';

    try {
        const resp = await fetch(`/api/summary/${gameId}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: '{}'
        });
        const data = await resp.json();
        if (data.summary) {
            textEl.textContent = data.summary;
            textEl.className = 'summary-ai-text';
        } else {
            textEl.textContent = data.error || 'Failed to generate summary';
            textEl.className = 'summary-ai-text';
        }
    } catch (err) {
        textEl.textContent = 'Error: ' + err.message;
        textEl.className = 'summary-ai-text';
    } finally {
        btn.disabled = false;
        btn.textContent = '\u2728 AI Coach';
    }
}

// ─── Utilities ──────────────────────────────────────────

function formatDate(dateStr) {
    if (!dateStr) return '';
    const parts = dateStr.split('.');
    if (parts.length === 3) {
        const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
                        'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
        const month = months[parseInt(parts[1]) - 1];
        return `${month} ${parseInt(parts[2])}, ${parts[0]}`;
    }
    return dateStr;
}

function formatEval(cp) {
    if (cp === null || cp === undefined) return '--';
    const sign = cp >= 0 ? '+' : '';
    return `${sign}${(cp / 100).toFixed(2)}`;
}

function escapeHtml(str) {
    if (!str) return '';
    return str.replace(/&/g, '&amp;')
              .replace(/</g, '&lt;')
              .replace(/>/g, '&gt;')
              .replace(/"/g, '&quot;');
}

function resetState() {
    currentGame = null;
    analysisData = null;
    moves = [];
    currentMoveIndex = -1;
    isDiverged = false;
    divergedFen = null;
    selectedSquare = null;
}
