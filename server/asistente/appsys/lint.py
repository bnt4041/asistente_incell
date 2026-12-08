"""Revisión estática del código de una APP.

**No es un sandbox**: Python no se puede aislar de verdad dentro del propio proceso. Sirve para dos
cosas: (1) decirle a la persona, antes de instalar, si el código se limita a lo que ofrece el SDK o si
toca cosas «avanzadas» (ficheros, procesos, red directa…), y (2) rechazar sin más el código generado
por la IA que se salga de lo permitido.

Código «seguro» = solo importa módulos de cálculo/texto/tiempo y el SDK (`asistente.appkit`), no usa
`open`, `eval`, `exec`, `__import__`… ni toca atributos internos (`__class__`, `__globals__`, marcos de pila…).
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

# Módulos que no dan acceso al sistema (cálculo, texto, fechas, estructuras de datos, asyncio).
SAFE_MODULES = frozenset({
    "__future__", "abc", "asyncio", "base64", "bisect", "calendar", "collections", "colorsys", "contextlib",
    "dataclasses", "datetime", "decimal", "difflib", "enum", "fractions", "functools", "hashlib", "heapq",
    "html", "itertools", "json", "math", "operator", "random", "re", "statistics", "string", "textwrap",
    "time", "typing", "unicodedata", "uuid", "zoneinfo",
    "asistente.appkit",
})

# Funciones incorporadas que abren la puerta a todo lo demás.
FORBIDDEN_NAMES = frozenset({
    "open", "exec", "eval", "compile", "__import__", "getattr", "setattr", "delattr", "globals", "locals",
    "vars", "input", "breakpoint", "memoryview", "help", "exit", "quit",
})

# Atributos con los que se llega a objetos internos (salida de la «jaula»): `x.__class__.__bases__[0]
# .__subclasses__()`, marcos de pila, globales de una función… Los demás «dunder» (`__init__`,
# `__name__`, `__str__`…) son inofensivos y se admiten.
FORBIDDEN_ATTRS = frozenset({
    "__class__", "__bases__", "__base__", "__mro__", "__subclasses__", "__globals__", "__builtins__",
    "__dict__", "__code__", "__closure__", "__func__", "__self__", "__module__", "__import__", "__loader__",
    "__spec__", "__getattribute__", "__reduce__", "__reduce_ex__", "__subclasshook__", "__init_subclass__",
    "__traceback__", "__wrapped__", "__defaults__", "__kwdefaults__", "__annotations__", "__file__",
    "f_globals", "f_locals", "f_builtins", "f_back", "f_code", "tb_frame", "tb_next", "gi_frame", "gi_code",
    "cr_frame", "cr_code", "ag_frame", "ag_code", "co_code",
})

# `asyncio` es seguro salvo para lanzar procesos o abrir conexiones propias.
FORBIDDEN_ASYNCIO = frozenset({
    "create_subprocess_exec", "create_subprocess_shell", "open_connection", "start_server",
    "open_unix_connection", "start_unix_server", "subprocess",
})

MAX_SOURCE_BYTES = 200_000


@dataclass
class LintReport:
    ok: bool = True  # el código se puede analizar (sintaxis correcta)
    issues: list[dict[str, object]] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)

    @property
    def level(self) -> str:
        """`safe` si no hay nada que señalar; `advanced` si el código toca cosas fuera del SDK."""
        return "safe" if self.ok and not self.issues else "advanced"

    def add(self, line: int, message: str) -> None:
        self.issues.append({"line": line, "message": message})

    def public(self) -> dict[str, object]:
        return {"ok": self.ok, "level": self.level, "issues": self.issues[:50], "imports": sorted(set(self.imports))}


def lint_source(source: str, *, filename: str = "main.py", local_modules: frozenset[str] = frozenset()) -> LintReport:
    report = LintReport()
    if len(source.encode("utf-8", errors="replace")) > MAX_SOURCE_BYTES:
        report.ok = False
        report.add(0, f"{filename}: el fichero es demasiado grande")
        return report
    try:
        tree = ast.parse(source, filename=filename)
    except (SyntaxError, ValueError) as exc:
        report.ok = False
        report.add(getattr(exc, "lineno", 0) or 0, f"{filename}: error de sintaxis ({exc})")
        return report

    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        if isinstance(node, ast.Import):
            for alias in node.names:
                _check_module(report, alias.name, line, local_modules)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                report.add(line, "Importación relativa: usa módulos de la propia carpeta por su nombre")
            else:
                _check_module(report, node.module or "", line, local_modules)
                if node.module == "asyncio":
                    for alias in node.names:
                        if alias.name in FORBIDDEN_ASYNCIO:
                            report.add(line, f"asyncio.{alias.name} lanza procesos o abre conexiones propias")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            report.add(line, f"Usa «{node.id}», que da acceso al sistema o a objetos internos")
        elif isinstance(node, ast.Attribute):
            if node.attr in FORBIDDEN_ATTRS:
                report.add(line, f"Accede a «{node.attr}» (atributo interno de Python)")
            elif isinstance(node.value, ast.Name) and node.value.id == "asyncio" and node.attr in FORBIDDEN_ASYNCIO:
                report.add(line, f"asyncio.{node.attr} lanza procesos o abre conexiones propias")
    return report


def _check_module(report: LintReport, name: str, line: int, local_modules: frozenset[str]) -> None:
    report.imports.append(name)
    top = name.split(".")[0]
    if top == "asyncio" and name.split(".")[-1] in FORBIDDEN_ASYNCIO:
        report.add(line, f"Importa «{name}», que lanza procesos o abre conexiones propias")
        return
    if name in SAFE_MODULES or top in SAFE_MODULES - {"asistente.appkit"} or top in local_modules:
        return
    report.add(line, f"Importa «{name}», fuera de lo que ofrece el SDK")
