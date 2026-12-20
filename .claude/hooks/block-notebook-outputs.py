#!/usr/bin/env python3
"""
Claude Code PreToolUse hook.

Lets Claude read and edit Jupyter notebooks only when they contain no outputs,
so it can help write the code without ever seeing query results.

Blocks (exit code 2) when:
  - Read / Edit / NotebookEdit targets a .ipynb that has any cell outputs
  - Grep searches a .ipynb with outputs, or a folder containing one
  - the notebook can't be parsed (fails closed)
"""
import json
import os
import sys

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__"}


def has_outputs(path):
    """True if the notebook has outputs, or if it can't be checked safely."""
    try:
        with open(path, encoding="utf-8") as f:
            nb = json.load(f)
    except Exception:
        return True  # unreadable or not valid JSON: block to be safe
    for cell in nb.get("cells", []):
        if cell.get("outputs"):
            return True
    return False


def notebooks_with_outputs_under(folder):
    found = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            if name.endswith(".ipynb"):
                full = os.path.join(root, name)
                if ".ipynb_checkpoints" in full or has_outputs(full):
                    found.append(full)
    return found


def block(message):
    print(message, file=sys.stderr)
    sys.exit(2)


def main():
    try:
        event = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    tool = event.get("tool_name", "")
    tool_input = event.get("tool_input", {}) or {}
    cwd = event.get("cwd") or os.getcwd()

    def resolve(p):
        return p if os.path.isabs(p) else os.path.join(cwd, p)

    clear_hint = (
        "Ask the user to clear the outputs first (for example: "
        "`nbstripout <notebook>.ipynb`, or Kernel > Restart & Clear Output in Jupyter). "
        "Do not try to view the outputs another way."
    )

    if tool in ("Read", "Edit", "NotebookEdit", "Write"):
        path = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
        if path.endswith(".ipynb") or ".ipynb_checkpoints" in path:
            full = resolve(path)
            if ".ipynb_checkpoints" in full:
                block("Blocked: notebook checkpoint files can contain query results.")
            if os.path.exists(full) and has_outputs(full):
                block(f"Blocked: {path} contains cell outputs (possible query results). {clear_hint}")

    elif tool == "Grep":
        path = resolve(tool_input.get("path") or ".")
        if os.path.isfile(path):
            if path.endswith(".ipynb") and has_outputs(path):
                block(f"Blocked: {path} contains cell outputs. {clear_hint}")
        elif os.path.isdir(path):
            hits = notebooks_with_outputs_under(path)
            if hits:
                listed = ", ".join(os.path.relpath(h, cwd) for h in hits[:10])
                block(
                    "Blocked: this search would include notebooks that contain outputs: "
                    f"{listed}. Search a narrower path that excludes them, or {clear_hint}"
                )

    sys.exit(0)


if __name__ == "__main__":
    main()