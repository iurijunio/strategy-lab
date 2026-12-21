import ast
import sys
from graphlib import CycleError, TopologicalSorter
from pathlib import Path


def default_root():
    return Path(__file__).resolve().parent.parent / "src"


def module_name(root, path):
    parts = list(path.relative_to(root).parts)
    if parts[-1] == "__init__.py":
        parts = parts[:-1]
    else:
        parts[-1] = parts[-1][:-3]
    if not parts:
        return None
    return ".".join(parts)


def collect_sources(root):
    modules = {}
    packages = set()
    errors = []
    for path in sorted(root.rglob("*.py")):
        name = module_name(root, path)
        if name is None:
            continue
        try:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(path))
        except SyntaxError as exc:
            errors.append(f"{path}:{exc.lineno}: {exc.msg}")
            continue
        except (OSError, UnicodeDecodeError) as exc:
            errors.append(f"{path}: {exc}")
            continue
        modules[name] = (tree, path)
        if path.name == "__init__.py":
            packages.add(name)
    return modules, packages, errors


def ancestors(name):
    parts = name.split(".")
    return {".".join(parts[:index]) for index in range(1, len(parts))}


def add_target(mod, target, modules, edges, allow_self):
    if not target or target not in modules:
        return
    if target == mod:
        if allow_self:
            edges[mod].add(mod)
        return
    edges[mod].add(target)
    mod_ancestors = ancestors(mod)
    parts = target.split(".")
    for index in range(1, len(parts)):
        ancestor = ".".join(parts[:index])
        if ancestor in modules and ancestor != mod and ancestor not in mod_ancestors:
            edges[mod].add(ancestor)


def resolve_relative(current, is_package, level, module):
    parts = current.split(".")
    package_parts = parts if is_package else parts[:-1]
    up = level - 1
    if up > len(package_parts):
        return None
    base = package_parts[: len(package_parts) - up]
    if module:
        base = base + module.split(".")
    return ".".join(base)


def collect_imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, 0, (), True
        elif isinstance(node, ast.ImportFrom):
            names = tuple(alias.name for alias in node.names)
            yield node.module or "", node.level, names, False


def build_graph(modules, packages):
    edges = {name: set() for name in modules}
    for name, (tree, _) in modules.items():
        is_package = name in packages
        for module, level, names, is_import in collect_imports(tree):
            if is_import:
                add_target(name, module, modules, edges, True)
                continue
            if level:
                base = resolve_relative(name, is_package, level, module)
            else:
                base = module
            if not base:
                continue
            needs_base = False
            for imported in names:
                if imported == "*":
                    needs_base = True
                    continue
                candidate = f"{base}.{imported}"
                if candidate in modules:
                    add_target(name, candidate, modules, edges, False)
                else:
                    needs_base = True
            if needs_base or not names:
                add_target(name, base, modules, edges, False)
    return edges


def find_cycle(edges):
    try:
        TopologicalSorter(edges).prepare()
    except CycleError as exc:
        cycle = list(exc.args[1])
        if cycle and cycle[0] == cycle[-1]:
            cycle = cycle[:-1]
        cycle = list(reversed(cycle))
        start = cycle.index(min(cycle))
        cycle = cycle[start:] + cycle[:start]
        return cycle + [cycle[0]]
    return None


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) > 1:
        print("error: expected at most one source root argument", file=sys.stderr)
        return 2
    root = Path(args[0]).resolve() if args else default_root()
    if not root.exists() or not root.is_dir():
        print(f"error: source root not found: {root}", file=sys.stderr)
        return 2
    modules, packages, errors = collect_sources(root)
    if errors:
        for error in errors:
            print(f"syntax error: {error}", file=sys.stderr)
        return 2
    if not modules:
        print(f"error: no Python files found under {root}", file=sys.stderr)
        return 2
    edges = build_graph(modules, packages)
    cycle = find_cycle(edges)
    if cycle:
        print(" -> ".join(cycle))
        return 1
    print(f"ok: no import cycles in {len(modules)} modules")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
