# SYSTEM_DESIGN

Core system design rules for this project.
Precedence on any conflict: project tool configs (`pyproject.toml`, ruff/mypy
settings) > this document > Google Python Style Guide > PEP 8.

## 1. Python Version & Typing

- The target is **Python 3.11+** (the same as `requires-python` in `pyproject.toml`).
  The lower bound follows CPython end of support. The first release after
  3.11 support ends in 2027-10 raises it to 3.12.
- Use modern type syntax:
  - Built-in generics (PEP 585): `list[int]`, `dict[str, float]`.
    Do not use `typing.List`, `typing.Dict`, and similar names.
  - Unions (PEP 604): `int | None`, `str | bytes`.
    Do not use `typing.Optional` or `typing.Union`.
  - PEP 695 (`type X = ...`, `def first[T](...)`) works only from 3.12, so do
    not use it until the lower bound is 3.12 or higher. Until then, write type
    aliases as module-level assignments (`Platform = Literal["mac", "win"]`)
    and use `TypeVar` only when a generic is really needed. The release that
    raises the lower bound to 3.12 switches to PEP 695.
- From `typing`, import only names that have no built-in replacement: `Any`,
  `Protocol`, `Literal`, `TypedDict`, `Self`, `TypeVar`, `cast`,
  `TYPE_CHECKING`, and so on.
  (The `TYPE_CHECKING` rule in AGENTS.md still applies.)
- Annotate the parameters and return type of every public function and method.

## 2. Code Style

- Primary guide: **Google Python Style Guide**
  (<https://google.github.io/styleguide/pyguide.html>).
  Where it is silent, **PEP 8** (<https://peps.python.org/pep-0008/>) applies.
- Mechanical style is enforced by tools, not prose. Before every commit run:
  - `uv run ruff format .`
  - `uv run ruff check --fix .`
  Code that passes these tools is correctly styled; do not hand-enforce
  formatting rules beyond them.

## 3. Object-Oriented Design

- Model the domain with classes that own both their data and the behavior on
  that data; keep internal state non-public (`_name`) unless callers need it.
- Depend on interfaces at boundaries: define a `Protocol` (or ABC) where a
  layer consumes a capability it does not implement.
- Prefer composition over inheritance. Inherit only for a genuine is-a
  relationship where the subclass is fully substitutable for the base
  (Liskov). Never inherit merely to reuse code.
- Do not introduce an abstraction (base class, interface, factory) until at
  least two concrete implementations need it.

## 4. Architecture (Clean Architecture)

We follow **Clean Architecture** (Robert C. Martin, *Clean Architecture: A
Craftsman's Guide to Software Structure and Design*, 2017). Its single
overriding constraint is the **Dependency Rule**: source code dependencies
must point only inward, toward higher-level policies. Nothing in an inner
circle may know anything about an outer circle.

Circles, from inner to outer (Martin's schematic):

```
Entities → Use Cases → Interface Adapters → Frameworks & Drivers
(inner)                                              (outer)
   ↑ all source-code dependencies point this way (inward) ↑
```

- **Entities**: enterprise/domain business rules. Pure logic; import no
  framework, no I/O, nothing from outer circles. Testable with plain unit
  tests.
- **Use Cases**: application-specific business rules orchestrating
  entities. Define the boundary interfaces (`Protocol`/ABC) for anything
  outward they need.
- **Interface Adapters**: controllers, presenters, gateways converting data
  between use-case format and external format (DB, web, UI).
- **Frameworks & Drivers**: DB, web framework, UI, devices. Details, kept
  at the outermost circle.

Crossing boundaries uses the Dependency Inversion Principle: the inner
circle owns the interface, the outer circle implements it, never the
reverse. Data crossing a boundary is simple structures, never rows/ORM
objects from the outer circle.

Martin is explicit that the four circles are schematic: there is no rule
requiring exactly four; the Dependency Rule always applies no matter how
many you have. Accordingly, the physical layout (package names, number of
layers, one package vs. many) is decided per project; compliance is judged
by import direction, not folder names. A small project may collapse circles
as long as the Dependency Rule holds.

Anti-over-engineering rules (equally binding):

- Do not create a separate layer, package, or file for a role that would
  contain only pass-through code.
- Group cohesive classes in one module; do not create one file per class.
- Do not add design patterns, generic frameworks, or configuration layers
  for hypothetical future needs (YAGNI). Add them when a second concrete
  use case exists.
