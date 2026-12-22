#!/usr/bin/env python3
"""Terse Type Checker — type checks AST programs."""
from __future__ import annotations

import copy

from .ast import (
    TypeNode, Param, Expr, IntLit, FloatLit, BoolLit, StrLit, Var,
    Binary, Unary, AwaitExpr, Call, Member, IfExpr, TernaryExpr, LetExpr,
    RetExpr, JumpExpr, Lambda, LoopExpr, ForInExpr, AssignExpr,
    Block, ListLit, MapLit, Index, SliceExpr, FnDecl, TrapExpr, TupleLit, TupleLetExpr,
    RecDecl, TraitDecl, MethodDecl, UseDecl, RecordLit, EnumVariantDecl,
    EnumDecl, FixDecl, Wildcard, LiteralPattern, BindPattern, SpreadExpr,
    EnumVariant, RecordPattern, TuplePattern, ListPattern, MatchArm, MatchExpr,
    Program,
)
from .utils import (
    _TYPE_ALIASES, _fn_type_tag, _norm_type_name, _mangle_overload,
    _resolve_overload, _types_compatible, _type_node_name,
    _subst_type_name, _subst_type_node, _mangle_generic,
)


class TypeChecker:
    def __init__(self, source_path=None):
        self.source_path = source_path
        self.funcs = {}
        self.env = {}
        self.errors = []
        self.current_fn = None
        self.current_ret = None
        self.recs = {}
        self.enums = {}
        self.sigs = {}     # trait name -> list of (method_name, [param_type_names], ret_type_name)
        self.methods = {}  # (receiver, method_name) -> ([param_type_names], ret_type_name)
        self.satisfied = set()  # set of (trait_name, struct_name) pairs
        self.generic_traits = {}
        self.generic_recs = {}
        self.generic_enums = {}
        self.generic_fns = {}  # name -> FnDecl with type_params
        self.overloads = {}  # name -> [(param_types, cname, ret)]
        self.function_decls = {}  # name -> concrete FnDecl overloads
        self.specialized = {}  # mangled -> FnDecl / rec / en
        self.prog = None

    def _located(self, line, col, message):
        if self.source_path and line and col:
            return f"{self.source_path}:{line}:{col}: {message}"
        if self.source_path:
            return f"{self.source_path}: {message}"
        return message

    def _node_location(self, node):
        """Best-effort source location; walk common child attrs if missing."""
        if node is None:
            return 0, 0
        line = getattr(node, 'line', 0) or 0
        col = getattr(node, 'col', 0) or 0
        if line and col:
            return line, col
        for attr in (
            'value', 'expr', 'left', 'right', 'func', 'obj', 'coll', 'cond',
            'then', 'els', 'target', 'body', 'iterable', 'subject', 'handler',
        ):
            child = getattr(node, attr, None)
            if child is not None and child is not node:
                cl, cc = self._node_location(child)
                if cl and cc:
                    return cl, cc
        items = getattr(node, 'args', None) or getattr(node, 'items', None) or getattr(node, 'stmts', None)
        if items:
            for child in items:
                cl, cc = self._node_location(child)
                if cl and cc:
                    return cl, cc
        return line, col

    def _err(self, node, message):
        """Append a located type error from an AST node (or None)."""
        line, col = self._node_location(node)
        self.errors.append(self._located(line, col, message))

    def _check_alternative_types(self, then_expr, else_expr, form):
        then_type = self.check(then_expr)
        else_type = self.check(else_expr)
        if not self._assignment_compatible(then_type, else_type):
            self.errors.append(
                self._located(
                    *self._node_location(else_expr),
                    f"type error: {form} branches have incompatible types "
                    f"'{then_type}' and '{else_type}'"
                )
            )
        return then_type

    def _type_name(self, t):
        if t is None:
            return 'long'
        if getattr(t, 'name', None) in _TYPE_ALIASES:
            return _norm_type_name(t)
        if t.name == 'list' and t.args:
            return f"list_{self._type_name(t.args[0])}"
        return t.name

    def compute_satisfaction(self, prog):
        """Structural trait satisfaction."""
        self.prog = prog
        self.generic_traits = {sig.name: sig for sig in prog.sigs if getattr(sig, 'type_params', None)}
        self.sigs = {}
        for sig in prog.sigs:
            if getattr(sig, 'type_params', None):
                continue  # specialized views filled below
            self.sigs[sig.name] = [
                (m[0], [self._type_name(p.typ) for p in m[1]], self._type_name(m[2]))
                for m in sig.methods
            ]
        self.methods = {
            (m.receiver, m.name): (
                [self._type_name(p.typ) for p in m.params],
                self._type_name(m.ret),
            )
            for m in prog.methods
        }
        self.satisfied = set()  # (trait_name, struct) or (trait_name, (args...), struct)

        concrete_recs = [r for r in prog.recs if not getattr(r, 'type_params', None)]
        # Non-generic traits
        for sig_name, sig_methods in self.sigs.items():
            for rec in concrete_recs:
                if self._matches(rec.name, sig_methods):
                    self.satisfied.add((sig_name, rec.name))

        # Generic traits: for each concrete type C, try Eq[C] etc.
        for sig in prog.sigs:
            tps = getattr(sig, 'type_params', None) or []
            if not tps:
                continue
            for rec in concrete_recs:
                if len(tps) == 1:
                    mapping = {tps[0]: rec.name}
                else:
                    mapping = {tp: rec.name for tp in tps}
                sig_methods = []
                for mname, params, ret in sig.methods:
                    ps = []
                    for p in params:
                        if p.typ is not None:
                            ps.append(self._type_name(_subst_type_node(p.typ, mapping)))
                        else:
                            ps.append('long')
                    rt = self._type_name(_subst_type_node(ret, mapping)) if ret else 'long'
                    sig_methods.append((mname, ps, rt))
                if self._matches(rec.name, sig_methods):
                    args = tuple(mapping[tp] for tp in tps)
                    mangled = _mangle_generic(sig.name, list(args))
                    self.sigs[mangled] = sig_methods
                    self.satisfied.add((sig.name, args, rec.name))
                    self.satisfied.add((mangled, rec.name))  # also as specialized name

    def _matches(self, struct_name, sig_methods):
        for mname, mparams, mret in sig_methods:
            key = (struct_name, mname)
            if key not in self.methods:
                return False
            mp, mr = self.methods[key]
            if mp != mparams or mr != mret:
                return False
        return True

    def check_program(self, prog):
        self.prog = prog
        _TYPE_ALIASES.clear()
        for alias in getattr(prog, 'aliases', []) or []:
            if alias.name in _TYPE_ALIASES:
                self.errors.append(
                    self._located(
                        alias.line, alias.col,
                        f"type error: duplicate type alias '{alias.name}'"
                    )
                )
            else:
                _TYPE_ALIASES[alias.name] = alias.typ

        def resolve_alias(name, stack):
            if name in stack:
                alias = next(
                    (item for item in getattr(prog, 'aliases', []) or [] if item.name == name),
                    None,
                )
                if alias is not None:
                    self.errors.append(
                        self._located(
                            alias.line, alias.col,
                            f"type error: cyclic type alias '{name}'"
                        )
                    )
                return
            typ = _TYPE_ALIASES.get(name)
            if typ is None:
                return
            target_name = getattr(typ, 'name', None)
            if target_name in _TYPE_ALIASES:
                resolve_alias(target_name, stack | {name})
            for arg in getattr(typ, 'args', []) or []:
                arg_name = getattr(arg, 'name', None)
                if arg_name in _TYPE_ALIASES:
                    resolve_alias(arg_name, stack | {name})

        for alias in getattr(prog, 'aliases', []) or []:
            resolve_alias(alias.name, set())

        self.compute_satisfaction(prog)
        self.recs = {}
        self.generic_recs = {}
        for r in prog.recs:
            if getattr(r, 'type_params', None):
                self.generic_recs[r.name] = r
            else:
                self.recs[r.name] = {n: (self._type_name(t) if t else 'long') for n, t in r.fields}
        self.enums = {}
        self.generic_enums = {}
        for e in prog.enums:
            if getattr(e, 'type_params', None):
                self.generic_enums[e.name] = e
            else:
                self.enums[e.name] = {v.name: [self._type_name(t) for t in v.fields] for v in e.variants}
        known_types = {
            'bool', 'str', 'chr', 'byte', 'int', 'long', 'flt', 'dbl',
            'unit', 'fn', 'list', 'map', 'tuple', 'List', 'Map',
        } | set(self.recs) | set(self.enums) | set(self.sigs) \
            | set(self.generic_recs) | set(self.generic_enums) \
            | set(self.generic_traits) | set(_TYPE_ALIASES)
        self.known_types = known_types
        for alias in getattr(prog, 'aliases', []) or []:
            def validate_alias_type(typ):
                name = getattr(typ, 'name', None)
                if name not in known_types and name not in _TYPE_ALIASES:
                    self.errors.append(
                        self._located(
                            alias.line, alias.col,
                            f"type error: unknown type '{name}' in type alias '{alias.name}'"
                        )
                    )
                for arg in getattr(typ, 'args', []) or []:
                    validate_alias_type(arg)
            validate_alias_type(alias.typ)
        for function in prog.funcs:
            type_params = set(getattr(function, 'type_params', []) or [])
            for param in function.params:
                self._validate_type_node(
                    param.typ,
                    type_params,
                    f"parameter '{param.name}' of function '{function.name}'",
                    function,
                )
            self._validate_type_node(
                function.ret,
                type_params,
                f"return type of function '{function.name}'",
                function,
            )
        for record in prog.recs:
            type_params = set(getattr(record, 'type_params', []) or [])
            for field_name, field_type in record.fields:
                self._validate_type_node(
                    field_type,
                    type_params,
                    f"field '{field_name}' of record '{record.name}'",
                    record,
                )
        for enum in prog.enums:
            type_params = set(getattr(enum, 'type_params', []) or [])
            for variant in enum.variants:
                for field_type in variant.fields:
                    self._validate_type_node(
                        field_type,
                        type_params,
                        f"payload of '{enum.name}.{variant.name}'",
                        enum,
                    )
        for trait in prog.sigs:
            type_params = set(getattr(trait, 'type_params', []) or [])
            for method_name, params, return_type in trait.methods:
                for param in params:
                    self._validate_type_node(
                        param.typ,
                        type_params,
                        f"parameter '{param.name}' of trait method '{trait.name}.{method_name}'",
                        trait,
                    )
                self._validate_type_node(
                    return_type,
                    type_params,
                    f"return type of trait method '{trait.name}.{method_name}'",
                    trait,
                )
        for method in prog.methods:
            for param in method.params:
                self._validate_type_node(
                    param.typ,
                    (),
                    f"parameter '{param.name}' of method '{method.receiver}.{method.name}'",
                    method,
                )
            self._validate_type_node(
                method.ret,
                (),
                f"return type of method '{method.receiver}.{method.name}'",
                method,
            )
        for fix in getattr(prog, 'fixes', []) or []:
            self._validate_type_node(
                fix.typ, (), f"type annotation of '{fix.name}'", fix
            )
        self.fixes = {}
        for c in getattr(prog, 'fixes', []) or []:
            if c.typ is not None:
                self.fixes[c.name] = self._declared_type_name(c.typ)
            else:
                self.fixes[c.name] = self.check(c.value)
        self.overloads = {}
        self.generic_fns = {}
        self.function_decls = {}
        for f in prog.funcs:
            if getattr(f, 'type_params', None):
                self.generic_fns[f.name] = f
                continue
            self.function_decls.setdefault(f.name, []).append(f)
            ats = [self._declared_type_name(p.typ) if p.typ else 'long' for p in f.params]
            ret = self._declared_type_name(f.ret) if f.ret else 'long'
            existing = self.overloads.setdefault(f.name, [])
            for pats, pret in existing:
                if pats == ats:
                    self._err(
                        f,
                        f"type error: duplicate overload '{f.name}({', '.join(ats)})'"
                    )
                    break
            else:
                existing.append((ats, ret))
            self.funcs[f.name] = (ats, ret)  # last wins for simple lookup
        for f in prog.funcs:
            if getattr(f, 'type_params', None):
                continue  # check specialized clones on demand
            self.current_fn = f.name
            self.current_ret = _norm_type_name(f.ret) if f.ret else 'long'
            self.env = {}
            for p in f.params:
                ptype = (
                    _fn_type_tag(p.typ) if p.typ and getattr(p.typ, 'name', None) == 'fn'
                    else (self._declared_type_name(p.typ) if p.typ else 'long')
                )
                if p.default is not None:
                    default_type = self.check(p.default)
                    if not _types_compatible(ptype, default_type):
                        self.errors.append(
                            self._located(
                                *self._node_location(p.default),
                                f"type error: default for parameter '{p.name}' in function "
                                f"'{f.name}' has type '{default_type}', expected '{ptype}'"
                            )
                        )
                self.env[p.name] = ptype
            body_t = self.check(f.body)
            if body_t and not _types_compatible(self.current_ret, body_t):
                self.errors.append(
                    self._located(
                        *self._node_location(f.body),
                        f"type error: function '{f.name}' returns "
                        f"'{self.current_ret}' but body yields '{body_t}'"
                    )
                )
            self.current_fn = None
            self.current_ret = None
        if prog.toplevel is not None:
            self.env = {}
            self.current_fn = None
            self.current_ret = None
            self.check(prog.toplevel)
        return self.errors

    def _trait_satisfied(self, trait_name: str, concrete_type: str) -> bool:
        if (trait_name, concrete_type) in self.satisfied:
            return True
        if (trait_name, (concrete_type,), concrete_type) in self.satisfied:
            return True
        specialized = _mangle_generic(trait_name, [concrete_type])
        if (specialized, concrete_type) in self.satisfied:
            return True
        return False

    def _assignment_compatible(self, expected: str, actual: str) -> bool:
        return _types_compatible(expected, actual) or (
            expected in self.sigs
            and actual in self.recs
            and self._trait_satisfied(expected, actual)
        )

    def _declared_type_name(self, typ) -> str:
        if typ is None:
            return 'long'
        if getattr(typ, 'name', None) in _TYPE_ALIASES:
            return _norm_type_name(typ)
        if typ.name == 'list' and typ.args:
            return f"list_{self._declared_type_name(typ.args[0])}"
        if typ.name in self.generic_traits:
            trait = self.generic_traits[typ.name]
            if len(typ.args) == len(trait.type_params):
                return _mangle_generic(
                    typ.name, [_type_node_name(arg) for arg in typ.args]
                )
        if typ.name in self.generic_recs:
            mangled = self.specialize_rec(
                typ.name,
                [_type_node_name(arg) for arg in typ.args],
                getattr(self, 'prog', None),
            )
            if mangled:
                return mangled
        if typ.name in self.generic_enums:
            mangled = self.specialize_enum(
                typ.name,
                [_type_node_name(arg) for arg in typ.args],
                getattr(self, 'prog', None),
            )
            if mangled:
                return mangled
        return _norm_type_name(typ)

    def _validate_type_node(self, typ, allowed_types, context, node):
        if typ is None:
            return
        name = getattr(typ, 'name', None)
        if not self._is_known_type_name(name, allowed_types):
            self._err(node, f"type error: unknown type '{name}' in {context}")
        for arg in getattr(typ, 'args', []) or []:
            self._validate_type_node(arg, allowed_types, context, node)

    def _is_known_type_name(self, name, allowed_types=()):
        if name in self.known_types or name in allowed_types:
            return True

        generic_types = {
            **self.generic_recs,
            **self.generic_enums,
            **self.generic_traits,
        }
        for generic_name, declaration in generic_types.items():
            prefix = f'{generic_name}__'
            if not name.startswith(prefix):
                continue
            suffix = name[len(prefix):]
            arity = len(getattr(declaration, 'type_params', []) or [])
            candidates = self.known_types | set(allowed_types)

            def matches_args(rest, count):
                if count == 1:
                    return self._is_known_type_name(rest, allowed_types)
                for candidate in sorted(candidates, key=len, reverse=True):
                    if rest.startswith(candidate + '_') and self._is_known_type_name(
                        candidate, allowed_types
                    ) and matches_args(rest[len(candidate) + 1:], count - 1):
                        return True
                return False

            if arity and matches_args(suffix, arity):
                return True
        return False

    def _infer_generic_args(self, g, arg_types):
        mapping = {}
        def bind(tp, concrete):
            if tp not in g.type_params:
                return True
            if tp in mapping and mapping[tp] != concrete:
                self._err(
                    None,
                    f"type error: cannot infer '{tp}' as both '{mapping[tp]}' and '{concrete}'"
                )
                return False
            mapping[tp] = concrete
            return True
        for p, at in zip(g.params, arg_types):
            if p.typ is None:
                continue
            t = p.typ
            if isinstance(t, TypeNode) and t.name == 'list' and t.args:
                inner = _type_node_name(t.args[0])
                atn = at[5:] if isinstance(at, str) and at.startswith('list_') else ('long' if at in ('list', 'List', 'list_long') else at)
                if at in ('list', 'List', 'list_long'):
                    atn = 'long'
                elif isinstance(at, str) and at.startswith('list_'):
                    atn = at[5:]
                if not bind(inner, atn):
                    return None
            else:
                tn = _type_node_name(t)
                if not bind(tn, at):
                    return None
        if len(mapping) != len(g.type_params):
            missing = [t for t in g.type_params if t not in mapping]
            self._err(
                g,
                f"type error: cannot infer type args for '{g.name}' (need explicit {g.name}[{', '.join(g.type_params)}](...); missing {missing})"
            )
            return None
        return [mapping[t] for t in g.type_params]

    def specialize_generic(self, name: str, type_args: list, prog=None):
        g = self.generic_fns.get(name)
        if not g:
            return None
        if len(type_args) != len(g.type_params):
            self._err(
                g,
                f"type error: '{name}' expects {len(g.type_params)} type arg(s), got {len(type_args)}"
            )
            return None
        mapping = {tp: _type_node_name(ta) for tp, ta in zip(g.type_params, type_args)}
        for tp, bounds in getattr(g, 'type_param_bounds', {}).items():
            concrete = mapping.get(tp)
            if concrete is None:
                continue
            for bound in bounds:
                if not self._trait_satisfied(bound, concrete):
                    self._err(
                        g,
                        f"type error: '{concrete}' does not satisfy trait bound '{tp}: {bound}'"
                    )
                    return None
        mangled = _mangle_generic(name, list(mapping.values()))
        if mangled in self.funcs:
            return mangled
        nf = copy.deepcopy(g)
        nf.name = mangled
        nf.type_params = []
        for p in nf.params:
            if p.typ is not None:
                p.typ = _subst_type_node(p.typ, mapping)
        if nf.ret is not None:
            nf.ret = _subst_type_node(nf.ret, mapping)
        def walk(e):
            if e is None:
                return
            if isinstance(e, LetExpr) and e.typ is not None:
                e.typ = _subst_type_node(e.typ, mapping)
            for attr in ('body', 'value', 'cond', 'then', 'els', 'left', 'right', 'expr', 'subject'):
                if hasattr(e, attr):
                    walk(getattr(e, attr))
            if hasattr(e, 'stmts'):
                for st in e.stmts:
                    walk(st)
            if hasattr(e, 'args'):
                for a in e.args:
                    walk(a)
            if hasattr(e, 'items'):
                for it in e.items:
                    walk(it)
            if hasattr(e, 'obj'):
                obj = getattr(e, 'obj')
                if isinstance(obj, Index) and isinstance(obj.coll, Var):
                    if isinstance(obj.idx, Var) and obj.idx.name in mapping:
                        obj.idx = Var(mapping[obj.idx.name])
                    elif isinstance(obj.idx, ListLit):
                        for item in obj.idx.items:
                            if isinstance(item, Var) and item.name in mapping:
                                item.name = mapping[item.name]
                walk(obj)
            if hasattr(e, 'arms'):
                for arm in getattr(e, 'arms'):
                    if hasattr(arm, 'pattern') and hasattr(arm.pattern, 'name'):
                        for tp, concrete in mapping.items():
                            arm.pattern.name = arm.pattern.name.replace(tp, concrete)
                    if hasattr(arm, 'guard'):
                        walk(arm.guard)
                    walk(arm.value)
        walk(nf.body)
        ats = [self._declared_type_name(p.typ) if p.typ else 'long' for p in nf.params]
        ret = self._declared_type_name(nf.ret) if nf.ret else 'long'
        self.funcs[mangled] = (ats, ret)
        self.overloads.setdefault(mangled, []).append((ats, ret))
        self.function_decls.setdefault(mangled, []).append(nf)
        self.specialized[mangled] = nf
        if prog is not None and not any(f.name == mangled for f in prog.funcs):
            prog.funcs.append(nf)
        old_fn, old_ret, old_env = self.current_fn, self.current_ret, self.env
        self.current_fn = mangled
        self.current_ret = ret
        self.env = {p.name: (self._declared_type_name(p.typ) if p.typ else 'long') for p in nf.params}
        body_t = self.check(nf.body)
        if body_t and not _types_compatible(ret, body_t):
            self.errors.append(
            self._located(
                *self._node_location(nf.body),
                f"type error: function '{mangled}' returns '{ret}' "
                f"but body yields '{body_t}'"
            )
            )
        self.current_fn, self.current_ret, self.env = old_fn, old_ret, old_env
        return mangled

    def specialize_rec(self, name: str, type_args: list, prog=None):
        g = self.generic_recs.get(name)
        if not g:
            return None
        if len(type_args) != len(g.type_params):
            self._err(
                g,
                f"type error: '{name}' expects {len(g.type_params)} type arg(s), got {len(type_args)}"
            )
            return None
        mapping = {tp: _type_node_name(ta) for tp, ta in zip(g.type_params, type_args)}
        mangled = _mangle_generic(name, list(mapping.values()))
        if mangled in self.recs:
            return mangled
        nr = copy.deepcopy(g)
        nr.name = mangled
        nr.type_params = []
        fields = []
        for fname, ft in nr.fields:
            fields.append((fname, _subst_type_node(ft, mapping)))
        nr.fields = fields
        self.recs[mangled] = {n: (self._type_name(t) if t else 'long') for n, t in nr.fields}
        self.specialized[mangled] = nr
        if prog is not None and not any(r.name == mangled for r in prog.recs):
            prog.recs.append(nr)
        return mangled

    def specialize_enum(self, name: str, type_args: list, prog=None):
        g = self.generic_enums.get(name)
        if not g:
            return None
        if len(type_args) != len(g.type_params):
            self._err(
                g,
                f"type error: '{name}' expects {len(g.type_params)} type arg(s), got {len(type_args)}"
            )
            return None
        mapping = {tp: _type_node_name(ta) for tp, ta in zip(g.type_params, type_args)}
        mangled = _mangle_generic(name, list(mapping.values()))
        if mangled in self.enums:
            return mangled
        ne = copy.deepcopy(g)
        ne.name = mangled
        ne.type_params = []
        for v in ne.variants:
            v.fields = [_subst_type_node(t, mapping) for t in v.fields]
        self.enums[mangled] = {v.name: [self._type_name(t) for t in v.fields] for v in ne.variants}
        self.specialized[mangled] = ne
        if prog is not None and not any(e.name == mangled for e in prog.enums):
            prog.enums.append(ne)
        return mangled

    def check(self, e, expected_type=None, value_used=True):
        if isinstance(e, IntLit): return 'long'
        if isinstance(e, BoolLit): return 'bool'
        if isinstance(e, StrLit): return 'str'
        if isinstance(e, SpreadExpr):
            return self.check(e.value)
        if isinstance(e, TupleLit):
            e.inferred_type = 'tuple__' + '__'.join(
                _norm_type_name(self.check(item)) for item in e.items
            )
            return e.inferred_type
        if isinstance(e, ListLit):
            item_types = []
            for item in e.items:
                if isinstance(item, SpreadExpr):
                    spread_type = self.check(item.value)
                    if not isinstance(spread_type, str) or not spread_type.startswith('list_'):
                        self.errors.append(
                            self._located(
                                *self._node_location(item),
                                f"type error: spread expects a list, got '{spread_type}'"
                            )
                        )
                    else:
                        item_types.append(spread_type[5:])
                else:
                    item_types.append(self.check(item))
            expected_element = (
                expected_type[5:]
                if isinstance(expected_type, str) and expected_type.startswith('list_')
                else None
            )
            if expected_element in self.sigs:
                for i, item_type in enumerate(item_types, start=1):
                    if not self._assignment_compatible(expected_element, item_type):
                        self.errors.append(
                            self._located(
                                *self._node_location(e.items[i - 1]),
                                f"type error: list element {i} has type '{item_type}', "
                                f"expected trait '{expected_element}'"
                            )
                        )
                return expected_type
            if not item_types:
                return 'list'  # empty: inhabits any list_* via annotation
            norms = [_norm_type_name(t) for t in item_types]
            base = norms[0]
            _intish = {'i8','i16','int','long','u8','u16','u32','u64','char'}
            for i, t in enumerate(norms[1:], start=2):
                if t == base:
                    continue
                if base in _intish and t in _intish:
                    base = 'long'
                    continue
                self.errors.append(
                    self._located(
                        *self._node_location(e.items[i - 1]),
                        f"type error: list element {i} has type '{t}', expected '{base}'"
                    )
                )
                break
            if base == 'str':
                return 'list_str'
            if base in self.recs or base in self.sigs:
                return f'list_{base}'
            if base in ('i8','i16','int','u8','u16','u32','u64','char','f32','dbl','bool'):
                return f'list_{base}'
            return 'list_long'
        if isinstance(e, RecordLit):
            for _, v in e.fields: self.check(v)
            if isinstance(e.ctor, Index) and isinstance(e.ctor.coll, Var):
                n = e.ctor.coll.name
                if n in getattr(self, 'generic_recs', {}):
                    raw = _type_node_name(self._type_arg_from_expr(e.ctor.idx))
                    targs = raw if isinstance(raw, list) else [raw]
                    mangled = self.specialize_rec(n, targs, getattr(self, 'prog', None))
                    if mangled:
                        e.ctor = Var(mangled)
                        return mangled
            if isinstance(e.ctor, Var) and e.ctor.name in self.recs:
                return e.ctor.name
            if isinstance(e.ctor, Var) and e.ctor.name in getattr(self, 'generic_recs', {}):
                self._err(
                    e,
                    f"type error: '{e.ctor.name}' is generic; use {e.ctor.name}[T] {{ ... }}"
                )
                return 'long'
            if isinstance(e.ctor, Var):
                loc = (
                    (e.ctor.line, e.ctor.col)
                    if getattr(e.ctor, 'line', 0)
                    else self._node_location(e)
                )
                self.errors.append(
                    self._located(
                        *loc,
                        f"unknown record '{e.ctor.name}'"
                    )
                )
            return 'long'
        if isinstance(e, Var):
            if e.name in self.env: return self.env[e.name]
            if hasattr(self, 'fixes') and e.name in self.fixes: return self.fixes[e.name]
            if e.name in self.enums: return e.name
            if e.name in self.funcs or e.name in (
                'pr','npr','pr_','len','env','str','push','substr','arg',
                'keys','values','has','up','low','trim','split','join',
                'parse','starts','ends','map','fmt','err'
            ): return 'fn'
            if e.name in ('http','db','tst','fs','gcc','io','prc','sock','arena','time','tim','async','loop','json'): return 'mod'
            self.errors.append(self._located(
                e.line, e.col, f"unknown name '{e.name}'"
            ))
            return 'long'
        if isinstance(e, Member):
            if isinstance(e.obj, Index) and isinstance(e.obj.coll, Var):
                n = e.obj.coll.name
                if n in getattr(self, 'generic_enums', {}):
                    raw = _type_node_name(self._type_arg_from_expr(e.obj.idx))
                    targs = raw if isinstance(raw, list) else [raw]
                    mangled = self.specialize_enum(n, targs, getattr(self, 'prog', None))
                    if mangled:
                        e.obj = Var(mangled)
            if isinstance(e.obj, Var) and e.obj.name in self.enums:
                if e.field in self.enums[e.obj.name]:
                    return e.obj.name
            base = self.check(e.obj)
            if base in self.sigs:
                method = next(
                    (sig for sig in self.sigs[base] if sig[0] == e.field),
                    None,
                )
                if method is not None:
                    return method[2]
                self.errors.append(
                    self._located(
                        *self._node_location(e),
                        f"unknown method '{e.field}' on trait '{base}'"
                    )
                )
                return 'long'
            if base in self.recs:
                if e.field in self.recs[base]:
                    return self.recs[base][e.field]
                self.errors.append(
                    self._located(
                        *self._node_location(e),
                        f"unknown field '{e.field}' on record '{base}'"
                    )
                )
                return 'long'
            if base in self.enums:
                if e.field in self.enums[base]:
                    return base
                self.errors.append(
                    self._located(
                        *self._node_location(e),
                        f"unknown variant '{e.field}' on enum '{base}'"
                    )
                )
                return 'long'
            if base in ('List', 'list') or (isinstance(base, str) and base.startswith('list_')):
                if e.field == 'len':
                    return 'long'
                self.errors.append(
                    self._located(
                        *self._node_location(e),
                        f"unknown field '{e.field}' on list"
                    )
                )
                return 'long'
            if base not in ('mod', 'fn'):
                self.errors.append(
                    self._located(
                        *self._node_location(e),
                        f"type error: unknown member '{e.field}' on '{base}'"
                    )
                )
            return 'long'
        if isinstance(e, Binary):
            lt = self.check(e.left); rt = self.check(e.right)
            if e.op == '=':
                if not _types_compatible(lt, rt):
                    self.errors.append(
                        self._located(
                            *self._node_location(e),
                            f"type error: cannot assign '{rt}' to '{lt}'"
                        )
                    )
                return lt
            if e.op == '+':
                if isinstance(lt, str) and (lt.startswith('list_') or lt in ('list', 'List')):
                    if isinstance(rt, str) and (rt.startswith('list_') or rt in ('list', 'List')):
                        if not _types_compatible(lt, rt):
                            self._err(
                                e,
                                f"type error: cannot concat '{lt}' and '{rt}'"
                            )
                        return lt if lt.startswith('list_') else rt
                    elem = lt[5:] if lt.startswith('list_') else 'long'
                    if not _types_compatible(elem, rt):
                        self._err(
                            e,
                            f"type error: cannot push '{rt}' into '{lt}'"
                        )
                    return lt
                if lt == 'list_str' or rt == 'list_str':
                    return 'list_str'
                if lt == 'str' or rt == 'str':
                    return 'str'
            if e.op in ('==', '!=', '<', '>', '<=', '>='):
                if (isinstance(lt, str) and lt.startswith('list_')) or (isinstance(rt, str) and rt.startswith('list_')):
                    if not _types_compatible(lt, rt, strict_list=True):
                        self._err(
                            e,
                            f"type error: cannot compare '{lt}' and '{rt}'"
                        )
                elif (lt == 'str') != (rt == 'str') and lt != rt:
                    self._err(
                        e,
                        f"type error: cannot compare '{lt}' and '{rt}'"
                    )
                return 'bool'
            if e.op in ('+','-','*','/','%'):
                if lt in ('dbl','f32') or rt in ('dbl','f32'):
                    if lt == 'dbl' or rt == 'dbl' or lt == 'double' or rt == 'double':
                        return 'dbl'
                    return 'f32'
                return 'long'
            return 'bool' if e.op in ('==','!=','<','>','<=','>=','&&','||') else 'long'
        if isinstance(e, AwaitExpr):
            # ~> and ~ both type as their inner expression
            return self.check(e.value)
        if isinstance(e, Unary): return self.check(e.expr)
        if isinstance(e, RetExpr):
            if e.value is not None:
                vt = self.check(e.value)
                if self.current_ret is not None and not _types_compatible(self.current_ret, vt):
                    fn = self.current_fn or '<fn>'
                    self.errors.append(
                        self._located(
                            *self._node_location(e.value),
                            f"type error: ret type '{vt}' does not match function "
                            f"'{fn}' return type '{self.current_ret}'"
                        )
                    )
                return vt
            if self.current_ret is not None and not _types_compatible(self.current_ret, 'long'):
                fn = self.current_fn or '<fn>'
                self._err(
                    e,
                    f"type error: bare ret is i64 but function '{fn}' returns '{self.current_ret}'"
                )
            return 'long'
        if isinstance(e, Call) and isinstance(e.func, Member):
            if isinstance(e.func.obj, Index) and isinstance(e.func.obj.coll, Var):
                n = e.func.obj.coll.name
                if n in getattr(self, 'generic_enums', {}):
                    raw = _type_node_name(self._type_arg_from_expr(e.func.obj.idx))
                    targs = raw if isinstance(raw, list) else [raw]
                    mangled = self.specialize_enum(n, targs, getattr(self, 'prog', None))
                    if mangled:
                        e.func.obj = Var(mangled)
                        for a in e.args:
                            self.check(a)
                        return mangled
            if isinstance(e.func.obj, Var) and e.func.obj.name in self.enums:
                enum_name = e.func.obj.name
                variant = e.func.field
                if variant not in self.enums[enum_name]:
                    self.errors.append(
                        self._located(
                            *self._node_location(e.func),
                            f"unknown variant '{variant}' on enum '{enum_name}'"
                        )
                    )
                    return enum_name
                for a in e.args:
                    self.check(a)
                payload_types = self.enums[enum_name][variant]
                if len(e.args) != len(payload_types):
                    self.errors.append(
                        self._located(
                            *self._node_location(e),
                            f"type error: enum variant '{enum_name}.{variant}' expects "
                            f"{len(payload_types)} argument(s), got {len(e.args)}"
                        )
                    )
                return enum_name
        if isinstance(e, Call):
            if isinstance(e.func, Var):
                n = e.func.name
                builtins = {'pr','npr','pr_','len','env','str','push','ins','rmv','first','last','find','count','fltr','substr','arg','keys','values',
                            'has','up','low','trim','split','join','parse','starts','ends','map','fmt','err','drain'}
                if (n not in self.funcs and n not in builtins and n not in self.env
                        and n not in getattr(self, 'generic_fns', {})):
                    self.errors.append(self._located(
                        e.func.line, e.func.col, f"unknown function '{n}'"
                    ))
            arg_types = [
                'fn'
                if isinstance(e.func, Var)
                and e.func.name == 'fltr'
                and i == 1
                and isinstance(arg, Lambda)
                else self.check(arg)
                for i, arg in enumerate(e.args)
            ]
            if isinstance(e.func, Var) and e.func.name in ('first', 'last'):
                if len(e.args) != 1:
                    self.errors.append(
                        self._located(
                            *self._node_location(e),
                            f"type error: function '{e.func.name}' expects 1 argument(s), "
                            f"got {len(e.args)}"
                        )
                    )
                    return 'long'
                coll_type = arg_types[0]
                if isinstance(coll_type, str) and coll_type.startswith('list_'):
                    return coll_type[5:]
                self.errors.append(
                    self._located(
                        *self._node_location(e.args[0]),
                        f"type error: '{e.func.name}' expects a list, got '{coll_type}'"
                    )
                )
                return 'long'
            if isinstance(e.func, Var) and e.func.name in ('find', 'count'):
                if len(e.args) != 2:
                    self.errors.append(
                        self._located(
                            *self._node_location(e),
                            f"type error: function '{e.func.name}' expects 2 argument(s), "
                            f"got {len(e.args)}"
                        )
                    )
                    return 'long'
                coll_type = arg_types[0]
                if not isinstance(coll_type, str) or not coll_type.startswith('list_'):
                    self.errors.append(
                        self._located(
                            *self._node_location(e.args[0]),
                            f"type error: '{e.func.name}' expects a list, got '{coll_type}'"
                        )
                    )
                    return 'long'
                elem = coll_type[5:]
                if elem in self.recs or elem in self.sigs:
                    if not arg_types[1] or arg_types[1] != elem:
                        self.errors.append(
                            self._located(
                                *self._node_location(e.args[1]),
                                f"type error: cannot compare '{arg_types[1]}' with "
                                f"'{coll_type}' element '{elem}'"
                            )
                        )
                    return 'long'
                if not _types_compatible(elem, arg_types[1]):
                    self.errors.append(
                        self._located(
                            *self._node_location(e.args[1]),
                            f"type error: cannot compare '{arg_types[1]}' with "
                            f"'{coll_type}' element '{elem}'"
                        )
                    )
                return 'long'
            if isinstance(e.func, Var) and e.func.name == 'fltr':
                if len(e.args) != 2:
                    self.errors.append(
                        self._located(
                            *self._node_location(e),
                            f"type error: function 'fltr' expects 2 argument(s), "
                            f"got {len(e.args)}"
                        )
                    )
                    return 'long'
                coll_type = arg_types[0]
                if not isinstance(coll_type, str) or not coll_type.startswith('list_'):
                    self.errors.append(
                        self._located(
                            *self._node_location(e.args[0]),
                            f"type error: 'fltr' expects a list, got '{coll_type}'"
                        )
                    )
                    return 'long'
                elem = coll_type[5:]
                predicate = e.args[1]
                if isinstance(predicate, Lambda):
                    if len(predicate.params) != 1:
                        self.errors.append(
                            self._located(
                                *self._node_location(predicate),
                                f"type error: fltr predicate expects 1 parameter, got {len(predicate.params)}"
                            )
                        )
                    else:
                        self._validate_type_node(
                            predicate.params[0].typ,
                            (),
                            f"parameter '{predicate.params[0].name}' of fltr predicate",
                            predicate,
                        )
                        ptype = (
                            self._declared_type_name(predicate.params[0].typ)
                            if predicate.params[0].typ is not None
                            else elem
                        )
                        if ptype != elem:
                            self._err(
                                e,
                                f"type error: fltr predicate parameter has type '{ptype}', expected '{elem}'"
                            )
                        old = self.env.copy()
                        self.env[predicate.params[0].name] = elem
                        body_type = self.check(predicate.body)
                        self.env = old
                        if body_type != 'bool':
                            self._err(
                                e,
                                f"type error: fltr predicate returns '{body_type}', expected 'bool'"
                            )
                elif isinstance(predicate, Var) and predicate.name in self.function_decls:
                    declarations = self.function_decls[predicate.name]
                    if len(declarations) != 1:
                        self._err(
                            e,
                            f"type error: fltr predicate '{predicate.name}' must resolve to one function"
                        )
                    else:
                        fn = declarations[0]
                        if len(fn.params) != 1:
                            self._err(
                                e,
                                f"type error: fltr predicate '{predicate.name}' expects 1 parameter"
                            )
                        else:
                            ptype = self._declared_type_name(fn.params[0].typ)
                            rtype = self._declared_type_name(fn.ret)
                            if ptype != elem:
                                self._err(
                                    e,
                                    f"type error: fltr predicate parameter has type '{ptype}', expected '{elem}'"
                                )
                            if rtype != 'bool':
                                self._err(
                                    e,
                                    f"type error: fltr predicate returns '{rtype}', expected 'bool'"
                                )
                elif arg_types[1] != 'fn':
                    self._err(
                        e,
                        f"type error: fltr predicate has type '{arg_types[1]}', expected 'fn'"
                    )
                return coll_type
            if isinstance(e.func, Var) and e.func.name in ('ins', 'rmv'):
                expected_count = 3 if e.func.name == 'ins' else 2
                if len(e.args) != expected_count:
                    self.errors.append(
                        self._located(
                            *self._node_location(e),
                            f"type error: function '{e.func.name}' expects "
                            f"{expected_count} argument(s), got {len(e.args)}"
                        )
                    )
                    return 'long'
                first_type = arg_types[0]
                if e.func.name == 'rmv' and isinstance(first_type, str) and first_type.startswith('map_'):
                    if arg_types[1] != 'str':
                        self.errors.append(
                            self._located(
                                *self._node_location(e.args[1]),
                                f"type error: map key has type '{arg_types[1]}', expected 'str'"
                            )
                        )
                    return first_type
                if e.func.name == 'rmv' and isinstance(first_type, str) and not first_type.startswith('list_'):
                    self.errors.append(
                        self._located(
                            *self._node_location(e.args[0]),
                            f"type error: 'rmv' expects a list or map, got '{first_type}'"
                        )
                    )
                    return 'long'
                if not arg_types or not isinstance(arg_types[0], str) or not arg_types[0].startswith('list_'):
                    self.errors.append(
                        self._located(
                            *self._node_location(e.args[0]),
                            f"type error: '{e.func.name}' expects a list, got "
                            f"'{arg_types[0] if arg_types else 'unknown'}'"
                        )
                    )
                    return 'long'
                if len(arg_types) >= 2 and arg_types[1] != 'long':
                    self.errors.append(
                        self._located(
                            *self._node_location(e.args[1]),
                            f"type error: index for '{e.func.name}' has type "
                            f"'{arg_types[1]}', expected 'long'"
                        )
                    )
                if e.func.name == 'ins':
                    elem = arg_types[0][5:]
                    if not _types_compatible(elem, arg_types[2]):
                        self.errors.append(
                            self._located(
                                *self._node_location(e.args[2]),
                                f"type error: cannot insert '{arg_types[2]}' into "
                                f"'{arg_types[0]}'; expected '{elem}'"
                            )
                        )
                return arg_types[0]
            if isinstance(e.func, Var) and e.func.name == 'err':
                if len(e.args) != 1:
                    self._err(
                        e,
                        f"type error: function 'err' expects 1 argument(s), got {len(e.args)}"
                    )
                elif not _types_compatible('str', arg_types[0]):
                    self._err(
                        e,
                        f"type error: argument 1 of 'err' has type '{arg_types[0]}', expected 'str'"
                    )
                return 'long'
            if isinstance(e.func, Var) and e.func.name == 'map' and e.args:
                source_type = arg_types[0]
                if isinstance(source_type, str) and source_type.startswith('list_'):
                    return source_type
                return 'list_long'
            if isinstance(e.func, Index) and isinstance(e.func.coll, Var):
                n = e.func.coll.name
                if n in getattr(self, 'generic_fns', {}):
                    raw = _type_node_name(self._type_arg_from_expr(e.func.idx))
                    targs = raw if isinstance(raw, list) else [raw]
                    mangled = self.specialize_generic(n, targs, getattr(self, "prog", None))
                    if mangled:
                        e.func = Var(mangled)
                        n = mangled
            elif isinstance(e.func, Var):
                n = e.func.name
                if n in getattr(self, 'generic_fns', {}):
                    targs = self._infer_generic_args(self.generic_fns[n], arg_types)
                    if targs:
                        mangled = self.specialize_generic(n, targs, getattr(self, "prog", None))
                        if mangled:
                            e.func = Var(mangled)
                            n = mangled
            if isinstance(e.func, Var):
                n = e.func.name
                declarations = self.function_decls.get(n, [])
                if declarations:
                    arity_candidates = []
                    for fn in declarations:
                        required = next(
                            (i for i, p in enumerate(fn.params) if p.default is not None),
                            len(fn.params),
                        )
                        if required <= len(e.args) <= len(fn.params):
                            pts = [
                                self._declared_type_name(p.typ) if p.typ else 'long'
                                for p in fn.params[:len(e.args)]
                            ]
                            ret = self._declared_type_name(fn.ret) if fn.ret else 'long'
                            arity_candidates.append((fn, pts, ret))
                    if not arity_candidates:
                        ranges = []
                        for fn in declarations:
                            required = next(
                                (i for i, p in enumerate(fn.params) if p.default is not None),
                                len(fn.params),
                            )
                            ranges.append(
                                str(required) if required == len(fn.params)
                                else f"{required}..{len(fn.params)}"
                            )
                        expected = ", ".join(sorted(set(ranges)))
                        self.errors.append(
                            self._located(
                                *self._node_location(e),
                                f"type error: function '{n}' expects {expected} argument(s), "
                                f"got {len(e.args)}"
                            )
                        )
                        return 'long'
                    if len(arity_candidates) == 1:
                        selected = [arity_candidates[0][0]]
                        ret_type = arity_candidates[0][2]
                    else:
                        partials = [(pts, fn.name, ret) for fn, pts, ret in arity_candidates]
                        resolved = _resolve_overload(partials, arg_types)
                        if resolved is None:
                            self.errors.append(
                                self._located(
                                    *self._node_location(e),
                                    f"type error: no overload of '{n}' matches "
                                    f"({', '.join(arg_types)})"
                                )
                            )
                            return 'long'
                        ret_type = resolved[2]
                        selected = [
                            fn for fn, pts, ret in arity_candidates
                            if pts == resolved[0]
                        ]
                    if len(selected) != 1:
                        self._err(
                            e,
                            f"type error: call to '{n}' is ambiguous with "
                            f"{len(e.args)} argument(s)"
                        )
                        return ret_type
                    fn = selected[0]
                    if len(e.args) < len(fn.params):
                        e.resolved_params = copy.deepcopy(fn.params)
                        old_env = self.env
                        self.env = old_env.copy()
                        for param in fn.params[:len(e.args)]:
                            self.env[param.name] = (
                                self._declared_type_name(param.typ) if param.typ else 'long'
                            )
                        for param in fn.params[len(e.args):]:
                            default_type = self.check(param.default)
                            expected_type = self._declared_type_name(param.typ) if param.typ else 'long'
                            if not _types_compatible(expected_type, default_type):
                                self.errors.append(
                                    self._located(
                                        *self._node_location(param.default),
                                        f"type error: default for parameter '{param.name}' in "
                                        f"function '{n}' has type '{default_type}', "
                                        f"expected '{expected_type}'"
                                    )
                                )
                            self.env[param.name] = expected_type
                        self.env = old_env
                    if not n.startswith('__module__'):
                        for i, (actual, param) in enumerate(zip(arg_types, fn.params)):
                            expected_type = self._declared_type_name(param.typ) if param.typ else 'long'
                            if not self._assignment_compatible(expected_type, actual):
                                self.errors.append(
                                    self._located(
                                        *self._node_location(e.args[i] if i < len(e.args) else e),
                                        f"type error: argument {i + 1} of '{n}' has type "
                                        f"'{actual}', expected '{expected_type}'"
                                    )
                                )
                    return ret_type
                overs = getattr(self, 'overloads', {}).get(n) or []
                if len(overs) > 1:
                    pack = [(pts, n, ret) for pts, ret in overs]
                    resolved = _resolve_overload(pack, arg_types)
                    if resolved is None:
                        self.errors.append(
                            self._located(
                                *self._node_location(e),
                                f"type error: no overload of '{n}' matches "
                                f"({', '.join(arg_types)})"
                            )
                        )
                        return 'long'
                    return resolved[2]
                if n in self.funcs:
                    return self.funcs[n][1]
                if n == 'fmt':
                    return 'str'
                if n in ('pr', 'npr', 'pr_'):
                    return 'long'
            if isinstance(e.func, Member):
                recv_t = self.check(e.func.obj)
                key = (recv_t, e.func.field)
                if key in getattr(self, 'methods', {}):
                    return self.methods[key][1]
                if recv_t in self.sigs:
                    method = next(
                        (sig for sig in self.sigs[recv_t] if sig[0] == e.func.field),
                        None,
                    )
                    if method is not None:
                        _, param_types, return_type = method
                        if len(e.args) != len(param_types):
                            self.errors.append(
                                self._located(
                                    *self._node_location(e),
                                    f"type error: trait method '{e.func.field}' expects "
                                    f"{len(param_types)} argument(s), got {len(e.args)}"
                                )
                            )
                        for i, (actual, expected) in enumerate(zip(arg_types, param_types)):
                            if not _types_compatible(expected, actual):
                                self.errors.append(
                                    self._located(
                                        *self._node_location(e.args[i]),
                                        f"type error: argument {i + 1} of trait method "
                                        f"'{e.func.field}' has type '{actual}', "
                                        f"expected '{expected}'"
                                    )
                                )
                        return return_type
                    self.errors.append(
                        self._located(
                            *self._node_location(e.func),
                            f"unknown method '{e.func.field}' on trait '{recv_t}'"
                        )
                    )
                    return 'long'
                if recv_t == 'str':
                    signatures = {
                        'len': (0, 'long'),
                        'has': (1, 'bool'),
                        'rpl': (2, 'str'),
                        'split': (1, 'list_str'),
                        'trim': (0, 'str'),
                        'up': (0, 'str'),
                        'low': (0, 'str'),
                        'start': (1, 'bool'),
                        'end': (1, 'bool'),
                        'fnd': (1, 'long'),
                        'empty': (0, 'bool'),
                        'rpt': (1, 'str'),
                    }
                    signature = signatures.get(e.func.field)
                    if signature is None:
                        self.errors.append(
                            self._located(
                                *self._node_location(e.func),
                                f"unknown string method '{e.func.field}'"
                            )
                        )
                        return 'long'
                    expected_count, return_type = signature
                    if len(e.args) != expected_count:
                        self._err(
                            e,
                            f"type error: string method '{e.func.field}' expects "
                            f"{expected_count} argument(s), got {len(e.args)}"
                        )
                    return return_type
                if (recv_t in ('List', 'list') or (
                    isinstance(recv_t, str)
                    and (recv_t.startswith('list_') or recv_t.startswith('List_'))
                )) \
                        and e.func.field == 'len':
                    if e.args:
                        self._err(
                            e,
                            f"type error: list method 'len' expects 0 argument(s), "
                            f"got {len(e.args)}"
                        )
                    return 'long'
                if recv_t not in ('mod', 'fn'):
                    self._err(
                        e.func,
                        f"type error: unknown method '{e.func.field}' on '{recv_t}'"
                    )
                    return 'long'
            if isinstance(e.func, Var) and e.func.name == 'push' and e.args:
                return self.check(e.args[0])
            if isinstance(e.func, Member) and isinstance(e.func.obj, Var) \
                    and e.func.obj.name in ('io', 'fs'):
                if e.func.field in ('in', 'read_text'): return 'str'
                if e.func.field in ('out', 'write_text', 'append', 'append_text'): return 'long'
                if e.func.field == 'dir': return 'list_str'
            if isinstance(e.func, Member) and isinstance(e.func.obj, Var) \
                    and e.func.obj.name == 'json':
                signatures = {
                    'parse': (['str'], 'long'),
                    'stringify': (['long'], 'str'),
                    'kind': (['long'], 'str'),
                    'valid': (['long'], 'bool'),
                    'error': (['long'], 'str'),
                    'len': (['long'], 'long'),
                    'at': (['long', 'long'], 'long'),
                    'get': (['long', 'str'], 'long'),
                    'has': (['long', 'str'], 'bool'),
                    'keys': (['long'], 'list_str'),
                    'as_string': (['long'], 'str'),
                    'as_number': (['long'], 'str'),
                    'as_bool': (['long'], 'bool'),
                    'null': ([], 'long'),
                    'from_bool': (['bool'], 'long'),
                    'from_number': (['str'], 'long'),
                    'from_string': (['str'], 'long'),
                    'array': (['list_long'], 'long'),
                    'object': (['list_str', 'list_long'], 'long'),
                }
                signature = signatures.get(e.func.field)
                if signature is None:
                    self.errors.append(
                        self._located(
                            *self._node_location(e.func),
                            f"unknown function 'json.{e.func.field}'"
                        )
                    )
                    return 'long'
                expected_types, return_type = signature
                if len(e.args) != len(expected_types):
                    self._err(
                        e,
                        f"type error: json.{e.func.field} expects "
                        f"{len(expected_types)} argument(s), got {len(e.args)}"
                    )
                for i, (actual, expected) in enumerate(zip(arg_types, expected_types)):
                    if not self._assignment_compatible(expected, actual):
                        self.errors.append(
                            self._located(
                                *self._node_location(e.args[i]),
                                f"type error: argument {i + 1} of 'json.{e.func.field}' "
                                f"has type '{actual}', expected '{expected}'"
                            )
                        )
                return return_type
            if isinstance(e.func, Member) and isinstance(e.func.obj, Var) \
                    and e.func.obj.name in ('time', 'tim'):
                f = e.func.field
                if f in ('now', 'now_ms', 'now_s', 'unix', 'mono', 'mono_ms',
                         'sleep', 'wait', 'parse'):
                    return 'long'
                if f in ('fmt', 'format'):
                    return 'str'
            if isinstance(e.func, Member) and isinstance(e.func.obj, Var) \
                    and e.func.obj.name == 'async':
                if e.func.field == 'drain': return 'long'
            if isinstance(e.func, Member) and isinstance(e.func.obj, Var) \
                    and e.func.obj.name == 'str':
                f = e.func.field
                if f == 'len':
                    return 'long'
                if f == 'split':
                    return 'list_str'
                if f in ('has', 'starts', 'ends'):
                    return 'bool'
                if f in ('find', 'fnd'):
                    return 'long'
                if f in ('replace', 'repeat', 'rpl', 'rpt', 'empty'):
                    return 'bool' if f == 'empty' else 'str'
                if f in ('trim', 'up', 'low', 'join'):
                    return 'str'
                if f == 'parse':
                    return 'long'
                if f == 'len':
                    return 'long'
            if isinstance(e.func, Var):
                n = e.func.name
                if n in ('pr', 'npr', 'pr_'):
                    return 'long'
                if n in ( 'env', 'substr', 'arg', 'trim', 'up', 'low', 'join', 'parse'):
                    return 'str' if n != 'parse' else 'long'
                if n == 'split':
                    return 'list_str'
                if n == 'len':
                    return 'long'
                if n == 'has':
                    return 'bool'
                if n == 'keys':
                    return 'list_str'
                if n == 'values':
                    return 'list'
                if n in ('starts', 'ends'):
                    return 'bool'
                if n == 'str':
                    return 'str'
            return 'long'
        if isinstance(e, Index):
            coll_type = self.check(e.coll)
            index_type = self.check(e.idx)
            if coll_type == 'str' or coll_type in ('List', 'list') or (
                isinstance(coll_type, str)
                and (coll_type.startswith('list_') or coll_type.startswith('List_'))
            ):
                if not self._assignment_compatible('long', index_type):
                    self._err(
                        e.idx,
                        f"type error: index has type '{index_type}', expected 'long'"
                    )
            elif coll_type == 'Map' or (
                isinstance(coll_type, str) and coll_type.startswith('map_')
            ):
                if index_type != 'str':
                    self._err(
                        e.idx,
                        f"type error: map key has type '{index_type}', expected 'str'"
                    )
            else:
                self._err(
                    e.coll,
                    f"type error: cannot index value of type '{coll_type}'"
                )
                return 'long'
            if isinstance(coll_type, str) and coll_type.startswith('list_'):
                return coll_type[5:]
            if isinstance(coll_type, str) and coll_type.startswith('List_'):
                return coll_type[5:]
            if isinstance(coll_type, str) and coll_type.startswith('map_'):
                parts = coll_type.split('_')
                return '_'.join(parts[2:]) if len(parts) >= 3 else 'long'
            if coll_type == 'str':
                return 'long'
            if coll_type == 'Map':
                return 'long'
            return 'long'
        if isinstance(e, SliceExpr):
            coll_type = self.check(e.value)
            start_type = self.check(e.start)
            end_type = self.check(e.end)
            if start_type != 'long':
                self.errors.append(
                    self._located(
                        *self._node_location(e.start),
                        f"type error: slice start has type '{start_type}', expected 'long'"
                    )
                )
            if end_type != 'long':
                self.errors.append(
                    self._located(
                        *self._node_location(e.end),
                        f"type error: slice end has type '{end_type}', expected 'long'"
                    )
                )
            if coll_type == 'str':
                return 'str'
            if isinstance(coll_type, str) and coll_type.startswith('list_'):
                return coll_type
            if coll_type in ('List', 'list', 'list_long'):
                return 'list_long'
            if not (isinstance(coll_type, str) and coll_type.startswith('List_')):
                self.errors.append(
                    self._located(
                        *self._node_location(e.value),
                        f"type error: range slicing requires 'str' or a list, got '{coll_type}'"
                    )
                )
            return 'long'
        if isinstance(e, MapLit):
            if not e.entries:
                if isinstance(expected_type, str) and expected_type.startswith('map_'):
                    return expected_type
                return 'map_str_long'
            vt = self.check(e.entries[0][1])
            for i, (k, v) in enumerate(e.entries):
                key_type = self.check(k)
                value_type = vt if i == 0 else self.check(v)
                if key_type != 'str':
                    self.errors.append(
                        self._located(
                            *self._node_location(k),
                            f"type error: map key {i + 1} has type '{key_type}', "
                            "expected 'str'"
                        )
                    )
                if not _types_compatible(vt, value_type):
                    self.errors.append(
                        self._located(
                            *self._node_location(v),
                            f"type error: map value {i + 1} has type '{value_type}', "
                            f"expected '{vt}'"
                        )
                    )
            if vt == 'str':
                return 'map_str_str'
            return 'map_str_long'
        if isinstance(e, IfExpr):
            self.check(e.cond)
            if e.els is None:
                return self.check(e.then, value_used=value_used)
            if not value_used:
                then_type = self.check(e.then, value_used=False)
                self.check(e.els, value_used=False)
                return then_type
            return self._check_alternative_types(e.then, e.els, 'if')
        if isinstance(e, TernaryExpr):
            self.check(e.cond)
            return self._check_alternative_types(e.then, e.els, 'ternary')
        if isinstance(e, LoopExpr):
            old_env = self.env.copy()
            if e.init is not None:
                if isinstance(e.init, LetExpr):
                    t = e.init.typ.name if e.init.typ else self.check(e.init.value)
                    self.env[e.init.name] = t
                elif isinstance(e.init, Binary) and e.init.op == '=' and isinstance(e.init.left, Var):
                    t = self.check(e.init.right)
                    self.env[e.init.left.name] = t
                else:
                    self.check(e.init)
            self.check(e.cond)
            self.check(e.body, value_used=False)
            if e.post is not None:
                self.check(e.post)
            self.env = old_env
            return 'long'
        if isinstance(e, ForInExpr):
            it = self.check(e.iterable)
            if isinstance(it, str) and it.startswith('map_'):
                et = 'str'  # iterate keys
            elif it == 'list_str':
                et = 'str'
            elif isinstance(it, str) and it.startswith('list_'):
                et = it[5:]
            else:
                et = 'long'
            old = self.env.get(e.var)
            self.env[e.var] = et
            self.check(e.body, value_used=False)
            if old is not None: self.env[e.var] = old
            else: self.env.pop(e.var, None)
            return 'long'
        if isinstance(e, LetExpr):
            self._validate_type_node(
                e.typ, (), f"type annotation of '{e.name}'", e
            )
            expected = self._declared_type_name(e.typ) if e.typ is not None else None
            vt = self.check(e.value, expected, value_used=e.name != "_")
            if e.typ is not None:
                t = self._declared_type_name(e.typ)
                if not self._assignment_compatible(t, vt):
                    self.errors.append(
                        self._located(
                            *self._node_location(e.value),
                            f"type error: '{e.name}' declared '{t}' but value is '{vt}'"
                        )
                    )
                else:
                    if t.startswith('list_') or t in ('list', 'List', 'str', 'bool') or t in (
                        'i8','i16','int','long','u8','u16','u32','u64','char','f32','dbl'
                    ):
                        vt = t
            store = self._declared_type_name(e.typ) if e.typ is not None else vt
            if e.typ is not None and _types_compatible(store, vt):
                t = store
            elif e.typ is not None:
                t = store  # keep declared even on error so later checks are consistent
            else:
                t = vt
            old = self.env.get(e.name)
            self.env[e.name] = t
            r = self.check(e.body, value_used=value_used)
            if old is not None: self.env[e.name] = old
            else: self.env.pop(e.name, None)
            return r
        if isinstance(e, TupleLetExpr):
            tuple_type = self.check(e.value)
            if tuple_type.startswith('tuple__'):
                item_types = tuple_type[7:].split('__')
            else:
                item_types = []
                self.errors.append(
                    self._located(
                        *self._node_location(e.value),
                        f"type error: tuple destructuring requires a tuple value, "
                        f"got '{tuple_type}'"
                    )
                )
            if tuple_type.startswith('tuple__') and len(item_types) != len(e.names):
                self.errors.append(
                    self._located(
                        *self._node_location(e.value),
                        f"type error: tuple destructuring expects {len(e.names)} value(s), "
                        f"got {len(item_types)}"
                    )
                )
                item_types = ['long'] * len(e.names)
            old_values = {name: self.env.get(name) for name in e.names}
            for name, item_type in zip(e.names, item_types):
                if name != "_":
                    self.env[name] = item_type
            result = self.check(e.body)
            for name, old in old_values.items():
                if old is None:
                    self.env.pop(name, None)
                else:
                    self.env[name] = old
            return result
        if isinstance(e, Lambda):
            old = self.env.copy()
            for p in e.params:
                self._validate_type_node(
                    p.typ, (), f"parameter '{p.name}' of lambda", e
                )
                self.env[p.name] = p.typ.name if p.typ else 'long'  # body often request body
            self.check(e.body)
            self.env = old
            return 'fn'
        if isinstance(e, MatchExpr):
            subj_type = self.check(e.subject)
            for arm in e.arms:
                self.check_pattern(
                    arm.pattern, subj_type, self._node_location(e.subject)
                )
                if arm.guard is not None:
                    self.check(arm.guard)
                self.check(arm.value)
            return self.check(e.arms[0].value)

        if isinstance(e, Block):
            t = 'long'
            for i, stmt in enumerate(e.stmts):
                t = self.check(stmt, value_used=value_used and i == len(e.stmts) - 1)
            return t
        if isinstance(e, TrapExpr):
            self.check(e.expr)
            old_env = self.env.copy()
            self.env[e.name] = 'str'
            self.check(e.handler)
            self.env = old_env
            return 'long'
        return 'long'

    def check_pattern(self, pat, subj_type, location=(0, 0)):
        if isinstance(pat, Wildcard):
            return
        if isinstance(pat, BindPattern):
            self.env[pat.name] = subj_type
            return
        if isinstance(pat, LiteralPattern):
            self.check(pat.value)
            return
        if isinstance(pat, EnumVariant):
            if subj_type in self.enums and pat.variant in self.enums[subj_type]:
                ftypes = self.enums[subj_type][pat.variant]
                for i, sub in enumerate(pat.fields):
                    ft = ftypes[i] if i < len(ftypes) else 'long'
                    self.check_pattern(sub, ft, location)
            return
        if isinstance(pat, TuplePattern):
            if subj_type.startswith('tuple__'):
                item_types = subj_type[7:].split('__')
                if len(pat.items) != len(item_types):
                    self.errors.append(
                        self._located(
                            *location,
                            f"type error: tuple pattern expects {len(pat.items)} value(s), "
                            f"got {len(item_types)}"
                        )
                    )
                for i, subpat in enumerate(pat.items):
                    sub_type = item_types[i] if i < len(item_types) else 'long'
                    self.check_pattern(subpat, sub_type, location)
            else:
                self.errors.append(
                    self._located(
                        *location,
                        f"type error: tuple pattern requires a tuple subject, "
                        f"got '{subj_type}'"
                    )
                )
            return
        if isinstance(pat, ListPattern):
            for p in pat.items: self.check_pattern(p, 'long', location)
            return
        if isinstance(pat, RecordPattern):
            for field_name, subpat in pat.fields:
                if subpat is not None:
                    self.check_pattern(subpat, 'long', location)
            return
        raise SyntaxError(f"unsupported pattern type {type(pat).__name__}")

    def _type_arg_from_expr(self, e):
        if isinstance(e, Var):
            return e.name
        if isinstance(e, ListLit):
            return [_type_node_name(self._type_arg_from_expr(x)) for x in e.items]
        if isinstance(e, StrLit):
            return 'str'
        return 'long'
