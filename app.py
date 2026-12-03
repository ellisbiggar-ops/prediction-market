"""
Aussie Markets – Paper Prediction Market (Streamlit demo)
A peer-to-peer prediction market for educational / CV purposes.
No real money. All balances are virtual.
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

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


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
            created_at TEXT,
            FOREIGN KEY (market_id) REFERENCES markets(id),
            FOREIGN KEY (user_id) REFERENCES users(id)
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

    # Ensure market-maker bot exists
    bot = c.execute("SELECT id FROM users WHERE username = 'market_maker'").fetchone()
    if not bot:
        bot_id = str(uuid.uuid4())
        c.execute(
            "INSERT INTO users (id, username, password_hash, balance, is_bot, created_at) VALUES (?, ?, ?, ?, 1, ?)",
            (bot_id, "market_maker", hash_password("bot"), 1_000_000.0, datetime.now(timezone.utc).isoformat())
        )

    conn.commit()
    conn.close()


def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

def create_user(username: str, password: str):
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


def authenticate(username: str, password: str):
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM users WHERE username = ? AND password_hash = ? AND is_bot = 0",
        (username, hash_password(password))
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def get_user(user_id: str):
    conn = get_conn()
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_bot_id():
    conn = get_conn()
    row = conn.execute("SELECT id FROM users WHERE username = 'market_maker'").fetchone()
    conn.close()
    return row["id"] if row else None


# ---------------------------------------------------------------------------
# Markets
# ---------------------------------------------------------------------------

def create_market(title: str, description: str, category: str, created_by: str, closes_at: str):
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
    if include_resolved:
        rows = conn.execute("SELECT * FROM markets ORDER BY created_at DESC").fetchall()
    else:
        rows = conn.execute("SELECT * FROM markets WHERE resolved = 0 ORDER BY created_at DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_market(market_id: str):
    conn = get_conn()
    row = conn.execute("SELECT * FROM markets WHERE id = ?", (market_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def resolve_market(market_id: str, outcome: str):
    conn = get_conn()
    market = conn.execute("SELECT * FROM markets WHERE id = ?", (market_id,)).fetchone()
    if not market or market["resolved"]:
        conn.close()
        return False, "Market not found or already resolved"

    conn.execute("UPDATE markets SET resolved = 1, outcome = ? WHERE id = ?", (outcome, market_id))

    positions = conn.execute("SELECT * FROM positions WHERE market_id = ?", (market_id,)).fetchall()
    for pos in positions:
        payout = 0.0
        if outcome == "YES" and pos["yes_qty"] > 0:
            payout = pos["yes_qty"] * 1.0
        elif outcome == "NO" and pos["no_qty"] > 0:
            payout = pos["no_qty"] * 1.0
        if payout > 0:
            conn.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (payout, pos["user_id"]))

    conn.execute(
        "UPDATE orders SET status = 'CANCELLED' WHERE market_id = ? AND status = 'OPEN'",
        (market_id,)
    )
    conn.commit()
    conn.close()
    return True, f"Market resolved as {outcome}"


# ---------------------------------------------------------------------------
# Order book & matching
# ---------------------------------------------------------------------------

def place_order(user_id: str, market_id: str, side: str, price: float, quantity: float, is_bot=False):
    if price < 0.01 or price > 0.99:
        return False, "Price must be between 0.01 and 0.99"
    if quantity <= 0:
        return False, "Quantity must be positive"

    user = get_user(user_id)
    market = get_market(market_id)
    if not user or not market:
        return False, "User or market not found"
    if market["resolved"]:
        return False, "Market is already resolved"

    cost = price * quantity if side == "YES" else (1 - price) * quantity
    if user["balance"] < cost:
        return False, f"Insufficient balance (need ${cost:.2f})"

    conn = get_conn()
    order_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()

    conn.execute("UPDATE users SET balance = balance - ? WHERE id = ?", (cost, user_id))
    conn.execute(
        """INSERT INTO orders (id, market_id, user_id, side, price, quantity, filled, status, created_at)
           VALUES (?, ?, ?, ?, ?, ?, 0, 'OPEN', ?)""",
        (order_id, market_id, user_id, side, price, quantity, now)
    )
    conn.commit()
    _match_orders(conn, market_id)
    conn.commit()
    conn.close()
    return True, order_id


def _match_orders(conn, market_id: str):
    yes_orders = conn.execute(
        """SELECT * FROM orders WHERE market_id = ? AND side = 'YES' AND status = 'OPEN'
           ORDER BY price DESC, created_at ASC""",
        (market_id,)
    ).fetchall()

    no_orders = conn.execute(
        """SELECT * FROM orders WHERE market_id = ? AND side = 'NO' AND status = 'OPEN'
           ORDER BY price ASC, created_at ASC""",
        (market_id,)
    ).fetchall()

    for y_order in yes_orders:
        remaining_y = y_order["quantity"] - y_order["filled"]
        if remaining_y <= 0:
            continue

        for n_order in no_orders:
            remaining_n = n_order["quantity"] - n_order["filled"]
            if remaining_n <= 0:
                continue

            if y_order["price"] >= n_order["price"]:
                trade_price = round((y_order["price"] + n_order["price"]) / 2, 4)
                trade_qty = min(remaining_y, remaining_n)

                trade_id = str(uuid.uuid4())
                now = datetime.now(timezone.utc).isoformat()
                conn.execute(
                    """INSERT INTO trades (id, market_id, buy_order_id, sell_order_id, price, quantity,
                       buyer_id, seller_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (trade_id, market_id, y_order["id"], n_order["id"], trade_price, trade_qty,
                     y_order["user_id"], n_order["user_id"], now)
                )

                conn.execute("UPDATE orders SET filled = filled + ? WHERE id = ?", (trade_qty, y_order["id"]))
                conn.execute("UPDATE orders SET filled = filled + ? WHERE id = ?", (trade_qty, n_order["id"]))

                new_filled_y = y_order["filled"] + trade_qty
                new_filled_n = n_order["filled"] + trade_qty
                if new_filled_y >= y_order["quantity"]:
                    conn.execute("UPDATE orders SET status = 'FILLED' WHERE id = ?", (y_order["id"],))
                if new_filled_n >= n_order["quantity"]:
                    conn.execute("UPDATE orders SET status = 'FILLED' WHERE id = ?", (n_order["id"],))

                _update_position(conn, y_order["user_id"], market_id, "YES", trade_qty, trade_price)
                _update_position(conn, n_order["user_id"], market_id, "NO", trade_qty, trade_price)

                conn.execute("UPDATE markets SET volume = volume + ? WHERE id = ?", (trade_qty, market_id))

                remaining_y -= trade_qty
                if remaining_y <= 0:
                    break


def _update_position(conn, user_id: str, market_id: str, side: str, qty: float, price: float):
    row = conn.execute(
        "SELECT * FROM positions WHERE user_id = ? AND market_id = ?",
        (user_id, market_id)
    ).fetchone()

    if not row:
        yes_qty = qty if side == "YES" else 0
        no_qty = qty if side == "NO" else 0
        avg_yes = price if side == "YES" else 0
        avg_no = price if side == "NO" else 0
        conn.execute(
            """INSERT INTO positions (user_id, market_id, yes_qty, no_qty, avg_yes_price, avg_no_price)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (user_id, market_id, yes_qty, no_qty, avg_yes, avg_no)
        )
    else:
        if side == "YES":
            new_qty = row["yes_qty"] + qty
            new_avg = ((row["yes_qty"] * row["avg_yes_price"]) + (qty * price)) / new_qty if new_qty > 0 else 0
            conn.execute(
                "UPDATE positions SET yes_qty = ?, avg_yes_price = ? WHERE user_id = ? AND market_id = ?",
                (new_qty, new_avg, user_id, market_id)
            )
        else:
            new_qty = row["no_qty"] + qty
            new_avg = ((row["no_qty"] * row["avg_no_price"]) + (qty * price)) / new_qty if new_qty > 0 else 0
            conn.execute(
                "UPDATE positions SET no_qty = ?, avg_no_price = ? WHERE user_id = ? AND market_id = ?",
                (new_qty, new_avg, user_id, market_id)
            )


def get_order_book(market_id: str):
    conn = get_conn()
    yes = conn.execute(
        """SELECT price, SUM(quantity - filled) as qty FROM orders
           WHERE market_id = ? AND side = 'YES' AND status = 'OPEN' AND (quantity - filled) > 0
           GROUP BY price ORDER BY price DESC""",
        (market_id,)
    ).fetchall()
    no = conn.execute(
        """SELECT price, SUM(quantity - filled) as qty FROM orders
           WHERE market_id = ? AND side = 'NO' AND status = 'OPEN' AND (quantity - filled) > 0
           GROUP BY price ORDER BY price ASC""",
        (market_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in yes], [dict(r) for r in no]


def get_trade_history(market_id: str, limit: int = 50):
    conn = get_conn()
    rows = conn.execute(
        """SELECT price, quantity, created_at FROM trades
           WHERE market_id = ? ORDER BY created_at ASC LIMIT ?""",
        (market_id, limit)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_user_orders(user_id: str, market_id: str = None):
    conn = get_conn()
    if market_id:
        rows = conn.execute(
            "SELECT * FROM orders WHERE user_id = ? AND market_id = ? ORDER BY created_at DESC",
            (user_id, market_id)
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM orders WHERE user_id = ? ORDER BY created_at DESC",
            (user_id,)
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_user_positions(user_id: str):
    conn = get_conn()
    rows = conn.execute(
        """SELECT p.*, m.title, m.resolved, m.outcome
           FROM positions p JOIN markets m ON p.market_id = m.id
           WHERE p.user_id = ?""",
        (user_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def cancel_order(order_id: str, user_id: str):
    conn = get_conn()
    order = conn.execute(
        "SELECT * FROM orders WHERE id = ? AND user_id = ? AND status = 'OPEN'",
        (order_id, user_id)
    ).fetchone()
    if not order:
        conn.close()
        return False, "Order not found or not open"

    remaining = order["quantity"] - order["filled"]
    refund = order["price"] * remaining if order["side"] == "YES" else (1 - order["price"]) * remaining

    conn.execute("UPDATE orders SET status = 'CANCELLED' WHERE id = ?", (order_id,))
    conn.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (refund, user_id))
    conn.commit()
    conn.close()
    return True, f"Cancelled. ${refund:.2f} refunded."


# ---------------------------------------------------------------------------
# Market Maker Bot
# ---------------------------------------------------------------------------

def run_market_maker(market_id: str, mid_price: float = 0.50, spread: float = 0.04, size: float = 50.0):
    """
    Posts two-sided liquidity around a mid price.
    Cancels previous bot orders first, then posts new YES and NO quotes.
    """
    bot_id = get_bot_id()
    if not bot_id:
        return False, "Market maker bot not found"

    conn = get_conn()
    # Cancel existing open bot orders on this market
    open_orders = conn.execute(
        "SELECT id, side, price, quantity, filled FROM orders WHERE market_id = ? AND user_id = ? AND status = 'OPEN'",
        (market_id, bot_id)
    ).fetchall()
    for o in open_orders:
        remaining = o["quantity"] - o["filled"]
        refund = o["price"] * remaining if o["side"] == "YES" else (1 - o["price"]) * remaining
        conn.execute("UPDATE orders SET status = 'CANCELLED' WHERE id = ?", (o["id"],))
        conn.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (refund, bot_id))
    conn.commit()
    conn.close()

    yes_price = max(0.01, min(0.99, round(mid_price - spread / 2, 2)))
    no_price = max(0.01, min(0.99, round(mid_price + spread / 2, 2)))  # NO priced in YES-equivalent

    ok1, _ = place_order(bot_id, market_id, "YES", yes_price, size, is_bot=True)
    ok2, _ = place_order(bot_id, market_id, "NO", no_price, size, is_bot=True)

    if ok1 and ok2:
        return True, f"MM quotes posted: YES @ {yes_price:.2f} / NO @ {no_price:.2f} (size {size:.0f})"
    return False, "Failed to post one or more quotes"


# ---------------------------------------------------------------------------
# Streamlit UI
# ---------------------------------------------------------------------------

st.set_page_config(
    page_title="Aussie Markets",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom CSS for cleaner look
st.markdown("""
<style>
    .stApp { max-width: 1200px; margin: 0 auto; }
    div[data-testid="stMetric"] {
        background: #f8f9fa;
        border: 1px solid #e9ecef;
        border-radius: 8px;
        padding: 12px 16px;
    }
    .market-card {
        border: 1px solid #e0e0e0;
        border-radius: 10px;
        padding: 16px;
        margin-bottom: 12px;
        background: #ffffff;
    }
    h1, h2, h3 { font-weight: 600; }
</style>
""", unsafe_allow_html=True)

init_db()

if "user" not in st.session_state:
    st.session_state.user = None


def login_page():
    st.title("🇦🇺 Aussie Markets")
    st.caption("Paper prediction market · No real money · Demo for educational / CV use")

    col1, col2, col3 = st.columns([1, 2, 1])
    with col2:
        tab1, tab2 = st.tabs(["Login", "Register"])

        with tab1:
            with st.form("login_form"):
                username = st.text_input("Username")
                password = st.text_input("Password", type="password")
                submitted = st.form_submit_button("Login", use_container_width=True)
                if submitted:
                    user = authenticate(username, password)
                    if user:
                        st.session_state.user = user
                        st.rerun()
                    else:
                        st.error("Invalid username or password")

        with tab2:
            with st.form("register_form"):
                new_user = st.text_input("Choose username")
                new_pass = st.text_input("Choose password", type="password")
                submitted = st.form_submit_button("Create account", use_container_width=True)
                if submitted:
                    if len(new_user) < 3 or len(new_pass) < 4:
                        st.error("Username ≥ 3 chars, password ≥ 4 chars")
                    else:
                        ok, msg = create_user(new_user, new_pass)
                        if ok:
                            st.success("Account created – you start with $10,000 paper balance. Please log in.")
                        else:
                            st.error(msg)

    st.divider()
    st.markdown("""
    **What is this?**  
    A simple peer-to-peer prediction market where you trade YES/NO contracts on real-world events.
    Prices are probabilities (0.01–0.99). Winning contracts pay $1 at resolution.
    """)


def main_app():
    user = get_user(st.session_state.user["id"])
    st.session_state.user = user

    with st.sidebar:
        st.markdown(f"### {user['username']}")
        st.metric("Paper Balance", f"${user['balance']:,.2f}")
        if st.button("Logout", use_container_width=True):
            st.session_state.user = None
            st.rerun()
        st.divider()
        page = st.radio(
            "Navigate",
            ["Markets", "Create Market", "My Positions", "My Orders", "Admin / Tools"],
            label_visibility="collapsed"
        )

    if page == "Markets":
        show_markets()
    elif page == "Create Market":
        show_create_market()
    elif page == "My Positions":
        show_positions()
    elif page == "My Orders":
        show_orders()
    elif page == "Admin / Tools":
        show_admin()


def show_markets():
    st.header("Open Markets")
    markets = list_markets(include_resolved=False)

    if not markets:
        st.info("No open markets yet. Create one from the sidebar.")
        return

    for m in markets:
        with st.container():
            st.markdown(f"### {m['title']}")
            st.caption(f"{m['category']}  ·  Volume: {m['volume']:.0f}  ·  Closes: {m['closes_at'][:10] if m['closes_at'] else '—'}")
            if m["description"]:
                st.write(m["description"])

            col_book, col_trade, col_chart = st.columns([1.2, 1.2, 1.4])

            with col_book:
                st.markdown("**Order Book**")
                yes_book, no_book = get_order_book(m["id"])
                b1, b2 = st.columns(2)
                with b1:
                    st.markdown("YES bids")
                    if yes_book:
                        st.dataframe(
                            pd.DataFrame(yes_book).rename(columns={"price": "Price", "qty": "Qty"}),
                            hide_index=True, use_container_width=True, height=160
                        )
                    else:
                        st.caption("Empty")
                with b2:
                    st.markdown("NO bids")
                    if no_book:
                        st.dataframe(
                            pd.DataFrame(no_book).rename(columns={"price": "Price", "qty": "Qty"}),
                            hide_index=True, use_container_width=True, height=160
                        )
                    else:
                        st.caption("Empty")

            with col_trade:
                st.markdown("**Place Order**")
                side = st.radio("Side", ["YES", "NO"], horizontal=True, key=f"side_{m['id']}")
                price = st.slider("Price", 0.01, 0.99, 0.50, 0.01, key=f"price_{m['id']}")
                qty = st.number_input("Quantity", min_value=1.0, value=10.0, step=1.0, key=f"qty_{m['id']}")
                cost = price * qty if side == "YES" else (1 - price) * qty
                st.caption(f"Cost: **${cost:.2f}**")
                if st.button("Submit", key=f"submit_{m['id']}", use_container_width=True):
                    ok, msg = place_order(st.session_state.user["id"], m["id"], side, price, qty)
                    if ok:
                        st.success("Order placed")
                        time.sleep(0.4)
                        st.rerun()
                    else:
                        st.error(msg)

            with col_chart:
                st.markdown("**Price History**")
                trades = get_trade_history(m["id"], limit=100)
                if trades:
                    df = pd.DataFrame(trades)
                    df["created_at"] = pd.to_datetime(df["created_at"])
                    chart_df = df.set_index("created_at")[["price"]]
                    st.line_chart(chart_df, height=200)
                    last = trades[-1]["price"]
                    st.caption(f"Last trade: {last:.3f}")
                else:
                    st.caption("No trades yet — chart appears after the first match.")

            st.divider()


def show_create_market():
    st.header("Create Market")
    with st.form("create_market_form"):
        title = st.text_input("Market question", placeholder="Will the Melbourne Storm win the 2027 NRL premiership?")
        description = st.text_area("Description / resolution criteria")
        category = st.selectbox("Category", ["Sports", "Politics", "Economics", "Other"])
        closes = st.date_input("Closes on")
        submitted = st.form_submit_button("Create Market", use_container_width=True)
        if submitted:
            if not title.strip():
                st.error("Title required")
            else:
                create_market(
                    title.strip(),
                    description.strip(),
                    category,
                    st.session_state.user["id"],
                    closes.isoformat()
                )
                st.success("Market created")
                time.sleep(0.5)
                st.rerun()


def show_positions():
    st.header("My Positions")
    positions = get_user_positions(st.session_state.user["id"])
    if not positions:
        st.info("No positions yet.")
        return

    rows = []
    for p in positions:
        rows.append({
            "Market": p["title"],
            "YES qty": round(p["yes_qty"], 2),
            "Avg YES": round(p["avg_yes_price"], 3) if p["yes_qty"] else "—",
            "NO qty": round(p["no_qty"], 2),
            "Avg NO": round(p["avg_no_price"], 3) if p["no_qty"] else "—",
            "Resolved": "Yes" if p["resolved"] else "No",
            "Outcome": p["outcome"] or "—",
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)


def show_orders():
    st.header("My Orders")
    orders = get_user_orders(st.session_state.user["id"])
    if not orders:
        st.info("No orders yet.")
        return

    for o in orders:
        market = get_market(o["market_id"])
        title = market["title"] if market else o["market_id"][:8]
        col1, col2, col3 = st.columns([5, 2, 1])
        with col1:
            st.write(f"**{title}** · {o['side']} @ {o['price']:.2f} × {o['quantity']:.0f} (filled {o['filled']:.0f})")
        with col2:
            st.write(o["status"])
        with col3:
            if o["status"] == "OPEN":
                if st.button("Cancel", key=f"cancel_{o['id']}"):
                    ok, msg = cancel_order(o["id"], st.session_state.user["id"])
                    if ok:
                        st.success(msg)
                        time.sleep(0.3)
                        st.rerun()
                    else:
                        st.error(msg)


def show_admin():
    st.header("Admin / Tools")

    st.subheader("Resolve Market")
    st.caption("Anyone can resolve in this demo. In production this would be restricted / oracle-based.")
    markets = list_markets(include_resolved=False)
    if not markets:
        st.info("No open markets.")
    else:
        options = {f"{m['title']}": m["id"] for m in markets}
        choice = st.selectbox("Select market", list(options.keys()))
        outcome = st.radio("Outcome", ["YES", "NO"], horizontal=True)
        if st.button("Resolve Market", type="primary"):
            ok, msg = resolve_market(options[choice], outcome)
            if ok:
                st.success(msg)
                time.sleep(0.5)
                st.rerun()
            else:
                st.error(msg)

    st.divider()
    st.subheader("Market Maker Bot")
    st.caption("Posts two-sided liquidity around a chosen mid-price. Cancels previous bot quotes first.")
    if markets:
        mm_choice = st.selectbox("Market for MM", list(options.keys()), key="mm_select")
        mid = st.slider("Mid price", 0.05, 0.95, 0.50, 0.01)
        spread = st.slider("Spread", 0.02, 0.20, 0.04, 0.01)
        size = st.number_input("Size per side", min_value=5.0, value=50.0, step=5.0)
        if st.button("Post / Refresh MM Quotes"):
            ok, msg = run_market_maker(options[mm_choice], mid_price=mid, spread=spread, size=size)
            if ok:
                st.success(msg)
                time.sleep(0.4)
                st.rerun()
            else:
                st.error(msg)
    else:
        st.info("Create a market first.")


# ---------------------------------------------------------------------------
# Entry
# ---------------------------------------------------------------------------

if st.session_state.user is None:
    login_page()
else:
    main_app()
