# Aussie Markets – Paper Prediction Market

A peer-to-peer paper prediction market built with Streamlit + SQLite.

**No real money.** Everyone starts with **$10,000** paper balance.

## Features

- User registration / login
- Create event markets (sports, politics, economics, etc.)
- Limit order book (YES / NO contracts priced 0.01–0.99)
- Continuous matching engine
- **Price history chart** (line chart of last trades)
- **Market maker bot** – posts two-sided liquidity around a mid-price
- Position tracking + average entry prices
- Cancel open orders (with refund)
- Market resolution + automatic payout to winners
- Cleaner UI styling

## How to run

### 1. Open a terminal

### 2. Go to the project folder
```bash
cd path/to/prediction_market
```
(Replace `path/to` with wherever you saved the folder.)

### 3. Install dependencies (first time only)
```bash
pip install -r requirements.txt
```
If you use a virtual environment:
```bash
python -m venv venv
source venv/bin/activate          # Mac / Linux
# or:  venv\Scripts\activate      # Windows
pip install -r requirements.txt
```

### 4. Start the app
```bash
streamlit run app.py
```

### 5. Open in browser
Streamlit will print a local URL, usually:
```
http://localhost:8501
```
Click it or paste it into your browser.

### First-time use
1. Click **Register** and create a username + password.
2. You start with $10,000 paper balance.
3. Create a market (or use an existing one).
4. Optionally go to **Admin / Tools** → **Market Maker Bot** to seed liquidity.
5. Place YES or NO orders and watch the order book + price chart update.

## Project structure
```
prediction_market/
├── app.py              # Full application
├── requirements.txt
├── README.md
└── aussie_markets.db   # Created automatically on first run
```

## Notes for CV / interviews
This is a clean, readable MVP focused on:
- Order book mechanics
- Matching logic
- Position and risk tracking
- Simple market-making
- Event resolution

It is **not** production-ready (no hardened auth, limited concurrency, no real-money compliance). Suitable as a demonstration of understanding prediction-market mechanics.
