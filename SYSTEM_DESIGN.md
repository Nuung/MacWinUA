# SYSTEM_DESIGN

Core system design rules for this project.
Precedence on any conflict: project tool configs (`pyproject.toml`, ruff/mypy
settings) > this document > Google Python Style Guide > PEP 8.

## 1. Python Version & Typing

- 대상은 **Python 3.11+**이다(`pyproject.toml`의 `requires-python`과 같다).
  하한은 CPython 지원 종료를 따라 올린다. 3.11 지원이 끝나는 2027-10 뒤
  첫 릴리스에서 3.12로 올린다.
- 현대 타입 문법을 쓴다:
  - 내장 제네릭(PEP 585): `list[int]`, `dict[str, float]`.
    `typing.List`, `typing.Dict` 등은 쓰지 않는다.
  - 합집합(PEP 604): `int | None`, `str | bytes`.
    `typing.Optional`, `typing.Union`은 쓰지 않는다.
  - PEP 695(`type X = ...`, `def first[T](...)`)는 3.12부터 동작하므로
    하한이 3.12 이상이 될 때까지 쓰지 않는다. 그동안 타입 별칭은 모듈 수준
    대입(`Platform = Literal["mac", "win"]`)으로 쓰고, 제네릭이 꼭 필요할 때만
    `TypeVar`를 쓴다. 하한을 3.12로 올리는 릴리스에서 PEP 695로 바꾼다.
- `typing`에서는 내장 대체가 없는 이름만 가져온다: `Any`, `Protocol`,
  `Literal`, `TypedDict`, `Self`, `TypeVar`, `cast`, `TYPE_CHECKING` 등.
  (AGENTS.md의 `TYPE_CHECKING` 규칙은 그대로 유효하다.)
- 모든 공개 함수와 메서드의 매개변수와 반환 타입에 주석을 단다.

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

- **Entities** — enterprise/domain business rules. Pure logic; import no
  framework, no I/O, nothing from outer circles. Testable with plain unit
  tests.
- **Use Cases** — application-specific business rules orchestrating
  entities. Define the boundary interfaces (`Protocol`/ABC) for anything
  outward they need.
- **Interface Adapters** — controllers, presenters, gateways converting data
  between use-case format and external format (DB, web, UI).
- **Frameworks & Drivers** — DB, web framework, UI, devices. Details, kept
  at the outermost circle.

Crossing boundaries uses the Dependency Inversion Principle: the inner
circle owns the interface, the outer circle implements it — never the
reverse. Data crossing a boundary is simple structures, never rows/ORM
objects from the outer circle.

Martin is explicit that the four circles are schematic — there is no rule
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
