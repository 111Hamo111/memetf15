import os
import time
from typing import Dict, List, Optional

import requests
from dotenv import load_dotenv


GECKO_BASE = "https://api.geckoterminal.com/api/v2"
SOLANA_NETWORK = "solana"
SOL_MINTS = {
    "So11111111111111111111111111111111111111112",  # WSOL
}


def get_env(name: str, required: bool = True, default: Optional[str] = None) -> str:
    value = os.getenv(name, default)
    if required and not value:
        raise RuntimeError(f"Missing required env var: {name}")
    return value or ""


def safe_float(value: Optional[str], default: float = 0.0) -> float:
    try:
        return float(value or default)
    except (TypeError, ValueError):
        return default


def fetch_json_with_retry(url: str, timeout: int = 20) -> Dict:
    max_attempts = int(safe_float(get_env("MAX_API_RETRIES", required=False, default="4"), 4))
    backoff = safe_float(get_env("BACKOFF_BASE_SECONDS", required=False, default="1.5"), 1.5)

    attempt = 0
    while True:
        attempt += 1
        response = requests.get(url, timeout=timeout)
        if response.status_code != 429:
            response.raise_for_status()
            return response.json()

        retry_after = response.headers.get("Retry-After")
        wait_seconds = safe_float(retry_after, default=backoff * attempt)
        time.sleep(max(1.0, wait_seconds))

        if attempt >= max_attempts:
            response.raise_for_status()


def pick_best_pool(token_ca: str) -> str:
    url = f"{GECKO_BASE}/networks/{SOLANA_NETWORK}/tokens/{token_ca}/pools?page=1"
    payload = fetch_json_with_retry(url)
    pools = payload.get("data", [])
    if not pools:
        raise RuntimeError("No pools found for this token CA.")

    def sort_key(pool: Dict) -> float:
        attrs = pool.get("attributes", {})
        volume_24h = attrs.get("volume_usd", {}).get("h24")
        reserve = attrs.get("reserve_in_usd")
        score = 0.0
        try:
            score += float(volume_24h or 0) * 10
        except (TypeError, ValueError):
            pass
        try:
            score += float(reserve or 0)
        except (TypeError, ValueError):
            pass
        return score

    best = sorted(pools, key=sort_key, reverse=True)[0]
    return best["id"].split("_", 1)[-1]


def get_recent_trades(pool_address: str) -> List[Dict]:
    url = f"{GECKO_BASE}/networks/{SOLANA_NETWORK}/pools/{pool_address}/trades"
    return fetch_json_with_retry(url).get("data", [])


def send_telegram_message(bot_token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {"chat_id": chat_id, "text": text}
    response = requests.post(url, json=payload, timeout=20)
    response.raise_for_status()


def parse_sol_amount(attributes: Dict) -> Optional[float]:
    from_token_address = attributes.get("from_token_address")
    to_token_address = attributes.get("to_token_address")
    from_token_amount = attributes.get("from_token_amount")
    to_token_amount = attributes.get("to_token_amount")

    if from_token_address in SOL_MINTS:
        try:
            return float(from_token_amount)
        except (TypeError, ValueError):
            return None

    if to_token_address in SOL_MINTS:
        try:
            return float(to_token_amount)
        except (TypeError, ValueError):
            return None

    # Backward compatibility for any payloads that still include base/quote fields.
    base = attributes.get("base_token_amount")
    quote = attributes.get("quote_token_amount")
    base_symbol = (attributes.get("base_token_symbol") or "").upper()
    quote_symbol = (attributes.get("quote_token_symbol") or "").upper()

    if base_symbol in {"SOL", "WSOL"}:
        try:
            return float(base)
        except (TypeError, ValueError):
            return None

    if quote_symbol in {"SOL", "WSOL"}:
        try:
            return float(quote)
        except (TypeError, ValueError):
            return None

    return None


def build_alert_text(token_ca: str, trade: Dict) -> Optional[str]:
    attrs = trade.get("attributes", {})
    trade_kind = (attrs.get("kind") or "").lower()
    if trade_kind not in {"buy", "sell"}:
        return None

    sol_amount = parse_sol_amount(attrs)
    if sol_amount is None:
        return None

    min_sol_alert = float(get_env("MIN_SOL_ALERT", required=False, default="0"))
    if sol_amount < min_sol_alert:
        return None

    return f"{trade_kind} {sol_amount:.4f} SOL\nCA: {token_ca}"


def run() -> None:
    load_dotenv()
    bot_token = get_env("TELEGRAM_BOT_TOKEN")
    chat_id = get_env("TELEGRAM_CHAT_ID")
    token_ca = get_env("TOKEN_CA")
    poll_interval = int(get_env("POLL_INTERVAL_SECONDS", required=False, default="5"))
    warning_cooldown = int(get_env("WARNING_COOLDOWN_SECONDS", required=False, default="300"))

    pool_address = pick_best_pool(token_ca)
    send_telegram_message(
        bot_token,
        chat_id,
        f"Started tracking token.\nCA: {token_ca}\nPool: {pool_address}",
    )

    seen_trade_ids = set()
    seen_trade_queue: List[str] = []
    first_pass = True
    last_warning_at = 0.0
    last_warning_text = ""

    while True:
        try:
            trades = get_recent_trades(pool_address)
            # API gives newest first, so iterate reverse for chronological alerts.
            for trade in reversed(trades):
                trade_id = trade.get("id")
                if not trade_id or trade_id in seen_trade_ids:
                    continue

                seen_trade_ids.add(trade_id)
                seen_trade_queue.append(trade_id)
                if first_pass:
                    continue

                alert_text = build_alert_text(token_ca, trade)
                if alert_text:
                    send_telegram_message(bot_token, chat_id, alert_text)

            first_pass = False
            # Prevent unbounded memory growth for long runs.
            if len(seen_trade_queue) > 5000:
                stale = seen_trade_queue[:2500]
                seen_trade_queue = seen_trade_queue[2500:]
                for trade_id in stale:
                    seen_trade_ids.discard(trade_id)
        except Exception as exc:
            err = f"Tracker warning: {type(exc).__name__}: {exc}"
            now = time.time()
            warning_changed = err != last_warning_text
            cooldown_passed = (now - last_warning_at) >= warning_cooldown
            if warning_changed or cooldown_passed:
                try:
                    send_telegram_message(bot_token, chat_id, err)
                    last_warning_at = now
                    last_warning_text = err
                except Exception:
                    pass

        time.sleep(poll_interval)


if __name__ == "__main__":
    run()
