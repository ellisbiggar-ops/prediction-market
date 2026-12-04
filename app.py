"""
Aussie Markets – Paper Prediction Market
Clean multi-user demo for portfolio / educational use.
No real money.
"""

import streamlit as st
import sqlite3
import pandas as pd
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import uuid
import time

DB_PATH = Path(__file__).parent / "aussie_markets.db"

# ─── Database ───────────────────────────────────────────────────────────────

def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


def init_db():
    conn = get_conn()
    c = conn.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            balance REAL DEFAULT 10000.0,
            is_bot INTEGER DEFAULT 0,
            created_at TEXT
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS markets (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            description TEXT,
            category TEXT,
            created_by TEXT,
            created_at TEXT,
            closes_at TEXT,
            resolved INTEGER DEFAULT 0,
            outcome TEXT,
            volume REAL DEFAULT 0
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            id TEXT PRIMARY KEY,
            market_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            side TEXT NOT NULL,
            price REAL NOT NULL,
            quantity REAL NOT NULL,
            filled REAL DEFAULT 0,
            status TEXT DEFAULT 'OPEN',
            created_at TEXT
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS trades (
            id TEXT PRIMARY KEY,
            market_id TEXT NOT NULL,
            buy_order_id TEXT,
            sell_order_id TEXT,
            price REAL NOT NULL,
            quantity REAL NOT NULL,
            buyer_id TEXT,
            seller_id TEXT,
            created_at TEXT
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS positions (
            user_id TEXT NOT NULL,
            market_id TEXT NOT NULL,
            yes_qty REAL DEFAULT 0,
            no_qty REAL DEFAULT 0,
            avg_yes_price REAL DEFAULT 0,
            avg_no_price REAL DEFAULT 0,
            PRIMARY KEY (user_id, market_id)
        )
    """)

    bot = c.execute("SELECT id FROM users WHERE username = 'market_maker'").fetchone()
    if not bot:
        bot_id = str(uuid.uuid4())
        c.execute(
            "INSERT INTO users (id, username, password_hash, balance, is_bot, created_at) VALUES (?, ?, ?, ?, 1, ?)",
            (bot_id, "market_maker", hash_password("bot"), 5_000_000.0,
             datetime.now(timezone.utc).isoformat())
        )
    else:
        bot_id = bot["id"]

    count = c.execute("SELECT COUNT(*) AS n FROM markets").fetchone()["n"]
    if count == 0:
        seeds = [
            ("Will the Sydney Kings win the NBL27 Championship?", "Resolves YES if Sydney Kings are 2026-27 NBL champions.", "Sports", "2027-04-05", 0.28),
            ("Will Melbourne Storm win the 2027 NRL Premiership?", "Resolves YES if Melbourne Storm win the 2027 NRL Grand Final.", "Sports", "2027-10-05", 0.22),
            ("Will Australia win the 2027 Cricket World Cup?", "Resolves YES if Australia are champions of the 2027 Men's Cricket World Cup.", "Sports", "2027-11-30", 0.18),
            ("Will the Australian All Ordinaries finish 2026 above 9,000?", "Resolves YES if All Ords closes >= 9,000 on last trading day of 2026.", "Economics", "2026-12-31", 0.55),
            ("Will the RBA cut the cash rate at least once in H1 2027?", "Resolves YES if RBA reduces the cash rate at any meeting Jan-Jun 2027.", "Economics", "2027-06-30", 0.62),
            ("Will Labor win the next Australian federal election?", "Resolves YES if the Australian Labor Party forms government after the next federal election.", "Politics", "2028-05-31", 0.48),
            ("Will Bitcoin trade above US$150,000 in 2027?", "Resolves YES if BTC/USD prints >= 150,000 on any major exchange before 1 Jan 2028.", "Economics", "2027-12-31", 0.35),
            ("Will Collingwood win the 2027 AFL Premiership?", "Resolves YES if Collingwood are 2027 AFL premiers.", "Sports", "2027-10-01", 0.12),
        ]
        for title, desc, cat, closes, mid in seeds:
            mid_id = str(uuid.uuid4())
            c.execute(
                """INSERT INTO markets (id, title, description, category, created_by, created_at, closes_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (mid_id, title, desc, cat, bot_id, datetime.now(timezone.utc).isoformat(), closes)
            )
            _seed_mm_quotes(c, bot_id, mid_id, mid_price=mid, spread=0.06, size=100)

    conn.commit()
    conn.close()


def _seed_mm_quotes(c, bot_id, market_id, mid_price=0.50, spread=0.06, size=50.0):
    yes_price = max(0.01, min(0.99, round(mid_price - spread / 2, 2)))
    no_price = max(0.01, min(0.99, round(mid_price + spread / 2, 2)))
    now = datetime.now(timezone.utc).isoformat()
    for side, price in [("YES", yes_price), ("NO", no_price)]:
        cost = price * size if side == "YES" else (1 - price) * size
        c.execute("UPDATE users SET balance = balance - ? WHERE id = ?", (cost, bot_id))
        oid = str(uuid.uuid4())
        c.execute(
            """INSERT INTO orders (id, market_id, user_id, side, price, quantity, filled, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, 0, 'OPEN', ?)""",
            (oid, market_id, bot_id, side, price, size, now)
        )


# ─── Auth ───────────────────────────────────────────────────────────────────

def create_user(username, password):
    conn = get_conn()
    try:
        uid = str(uuid.uuid4())
        conn.execute(
            "INSERT INTO users (id, username, password_hash, balance, created_at) VALUES (?, ?, ?, ?, ?)",
            (uid, username, hash_password(password), 10000.0, datetime.now(timezone.utc).isoformat())
        )
        conn.commit()
        return True, uid
    except sqlite3.IntegrityError:
        return False, "Username already taken"
    finally:
        conn.close()


def authenticate(username, password):
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM users WHERE username = ? AND password_hash = ? AND is_bot = 0",
        (username, hash_password(password))
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def get_user(user_id):
    conn = get_conn()
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_bot_id():
    conn = get_conn()
    row = conn.execute("SELECT id FROM users WHERE username = 'market_maker'").fetchone()
    conn.close()
    return row["id"] if row else None


# ─── Markets ────────────────────────────────────────────────────────────────

def create_market(title, description, category, created_by, closes_at):
    conn = get_conn()
    mid = str(uuid.uuid4())
    conn.execute(
        """INSERT INTO markets (id, title, description, category, created_by, created_at, closes_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (mid, title, description, category, created_by, datetime.now(timezone.utc).isoformat(), closes_at)
    )
    conn.commit()
    conn.close()
    return mid


def list_markets(include_resolved=False):
    conn = get_conn()
    q = "SELECT * FROM markets ORDER BY created_at DESC" if include_resolved else \
        "SELECT * FROM markets WHERE resolved = 0 ORDER BY created_at DESC"
    rows = conn.execute(q).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_market(market_id):
    conn = get_conn()
    row = conn.execute("SELECT * FROM markets WHERE id = ?", (market_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def resolve_market(market_id, outcome):
    conn = get_conn()
    market = conn.execute("SELECT * FROM markets WHERE id = ?", (market_id,)).fetchone()
    if not market or market["resolved"]:
        conn.close()
        return False, "Market not found or already resolved"
    conn.execute("UPDATE markets SET resolved = 1, outcome = ? WHERE id = ?", (outcome, market_id))
    for pos in conn.execute("SELECT * FROM positions WHERE market_id = ?", (market_id,)).fetchall():
        payout = 0.0
        if outcome == "YES" and pos["yes_qty"] > 0:
            payout = pos["yes_qty"]
        elif outcome == "NO" and pos["no_qty"] > 0:
            payout = pos["no_qty"]
        if payout > 0:
            conn.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (payout, pos["user_id"]))
    conn.execute("UPDATE orders SET status = 'CANCELLED' WHERE market_id = ? AND status = 'OPEN'", (market_id,))
    conn.commit()
    conn.close()
    return True, f"Resolved as {outcome}"


# ─── Trading ────────────────────────────────────────────────────────────────

def place_order(user_id, market_id, side, price, quantity):
    if not (0.01 <= price <= 0.99) or quantity <= 0:
        return False, "Invalid price or quantity"
    user = get_user(user_id)
    market = get_market(market_id)
    if not user or not market or market["resolved"]:
        return False, "Invalid user or market"
    cost = price * quantity if side == "YES" else (1 - price) * quantity
    if user["balance"] < cost:
        return False, f"Insufficient balance (need ${cost:.2f})"

    conn = get_conn()
    oid = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    conn.execute("UPDATE users SET balance = balance - ? WHERE id = ?", (cost, user_id))
    conn.execute(
        """INSERT INTO orders (id, market_id, user_id, side, price, quantity, filled, status, created_at)
           VALUES (?, ?, ?, ?, ?, ?, 0, 'OPEN', ?)""",
        (oid, market_id, user_id, side, price, quantity, now)
    )
    conn.commit()
    _match_orders(conn, market_id)
    conn.commit()
    conn.close()
    return True, oid


def _match_orders(conn, market_id):
    yes_orders = conn.execute(
        """SELECT * FROM orders WHERE market_id = ? AND side = 'YES' AND status = 'OPEN'
           ORDER BY price DESC, created_at ASC""", (market_id,)).fetchall()
    no_orders = conn.execute(
        """SELECT * FROM orders WHERE market_id = ? AND side = 'NO' AND status = 'OPEN'
           ORDER BY price ASC, created_at ASC""", (market_id,)).fetchall()

    for y in yes_orders:
        rem_y = y["quantity"] - y["filled"]
        if rem_y <= 0:
            continue
        for n in no_orders:
            rem_n = n["quantity"] - n["filled"]
            if rem_n <= 0:
                continue
            if y["price"] >= n["price"]:
                px = round((y["price"] + n["price"]) / 2, 4)
                qty = min(rem_y, rem_n)
                tid = str(uuid.uuid4())
                now = datetime.now(timezone.utc).isoformat()
                conn.execute(
                    """INSERT INTO trades (id, market_id, buy_order_id, sell_order_id, price, quantity,
                       buyer_id, seller_id, created_at) VALUES (?,?,?,?,?,?,?,?,?)""",
                    (tid, market_id, y["id"], n["id"], px, qty, y["user_id"], n["user_id"], now)
                )
                conn.execute("UPDATE orders SET filled = filled + ? WHERE id = ?", (qty, y["id"]))
                conn.execute("UPDATE orders SET filled = filled + ? WHERE id = ?", (qty, n["id"]))
                if y["filled"] + qty >= y["quantity"]:
                    conn.execute("UPDATE orders SET status = 'FILLED' WHERE id = ?", (y["id"],))
                if n["filled"] + qty >= n["quantity"]:
                    conn.execute("UPDATE orders SET status = 'FILLED' WHERE id = ?", (n["id"],))
                _update_position(conn, y["user_id"], market_id, "YES", qty, px)
                _update_position(conn, n["user_id"], market_id, "NO", qty, px)
                conn.execute("UPDATE markets SET volume = volume + ? WHERE id = ?", (qty, market_id))
                rem_y -= qty
                if rem_y <= 0:
                    break


def _update_position(conn, user_id, market_id, side, qty, price):
    row = conn.execute(
        "SELECT * FROM positions WHERE user_id = ? AND market_id = ?", (user_id, market_id)
    ).fetchone()
    if not row:
        conn.execute(
            """INSERT INTO positions (user_id, market_id, yes_qty, no_qty, avg_yes_price, avg_no_price)
               VALUES (?,?,?,?,?,?)""",
            (user_id, market_id,
             qty if side == "YES" else 0, qty if side == "NO" else 0,
             price if side == "YES" else 0, price if side == "NO" else 0)
        )
    else:
        if side == "YES":
            nq = row["yes_qty"] + qty
            avg = ((row["yes_qty"] * row["avg_yes_price"]) + qty * price) / nq if nq else 0
            conn.execute(
                "UPDATE positions SET yes_qty=?, avg_yes_price=? WHERE user_id=? AND market_id=?",
                (nq, avg, user_id, market_id)
            )
        else:
            nq = row["no_qty"] + qty
            avg = ((row["no_qty"] * row["avg_no_price"]) + qty * price) / nq if nq else 0
            conn.execute(
                "UPDATE positions SET no_qty=?, avg_no_price=? WHERE user_id=? AND market_id=?",
                (nq, avg, user_id, market_id)
            )


def get_order_book(market_id):
    conn = get_conn()
    yes = conn.execute(
        """SELECT price, SUM(quantity-filled) as qty FROM orders
           WHERE market_id=? AND side='YES' AND status='OPEN' AND (quantity-filled)>0
           GROUP BY price ORDER BY price DESC""", (market_id,)).fetchall()
    no = conn.execute(
        """SELECT price, SUM(quantity-filled) as qty FROM orders
           WHERE market_id=? AND side='NO' AND status='OPEN' AND (quantity-filled)>0
           GROUP BY price ORDER BY price ASC""", (market_id,)).fetchall()
    conn.close()
    return [dict(r) for r in yes], [dict(r) for r in no]


def get_best_prices(market_id):
    yes_book, no_book = get_order_book(market_id)
    best_yes = yes_book[0]["price"] if yes_book else None
    best_no = no_book[0]["price"] if no_book else None
    mid = None
    if best_yes is not None and best_no is not None:
        mid = round((best_yes + best_no) / 2, 3)
    elif best_yes is not None:
        mid = best_yes
    elif best_no is not None:
        mid = best_no
    return best_yes, best_no, mid


def get_trade_history(market_id, limit=60):
    conn = get_conn()
    rows = conn.execute(
        "SELECT price, quantity, created_at FROM trades WHERE market_id=? ORDER BY created_at ASC LIMIT ?",
        (market_id, limit)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_user_orders(user_id):
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM orders WHERE user_id=? ORDER BY created_at DESC", (user_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_user_positions(user_id):
    conn = get_conn()
    rows = conn.execute(
        """SELECT p.*, m.title, m.resolved, m.outcome
           FROM positions p JOIN markets m ON p.market_id = m.id WHERE p.user_id=?""",
        (user_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def cancel_order(order_id, user_id):
    conn = get_conn()
    order = conn.execute(
        "SELECT * FROM orders WHERE id=? AND user_id=? AND status='OPEN'", (order_id, user_id)
    ).fetchone()
    if not order:
        conn.close()
        return False, "Order not found"
    remaining = order["quantity"] - order["filled"]
    refund = order["price"] * remaining if order["side"] == "YES" else (1 - order["price"]) * remaining
    conn.execute("UPDATE orders SET status='CANCELLED' WHERE id=?", (order_id,))
    conn.execute("UPDATE users SET balance = balance + ? WHERE id=?", (refund, user_id))
    conn.commit()
    conn.close()
    return True, f"${refund:.2f} refunded"



def seed_demo_markets():
    """Insert the standard demo markets if they are not already present (by title)."""
    conn = get_conn()
    bot_id = get_bot_id()
    if not bot_id:
        conn.close()
        return False, "Market maker bot missing"

    existing = {r["title"] for r in conn.execute("SELECT title FROM markets").fetchall()}
    seeds = [
        ("Will the Sydney Kings win the NBL27 Championship?", "Resolves YES if Sydney Kings are 2026-27 NBL champions.", "Sports", "2027-04-05", 0.28),
        ("Will Melbourne Storm win the 2027 NRL Premiership?", "Resolves YES if Melbourne Storm win the 2027 NRL Grand Final.", "Sports", "2027-10-05", 0.22),
        ("Will Australia win the 2027 Cricket World Cup?", "Resolves YES if Australia are champions of the 2027 Men's Cricket World Cup.", "Sports", "2027-11-30", 0.18),
        ("Will the Australian All Ordinaries finish 2026 above 9,000?", "Resolves YES if All Ords closes >= 9,000 on last trading day of 2026.", "Economics", "2026-12-31", 0.55),
        ("Will the RBA cut the cash rate at least once in H1 2027?", "Resolves YES if RBA reduces the cash rate at any meeting Jan-Jun 2027.", "Economics", "2027-06-30", 0.62),
        ("Will Labor win the next Australian federal election?", "Resolves YES if the Australian Labor Party forms government after the next federal election.", "Politics", "2028-05-31", 0.48),
        ("Will Bitcoin trade above US$150,000 in 2027?", "Resolves YES if BTC/USD prints >= 150,000 on any major exchange before 1 Jan 2028.", "Economics", "2027-12-31", 0.35),
        ("Will Collingwood win the 2027 AFL Premiership?", "Resolves YES if Collingwood are 2027 AFL premiers.", "Sports", "2027-10-01", 0.12),
    ]
    added = 0
    c = conn.cursor()
    for title, desc, cat, closes, mid in seeds:
        if title in existing:
            continue
        mid_id = str(uuid.uuid4())
        c.execute(
            """INSERT INTO markets (id, title, description, category, created_by, created_at, closes_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (mid_id, title, desc, cat, bot_id, datetime.now(timezone.utc).isoformat(), closes)
        )
        _seed_mm_quotes(c, bot_id, mid_id, mid_price=mid, spread=0.06, size=100)
        added += 1
    conn.commit()
    conn.close()
    return True, f"Added {added} demo market(s)" if added else "All demo markets already present"


def run_market_maker(market_id, mid_price=0.50, spread=0.05, size=80.0, levels=3, level_gap=0.02):
    """Post multi-level two-sided liquidity around mid_price."""
    bot_id = get_bot_id()
    if not bot_id:
        return False, "Bot missing"
    conn = get_conn()
    for o in conn.execute(
        "SELECT id, side, price, quantity, filled FROM orders WHERE market_id=? AND user_id=? AND status='OPEN'",
        (market_id, bot_id)
    ).fetchall():
        rem = o["quantity"] - o["filled"]
        refund = o["price"] * rem if o["side"] == "YES" else (1 - o["price"]) * rem
        conn.execute("UPDATE orders SET status='CANCELLED' WHERE id=?", (o["id"],))
        conn.execute("UPDATE users SET balance = balance + ? WHERE id=?", (refund, bot_id))
    conn.commit()
    conn.close()

    posted = 0
    # Level 0 = tightest around mid; further levels step away
    for i in range(max(1, int(levels))):
        half = spread / 2 + i * level_gap
        yes_p = max(0.01, min(0.99, round(mid_price - half, 2)))
        no_p = max(0.01, min(0.99, round(mid_price + half, 2)))
        # Slightly larger size on outer levels
        lvl_size = size * (1 + 0.25 * i)
        ok1, _ = place_order(bot_id, market_id, "YES", yes_p, lvl_size)
        ok2, _ = place_order(bot_id, market_id, "NO", no_p, lvl_size)
        if ok1:
            posted += 1
        if ok2:
            posted += 1
    if posted:
        return True, f"MM posted {posted} quotes across {levels} level(s) around {mid_price:.2f}"
    return False, "MM failed"


# ─── UI ─────────────────────────────────────────────────────────────────────

st.set_page_config(page_title="Aussie Markets", page_icon="🇦🇺", layout="wide", initial_sidebar_state="collapsed")

st.markdown("""
<style>
  .block-container { padding-top: 1.2rem; padding-bottom: 2rem; max-width: 980px; }
  /* Header */
  .am-header {
    display: flex; justify-content: space-between; align-items: center;
    padding-bottom: 0.75rem; margin-bottom: 1rem;
    border-bottom: 1px solid #e5e7eb;
  }
  .am-logo { font-size: 1.35rem; font-weight: 700; color: #0f172a; letter-spacing: -0.02em; }
  .am-sub { font-size: 0.75rem; color: #94a3b8; font-weight: 500; }
  .am-balance {
    background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px;
    padding: 8px 14px; font-size: 0.9rem; font-weight: 600; color: #0f172a;
  }
  /* Market card */
  .mkt-card {
    background: #fff; border: 1px solid #e5e7eb; border-radius: 14px;
    padding: 18px 20px; margin-bottom: 14px;
    transition: box-shadow 0.15s;
  }
  .mkt-card:hover { box-shadow: 0 4px 16px rgba(0,0,0,0.06); }
  .mkt-title { font-size: 1.05rem; font-weight: 650; color: #0f172a; line-height: 1.35; margin-bottom: 6px; }
  .mkt-meta { font-size: 0.78rem; color: #94a3b8; margin-bottom: 12px; }
  .prob-big {
    font-size: 2.1rem; font-weight: 700; color: #0f172a;
    letter-spacing: -0.03em; line-height: 1;
  }
  .prob-label { font-size: 0.7rem; color: #94a3b8; font-weight: 500; text-transform: uppercase; letter-spacing: 0.04em; }
  .btn-yes {
    background: #10b981 !important; color: white !important; border: none !important;
    font-weight: 650 !important; border-radius: 10px !important;
  }
  .btn-no {
    background: #ef4444 !important; color: white !important; border: none !important;
    font-weight: 650 !important; border-radius: 10px !important;
  }
  div[data-testid="stMetric"] {
    background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px; padding: 10px 14px;
  }
  hr { border: none; border-top: 1px solid #f1f5f9; margin: 0.6rem 0; }
</style>
""", unsafe_allow_html=True)

init_db()

if "user" not in st.session_state:
    st.session_state.user = None
if "selected_market" not in st.session_state:
    st.session_state.selected_market = None


def login_page():
    st.markdown("""
    <div style="text-align:center; padding: 2.5rem 0 1rem;">
      <div style="font-size:1.8rem; font-weight:700; color:#0f172a;">🇦🇺 Aussie Markets</div>
      <div style="color:#94a3b8; font-size:0.95rem; margin-top:6px;">Paper prediction market · No real money</div>
    </div>
    """, unsafe_allow_html=True)

    c1, c2, c3 = st.columns([1, 1.4, 1])
    with c2:
        tab1, tab2 = st.tabs(["Login", "Register"])
        with tab1:
            with st.form("login"):
                u = st.text_input("Username")
                p = st.text_input("Password", type="password")
                if st.form_submit_button("Log in", use_container_width=True):
                    user = authenticate(u, p)
                    if user:
                        st.session_state.user = user
                        st.rerun()
                    else:
                        st.error("Invalid credentials")
        with tab2:
            with st.form("reg"):
                u = st.text_input("Username", key="ru")
                p = st.text_input("Password", type="password", key="rp")
                if st.form_submit_button("Create account", use_container_width=True):
                    if len(u) < 3 or len(p) < 4:
                        st.error("Username ≥ 3, password ≥ 4")
                    else:
                        ok, msg = create_user(u, p)
                        if ok:
                            st.success("Account created — $10,000 paper balance. Log in.")
                        else:
                            st.error(msg)

    st.markdown("""
    <div style="max-width:480px; margin:2rem auto 0; color:#64748b; font-size:0.88rem; text-align:center; line-height:1.55;">
      Trade YES / NO contracts on real-world events. Prices are probabilities (1¢–99¢).
      Winning contracts pay $1.00 at resolution. This is a multi-user paper demo.
    </div>
    """, unsafe_allow_html=True)


def header(user):
    st.markdown(f"""
    <div class="am-header">
      <div>
        <div class="am-logo">🇦🇺 Aussie Markets</div>
        <div class="am-sub">PAPER TRADING · DEMO</div>
      </div>
      <div class="am-balance">${user['balance']:,.2f}</div>
    </div>
    """, unsafe_allow_html=True)


def main_app():
    user = get_user(st.session_state.user["id"])
    st.session_state.user = user
    header(user)

    tabs = st.tabs(["Markets", "Portfolio", "How it works", "Create", "Admin"])

    with tabs[0]:
        show_markets_list()
    with tabs[1]:
        show_portfolio()
    with tabs[2]:
        show_how_it_works()
    with tabs[3]:
        show_create()
    with tabs[4]:
        show_admin()

    st.markdown("")
    if st.button("Log out", key="logout"):
        st.session_state.user = None
        st.session_state.selected_market = None
        st.rerun()


def show_markets_list():
    markets = list_markets()
    if not markets:
        st.info("No open markets yet. Go to Admin → Load demo markets.")
        return

    # If user clicked Yes/No, show trade panel at the TOP so it's obvious
    if st.session_state.selected_market:
        render_trade_panel(st.session_state.selected_market)
        st.markdown("---")

    # Category filter
    cats = ["All"] + sorted(set(m["category"] for m in markets))
    cat = st.radio("Category", cats, horizontal=True, label_visibility="collapsed")

    for m in markets:
        if cat != "All" and m["category"] != cat:
            continue
        best_yes, best_no, mid = get_best_prices(m["id"])
        prob = mid if mid is not None else (best_yes or 0.5)

        # Card layout via columns
        with st.container():
            col_prob, col_info, col_trade = st.columns([0.9, 2.4, 1.6])

            with col_prob:
                st.markdown(
                    f'<div class="prob-label">Chance</div>'
                    f'<div class="prob-big">{prob:.0%}</div>',
                    unsafe_allow_html=True
                )

            with col_info:
                st.markdown(f'<div class="mkt-title">{m["title"]}</div>', unsafe_allow_html=True)
                meta = f'{m["category"]} · Vol {m["volume"]:.0f} · Closes {m["closes_at"][:10] if m["closes_at"] else "—"}'
                st.markdown(f'<div class="mkt-meta">{meta}</div>', unsafe_allow_html=True)
                if m["description"]:
                    st.caption(m["description"][:120] + ("…" if len(m["description"]) > 120 else ""))

            with col_trade:
                yes_px = best_yes if best_yes is not None else (mid or 0.50)
                no_px = (1 - best_no) if best_no is not None else (1 - (mid or 0.50))
                # Display prices as cents-style
                y1, y2 = st.columns(2)
                with y1:
                    if st.button(f"Yes {yes_px*100:.0f}¢", key=f"y_{m['id']}", use_container_width=True):
                        st.session_state.selected_market = m["id"]
                        st.session_state.trade_side = "YES"
                        st.session_state.trade_price = float(yes_px)
                        st.rerun()
                with y2:
                    if st.button(f"No {no_px*100:.0f}¢", key=f"n_{m['id']}", use_container_width=True):
                        st.session_state.selected_market = m["id"]
                        st.session_state.trade_side = "NO"
                        # store YES-equivalent for NO order
                        st.session_state.trade_price = float(best_no if best_no is not None else (mid or 0.50))
                        st.rerun()

            st.markdown("<hr>", unsafe_allow_html=True)


def render_trade_panel(market_id):
    m = get_market(market_id)
    if not m:
        return
    best_yes, best_no, mid = get_best_prices(market_id)
    side = st.session_state.get("trade_side", "YES")
    default_price = st.session_state.get("trade_price", mid or 0.50)

    st.info(f"Placing order on: **{m['title']}**")
    st.caption("Adjust side, price and size, then click Submit. Scroll up if you don't see this panel.")

    c1, c2 = st.columns([1.2, 1])
    with c1:
        st.markdown("**Place order**")
        side = st.radio("Side", ["YES", "NO"], index=0 if side == "YES" else 1, horizontal=True, key="panel_side")
        price = st.slider("Limit price", 0.01, 0.99, float(default_price), 0.01, key="panel_price")
        qty = st.number_input("Contracts", min_value=1.0, value=10.0, step=1.0, key="panel_qty")
        cost = price * qty if side == "YES" else (1 - price) * qty
        dec = (1 / price) if side == "YES" and price > 0 else (1 / (1 - price) if price < 1 else 0)
        st.caption(f"Cost **${cost:.2f}** · Implied odds **{dec:.2f}**")
        b1, b2 = st.columns(2)
        with b1:
            if st.button("Submit", type="primary", use_container_width=True):
                ok, msg = place_order(st.session_state.user["id"], market_id, side, price, qty)
                if ok:
                    st.success("Order placed")
                    time.sleep(0.3)
                    st.rerun()
                else:
                    st.error(msg)
        with b2:
            if st.button("Close", use_container_width=True):
                st.session_state.selected_market = None
                st.rerun()

    with c2:
        st.markdown("**Order book**")
        yes_book, no_book = get_order_book(market_id)
        ob1, ob2 = st.columns(2)
        with ob1:
            st.caption("YES")
            if yes_book:
                df = pd.DataFrame(yes_book)
                df["price"] = df["price"].map(lambda x: f"{x:.2f}")
                st.dataframe(df.rename(columns={"price": "Px", "qty": "Qty"}), hide_index=True, height=140, use_container_width=True)
            else:
                st.caption("—")
        with ob2:
            st.caption("NO")
            if no_book:
                df = pd.DataFrame(no_book)
                df["price"] = df["price"].map(lambda x: f"{x:.2f}")
                st.dataframe(df.rename(columns={"price": "Px", "qty": "Qty"}), hide_index=True, height=140, use_container_width=True)
            else:
                st.caption("—")

        trades = get_trade_history(market_id)
        if trades:
            st.caption("Price history")
            df = pd.DataFrame(trades)
            df["created_at"] = pd.to_datetime(df["created_at"])
            st.line_chart(df.set_index("created_at")[["price"]], height=120)


def show_portfolio():
    st.subheader("Positions")
    positions = get_user_positions(st.session_state.user["id"])
    if positions:
        rows = [{
            "Market": p["title"][:50],
            "YES": round(p["yes_qty"], 1),
            "Avg YES": f"{p['avg_yes_price']:.2f}" if p["yes_qty"] else "—",
            "NO": round(p["no_qty"], 1),
            "Avg NO": f"{p['avg_no_price']:.2f}" if p["no_qty"] else "—",
            "Status": p["outcome"] or ("Open" if not p["resolved"] else "—"),
        } for p in positions]
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    else:
        st.caption("No positions yet.")

    st.subheader("Open orders")
    orders = [o for o in get_user_orders(st.session_state.user["id"]) if o["status"] == "OPEN"]
    if orders:
        for o in orders:
            m = get_market(o["market_id"])
            title = m["title"][:45] if m else "?"
            c1, c2 = st.columns([5, 1])
            with c1:
                st.write(f"{title} · **{o['side']}** @ {o['price']:.2f} × {o['quantity']:.0f}")
            with c2:
                if st.button("Cancel", key=f"c_{o['id']}"):
                    ok, msg = cancel_order(o["id"], st.session_state.user["id"])
                    st.success(msg) if ok else st.error(msg)
                    time.sleep(0.25)
                    st.rerun()
    else:
        st.caption("No open orders.")



def show_how_it_works():
    st.subheader("How this prediction market works")
    st.markdown("""
**Binary contracts**  
Each market is a YES / NO question about a future event.

- **YES** pays **$1.00** if the event happens, **$0** otherwise  
- **NO** pays **$1.00** if the event does *not* happen, **$0** otherwise  

**Prices are probabilities**  
A YES price of **$0.65** means the market is implying about a **65%** chance.  
If you buy YES at $0.65 and it resolves YES, you receive $1.00 → profit $0.35.  
If it resolves NO, that contract is worth $0 → you lose the $0.65.

**Order book (peer-to-peer)**  
You place **limit orders** at a price you choose. Orders rest in the book until someone takes the other side.

- Buying YES at price p costs p per contract  
- Buying NO at YES-equivalent price p costs (1-p) per contract  
- A match occurs when a YES bid and a NO bid cross (YES price ≥ NO price)  
- The trade price becomes the latest signal of the market probability  

**Market maker bot**  
A bot posts two-sided quotes (multiple price levels) so the book is not empty. You can refresh quotes in **Admin**.

**Resolution**  
When the outcome is known, an admin resolves the market. Winning contracts pay $1.00; open orders are cancelled.

**This is paper trading only**  
Balances are virtual. No real money, no withdrawal, demo-level security. Built to demonstrate order-book mechanics, position tracking, and event resolution.
""")
    with st.expander("Example"):
        st.markdown("""
1. Market: “Will Team A win?” mid ≈ 40¢ YES  
2. You buy 10 YES at 40¢ → cost $4.00  
3. If Team A wins → you receive $10.00 (profit $6.00)  
4. If Team A loses → you receive $0 (loss $4.00)  
""")

def show_create():
    st.subheader("Create market")
    with st.form("create"):
        title = st.text_input("Question", placeholder="Will X happen by date Y?")
        desc = st.text_area("Resolution criteria")
        cat = st.selectbox("Category", ["Sports", "Politics", "Economics", "Other"])
        closes = st.date_input("Closes on")
        if st.form_submit_button("Create", use_container_width=True):
            if not title.strip():
                st.error("Title required")
            else:
                create_market(title.strip(), desc.strip(), cat, st.session_state.user["id"], closes.isoformat())
                st.success("Created")
                time.sleep(0.3)
                st.rerun()


def show_admin():
    st.subheader("Demo data")
    st.caption("Load the standard set of Aussie sports / politics / economics markets with starter liquidity.")
    if st.button("Load demo markets", use_container_width=True):
        ok, msg = seed_demo_markets()
        if ok:
            st.success(msg)
            time.sleep(0.4)
            st.rerun()
        else:
            st.error(msg)

    st.divider()
    st.subheader("Resolve market")
    markets = list_markets()
    if not markets:
        st.caption("No open markets.")
    else:
        opts = {m["title"]: m["id"] for m in markets}
        choice = st.selectbox("Market", list(opts.keys()))
        outcome = st.radio("Outcome", ["YES", "NO"], horizontal=True)
        if st.button("Resolve", type="primary"):
            ok, msg = resolve_market(opts[choice], outcome)
            st.success(msg) if ok else st.error(msg)
            time.sleep(0.3)
            st.rerun()

    st.divider()
    st.subheader("Market maker")
    if markets:
        opts = {m["title"]: m["id"] for m in markets}
        mm = st.selectbox("Market", list(opts.keys()), key="mm")
        _, _, cur = get_best_prices(opts[mm])
        mid = st.slider("Mid", 0.05, 0.95, float(cur or 0.5), 0.01)
        spread = st.slider("Spread", 0.02, 0.15, 0.05, 0.01)
        size = st.number_input("Size (base level)", 10.0, 200.0, 80.0, 10.0)
        levels = st.slider("Price levels", 1, 5, 3)
        if st.button("Refresh quotes", use_container_width=True):
            ok, msg = run_market_maker(opts[mm], mid, spread, size, levels=levels)
            st.success(msg) if ok else st.error(msg)
            time.sleep(0.3)
            st.rerun()


# ─── Entry ──────────────────────────────────────────────────────────────────

if st.session_state.user is None:
    login_page()
else:
    main_app()
