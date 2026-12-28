import ast
from pathlib import Path


def module_name(base, path):
    parts = list(path.relative_to(base).with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    if not parts:
        return "strategy_lab"
    return "strategy_lab." + ".".join(parts)


def package_parts(name, path):
    parts = name.split(".")
    if path.name == "__init__.py":
        return parts
    return parts[:-1]


def resolve_relative(package, level, module):
    if level > len(package):
        return None
    base = package[: len(package) - (level - 1)] if level > 1 else package
    parts = list(base)
    if module:
        parts.extend(module.split("."))
    return ".".join(parts)


def dynamic_target(node, package):
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    name = None
    if isinstance(func, ast.Name):
        name = func.id
    elif isinstance(func, ast.Attribute):
        name = func.attr
    if name not in {"import_module", "__import__"}:
        return None
    if not node.args or not isinstance(node.args[0], ast.Constant):
        return None
    literal = node.args[0].value
    if not isinstance(literal, str):
        return None
    if literal.startswith("."):
        if name != "import_module":
            return None
        package_name = None
        for keyword in node.keywords:
            if (
                keyword.arg == "package"
                and isinstance(keyword.value, ast.Constant)
                and isinstance(keyword.value.value, str)
            ):
                package_name = keyword.value.value
        if package_name is None and len(node.args) > 1:
            argument = node.args[1]
            if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                package_name = argument.value
        if package_name is None:
            return None
        dots = len(literal) - len(literal.lstrip("."))
        parts = package_name.split(".")
        if dots > 1:
            if dots - 1 >= len(parts):
                return None
            parts = parts[: -(dots - 1)]
        rest = literal[dots:]
        if rest:
            parts.extend(rest.split("."))
        return ".".join(parts)
    return literal


def import_targets(tree, name, path):
    package = package_parts(name, path)
    targets = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            targets.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = resolve_relative(package, node.level, node.module or "")
            else:
                base = node.module or ""
            if not base:
                continue
            targets.append(base)
            for alias in node.names:
                if alias.name != "*":
                    targets.append(f"{base}.{alias.name}")
        else:
            dynamic = dynamic_target(node, package)
            if dynamic is not None:
                targets.append(dynamic)
    return targets


def violates_package(name, package):
    return name == package or name.startswith(package + ".")


def check_api_cli_imports(root):
    base = root / "strategy_lab"
    if not (base / "api").is_dir():
        return ["api folder not found"]
    modules = {}
    for path in sorted(base.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        modules[module_name(base, path)] = path
    graph = {}
    syntax_errors = []
    for name, path in modules.items():
        relative = path.relative_to(root).as_posix()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as exc:
            syntax_errors.append(f"{relative}: syntax error: {exc.msg}")
            graph[name] = set()
            continue
        edges = set()
        for target in import_targets(tree, name, path):
            if target == name:
                continue
            if (
                target in modules
                or violates_package(target, "strategy_lab.api")
                or violates_package(target, "strategy_lab.cli")
            ):
                edges.add(target)
        graph[name] = edges
    violations = list(syntax_errors)
    for start, start_path in sorted(modules.items()):
        if violates_package(start, "strategy_lab.cli"):
            other = "api"
        elif violates_package(start, "strategy_lab.api"):
            other = "cli"
        else:
            continue
        offending = None
        visited = {start}
        queue = [(start, [start])]
        while queue and offending is None:
            current, trail = queue.pop(0)
            for target in sorted(graph.get(current, ())):
                if target == "strategy_lab.api_entry":
                    continue
                path = trail + [target]
                if violates_package(target, f"strategy_lab.{other}"):
                    offending = path
                    break
                if target not in visited:
                    visited.add(target)
                    queue.append((target, path))
        if offending is not None:
            relative = start_path.relative_to(root).as_posix()
            via = " -> ".join(offending[1:])
            violations.append(f"{relative}: imports {other} via {via}")
    return violations
