"""Telegram bildirimleri (Bot API sendMessage, HTML biçim)."""
from __future__ import annotations

import html
import logging

import httpx

from .signals import Signal

log = logging.getLogger("telegram")

TF_NAMES = {"1": "1d", "3": "3d", "5": "5d", "15": "15d", "30": "30d", "60": "1s", "120": "2s",
            "240": "4s", "D": "1G", "1D": "1G", "W": "1H", "1W": "1H"}


def tf_name(tf: str) -> str:
    return TF_NAMES.get(tf, tf)


def fmt_price(x: float | None) -> str:
    if x is None:
        return "—"
    if abs(x) >= 1000:
        return f"{x:,.2f}".replace(",", " ")
    if abs(x) >= 1:
        return f"{x:.4f}".rstrip("0").rstrip(".")
    return f"{x:.6f}".rstrip("0").rstrip(".")


def _e(s: str) -> str:
    return html.escape(s or "", quote=False)


def format_entry(s: Signal) -> str:
    icon = "🪙" if s.direction == 1 else "🔱"
    strong = " +" if (s.score or 0) >= 70 else ""
    risk = abs((s.entry or 0) - (s.sl or 0))
    lines = [
        f"{icon} <b>{s.side_name}{strong}</b> • <b>{_e(s.ticker)}</b> • {tf_name(s.tf)}",
        f"Kurulum: {_e(s.setup)} • Rejim: {_e(s.regime)}",
        f"Skor: {s.score:.0f} • Delta verisi: {_e(s.data)} • Model: {_e(s.model)}" if s.score is not None else f"Model: {_e(s.model)}",
        "",
        f"🎫 Giriş (sinyal kapanışı): <code>{fmt_price(s.entry)}</code>",
        f"✘ SL: <code>{fmt_price(s.sl)}</code>  (1R = {fmt_price(risk)})",
        f"🎯 TP1: <code>{fmt_price(s.tp1)}</code>",
        f"🎯 TP2: <code>{fmt_price(s.tp2)}</code>",
        f"🎯 TP3: <code>{fmt_price(s.tp3)}</code>",
        "",
        f"<i>#{_e(s.id)}</i>",
    ]
    return "\n".join(lines)


def format_tp(s: Signal) -> str:
    n = s.event[-1]
    rem = f" • kalan pay %{s.remaining * 100:.0f}" if s.remaining is not None else ""
    return (f"🎯 <b>TP{n} geldi</b> • {_e(s.ticker)} {s.side_name} • {tf_name(s.tf)}{rem}\n"
            f"Güncel SL: <code>{fmt_price(s.sl)}</code>\n<i>#{_e(s.id)}</i>")


def format_exit(s: Signal) -> str:
    r = s.r_gross
    icon = "✅" if (r or 0) > 0 else "⛔" if (r or 0) < 0 else "➖"
    rtxt = f"{r:+.2f}R" if r is not None else "—"
    net = f" • net {s.r_net:+.2f}R" if s.r_net is not None and s.r_net != r else ""
    return (f"{icon} <b>Plan kapandı</b> • {_e(s.ticker)} {s.side_name} • {tf_name(s.tf)}\n"
            f"Sonuç: <b>{_e(s.reason)}</b> • {rtxt}{net}\n<i>#{_e(s.id)}</i>")


class Telegram:
    def __init__(self, token: str, chat_id: str, client: httpx.AsyncClient | None = None):
        self.token = token
        self.chat_id = chat_id
        self._client = client or httpx.AsyncClient(timeout=10)

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.chat_id)

    async def send(self, text: str) -> bool:
        if not self.enabled:
            log.info("Telegram kapalı, mesaj: %s", text.replace("\n", " | "))
            return False
        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        payload = {"chat_id": self.chat_id, "text": text, "parse_mode": "HTML",
                   "disable_web_page_preview": True}
        for attempt in (1, 2):
            try:
                r = await self._client.post(url, json=payload)
                if r.status_code == 200:
                    return True
                log.warning("Telegram yanıtı %s: %s", r.status_code, r.text[:200])
                if r.status_code < 500:
                    return False
            except httpx.HTTPError as exc:
                log.warning("Telegram hatası (deneme %s): %s", attempt, type(exc).__name__)
        return False

    async def aclose(self) -> None:
        await self._client.aclose()
