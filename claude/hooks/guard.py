# ABOUTME: PreToolUse hook for Bash and Write that enforces the hard rules in CLAUDE.md.
# ABOUTME: Prints a deny or ask decision, or nothing to leave the normal permission flow alone.
import json
import os
import re
import shlex
import subprocess
import sys

CODE = (".rb", ".erb", ".ts", ".tsx", ".js", ".jsx", ".go", ".py", ".sh", ".fish", ".lua", ".swift")
TEST_FILE = re.compile(r"(_spec|_test|\.spec|\.test)\.\w+$|(^|/)test_[^/]+\.py$")
GLAB_WRITES = {"note", "create", "update", "close", "reopen", "merge", "approve", "revoke", "delete"}
API_FIELDS = re.compile(r"-[fF]|--(raw-)?field|--input|--form")
# A digit and a letter are both required, so plain numbers and words such as "defaced" do not match.
COMMIT_REFERENCE = re.compile(r"\b(in|by|commit|sha):?\s+`?(?=[0-9a-f]*\d)(?=\d*[a-f])[0-9a-f]{7,40}\b", re.I)
TOKEN = re.compile(r"\b(sntry[a-z]_|glpat-|gh[pousr]_|github_pat_|xox[abprs]-|AKIA|sk-ant-)[\w-]{16,}")


def decide(decision, reason):
    output = {"hookEventName": "PreToolUse", "permissionDecision": decision, "permissionDecisionReason": reason}
    print(json.dumps({"hookSpecificOutput": output}))
    sys.exit()


def git(cwd, *args):
    run = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)
    return run.stdout.strip() if run.returncode == 0 else None


def segments(command):
    lexer = shlex.shlex(command.replace("\\\n", " "), posix=True, punctuation_chars=";&|()\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    current = []
    for token in lexer:
        if set(token) <= set(";&|()\n"):
            yield current
            current = []
        else:
            current.append(token)
    yield current


def is_glab_write(words):
    args = words[1:]
    while args and args[0] in ("-R", "--repo"):
        args = args[2:]
    if args[:1] != ["api"]:
        return len(args) > 1 and args[1] in GLAB_WRITES and args[:2] != ["mr", "create"]
    method = re.search(r"(?:-X|--method)[ =]?(\w+)", " ".join(args))
    if "graphql" in args:
        return any(re.search(r"\bmutation\b", arg) for arg in args)
    if method:
        return method[1].upper() != "GET"
    return any(API_FIELDS.match(arg) for arg in args)


def check_glab(command, is_review_reply):
    if is_review_reply and COMMIT_REFERENCE.search(command):
        decide("deny", 'Never reference commits in review replies. Say "Done" and the change in plain words.')
    decide("ask", "This writes to GitLab, where other people see it.")


def check_delete(words, cwd):
    if words[0] == "git" and words[1:2] == ["-C"]:
        cwd, words = os.path.join(cwd, words[2]), ["git", *words[3:]]
    if words[0] == "git":
        words = words[1:]
    if words[:1] != ["rm"]:
        return
    for path in words[1:]:
        if path.startswith("-"):
            continue
        tracked = git(cwd, "ls-files", "--", os.path.expanduser(path)) or ""
        if any(TEST_FILE.search(name) for name in tracked.splitlines()):
            decide("ask", f"This deletes tests that git tracks: {path}")


def check_bash(command, cwd):
    if TOKEN.search(command):
        decide("deny", "This command contains a token, and approvals and logs would save it. Use the tool's own login.")
    if not re.search(r"\bglab\b|\brm\b", command):
        return
    try:
        parts = [part for part in segments(command) if part]
    except ValueError:
        if re.search(r"\bglab\s+(\w+\s+(note|create|update)|api\b.*(POST|PUT|PATCH|DELETE))", command):
            check_glab(command, "glab mr note" in command)
        return
    for words in parts:
        if words[0] == "cd" and len(words) > 1:
            cwd = os.path.join(cwd, os.path.expanduser(words[1]))
        elif words[0] == "glab" and is_glab_write(words):
            text = " ".join(words)
            check_glab(text, "mr note" in text or "/merge_requests/" in text)
        elif words[0] in ("rm", "git"):
            check_delete(words, cwd)


def check_write(path, content):
    path = os.path.realpath(path)
    parent = os.path.dirname(path)
    while not os.path.isdir(parent):
        parent = os.path.dirname(parent)
    root = git(parent, "rev-parse", "--show-toplevel")
    if os.path.exists(path) or not root or git(parent, "check-ignore", path):
        return
    folders = os.path.relpath(path, root).split("/")[:-1]
    name = os.path.basename(path)
    if name.endswith(".md"):
        if name not in ("README.md", "CLAUDE.md", "AGENTS.md") and not {"_docs", "skills", ".claude"} & set(folders):
            decide("ask", "This is a new document outside _docs.")
    elif name.endswith(CODE) and "".join(content.splitlines(True)[:6]).count("ABOUTME: ") < 2:
        if "silverfin" not in (git(root, "remote", "-v") or "") and "/Code/Silverfin/" not in path:
            decide("deny", "New code files in personal projects start with two comment lines that begin with 'ABOUTME: '.")


def main():
    call = json.load(sys.stdin)
    tool_input = call["tool_input"]
    if call["tool_name"] == "Bash":
        check_bash(tool_input["command"], call["cwd"])
    else:
        check_write(tool_input["file_path"], tool_input["content"])


main()
