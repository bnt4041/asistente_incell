"""Cliente de consola para probar el servidor sin la app.

    python -m asistente.devclient ws://127.0.0.1:8765/ws --token TOKEN
"""

from __future__ import annotations

import argparse
import asyncio
import json

import websockets

from .protocol import PROTOCOL_VERSION


async def run(url: str, token: str, answer: str | None) -> None:
    async with websockets.connect(url) as ws:
        await ws.send(
            json.dumps(
                {
                    "t": "hello",
                    "protocol": PROTOCOL_VERSION,
                    "token": token,
                    "device": {"name": "devclient", "model": "console", "app_version": "dev"},
                }
            )
        )
        async for raw in ws:
            msg = json.loads(raw)
            print(json.dumps(msg, ensure_ascii=False))
            # Con --answer, responde automáticamente a avisos con botones.
            if answer and msg.get("t") == "notify" and msg.get("actions"):
                await ws.send(json.dumps({"t": "action", "id": msg["id"], "action": answer}))


def main() -> None:
    parser = argparse.ArgumentParser(description="Cliente de consola del asistente")
    parser.add_argument("url")
    parser.add_argument("--token", required=True)
    parser.add_argument("--answer", help="id de acción con el que responder a avisos con botones")
    args = parser.parse_args()
    try:
        asyncio.run(run(args.url, args.token, args.answer))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
