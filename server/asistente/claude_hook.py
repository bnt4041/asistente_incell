"""Hook de Claude Code -> servidor del asistente.

Solo usa la biblioteca estándar. Lee el JSON del hook por stdin y lo envía al servidor local.
Nunca debe bloquear ni romper a Claude: ante cualquier error sale en silencio con código 0.

Se ejecuta como módulo (lo registra el panel en ~/.claude/settings.json):
    python -m asistente.claude_hook --config "<ruta a config.json del asistente>"

Con ASISTENTE_DEBUG=1 imprime el error en stderr.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
import urllib.request

# Siempre es una llamada a localhost: nunca debe pasar por el proxy del sistema.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True, help="ruta a config.json del asistente")
    parser.add_argument("--timeout", type=float, default=2.0)
    args = parser.parse_args()

    try:
        # utf-8-sig: tolera el BOM que algunas shells (PowerShell 5.1) anteponen al stdin.
        payload = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        with open(args.config, encoding="utf-8-sig") as f:
            cfg = json.load(f)
        req = urllib.request.Request(
            f"http://127.0.0.1:{cfg['port']}/hooks/claude",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Asistente-Secret": cfg["hook_secret"]},
            method="POST",
        )
        _OPENER.open(req, timeout=args.timeout).read()
    except Exception:
        # El asistente apagado no debe afectar a Claude: salida silenciosa, salvo en depuración.
        if os.environ.get("ASISTENTE_DEBUG"):
            traceback.print_exc()
    return 0


if __name__ == "__main__":
    sys.exit(main())
