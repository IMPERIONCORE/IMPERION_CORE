import asyncio
import struct

from app.ctrader.client import CTraderError, OpenApiClient
from app.ctrader.messages import OpenApiCommonMessages_pb2 as common
from app.ctrader.messages import OpenApiMessages_pb2 as oa
from app.ctrader.messages import OpenApiModelMessages_pb2 as model


def _frame(msg, cid=""):
    pm = common.ProtoMessage(payloadType=msg.payloadType, payload=msg.SerializeToString())
    if cid:
        pm.clientMsgId = cid
    data = pm.SerializeToString()
    return struct.pack(">I", len(data)) + data


async def _fake_server(reader, writer):
    try:
        while True:
            (n,) = struct.unpack(">I", await reader.readexactly(4))
            pm = common.ProtoMessage()
            pm.ParseFromString(await reader.readexactly(n))
            if pm.payloadType == oa.ProtoOAApplicationAuthReq().payloadType:
                writer.write(_frame(common.ProtoHeartbeatEvent()))  # araya giren heartbeat
                writer.write(_frame(oa.ProtoOAApplicationAuthRes(), pm.clientMsgId))
            elif pm.payloadType == oa.ProtoOANewOrderReq().payloadType:
                req = oa.ProtoOANewOrderReq()
                req.ParseFromString(pm.payload)
                acc = oa.ProtoOAExecutionEvent(ctidTraderAccountId=1, executionType=model.ORDER_ACCEPTED)
                fill = oa.ProtoOAExecutionEvent(ctidTraderAccountId=1, executionType=model.ORDER_FILLED)
                fill.position.positionId = 99
                fill.position.price = 45480.0
                fill.position.tradeData.symbolId = req.symbolId
                fill.position.tradeData.volume = req.volume
                fill.position.tradeData.tradeSide = req.tradeSide
                fill.position.tradeData.openTimestamp = 1
                fill.position.positionStatus = model.POSITION_STATUS_OPEN
                fill.position.swap = 0
                writer.write(_frame(acc, pm.clientMsgId))
                writer.write(_frame(fill, pm.clientMsgId))
            elif pm.payloadType == oa.ProtoOATraderReq().payloadType:
                writer.write(_frame(oa.ProtoOAErrorRes(errorCode="CH_ACCESS_TOKEN_INVALID", description="x"),
                                    pm.clientMsgId))
            await writer.drain()
    except asyncio.IncompleteReadError:
        pass


def test_roundtrip_with_fake_server():
    async def go():
        server = await asyncio.start_server(_fake_server, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        events = []
        c = OpenApiClient("127.0.0.1", port, on_event=events.append, use_ssl=False)
        await c.connect()
        res = await c.request(oa.ProtoOAApplicationAuthReq(clientId="a", clientSecret="b"))
        assert isinstance(res, oa.ProtoOAApplicationAuthRes)
        req = oa.ProtoOANewOrderReq(ctidTraderAccountId=1, symbolId=1310, orderType=model.MARKET,
                                    tradeSide=model.SELL, volume=16, relativeStopLoss=60000000)
        ev = await c.request(req, until=lambda m: isinstance(m, oa.ProtoOAExecutionEvent)
                             and m.executionType == model.ORDER_FILLED)
        assert ev.position.positionId == 99 and ev.position.tradeData.volume == 16
        try:
            await c.request(oa.ProtoOATraderReq(ctidTraderAccountId=1))
            raise AssertionError("hata bekleniyordu")
        except CTraderError as exc:
            assert exc.code == "CH_ACCESS_TOKEN_INVALID"
        await c.close()
        assert c.closed.is_set() and not c.connected
        server.close()

    asyncio.run(go())
