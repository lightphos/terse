# The Terse Programming Language

Terse is a compact, statically typed programming language that compiles ahead of time to native binaries. Programs are organized around declarations, an explicit `go` entry point, modules, and a small standard library covering strings, collections, files, sockets, JSON, and unit tests.

This guide is a user-facing reference for the language as implemented by the host reference compiler, `compiler/tersec.py` (Terse 0.3). The self-hosting compiler in `compiler/tc.te` currently supports an experimental subset; see [Implementation Notes and Limitations](#implementation-notes-and-limitations). For the formal design contract and grammar, see [SPEC.md](SPEC.md) and [BNF.md](BNF.md). Where those documents and the compiler disagree, this guide follows the behavior exercised by the compiler and its tests.

## Contents

1. [Getting Started](#getting-started)
2. [Lexical Structure](#lexical-structure)
3. [Types](#types)
4. [Declarations, Bindings, and Functions](#declarations-bindings-and-functions)
5. [Expressions and Operators](#expressions-and-operators)
6. [Control Flow and Pattern Matching](#control-flow-and-pattern-matching)
7. [Records, Enums, Tuples, Traits, and Generics](#records-enums-tuples-traits-and-generics)
8. [Collections and Strings](#collections-and-strings)
9. [Modules and Visibility](#modules-and-visibility)
10. [Error Handling](#error-handling)
11. [Asynchronous Programming](#asynchronous-programming)
12. [Standard Library](#standard-library)
13. [Optional Packages](#optional-packages)
14. [Tooling, Tests, and Diagnostics](#tooling-tests-and-diagnostics)
15. [Grammar Summary](#grammar-summary)
16. [Implementation Notes and Limitations](#implementation-notes-and-limitations)

---

## Getting Started

### Requirements

- Python 3.12 or newer for the host compiler.
- A C compiler such as `gcc` or `clang` on `PATH` (the `CC` environment variable can override it).
- OpenSSL development files if you use HTTPS through `cnx.http`.

The project installer puts `tc`, `tersec`, and the `te` launcher on your `PATH`. In a source checkout, invoke the compiler directly with `python3 compiler/tersec.py`.

### Hello, world

Create `hello.te`:

```terse
go {
  pr("Hello, Terse!")
}
```

Build and run it:

```sh
python3 compiler/tersec.py run hello.te
```

`run` builds the program to the default output location (`~/.terse/out/hello`) and executes it. To produce a binary yourself:

```sh
python3 compiler/tersec.py build hello.te -o out/hello
./out/hello
```

With an installed launcher, `te hello.te` runs a source file, `te -b hello.te` builds it, and `te -r hello.te` runs it.

### Program structure

A source file contains declarations in any order:

- `use` imports
- `type` aliases
- record declarations (no keyword; `Point { x: long, y: long }`)
- `en` enum declarations
- `tr` trait declarations
- `fix` constants
- `fn` functions and methods

An executable program has exactly one `go` entry point:

```terse
go { ... }        // block entry point
go expr           // expression entry point
go()              // shorthand for an entry that produces 0
```

Top-level executable statements outside `go` are rejected, and more than one `go` is an error. `fn main` is also rejected with the guidance to use `go { ... }` or `go()`.

```terse
use std.str

fn double(n: long) -> long = n * 2

go {
  pr("twice 21 = " + double(21))
}
```

A `go` block yields the value of its last expression, or `0` if empty. When the process starts, the runtime calls this entry. If the program has not printed anything with `pr`/`npr` (or the test runtime), the returned value is printed with a trailing newline. The process exit status is the low byte of the returned value, so `go { 42 }` prints `42` and exits with status 42. A block ending in a `pr(...)` call yields `pr`'s result, `0`.

Unit test files under `tst/**/t_*.te` are the one exception to the `go` requirement: they may omit `go` and have all zero-argument functions whose names start with `t_` run automatically. See [Unit tests](#unit-tests).

---

## Lexical Structure

### Whitespace, comments, and separators

Terse source is UTF-8 text. Spaces, tabs, carriage returns, and newlines separate tokens. Newlines are not significant except as whitespace.

```terse
// line comment
/* block comment; block comments do not nest */
```

Statements inside blocks and declarations at top level are separated by newlines or optional `;` characters. A semicolon is accepted after most declarations and statements.

### Identifiers

Identifiers consist of ASCII letters, digits, and underscores, and must not start with a digit:

```text
[a-zA-Z_][a-zA-Z0-9_]*
```

`_` on its own is the wildcard identifier in destructuring patterns and match arms.

### Keywords and contextual names

The following words are reserved:

```text
fn  if  else  lp  pr  npr  true  false  ret  use  type  go  tr  pub
en  val  var  fix  brk  skip  drain
```

- `pr` and `npr` are reserved keywords and are also the names of the printing built-ins.
- `self` is a contextual name available inside methods.
- `trap` is contextual in the postfix error-handler syntax.
- `as` is contextual in `use ... as ...` imports.

### Literals

| Kind | Examples | Notes |
|------|----------|-------|
| Integer | `0`, `42`, `-7` | Decimal only; unannotated integer literals are `long`. No hex or binary literals. |
| Floating point | `3.14`, `-0.5` | Decimal digits on both sides of `.`; no exponent notation. Unannotated float literals are `dbl`. |
| String | `"hello"` | Escapes: `\n`, `\r`, `\t`, `\"`, `\\`, `\0`. No string interpolation. |
| Boolean | `true`, `false` | |

A minus sign immediately before a digit is tokenized as part of a negative literal. Write a space after a binary subtraction before a number to avoid ambiguity:

```terse
n - 1        // good
n-1          // lexes as n followed by literal -1; write n - 1
```

Strings are byte strings internally. Length, indexing, and slicing operate on UTF-8 bytes, not Unicode code points.

### Operators and punctuation

```text
( ) { } [ ] , : ; .  ...  =>
+ - * / %            += -= *= /= %=
== != < > <= >=      && || !
=                    |>
? :                  ->
~~ ~~> ~ ~>          >>
```

- `>>` is tokenized but is not part of the currently documented expression surface; use `|>` for piped application.
- There are no bitwise operators.
- `{:}` is an empty map literal. `{...}` is a block, map literal, or record literal depending on context.

---

## Types

Terse is statically typed. The host compiler type-checks the program before generating C, reporting unknown names, unknown functions, and many type mismatches as hard errors. Type inference is local: literals, expressions, and many calls infer their types, but unannotated function parameters and return types default to `long`. Annotate parameters and return types when you need anything else.

### Primitive types

| Type | Meaning | Default / notes |
|------|---------|-----------------|
| `bool` | Boolean (`true`/`false`) | |
| `str` | Immutable byte string | |
| `chr` | Signed 8-bit integer | |
| `byte` | Unsigned 8-bit integer | |
| `int` | Signed 32-bit integer | Checked arithmetic |
| `long` | Signed 64-bit integer | Default integer type; checked arithmetic |
| `flt` | 32-bit floating point | |
| `dbl` | 64-bit floating point | Default float type |

Integer types (`chr`, `byte`, `int`, `long`) mix in arithmetic and comparisons, promoting toward the wider type. Integer arithmetic on `int` and `long` is checked at runtime: overflow, division by zero, and the minimum signed value divided by `-1` abort with an error (`integer overflow` or `division by zero`). Floating-point behavior follows the platform's IEEE arithmetic.

### Composite types

| Type | Example | Description |
|------|---------|-------------|
| List | `[long]`, `[str]`, `[Shape]` | Ordered sequence; lists carry an element type and are value-like. |
| Map | `{str: long}`, `{str: str}` | String-keyed map; values may currently be `long` or `str`. |
| Tuple | `(long, str)`, `(int, int, int)` | Fixed-size product type. |
| Record | `Point`, `Box[long]` | Named fields and methods. |
| Enum | `Option`, `Status` | Named variants, optionally with payloads or numeric discriminants. |
| Trait | `Printable`, `Shape`, `Show[Point]` | Interface contract satisfied structurally by methods. |
| Function | `fn(long) -> long`, `fn` | Function value; bare `fn` is an untyped function value. |
| Unit-like empty tuple | `()` | Parses/evaluates as `0`. |

There are no implicit nullable references. Use enums such as `std.option.Option` to model optional values.

### Type aliases

Non-generic aliases name an existing type:

```terse
type Count = long
type Names = [str]

pub type UserId = long
```

Aliases may refer to primitives, lists, maps, tuples, records, enums, and other aliases. Aliases are expanded during type checking. Generic aliases (`type BoxAlias[T] = ...`) are not supported, and cyclic aliases are rejected.

### Type compatibility and conversions

- Integer types are compatible with one another; floating types accept numeric arguments and promote to `dbl` when mixed with integer values in typed expressions.
- A value must be used according to its declared type at typed boundaries: annotated bindings, function arguments, return values, and branches of `if`/ternary expressions must be compatible.
- `str` does not participate in arithmetic. It has a small, explicit concatenation surface:

  ```terse
  "name: " + "Terse"     // str + str
  "n=" + 42              // str + long
  true + "!"             // bool + str -> "true!"
  // "x" + 3.5            // not supported; use fmt(3.5)
  ```

  `fmt(...)` accepts mixed values and stringifies each argument (strings, booleans, integers, and floating-point numbers).
- Lists only accept elements of a compatible element type. Empty list literals take their element type from context, so annotate them: `var xs: [long] = []`.
- A record satisfies a trait when it has methods with matching names and signatures; this is checked structurally.

---

## Declarations, Bindings, and Functions

### Bindings

Use `val` or `var` to introduce a local binding:

```terse
val count = 3
var total: long = 0
```

Type annotations are optional and can appear after a single name. `val` is the intended spelling for a binding that will not be changed, and `var` for one that will. They are stored the same way at runtime; the current host compiler does **not** reject reassignment to a `val` binding. Prefer `var` whenever you intend to reassign.

Tuple values can be destructured directly into several names:

```terse
val pair = (7, "items")
val count, label = pair
val _, only = pair         // _ discards a component
```

Tuple destructuring supports `_` placeholders but not a type annotation on the whole destructuring. The number of names must match the tuple length.

Assignments use `=` or a compound operator:

```terse
total = 10
total += 5
total -= 2
total *= 3
total /= 2
total %= 7
```

Assignment targets include local variables, map entries (`m[key] = value`), and record fields (`point.x = 10`). Direct assignment into a list element (`xs[1] = value`) is not supported by the host code generator; use `ins`, `rmv`, or rebuild/push a new list and assign it back to the variable instead.

### Constants with `fix`

`fix` declares a named constant. A plain `fix` is file-local; `pub fix` exports it from a module.

```terse
fix SECRET = "local only"
pub fix VERSION: str = "0.3"

go {
  pr(VERSION + " " + SECRET)
}
```

Use simple constant values (strings, integers, booleans, or constant expressions). Constants are emitted as static values at the top of the generated C program.

### Functions

Functions are declared with `fn`, an optional `pub` export marker, a name, a parameter list, an optional return type, and a body. The body is either `= expr` or a block `{ ... }`:

```terse
fn square(n: long) -> long = n * n

pub fn describe(name: str, count: long) -> str {
  val label = count == 1 ? "item" : "items"
  fmt(name, " has ", count, " ", label)
}
```

- Parameters without a type annotation default to `long`.
- A missing return type defaults to `long`.
- A function returns either via `ret expr`, bare `ret` (equivalent to `ret 0`), or by yielding the value of its body. A block's value is its last expression, or `0` if empty. `ret` returns from the enclosing function, not merely from a block. Bare `ret` is only valid when the function's declared return type accepts an integer (for example `long` or no declared return type); a function returning `str` must use `ret ""` or another expression.
- The type checker verifies that a function body's yielded value is compatible with the declared return type. A function whose final statement is a block or an `if` can yield the value of that expression.

```terse
fn abs(x: long) -> long =
  if x < 0 { 0 - x } else { x }

fn find_index(xs: [long], wanted: long) -> long {
  lp i = 0; i < len(xs); i += 1 {
    if xs[i] == wanted { ret i }
  }
  ret -1
}
```

### Default parameters

Function parameters may have default expressions. Defaulted parameters must be trailing. When a call omits them, the default expression is evaluated at the call site and may refer to earlier parameters.

```terse
fn range_sum(start: long, count: long = 3, step: long = 1) -> long {
  var total = 0
  lp i = 0; i < count; i += 1 {
    total += start + i * step
  }
  total
}

fn later_step(start: long, count: long, step: long = count + 1) -> long =
  start + count * step
```

Default parameters are supported on top-level functions; methods do not accept default parameter values.

### Function overloading

Multiple functions may share a name when their parameter type lists differ. The compiler resolves a call by argument types:

```terse
fn eq(a: long, b: long) -> bool = a == b
fn eq(a: str, b: str) -> bool = a == b

go {
  pr(eq(1, 1))
  pr(eq("a", "b"))
}
```

Identical parameter type lists for the same name are a type error. The return type is not part of the overload key. Callers must supply all required arguments and no more than the declared parameter count.

### Recursion

Functions may call themselves and each other. There is no special recursion syntax:

```terse
fn fact(n: long) -> long =
  if n <= 1 { 1 } else { n * fact(n - 1) }
```

### Lambdas and closures

A lambda is written with vertical bars around parameters, followed by a body:

```terse
val add = |a, b| a + b
val doubled = |n| { val x = n * 2; x }
```

A lambda may read outer locals. Captures are **copied by value when the lambda is created**:

```terse
fn apply(f: fn, x: long) -> long = f(x)

go {
  var k = 3
  val add_k = |n| n + k
  k = 100
  pr(apply(add_k, 4))       // 7, not 104
}
```

Because capture is a snapshot, later mutation of the source variable does not affect a lambda that already exists. Named functions can also be passed as function values:

```terse
fn twice(n: long) -> long = n * 2

fn apply(f: fn, x: long) -> long = f(x)

go pr(apply(twice, 21))
```

Function types can be written explicitly, for example `fn(long) -> long`, or loosely as `fn`. Lambdas and named functions work with higher-order helpers such as `map` and `fltr`.

### Methods

Methods are declared with a receiver type before the method name. Inside the body, the receiver is available as `self`:

```terse
pub Point { x: long, y: long }

fn Point.sum() -> long = self.x + self.y

fn Point.moved(dx: long, dy: long) -> Point =
  Point { x: self.x + dx, y: self.y + dy }

go {
  val p = Point { x: 3, y: 4 }
  pr(p.sum())
  val moved = p.moved(1, 1)
  pr(moved.sum())
}
```

Methods are called with dot syntax. A method declaration may have parameters and a return type, but no default parameter values. Methods on exported record types are available to importers; see [Modules and Visibility](#modules-and-visibility). Directly chaining a method call on the result of another method call (for example `p.moved(1, 1).sum()`) can fail in the C backend; bind the intermediate result to a local first.

---

## Expressions and Operators

### Expression forms

Expressions include literals, variables, calls, member access, indexing, slices, lists, maps, record literals, lambdas, blocks, `if` expressions, `lp` loop expressions, tuples, and postfix `trap` handlers.

- Parentheses group expressions: `(a + b) * c`.
- `(a, b)` creates a tuple; `(x)` is just grouping. A one-element tuple syntax is not used.
- A block `{ ... }` is an expression whose value is its last expression (or `0` when empty).
- A function body may be a single expression beginning with `=`, or a block.

### Operator precedence

From highest to lowest:

1. Postfix operations: calls `f(...)`, member access `x.field`, indexing `x[i]`, slices `x[a..b]`, and `trap`.
2. Unary: `!`, `-`, `~`, `~>` (the async awaits are described under [Asynchronous Programming](#asynchronous-programming)).
3. Multiplicative: `*`, `/`, `%`.
4. Additive: `+`, `-`.
5. Comparisons: `==`, `!=`, `<`, `>`, `<=`, `>=`.
6. Logical AND: `&&`.
7. Logical OR: `||`.
8. Ternary: `cond ? then : else` (the else branch associates to the right).
9. Assignment: `=`, `+=`, `-=`, `*=`, `/=`, `%=` (right-associative).
10. Pipe: `|>` (low-precedence application rewrite).

### Arithmetic and comparisons

```terse
val sum = 1 + 2 * 3
val quotient = 10 / 3          // integer division
val remainder = 10 % 3
val comparison = sum >= 7
```

- `+`, `-`, `*`, `/`, `%` on integers perform checked arithmetic where supported.
- `/` between integers truncates toward zero. Division or modulo by zero aborts.
- Negative literals are written `-7`; the unary `-` operator also negates expressions.
- Comparisons return `bool`.
- `==` and `!=` work on primitives, strings, and lists. List equality compares length and element values; string equality compares contents.
- `&&` and `||` are short-circuiting boolean operators; `!` negates a boolean.

### String concatenation

`+` concatenates when a string is involved, using the coercion rules described under [Types](#types):

```terse
val msg = "count = " + 3
val ok = "done: " + true
```

`fmt(...)` is the general helper for building strings from several values:

```terse
pr(fmt("x=", x, " y=", y, " ok=", x < y))
```

There is no `"{name}"` string interpolation syntax.

### Ternary and pipe

The ternary operator chooses between two expressions:

```terse
val parity = n % 2 == 0 ? "even" : "odd"
```

The pipe operator passes the left-hand value as the first argument of the right-hand call. It is a parse-time rewrite:

```terse
xs |> map(|n| n * 2) |> fltr(|n| n > 2)
// equivalent to fltr(map(xs, |n| n * 2), |n| n > 2)

42 |> double
// equivalent to double(42)
```

### Blocks and expression values

```terse
val result = {
  val a = 10
  val b = 20
  a + b             // 30; this is the block's value
}
```

A block may contain bindings, `ret`, loop control, and expression statements. A statement's value is discarded unless it is the last expression in the block. `if` and pattern-matching expressions also produce values:

```terse
val label = if n == 0 { "zero" } else { "other" }
```

---

## Control Flow and Pattern Matching

### `if` / `else if` / `else`

Ordinary conditionals support optional parentheses and chain with `else if`:

```terse
if x < 0 {
  pr("negative")
} else if x == 0 {
  pr("zero")
} else {
  pr("positive")
}
```

Because `if` is an expression, branches can yield values of compatible types:

```terse
fn abs(x: long) -> long =
  if x < 0 { 0 - x } else { x }
```

### Pattern-matching `if`

When the braces after `if subject` contain arms with `=>`, the `if` is parsed as a pattern match. Each arm is `pattern [if guard] => expression`; a trailing `else` block or expression acts as a catch-all. Commas between arms are optional.

```terse
en Result {
  Ok(long),
  Err(str)
}

fn unwrap_or(r: Result, fallback: long) -> long =
  if r {
    Result.Ok(value) => value
    Result.Err(message) => fallback
  }

fn classify(n: long) -> str =
  if n {
    0 => "zero"
    x if x < 0 => "negative"
    _ => "positive"
  }
```

A match expression yields the value of the first matching arm. If no arm matches, the result is the zero value for the result type (`0`, `""`, and so on), so include a wildcard arm when a match may not be exhaustive. The host compiler does not enforce exhaustiveness at compile time.

Pattern forms:

| Pattern | Example | Notes |
|---------|---------|-------|
| Wildcard | `_` | Matches anything without binding. |
| Binding | `n` | Matches anything and binds it to `n`. |
| Literal | `0`, `"ok"`, `true` | Matches equal primitive literals. Float patterns are not parsed. |
| Tuple | `("answer", n)` | Destructures a tuple; literal and binding subpatterns are supported. |
| Enum variant | `Result.Ok(value)` or `Option.None` | Matches a variant and binds payload fields. |
| List | `[a, b]` | Parsed and type-checked; host codegen support is limited (see limitations). |
| Record | `Point { x: a }` | Parsed and type-checked; host codegen support is limited (see limitations). |

Guards may follow a pattern with `if condition`. A pattern-style `if` cannot continue with `else if`; use another arm or a final `else` block instead.

### Loops

Terse has three loop forms, all introduced with `lp`:

```terse
// For-in: iterate list elements or map keys
lp item: items {
  pr(item)
}

// C-style: init; condition; step
lp i = 0; i < len(items); i += 1 {
  pr(items[i])
}

// Condition-only loop
lp running {
  // ...
}
```

- `lp name: iterable { ... }` visits list elements in order. For a map, it visits keys (`str`).
- `lp init; condition; step { ... }` uses the familiar counted-loop shape. `init` may be an assignment such as `i = 0` or a binding with `var`/`val`. The condition is checked before each iteration.
- `lp condition { ... }` repeats while the condition is truthy. Step manually inside the body with an assignment or `brk`.

Loop control statements:

- `brk` exits the innermost enclosing loop.
- `skip` continues with the next iteration.
- `drain` joins all outstanding thread-async tasks (see [Asynchronous Programming](#asynchronous-programming)); it is not a loop control statement.

```terse
var total = 0
lp i = 0; i < 8; i += 1 {
  if i % 3 == 0 { skip }
  if i > 6 { brk }
  total += i
}
```

A loop expression has type `long` and evaluates to `0`; use loops for their effects.

### Returns and entry-point results

`ret expr` returns immediately from the nearest enclosing function. Bare `ret` is shorthand for `ret 0`; it is only accepted when the return type accepts an integer, so a function declared `-> str` cannot use bare `ret`. A function can also finish by yielding its body expression.

```terse
fn sign(n: long) -> long {
  if n < 0 { ret -1 }
  if n > 0 { ret 1 }
  ret 0
}
```

At the top level, the `go` block's final value follows the entry-point rules described in [Program structure](#program-structure).

---

## Records, Enums, Tuples, Traits, and Generics

### Records

A record is declared with a name, optional type parameters, and brace-delimited fields. Records are private to their module unless marked `pub`.

```terse
pub Point { x: long, y: long }

fn Point.sum() -> long = self.x + self.y

go {
  var p = Point { x: 3, y: 4 }
  pr(p.sum())
  p.x = 10
  pr(p.x)
}
```

Record literals initialize fields by name. Records and their fields have value semantics: assigning a record to another variable or storing it in a list copies the value; mutating one variable does not mutate a previously bound copy.

### Enums

Enums are declared with `en` and are exported from their module by default. Variants may be simple, carry an explicit integer discriminant, or carry positional payload types:

```terse
en Colour {
  Red,
  Green = 5,
  Blue
}

en Payload {
  Empty,
  One(long),
  Pair(str, long)
}

go {
  val c = Colour.Green
  val p = Payload.Pair("x", 9)
  if p {
    Payload.Empty => pr("empty")
    Payload.One(n) => pr(fmt("one ", n))
    Payload.Pair(label, n) => pr(fmt(label, n))
  }
}
```

A data-less variant declared without an explicit discriminant uses its declaration index as its numeric tag; an explicit `= N` sets the tag. Payload variants are constructed by calling the variant name and matched by naming the variant and binding or matching its fields.

### Tuples

Tuples group a fixed number of values with fixed types. They are created with parentheses and commas and can be returned, stored, printed, destructured, and matched:

```terse
fn labeled() -> (str, long) = ("answer", 42)

fn answer(xs: (str, long)) -> long =
  if xs {
    ("answer", n) => n
    _ => 0
  }

go {
  val label, value = labeled()
  pr(label + ": " + value)
  pr(answer(("answer", 42)))
}
```

Tuple types are written `(T1, T2, ...)`. Tuple literals evaluate their items in order. Use `val a, b = expression` for destructuring; nested tuple patterns have limited support.

### Traits

A trait declares a set of method signatures. A record satisfies a trait structurally when it supplies compatible methods—there is no `impl` declaration.

```terse
tr Printable {
  fn str() -> str
}

pub Point { x: long, y: long }

fn Point.str() -> str = fmt("Point(", self.x, ", ", self.y, ")")

fn show(p: Printable) {
  pr(p.str())
}

go {
  val p = Point { x: 3, y: 4 }
  val printable: Printable = p
  show(p)
  pr(printable.str())
}
```

Trait-typed parameters and local bindings accept any structurally satisfying record. Trait values are copied into arena-backed storage so they remain valid independently of the source local. A typed list of a non-generic trait can hold different implementing record types:

```terse
tr Shape {
  fn area() -> dbl
}

pub Circle { radius: dbl }
pub Square { side: dbl }

fn Circle.area() -> dbl = 3.14159 * self.radius * self.radius
fn Square.area() -> dbl = self.side * self.side

fn total_area(shapes: [Shape]) -> dbl {
  var total: dbl = 0.0
  lp s: shapes {
    total += s.area()
  }
  total
}

go {
  val shapes: [Shape] = [Circle { radius: 2.0 }, Square { side: 3.0 }]
  pr(fmt(total_area(shapes)))
}
```

Traits are private to their declaring module by default. Mark a trait with `pub tr` to export it to importers, where it can be used in annotations, parameter types, generic bounds, and trait values:

```terse
pub tr Show {
  fn show() -> str
}
```

Tests may also see non-public traits of the modules they test, matching the test visibility rules described under [Modules and Visibility](#modules-and-visibility).

### Generics

Functions, records, enums, traits, and trait bounds support type parameters. Generics are implemented by monomorphization: each concrete instantiation generates a specialized function or type.

```terse
fn id[T](x: T) -> T = x
fn first[T](xs: [T]) -> T = xs[0]

go {
  pr(id(42))                 // infers T = long
  pr(id[str]("hi"))          // explicit type argument
  pr(first([10, 20, 30]))
}
```

Generic records and enums are written with explicit type arguments at construction, and generic records can use source-level type arguments in annotations. For generic enums, annotations and patterns must use the monomorphized name with a double underscore (`Opt__long`), as described below:

```terse
Box[T] {
  value: T
}

en Opt[T] {
  Some(T),
  None
}

go {
  val b = Box[long] { value: 7 }
  val o = Opt[long].Some(3)
  pr(fmt(b.value))
}
```

Pattern matching a generic enum, or annotating a binding with one, uses the specialized (mangled) enum name in the current host compiler. Construction still uses source type-argument syntax:

```terse
go {
  val o = Opt[long].Some(3)
  val typed: Opt__long = o
  if typed {
    Opt__long.Some(x) => pr(fmt("some ", x))
    Opt__long.None => pr("none")
  }
}
```

Writing the source-level annotation `val o: Opt[long] = ...` currently reaches C codegen with an undeclared identifier for `Opt`; use `Opt__long` for enum annotations.

Generic traits may be used in bounds with `+` separating multiple bounds, and generic trait types may appear as parameter or binding types:

```terse
tr Eq[T] {
  fn eq(other: T) -> bool
}

tr Ord[T] {
  fn lt(other: T) -> bool
}

Pt { x: long, y: long }

fn Pt.eq(other: Pt) -> bool = self.x == other.x && self.y == other.y
fn Pt.lt(other: Pt) -> bool = self.x < other.x && self.y < other.y

fn same[T: Eq](a: T, b: T) -> bool = a.eq(b)
fn max[T: Ord](a: T, b: T) -> T = a.lt(b) ? b : a

go {
  val a = Pt { x: 1, y: 2 }
  val b = Pt { x: 3, y: 4 }
  pr(same(a, b))
  pr(max(a, b).x)
}
```

Generic records and enums are monomorphized at use sites; generic enum names in annotations and pattern arms remain a mangled implementation detail in this release.

---

## Collections and Strings

### Lists

List literals use square brackets. Lists are typed by their elements; empty literals need an annotation in a binding.

```terse
var xs: [long] = []
val ys = [1, 2, 3]
val names: [str] = ["Ada", "Linus"]
```

Lists are value-like. Indexing reads an element:

```terse
val xs = [10, 20, 30]
pr(xs[0])             // 10
pr(len(xs))           // 3
pr(xs.len())          // 3
```

Common operations:

| Operation | Form | Result |
|-----------|------|--------|
| Concatenate | `a + b` | New list with elements of `b` appended to `a` |
| Append one | `xs + value` | New list with `value` appended |
| Prepend/insert | `ins(xs, index, value)` | New list with `value` inserted at `index` (`0..len`) |
| Remove | `rmv(xs, index)` | New list without the element at `index` |
| Push helper | `push(xs, value)` | New list with `value` appended |
| Length | `len(xs)` or `xs.len()` | `long` |
| First / last | `first(xs)`, `last(xs)` | First/last element; abort if empty |
| Find | `find(xs, value)` | First index, or `-1` |
| Count | `count(xs, value)` | Number of equal elements |
| Filter | `fltr(xs, |x| condition)` or named predicate | New list of elements for which the predicate is true |
| Transform | `map(xs, |x| expression)` or named function | New list of transformed elements (see caveat below for string-returning inline lambdas) |
| Slice | `xs[start..end]` | Half-open copy; endpoints are clamped |
| Spread | `[0, ...xs, 10]` | New list combining literals and list elements |
| Equality | `a == b`, `a != b` | Deep comparison of length and elements |

```terse
use std.str

go {
  var nums: [long] = [1, 2, 3]
  nums = nums + 4
  nums = nums + [5, 6]
  nums = ins(nums, 1, 9)
  nums = rmv(nums, 2)
  val evens = fltr(nums, |n| n % 2 == 0)
  val doubled = [1, 2, 3] |> map(|n| n * 2)
  pr(fmt("len=", len(nums), " first=", first(nums), " even0=", evens[0], " doubled0=", doubled[0]))
}
```

A naive loop that appends one element at a time is quadratic in allocation for large lists because `+` returns a new list; prefer building from literals or slices when performance matters. Indexing past the end of a list aborts with a bounds error. Slices are half-open and clamp endpoints to the list length, so `xs[-5..2]` and `xs[2..99]` are safe.

There is no direct `xs[i] = value` mutation in the host code generator. Reassign the list variable to the result of `ins`, `rmv`, spread, or `+` instead.

`map` with a named function works for numeric and string elements. In the current host compiler, mapping a `[str]` list with an inline string-building lambda such as `map(xs, |s| s + "!")` can produce corrupted output in the generated C; use a named helper function or an explicit `lp` loop when transforming strings.

### Maps

Maps are string-keyed and value-like. Use `{:}` for an empty map; a non-empty literal looks like `{"key": value}`.

```terse
var ages: {str: long} = {:}
ages["ada"] = 36
ages["linus"] = 54

val labels: {str: str} = {"ok": "yes"}
```

Operations:

| Operation | Form |
|-----------|------|
| Read | `m[key]` |
| Write | `m[key] = value` |
| Membership | `has(m, key)` |
| Keys | `keys(m)` -> `[str]` |
| Length | `len(m)` |
| Remove | `m = rmv(m, key)` |
| Iterate | `lp key: m { ... }` |

Reading a missing key does not abort: it returns `0` for `{str: long}` maps and `""` for `{str: str}` maps. Use `has(m, key)` when absence needs to be distinguished from a stored zero/empty value. `keys(m)` returns keys in map iteration order. Removing a missing key is a no-op. Map literal and index keys must be `str`.

```terse
go {
  var counts: {str: long} = {:}
  lp word: ["one", "two", "one"] {
    counts[word] = counts[word] + 1
  }
  pr(fmt("one=", counts["one"], " missing=", counts["missing"], " has=", has(counts, "two")))
}
```

### Strings

Strings support concatenation, comparison, indexing, slicing, and library helpers. Indexing `s[i]` yields the unsigned byte value at byte offset `i` as a `long`; slices `s[start..end]` return a string using half-open byte offsets and clamp out-of-range endpoints.

```terse
use std.str

go {
  val s = "  Terse  "
  pr(s.trim())
  val trimmed = s.trim()
  pr(trimmed.up())
  pr(str.has("Terse", "ers"))
  pr(str.starts("Terse", "Te"))
  pr(str.ends("Terse", "se"))
  pr(str.fnd("banana", "na"))
  pr(str.sub("abcdef", 1, 4))
  pr(str.join(str.split("a,b,c", ","), "-"))
  pr(str.rpl("a-b-c", "-", "_"))
  pr(str.rpt("ha", 3))
  pr(str.parse("42"))
}
```

The `std.str` module exports:

| Call | Result | Notes |
|------|--------|-------|
| `str.len(s)` | `long` | Byte length |
| `str.sub(s, start, end)` | `str` | Half-open byte range; clamped |
| `str.fnd(s, sub)` | `long` | First byte offset, or `-1` |
| `str.has(s, sub)` | `bool` | Substring test |
| `str.starts(s, prefix)` | `bool` | Prefix test |
| `str.ends(s, suffix)` | `bool` | Suffix test |
| `str.empty(s)` | `bool` | Length is zero |
| `str.trim(s)` | `str` | Strip ASCII spaces, tabs, CR, LF from both ends |
| `str.split(s, sep)` | `[str]` | Preserves empty fields; empty separator splits into one-byte strings |
| `str.rpl(s, old, new)` | `str` | Replace all non-overlapping occurrences; empty `old` returns `s` |
| `str.up(s)` / `str.low(s)` | `str` | ASCII case conversion |
| `str.rpt(s, count)` | `str` | Repeat `count` times; non-positive count yields `""` |
| `str.parse(s)` | `long` | Parse a decimal integer |
| `str.join(parts, sep)` | `str` | Join a `[str]` with a separator |

Many string helpers also have receiver-method spellings. With `use std.str`:

```terse
s.len()        s.has(sub)       s.start(prefix)  s.end(suffix)
s.fnd(sub)     s.rpl(old, new)  s.rpt(count)
s.trim()       s.up()           s.low()
s.split(sep)   s.empty()
```

`str.starts`/`str.ends` are the module spellings; receiver spellings are `.start(...)` and `.end(...)`. `str.sub`, `str.parse`, and `str.join` are available in module form only (there is no `s.sub(...)` receiver method). Directly chaining receiver calls on a call result, such as `s.trim().up()`, can fail in the C backend; assign the intermediate string to a binding first. `len(s)` and `s.len()` are always available; `substr(s, start, length)` is a core builtin taking a length rather than an end offset.

Case conversion and trimming are ASCII-only. There is no Unicode normalization or grapheme-cluster awareness in the string primitives.

---

## Modules and Visibility

### Imports

Use `use` to import a module:

```terse
use std.str
use std.tst
use calc.math
use cnx.http
```

A dotted path maps to directories and a `.te` file: `use usage.util` loads `usage/util.te`, and `use acme.math` loads `acme/math.te`. The module's callable alias is its last segment unless changed with `as`:

```terse
use calc.math as m

go {
  pr(m.fact(5))
  pr(m.abs(0 - 3))
}
```

Other import forms:

```terse
use calc.math.*             // bring public names into scope unqualified
use calc.math.{fact, abs}   // bring selected public names unqualified
use calc.math.{fact as f}   // selected name with a local alias
```

`use m` exposes the module through the alias `m` (for example `math.fact(5)`). `use m.*` opens all exported names unqualified. Tests may call exported names from imported modules both qualified and unqualified, and may also see non-public symbols of the modules they test.

### Module resolution

For `use a.b`, the compiler searches for `a/b.te` in this order:

1. The directory containing the importing file.
2. A parallel `src/` tree when the importer is under `tst/` (`tst/usage/t_mod.te` can import `src/usage/mod.te` as `use usage.mod`).
3. The project's `lib/` directory (optional packages and standard libraries).
4. The project's `src/` directory (application modules).
5. The project root and nearby fallback locations.
6. User libraries under `TERSE_LIB`, or `$TERSE_HOME/lib` (default `~/.terse/lib`).

For `use std.*`, the compiler first looks in `lib/std/`, then fallback locations and host built-in support.

A third-party module placed at `~/.terse/lib/acme/math.te` is imported as `use acme.math` and called as `math.answer()`. Project-local modules take precedence over user libraries. There is no package registry.

### Visibility

| Declaration | Default | Export marker |
|-------------|---------|---------------|
| Function | Private | `pub fn` |
| Method | Available with exported receiver type in tests/modules | `pub fn Type.method` where supported |
| Record | Private | `pub Name { ... }` |
| Enum (`en`) | Public in its module | Always exported |
| Trait (`tr`) | Private (module-local) | `pub tr` |
| Type alias | Private | `pub type` |
| Constant (`fix`) | File-local | `pub fix` |

A module file may contain `go`, but its entry point is ignored when the module is imported as a library. The program's own `go` is not exported.

Example module files:

```terse
// src/mathx.te
pub fix SCALE = 2

pub fn twice(x: long) -> long = x * SCALE

fn hidden(x: long) -> long = x + 1
```

```terse
// main.te
use mathx

go {
  pr(mathx.twice(21))
}
```

A test under `tst/` can import the corresponding parallel `src/` module and call both exported and private functions:

```terse
// tst/t_mathx.te
use std.tst
use mathx

fn t_twice() {
  tst.eq(mathx.twice(21), 42)
}
```

---

## Error Handling

Terse has two complementary styles for handling failure.

### Recoverable values: `Result` and `Option`

Use data types when failure is an ordinary value:

```terse
use std.result

fn parse_positive(s: str) -> Result {
  val n = str.parse(s)
  if n >= 0 { ret result.ok(n) }
  ret result.err("not positive")
}
```

`std.option` and `std.result` are plain enums with helper functions; they do not throw or unwind control flow. Match them with pattern matching or use their `unwrap_or` helpers. See [Standard Library](#standard-library).

### Raising and catching errors: `err` and `trap`

Use `err(message)` to raise a string error and a postfix `trap` expression to handle it:

```terse
use std.err

fn risky(flag: bool) {
  if flag { err("boom") }
}

go {
  risky(true) trap e: {
    pr("caught: " + e)
  }
  pr("after")
}
```

- `err(message)` takes a `str` and raises an error. `use std.err` makes the API explicit; `err` is also a host builtin.
- `expr trap name: { handler }` evaluates `expr` and catches the nearest raised error while evaluating it, including errors propagated from called functions. The handler receives the message as a `str` in `name`.
- A handler may rethrow with `err(name)`, which propagates to the next enclosing `trap`.
- A trap expression evaluates to `0`; its handler's value is discarded.
- An uncaught error prints `uncaught error: <message>` to stderr and exits with status 1.

`trap` is postfix syntax attached to the immediately preceding expression. You can also write it on a parenthesized expression or a call:

```terse
val result = (compute() trap e: { -1 })
```

Runtime failures such as integer overflow, division by zero, and out-of-bounds list indexing also abort execution; catch them with `trap` only where they are raised through the runtime's error mechanism. Use `Result`/`Option` for expected, recoverable failures and `err`/`trap` for exceptional control flow.

---

## Asynchronous Programming

Terse has two explicit async models: thread-backed tasks (`~~`/`~`) and event-loop tasks (`~~>`/`~>`). They are meant for different workloads.

### Thread async: `~~` and `~`

Annotate a function with `~~` to make it available as a background-thread task:

```terse
use time.tim

~~ fn work(id: long) {
  tim.wait(20)
  pr(fmt("worker ", id))
}

go {
  work(1)          // fire-and-forget task
  work(2)
  drain            // join all outstanding tasks now
  pr("done")
}
```

- Calling an async `~~ fn` without `~` starts it without blocking the caller (fire-and-forget). The runtime tracks outstanding tasks.
- `~ work(...)` starts the task and joins it before continuing.
- `drain` (a statement keyword) joins all outstanding thread tasks. The process also drains outstanding tasks before exiting.
- Thread tasks are suitable for CPU or blocking work that should overlap. Output ordering between concurrent tasks is nondeterministic.

```terse
go {
  ~ work(1)        // run this one and wait for it
  pr("joined")
}
```

### Event-loop async: `~~>` and `~>`

Annotate a task that should run on the non-blocking event loop with `~~>`. Inside it, prefix an I/O or timer operation with `~>` to suspend that task while the loop continues serving other tasks:

```terse
use cnx.nhttp
use cnx.http.*
use time.tim

~~> fn handle(r: Req) -> Rsp {
  if r.get() {
    "/" => ret success("hello\n", TXT_PLAIN)
    "/slow" => {
      ~> tim.wait(100)
      ret success("finished\n", TXT_PLAIN)
    }
  }
  ret fail(Status.not_found, "not found\n", TXT_PLAIN)
}

go {
  nhttp.asrv(8766, handle)
}
```

`~> io.connect`, `~> io.send`, `~> io.recv`, and `~> io.wait` suspend the current event-loop task until the operation is ready. The non-blocking HTTP server (`nhttp.asrv` / `sock.nb_srv`) uses this model for concurrent connections.

Guidelines:

- Use `~~`/`~` for CPU-bound or blocking background jobs. Do not use a thread join (`~`) inside an event-loop task.
- Use `~~>`/`~>` for connection handlers and timers managed by the event loop.
- Use `~>` for I/O and sleeps that should suspend only the current task. A plain blocking `tim.wait` or blocking `io.*` call inside a `~~>` task blocks the loop thread.
- Plain `io.*`, `sock.*`, and `tim.*` calls are synchronous outside an await context.

---

## Standard Library

The host standard library is intentionally small and frozen around the following public surface. `lib/std/*.te` files hold the Terse-visible declarations; some functions are implemented by host runtime intrinsics.

### Core built-ins

| Built-in | Description |
|----------|-------------|
| `pr(x)` | Print a value followed by a newline; returns `0`. Supports strings, bools, ints/longs, lists, tuples, and records. Use `fmt` to stringify floating-point values before printing. |
| `npr(x)` / `pr_(x)` | Print a value without a trailing newline; returns `0`. |
| `fmt(a, b, ...)` | Concatenate stringified arguments into a new `str`. |
| `len(x)` | Length of a string (bytes), list, or map. |
| `arg(n)` | `arg(0)` is the executable path; `arg(n)` for `n >= 1` is the nth command-line argument, or `""` if missing. |
| `env(key)` / `env(key) = value` | Read/write a process environment variable. Missing reads return `""`. |
| `err(message)` | Raise a string error (see [Error Handling](#error-handling)). |
| `substr(s, start, length)` | Extract a substring by start offset and length. |
| `arena.used()` / `arena.chunks()` / `arena.reset()` | Inspect/reset the runtime arena allocator. `arena.reset()` returns `0` and invalidates arena-backed values created since the last reset. |
| `gcc.compile(source, output)` | Compile a C source file with the host C compiler and write the executable. |

List and map built-ins (`ins`, `rmv`, `first`, `last`, `find`, `count`, `fltr`, `map`, `push`, `has`, `keys`) are described in [Collections and Strings](#collections-and-strings). Do not rely on `values(m)` for maps: it is currently broken in host code generation. String helpers are available from `std.str`.

### `std.str`

Import with `use std.str`. See [Strings](#strings) for the complete table: `len`, `sub`, `fnd`, `has`, `starts`, `ends`, `empty`, `trim`, `split`, `rpl`, `up`, `low`, `rpt`, `parse`, and `join`. Receiver methods such as `s.trim()`, `s.split(",")`, and `s.up()` are also available.

### `std.io`

Import with `use std.io`. Host intrinsics provide file and TCP socket operations:

```terse
use std.io

go {
  io.out("notes.txt", "hello\n")
  val text = io.in("notes.txt")
  io.append("notes.txt", "more\n")
  pr(text)
  pr(len(io.dir(".")))
}
```

| Function | Description |
|----------|-------------|
| `io.in(path) -> str` | Read a text file. |
| `io.out(path, text) -> long` | Write a text file. |
| `io.append(path, text) -> long` | Append text to a file. |
| `io.dir(path) -> [str]` | Recursively list full paths below a directory. |
| `io.listen(port) -> long` | Open a TCP listening socket, or return `-1`. |
| `io.accept(fd) -> long` | Accept a client socket, or return `-1`. |
| `io.connect(host, port) -> long` | Connect to a TCP host/port, or return `-1`. |
| `io.send(fd, data) -> long` | Send bytes; returns bytes sent. |
| `io.recv(fd) -> str` | Receive data. |
| `io.close(fd) -> long` | Close a socket or fd. |
| `io.wait(ms) -> long` | Sleep / await milliseconds; with `~>` this suspends the event-loop task. |

The lower-level `sock.*` aliases used by optional networking packages expose the same host socket operations (`listen`, `accept`, `connect`, `connect_tls`, `send`, `recv`, `recv_all`, `close`, `nb_srv`). Prefer `io.*` for simple code and `cnx.http` / `cnx.nhttp` for HTTP.

### `std.json`

Import with `use std.json`. JSON values are opaque immutable handles of type `Json` (an alias for `long`). Inspect them with accessor functions. Malformed input, missing object properties, and invalid array indexes produce invalid `Json` values with an error message; calling typed accessors on the wrong kind is a runtime error.

```terse
use std.json

go {
  val root = json.parse("{\"name\":\"Terse\",\"items\":[true,null,1.25]}")
  if json.valid(root) {
    pr(json.as_string(json.get(root, "name")))
    val items = json.get(root, "items")
    pr(fmt("len=", json.len(items), " first=", json.as_bool(json.at(items, 0))))
    pr(json.stringify(json.array([json.null(), json.from_bool(true)])))
  } else {
    pr("invalid JSON: " + json.error(root))
  }
}
```

API:

```text
json.parse(source) -> Json
json.stringify(value) -> str
json.kind(value) -> str                 // null, bool, number, string, array, object, error
json.valid(value) -> bool
json.error(value) -> str
json.len(value) -> long                 // array/object item count or string byte length
json.at(array, index) -> Json
json.get(object, key) -> Json
json.has(object, key) -> bool
json.keys(object) -> [str]
json.as_string(value) -> str
json.as_number(value) -> str            // preserves the JSON number spelling
json.as_bool(value) -> bool
json.null() -> Json
json.from_bool(value) -> Json
json.from_number(source) -> Json
json.from_string(value) -> Json
json.array(values) -> Json
json.object(keys, values) -> Json
```

Object member order and number spelling are preserved by `stringify`.

### `std.err`

`use std.err` documents the error surface; `err(message)` raises an error caught by `trap`. See [Error Handling](#error-handling).

### `std.option`

`use std.option` exports the enum `Option { Some(long), None }` and helpers:

```terse
use std.option

go {
  val present = option.some(9)
  val missing = option.none()
  pr(option.unwrap_or(present, 0))
  pr(option.unwrap_or(missing, 7))
}
```

`Option` is data, not an exception mechanism. Pattern-match it or call `option.unwrap_or(value, fallback)`.

### `std.result`

`use std.result` exports the enum `Result { Ok(long), Err(str) }` and helpers:

```terse
use std.result

go {
  val ok = result.ok(3)
  val bad = result.err("nope")
  pr(result.unwrap_or(ok, -1))
  pr(result.unwrap_or(bad, -1))
}
```

`result.err(...)` is a data constructor and is distinct from the throwing `err(...)` built-in.

### `std.tst`

`use std.tst` provides unit-test assertions. The compiler supplies file and line information automatically for calls in test files.

```terse
use std.tst

fn t_arithmetic() {
  tst.eq(2 + 2, 4)
  tst.ne(2, 3)
  tst.chk("hello", "hello")     // expected first, actual second
}
```

| Call | Description |
|------|-------------|
| `tst.eq(got, expected)` | Values must be equal; overloaded for `long`, `str`, and `bool`. |
| `tst.ne(got, unexpected)` | Values must differ; overloaded for `long`, `str`, and `bool`. |
| `tst.chk(expected, actual)` | Same as equality with expected first. |
| `tst.check.equals(got, expected)` | Alias equality form. |
| `tst.report()` | Print failure summary if any and return the failure count. |

Assertions continue after a failure, print `FAIL <file>:<line>: ...` to stderr, and accumulate a failure count. On success the suite is quiet. In `t_*.te` test files the compiler injects a call to every zero-arg `t_*` function followed by `tst.report()`, and the process exit status is the failure count. See [Unit tests](#unit-tests).

### `std.prc`

`use std.prc` exposes `prc.exec(cmd) -> str`, which runs a shell command and returns its standard output as a string (stderr is not captured).

```terse
use std.prc

go {
  val out = prc.exec("printf hello")
  pr(out)
}
```

---

## Optional Packages

Optional packages live under `lib/` and are imported by their dotted path. They are shipped with the source tree but are not part of the frozen `std.*` surface.

### `time.tim`

Import with `use time.tim` (the host also recognizes `time.*` and `tim.*` prefixes):

```terse
use time.tim

go {
  val start = tim.mono()
  tim.wait(10)
  pr(fmt("elapsed ms: ", tim.elapsed(start)))
  pr(tim.fmt("%Y-%m-%d %H:%M:%S", tim.now_s()))
}
```

| Function | Description |
|----------|-------------|
| `tim.now() -> long` | Unix wall-clock milliseconds. |
| `tim.now_s() -> long` | Unix epoch seconds. |
| `tim.mono() -> long` | Monotonic milliseconds for measuring intervals. |
| `tim.wait(ms)` | Blocking sleep; under `~>` in an event-loop task, suspends instead. |
| `tim.elapsed(start) -> long` | Milliseconds since a previous `mono()` reading. |
| `tim.fmt(pattern, unix_s) -> str` | Format a Unix timestamp with `strftime`-style patterns. |
| `tim.parse(s) -> long` | Parse `"YYYY-MM-DD HH:MM:SS"` local time into Unix seconds, or `-1`. |
| `tim.after(ms, f)` | Sleep, then call a zero-arg callback synchronously. |
| `tim.before(deadline_mono, f)` | Call `f` if the monotonic deadline has not passed. |
| `tim.at(when, f)` | Sleep until local wall time `when`, then call `f`. |

### `calc.math` and `calc.complex`

`use calc.math` provides integer helpers:

```terse
use calc.math

go {
  pr(math.abs(0 - 3))
  pr(math.fact(5))
  pr(math.max(4, 9))
}
```

`use calc.complex` provides the `Complex` record (`r: dbl`, `i: dbl`), its `.str()` method, and functions `add`, `sub`, `mul`, `div`, `sqr`, and `abs`:

```terse
use calc.complex

go {
  val z = Complex { r: 3.0, i: 4.0 }
  pr(fmt(complex.abs(z)))
}
```

### `crypto.crypto`

`use crypto.crypto` is a pure-Terse package (no native dependencies) returning lowercase hex digests:

```text
crypto.sha256(message) -> str
crypto.hmacSha256(key, message) -> str
crypto.pbkdf2Sha256(password, salt, iterations, keyLen) -> str
crypto.hashPassword(password, salt) -> str
crypto.verifyPassword(password, salt, expected) -> bool
crypto.makeSalt(seed = "") -> str
```

`hashPassword` uses PBKDF2-HMAC-SHA256 with `HASH_ITERATIONS` (default 1000) and encodes `pbkdf2-sha256$<iterations>$<hex>`. `verifyPassword` checks iteration bounds and compares the derived key. `makeSalt` returns 32 lowercase hex characters derived from its seed and clocks; mix in OS entropy when you need unpredictable salts. These helpers are intended for password storage, not general-purpose encryption.

### `cnx.http` and `cnx.nhttp`

`use cnx.http` provides HTTP types, formatting/parsing, a blocking single-connection server, and HTTP client helpers. Import types and constants unqualified with `use cnx.http.*`.

Key values and functions:

```text
http.TXT_PLAIN                 // "text/plain; charset=utf-8"
http.APP_JSON                  // "application/json; charset=utf-8"

en Status { ok = 200, created = 201, no_content = 204,
            bad_request = 400, unauthorized = 401, forbidden = 403,
            not_found = 404, method_not_allowed = 405, conflict = 409,
            server_error = 500 }

Req { method: str, path: str, query: str, body: str }
Res { status: Status, body: str, ctype: str }
Rsp { status: Status, body: str, ctype: str }

http.success(body, ctype) -> Rsp
http.fail(status, body, ctype) -> Rsp
http.corsHeaders(origin = "*", methods = "...", allow_headers = "...") -> str
http.parseReq(raw) -> Req
http.statusOf(code) -> Status
http.formatRsp(res, headers = "") -> str
http.formatResponse(resp, headers = "") -> str

http.srv(port, handler: fn(Req) -> Rsp, headers = "")
http.get(url) -> Rsp
http.post(url, body, ctype = "application/json", headers = "") -> Rsp
http.put(url, body, ctype) -> Rsp
http.delete(url) -> Rsp
http.request(method, url, body, ctype) -> Rsp
http.requestWithHeaders(method, url, body, ctype, headers) -> Rsp
```

`Req.get()` and `Req.post()` return the request path when the method matches, or `""`. HTTP responses use the `Status` enum; `statusOf(code)` maps common status codes to `Status` values, falling back to `server_error`.

Blocking server:

```terse
use cnx.http.*
use time.tim

fn handle(r: Req) -> Rsp {
  if r.get() {
    "/" => ret success("hello\n", TXT_PLAIN)
    "/slow" => {
      tim.wait(100)
      ret success("ok\n", TXT_PLAIN)
    }
  }
  ret fail(Status.not_found, "not found\n", TXT_PLAIN)
}

go {
  srv(8765, handle)
}
```

For concurrent connections, use `use cnx.nhttp` and define an event-loop handler with `~~>`/`~>` as shown in [Event-loop async](#event-loop-async-and-await):

```terse
use cnx.nhttp
use cnx.http.*

~~> fn handle(r: Req) -> Rsp {
  ret success("hello\n", TXT_PLAIN)
}

go {
  nhttp.asrv(8777, handle)
}
```

`nhttp.asrv(port, handler, headers = "")` is implemented on the non-blocking select server (`sock.nb_srv`) and marks `~>` suspension points. HTTPS client requests use TLS via OpenSSL when the program uses `cnx.http`.

### `cnx.db`, `cnx.dbSqlite`, and `cnx.dbPgsql`

`cnx.db` defines shared configuration, status constants, and traits:

```text
DbConfig { driver: str, dsn: str }
DB_OK = 0, DB_ERROR = -1, DB_ROW = 1, DB_DONE = 0
DB_INTEGER = 1, DB_FLOAT = 2, DB_TEXT = 3, DB_BLOB = 4, DB_NULL = 5

tr DbConnection { ... }
tr DbStatement { ... }
tr DbRow { ... }
```

Concrete backends require an explicit compiler feature:

- `use cnx.dbSqlite` with `--feature sqlite` (also `make run.db`). Use driver `"sqlite"` and a SQLite path or `":memory:"`. `open(path)` is shorthand for `connect(DbConfig { driver: "sqlite", dsn: path })`.
- `use cnx.dbPgsql` with `--feature pgsql`. Use driver `"postgres"`, a libpq DSN, and `$1`, `$2`, ... placeholders.

Typical SQLite usage:

```terse
use cnx.db.*
use cnx.dbSqlite.*

go {
  val conn = open(":memory:")
  if conn.isOpen() {
    conn.exec("CREATE TABLE notes (id INTEGER, body TEXT)")
    val insert = conn.prepare("INSERT INTO notes (id, body) VALUES (?, ?)")
    insert.bindInt(1, 7)
    insert.bindText(2, "hello")
    insert.step()
    insert.finalize()

    val query = conn.prepare("SELECT id, body FROM notes")
    if query.step() == DB_ROW {
      val row = query.row()
      pr(row.asInt(0))
      pr(row.text(1))
    }
    query.finalize()
    conn.close()
  } else {
    pr(conn.error())
  }
}
```

Connection and statement methods include `isOpen`, `error`, `close`, `exec`, `prepare`, `bindText`, `bindInt`, `bindDouble`, `bindNull`, `step`, `reset`, `clearBindings`, `finalize`, `columnCount`, `row`, `columnName`, `columnType`, `isNull`, `text`, `asInt`, and `asDouble`. `step()` returns `DB_ROW`, `DB_DONE`, or `DB_ERROR`. Check `isNull` before interpreting a SQL NULL as text. Trait contracts cover no-argument operations; parameterized binding and column accessors remain on concrete backend record types.

---

## Tooling, Tests, and Diagnostics

### Compiler CLI

```sh
python3 compiler/tersec.py build <source.te> [-o output] [-f] [--keep-c]
python3 compiler/tersec.py run   <source.te> [-o output] [-f]
python3 compiler/tersec.py check <source.te> [--diagnostics text|json] [--stdin]
python3 compiler/tersec.py lib   <module.te>
```

Common options:

| Option | Meaning |
|--------|---------|
| `-o`, `--output <path>` | Output binary path; default is `$TERSE_OUT/<name>` or `~/.terse/out/<name>`. |
| `-f`, `--force` | Rebuild even if the output appears up to date. |
| `--keep-c` | Keep the generated C file next to the output. |
| `--no-libs` | Skip linking cached library objects. |
| `--feature sqlite` / `--feature pgsql` | Enable database runtime features (repeatable). |
| `--target windows` | Cross-compile for Windows with MinGW. |
| `--diagnostics json` | Machine-readable diagnostics for `check`. |
| `--stdin` | Read source from standard input for `check` (still supply a source path). |
| `--verbose` | Extra compiler tracing. |
| `-v`, `--version` | Print compiler version. |
| `-a`, `--announce` | Print the file being compiled. |

`check` prints `OK` and exits 0 on success. Syntax and type errors are reported with source locations where available (`file:line:col: message`) and exit non-zero.

Environment variables include `TERSE_HOME` (base install/output directory, default `~/.terse`), `TERSE_OUT` (default binary output directory), `TERSE_LIB` (user module root), `TERSE_VERBOSE`, `CC` (C compiler), `TERSE_TARGET`, and `MINGW_CC` for Windows cross-compilation. TLS for `cnx.http` can be controlled with `TERSE_NO_TLS` / `TERSE_FORCE_TLS` / `TERSE_TLS` when needed.

### `te` launcher

The installed `te` command wraps the compiler:

```sh
te hello.te          # run hello.te
te -b hello.te       # build
te -r hello.te       # run
te -t                # test all
te -h                # usage
```

### Make targets

From the project root:

| Target | Purpose |
|--------|---------|
| `make run.NAME [dir=src]` | Build and run `src/NAME.te` (or another directory via `dir=`). |
| `make bld.NAME [dir=src]` | Build a source file. |
| `make tst.NAME` | Build and run one `tst/NAME.te` test. |
| `make tst` | Run all top-level `tst/t_*.te` tests. |
| `make verify` / `make verify-all` | Run host compiler unit tests and all Terse tests. |
| `make run.db` | Run the SQLite example with `--feature sqlite`. |
| `make tcc` / `make bootstrap` / `make bootstrap-verify` | Experimental native compiler bootstrap targets. |

The cross-platform test runner can be invoked directly:

```sh
python3 support/run_tst.py              # all tst/t_*.te
python3 support/run_tst.py t_hi         # one test
python3 support/run_tst.py --list       # list tests
```

### Unit tests

Test files live under `tst/` in files named `t_*.te` (including subdirectories such as `tst/usage/`). A test file needs no `go`: the compiler automatically calls every zero-argument function whose name starts with `t_`, in declaration order, and reports the failure count. Tests may import parallel modules under `src/` and can see non-public symbols of modules they test.

```terse
// tst/t_greet.te
use std.tst
use greeting

fn t_greeting() {
  tst.eq(greet("Ada"), "Hello, Ada!")
}
```

Test failures continue and print diagnostics to stderr:

```text
FAIL tst/t_greet.te:5: expected "Hello, Ada!", got "Hi, Ada!"
FAILED 1 of 1 check(s)
```

The process exit status equals the failure count; a passing suite prints nothing and exits 0. `tst/errors/` contains files expected to fail compilation, and `tst/failures/` contains tests that intentionally fail assertions.

### Diagnostics

The host compiler reports hard errors before invoking the C backend when possible. Typical messages include:

- `unknown name 'X'`
- `unknown function 'X'`
- `type error: type mismatch ...`
- `type error: cannot assign 'Y' to 'X'`
- `type error: 'X' expects N argument(s), got M`
- `type error: unknown field 'f' on record 'R'`

Locations use `path:line:col` where the AST carries line/column information. If C compilation or linking fails, the compiler includes the backend phase, source path, and backend diagnostic; generated function bodies carry C line directives so many backend errors point back to the corresponding Terse function body. Some generated-code or linker errors may only point to generated C.

---

## Grammar Summary

This is a compact summary of the source grammar accepted by the host parser. It is not a replacement for the parser; see [BNF.md](BNF.md) for a fuller presentation.

### Program and declarations

```ebnf
program        ::= { item }
item           ::= use-decl | type-decl | record-decl | enum-decl
                 | trait-decl | fix-decl | fn-decl | go-decl
                 | top-level-statement   (* only to produce entrypoint errors *)

use-decl       ::= "use" use-item { "," use-item }
use-item       ::= path [ "as" ident ]
                 | path ".*"
                 | path ".{" use-item { "," use-item } "}"
path           ::= ident { "." ident }

type-decl      ::= [ "pub" ] "type" ident "=" type
record-decl    ::= [ "pub" ] ident type-params? "{" [ field { "," field } [ "," ] ] "}"
field          ::= ident ":" type

enum-decl      ::= "en" ident type-params? "{" [ variant { "," variant } [ "," ] ] "}"
variant        ::= ident [ "(" [ type { "," type } [ "," ] ] ")" ]
                 | ident "=" int

trait-decl     ::= [ "pub" ] "tr" ident type-params? "{" { trait-method } "}"
trait-method   ::= "fn" ident params [ "->" type ]

fix-decl       ::= [ "pub" ] "fix" ident [ ":" type ] "=" expr

fn-decl        ::= [ "pub" ] [ "~~" | "~~>" ] "fn" fn-name params
                   [ "->" type ] fn-body
fn-name        ::= ident [ "." ident ]           (* ident "." ident = method *)
fn-body        ::= "=" expr | block
params         ::= "(" [ param { "," param } [ "," ] ] ")"
param          ::= ident [ ":" type ] [ "=" expr ]

go-decl        ::= "go" ( "(" ")" | expr )
```

Notes:

- `go` may be followed by `go()`, a block, or another expression; top-level statements are rejected by the compiler after parsing.
- The current parser accepts `pub` before `fn`, `~~ fn`, record declarations, `fix`, `type`, and `tr`, but does not accept `pub ~~>`.
- Type parameters on declarations use `[T]`, `[A, B]`, or bounded forms `[T: Trait]`, `[T: TraitA + TraitB]`.
- `pub fn Type.method(...)` marks a method public where accepted.

### Types

```ebnf
type           ::= ident [ "[" type { "," type } [ "," ] "]" ]
                 | "fn" "(" [ type { "," type } [ "," ] ] ")" [ "->" type ]
                 | "[" type "]"
                 | "{" type ":" type "}"
                 | "(" ")"
                 | "(" type "," type { "," type } [ "," ] ")"
```

Map types are semantically string-keyed in the current implementation (`{str: V}` with `V` as `long` or `str`). Lists are `[T]`, tuples `(T1, T2, ...)`, and function types `fn(T1, ...) -> R` or bare `fn`.

### Expressions

```ebnf
expr           ::= pipe-expr
pipe-expr      ::= assign-expr { "|>" assign-expr }
assign-expr    ::= ternary-expr [ assign-op assign-expr ]
assign-op      ::= "=" | "+=" | "-=" | "*=" | "/=" | "%="
ternary-expr   ::= or-expr [ "?" expr ":" ternary-expr ]
or-expr        ::= and-expr { "||" and-expr }
and-expr       ::= cmp-expr { "&&" cmp-expr }
cmp-expr       ::= add-expr { cmp-op add-expr }
cmp-op         ::= "==" | "!=" | "<" | ">" | "<=" | ">="
add-expr       ::= mul-expr { ( "+" | "-" ) mul-expr }
mul-expr       ::= unary-expr { ( "*" | "/" | "%" ) unary-expr }
unary-expr     ::= ( "!" | "-" | "~" | "~>" ) unary-expr | postfix-expr

postfix-expr   ::= primary-expr { postfix-op }
postfix-op     ::= "." ident
                 | "(" [ expr { "," expr } [ "," ] ] ")"
                 | "[" expr "]"
                 | "[" expr ".." expr "]"
                 | "trap" ident ":" block

primary-expr   ::= int | float | string | "true" | "false"
                 | ident | "pr" | "npr"
                 | "(" ")" | "(" expr ")"
                 | "(" expr "," expr { "," expr } [ "," ] ")"
                 | list-lit | map-lit | record-lit
                 | lambda-expr | if-expr | loop-expr | block
                 | ret-expr | "brk" [ expr ] | "skip" | "drain"

list-lit       ::= "[" [ list-item { "," list-item } [ "," ] ] "]"
list-item      ::= expr | "..." expr
map-lit        ::= "{:" "}"
                 | "{" expr ":" expr { "," expr ":" expr } [ "," ] "}"
record-lit     ::= ident "{" [ ident ":" expr { "," ident ":" expr } [ "," ] ] "}"
lambda-expr    ::= "|" [ param { "," param } [ "," ] ] "|" expr

block          ::= "{" { statement } [ expr ] "}"
statement      ::= ("val" | "var") binding
                 | ret-expr
                 | "brk" [ expr ] | "skip" | "drain"
                 | expr
binding        ::= name [ ":" type ] "=" expr
name           ::= ident | "_" | name "," name        (* tuple names, no type annotation *)

ret-expr       ::= "ret" [ expr ]
```

### Control flow and patterns

```ebnf
if-expr        ::= "if" expr ( block | expr ) [ "else" ( if-expr | block | expr ) ]
                 | "if" expr "{" { match-arm } "}" [ "else" block ]

match-arm      ::= pattern [ "if" expr ] "=>" expr [ "," ]

pattern        ::= "_"
                 | ident                                  (* binding *)
                 | int | string | "true" | "false"
                 | "(" ")"
                 | "(" pattern "," pattern { "," pattern } [ "," ] ")"
                 | "[" [ pattern { "," pattern } [ "," ] ] "]"
                 | ident "." ident [ "(" [ pattern { "," pattern } [ "," ] ] ")" ]
                 | ident "{" [ field-pat { "," field-pat } [ "," ] ] "}"

field-pat      ::= ident [ ":" pattern ]

loop-expr      ::= "lp" ident ":" expr ( block | expr )
                 | "lp" [ ("val" | "var") binding | expr ] ";" [ expr ] ";"
                        [ expr ] ( block | expr )
                 | "lp" expr ( block | expr )
```

Notes:

- Ordinary `if` supports `else if`; pattern-style `if` (arms with `=>`) does not accept `else if` and uses `_` or a trailing `else` block as catch-all.
- The third `lp` form is the condition loop (`lp condition { ... }`), while the second is the C-style loop. In the C-style form, the first clause may be an assignment expression such as `i = 0` or a `val`/`var` binding.
- Pattern arms may be separated by optional commas; match results yield the first matching arm's value.

---

## Implementation Notes and Limitations

The host compiler is the conformance reference for Terse 0.3. Keep the following current implementation details in mind:

- **Entry point:** `go` is required for executable programs, exactly one per program, and `fn main` is an error. Top-level statements are rejected. Test files under `tst/**/t_*.te` are auto-run without `go`.
- **`val` versus `var`:** `val` is intended as an immutable binding, but reassignment to a `val` local is currently accepted and compiled by the host compiler. Use `var` for variables you intend to mutate.
- **Value semantics:** records, lists, maps, and strings are copied as values at bindings and calls. Container-returning operations produce new values. Maps support in-place key assignment (`m[k] = v`) on variables, but direct list index assignment (`xs[i] = v`) is not supported; use `ins`/`rmv`/`+` and reassign the list.
- **Pattern matching:** tuple, enum, literal, binding, and wildcard patterns are the reliable host-codegen path. List and record patterns are parsed and type-checked but have limited codegen support; avoid relying on them for binding fields. Pattern matching is not checked for exhaustiveness; an unmatched `if` pattern yields the that result type's zero value.
- **Generic enum names:** construction uses source type arguments (`Opt[long].Some(3)`), but pattern arms and type annotations must use the monomorphized name (`Opt__long.Some(x)`, `val o: Opt__long = ...`). Writing `val o: Opt[long]` fails in the C backend.
- **Generics:** generic functions, records, enums, and traits are monomorphized. Type arguments can be inferred or written explicitly. Type aliases are non-generic. Generic traits and bounds are supported for functions and trait-typed values; methods cannot have default parameters.
- **Traits:** satisfaction is structural and implicit. Traits are module-local by default and exported across modules with `pub tr`; tests can see non-public traits of tested modules. Trait adapters currently cover no-argument trait methods; parameterized methods remain on concrete record types.
- **Modules:** enums are public by default; functions, records, traits, aliases, and constants need `pub`, and plain `fix` is file-local. Tests can see non-public symbols of tested modules.
- **Floating-point printing:** `fmt` stringifies floating-point values, while `pr` has limited direct formatting support for floats. Build a string with `fmt(x)` and print that when printing `flt`/`dbl` values.
- **String model:** strings are byte strings. Index/slice/length operations and `fnd`/`sub` use byte offsets; case conversion and trimming are ASCII-only. There is no interpolation syntax; use `+` or `fmt`.
- **No Unicode/UTF-8 decoding layer:** slicing can split a multi-byte UTF-8 code point; treat strings as bytes unless your application handles encoding itself.
- **Memory:** runtime lists, maps, strings, closures, and trait adapters are allocated from an arena allocator. There is no per-value free or garbage collector. `arena.reset()` can be used at explicit safe points, but it invalidates all arena-backed values created since the last reset.
- **Async:** `~~`/`~` uses host threads and `~~>`/`~>` drives a non-blocking event loop for supported I/O. Do not block an event-loop task with a thread join or a blocking sleep unless you intend to stall the loop. Plain `io.*` and `sock.*` calls are blocking.
- **C backend:** the host compiler generates C11 and invokes `cc`/`gcc`/`clang` at `-O0 -std=c11` for portability. Some invalid or unsupported operations pass type checking and surface as C backend errors; diagnostics are best-effort with source locations when available. Known codegen gaps in this release include direct chaining on method-call or string-method-call results (`p.moved(1, 1).sum()`, `s.trim().up()`), string-returning inline lambdas passed to `map` on `[str]`, generic enum source-name annotations (`Opt[long]`), and `values(m)` on maps. Bind intermediate results, use named helpers or explicit loops, and use mangled names as noted above.
- **Experimental native compiler:** `compiler/tc.te` is a self-hosting subset, not full parity with `tersec.py`. Its documented supported subset includes simple standalone programs, typed lists (`[long]`, `[int]`, `[bool]`, `[str]`) with `push`, `len`, indexing, and typed parameters/returns. Use the host compiler for conformance and full library support.
- **Optional packages:** database backends require `--feature sqlite` or `--feature pgsql` and their native client libraries. HTTPS requires OpenSSL development files. There is no package registry; third-party modules are files on the module search path.
- **Language surface limits:** there are no bitwise operators, hex/binary literals, exponent float literals, string interpolation, classes, interfaces with explicit `impl`, or package manager. Use pattern `if`, records/traits, modules, and the standard library described above.

For the complete test suite and working examples, see `tst/`, `src/`, and `compiler/test_compiler.py`.
