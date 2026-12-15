"""cTrader Open API için küçük asyncio istemcisi.

Bağlantı: TLS TCP (demo.ctraderapi.com / live.ctraderapi.com, port 5035).
Her ileti: 4 baytlık büyük-endian uzunluk + ProtoMessage (payloadType, payload, clientMsgId).
Bu yapı Spotware'in resmi OpenApiPy paketiyle aynıdır (Int32StringReceiver + ProtoMessage).
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import ssl
import struct
import uuid
from typing import Any, Awaitable, Callable

from .messages import OpenApiCommonMessages_pb2 as common
from .messages import OpenApiMessages_pb2 as oa

log = logging.getLogger("ctrader.client")

PORT = 5035
HEARTBEAT_EVERY = 10.0
MAX_FRAME = 15_000_000


def _build_registry() -> dict[int, type]:
    reg: dict[int, type] = {}
    for module in (common, oa):
        for name in dir(module):
            if not name.startswith("Proto"):
                continue
            klass = getattr(module, name)
            desc = getattr(klass, "DESCRIPTOR", None)
            if desc is None or not hasattr(desc, "fields_by_name"):
                continue
            if "payloadType" not in desc.fields_by_name:
                continue
            reg[klass().payloadType] = klass
    return reg


REGISTRY = _build_registry()
HEARTBEAT_TYPE = common.ProtoHeartbeatEvent().payloadType
ERROR_TYPES = (oa.ProtoOAErrorRes, common.ProtoErrorRes, oa.ProtoOAOrderErrorEvent)


class CTraderError(Exception):
    def __init__(self, code: str, description: str = ""):
        super().__init__(f"{code}: {description}" if description else code)
        self.code = code
        self.description = description


def error_from(msg: Any) -> CTraderError:
    return CTraderError(str(getattr(msg, "errorCode", "ERROR")), str(getattr(msg, "description", "")))


class _Waiter:
    def __init__(self, until: Callable[[Any], bool] | None):
        self.until = until
        self.future: asyncio.Future = asyncio.get_running_loop().create_future()
        self.seen: list[Any] = []

    def feed(self, msg: Any) -> None:
        if self.future.done():
            return
        self.seen.append(msg)
        if isinstance(msg, ERROR_TYPES):
            self.future.set_exception(error_from(msg))
        elif self.until is None or self.until(msg):
            self.future.set_result(msg)


EventHandler = Callable[[Any], Awaitable[None] | None]


class OpenApiClient:
    def __init__(self, host: str, port: int = PORT, on_event: EventHandler | None = None,
                 on_disconnect: Callable[[], Any] | None = None, use_ssl: bool = True):
        self.use_ssl = use_ssl
        self.host = host
        self.port = port
        self.on_event = on_event
        self.on_disconnect = on_disconnect
        self.connected = False
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._pending: dict[str, _Waiter] = {}
        self._tasks: list[asyncio.Task] = []
        self._event_tasks: set[asyncio.Task] = set()
        self._lock = asyncio.Lock()
        self._last_send = 0.0
        self.closed = asyncio.Event()

    async def connect(self, timeout: float = 20.0) -> None:
        if self.use_ssl:
            ctx = ssl.create_default_context()
            conn = asyncio.open_connection(self.host, self.port, ssl=ctx, server_hostname=self.host)
        else:  # yalnızca testler için
            conn = asyncio.open_connection(self.host, self.port)
        self._reader, self._writer = await asyncio.wait_for(conn, timeout)
        self.connected = True
        self.closed.clear()
        self._tasks = [asyncio.create_task(self._read_loop(), name="ctrader-read"),
                       asyncio.create_task(self._heartbeat_loop(), name="ctrader-heartbeat")]
        log.info("cTrader bağlantısı açıldı: %s:%s", self.host, self.port)

    async def close(self) -> None:
        for t in self._tasks:
            if t is not asyncio.current_task():
                t.cancel()
        if self._writer is not None:
            try:
                self._writer.close()
            except Exception:  # noqa: BLE001
                pass
        self._mark_closed()

    def _mark_closed(self) -> None:
        if not self.connected and self.closed.is_set():
            return
        self.connected = False
        for w in self._pending.values():
            if not w.future.done():
                w.future.set_exception(ConnectionError("cTrader bağlantısı kapandı"))
        self._pending.clear()
        self.closed.set()
        if self.on_disconnect:
            try:
                self.on_disconnect()
            except Exception:  # noqa: BLE001
                log.exception("on_disconnect hatası")

    async def send(self, msg: Any, client_msg_id: str | None = None) -> None:
        if not self.connected or self._writer is None:
            raise ConnectionError("cTrader bağlı değil")
        pm = common.ProtoMessage(payloadType=msg.payloadType, payload=msg.SerializeToString())
        if client_msg_id:
            pm.clientMsgId = client_msg_id
        data = pm.SerializeToString()
        async with self._lock:
            self._writer.write(struct.pack(">I", len(data)) + data)
            await self._writer.drain()
            self._last_send = asyncio.get_running_loop().time()

    async def request(self, msg: Any, timeout: float = 15.0,
                      until: Callable[[Any], bool] | None = None) -> Any:
        """İsteği gönderir ve aynı clientMsgId ile gelen yanıtı bekler.

        `until` verilirse, koşulu sağlayan ilk ileti beklenir (ör. emir için ORDER_FILLED).
        Hata iletisi (ProtoOAErrorRes, ProtoOAOrderErrorEvent) CTraderError olarak fırlatılır.
        """
        cid = uuid.uuid4().hex[:16]
        waiter = _Waiter(until)
        self._pending[cid] = waiter
        try:
            await self.send(msg, cid)
            return await asyncio.wait_for(waiter.future, timeout)
        finally:
            self._pending.pop(cid, None)

    async def _read_loop(self) -> None:
        assert self._reader is not None
        try:
            while True:
                header = await self._reader.readexactly(4)
                (size,) = struct.unpack(">I", header)
                if size > MAX_FRAME:
                    raise ConnectionError(f"Çok büyük ileti: {size}")
                data = await self._reader.readexactly(size)
                pm = common.ProtoMessage()
                pm.ParseFromString(data)
                if pm.payloadType == HEARTBEAT_TYPE:
                    continue
                klass = REGISTRY.get(pm.payloadType)
                if klass is None:
                    log.debug("Bilinmeyen payloadType %s", pm.payloadType)
                    continue
                msg = klass()
                msg.ParseFromString(pm.payload)
                waiter = self._pending.get(pm.clientMsgId) if pm.clientMsgId else None
                if waiter is not None:
                    waiter.feed(msg)
                    continue
                # İşleyici ayrı görevde çalışır: içinde yeni istek beklenebilir, okuma döngüsü kilitlenmez
                task = asyncio.create_task(self._dispatch(msg))
                self._event_tasks.add(task)
                task.add_done_callback(self._event_tasks.discard)
        except asyncio.CancelledError:
            raise
        except (asyncio.IncompleteReadError, ConnectionError, OSError, ssl.SSLError) as exc:
            log.warning("cTrader okuma sonlandı: %s", type(exc).__name__)
        except Exception:  # noqa: BLE001
            log.exception("cTrader okuma hatası")
        finally:
            self._mark_closed()

    async def _dispatch(self, msg: Any) -> None:
        if self.on_event is None:
            return
        try:
            res = self.on_event(msg)
            if inspect.isawaitable(res):
                await res
        except Exception:  # noqa: BLE001
            log.exception("Olay işleyici hatası")

    async def _heartbeat_loop(self) -> None:
        loop = asyncio.get_running_loop()
        try:
            while self.connected:
                await asyncio.sleep(HEARTBEAT_EVERY / 2)
                if loop.time() - self._last_send >= HEARTBEAT_EVERY:
                    await self.send(common.ProtoHeartbeatEvent())
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("Heartbeat gönderilemedi: %s", type(exc).__name__)
            await self.close()
