"""
Admin command line for the LightShowPi Neo API.

    python -m api.manage set-password admin            # prompts twice
    echo 'new-pass' | python -m api.manage set-password admin --stdin
    python -m api.manage create-user alice --role operator
    python -m api.manage set-role alice admin
    python -m api.manage list-users

``set-password`` creates the user (as an admin) if it doesn't exist, so it
also covers a first run without $ADMIN_PASSWORD and a forgotten password.
``create-user`` makes a new user with a role: ``admin`` (everything) or
``operator`` (limited; can change their own password). ``set-role`` applies on
the user's next request. Run these from the repo root in the lightshowpi-neo
conda env, as the user the API service runs as (not with sudo, so the database
stays owned by that user). The API doesn't need to be stopped.
"""

import argparse
import getpass
import sys
from typing import List, Optional

from api.core.auth import ROLE_ADMIN, VALID_ROLES, AuthManager, check_role, password_problem
from api.core.config import get_api_config
from api.core.database import init_database


def read_password(use_stdin: bool) -> str:
    """Read the new password from stdin or an interactive prompt (twice)."""
    if use_stdin:
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass("New password: ")
    if getpass.getpass("Repeat password: ") != first:
        raise ValueError("Passwords don't match")
    return first


def set_password(db, username: str, password: str) -> str:
    """Set ``username``'s password, creating the user (as admin) if needed.

    Returns "updated" or "created".
    """
    problem = password_problem(password)
    if problem:
        raise ValueError(problem)
    auth_manager = AuthManager(db)
    if auth_manager.set_password(username, password):
        return "updated"
    auth_manager.create_user(username, password, role=ROLE_ADMIN)
    return "created"


def create_user(db, username: str, password: str, role: str) -> None:
    """Create ``username`` with ``role``. Raises ValueError if it exists or input is bad."""
    check_role(role)
    problem = password_problem(password)
    if problem:
        raise ValueError(problem)
    AuthManager(db).create_user(username, password, role=role)


def set_role(db, username: str, role: str) -> None:
    """Change ``username``'s role. Raises ValueError if the user or role is unknown."""
    if not AuthManager(db).set_role(username, role):
        raise ValueError(f"No user named '{username}'")


def add_password_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--stdin", "--password-stdin", dest="stdin", action="store_true",
                        help="read the password from the first line of stdin")


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(prog="python -m api.manage", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    db_help = "database path (default: [api] db_path, else api/data)"
    sub = parser.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("set-password", help="set (or create, as admin) a user's password")
    sp.add_argument("username")
    add_password_args(sp)
    sp.add_argument("--db", help=db_help)

    cu = sub.add_parser("create-user", help="create a user with a role")
    cu.add_argument("username")
    cu.add_argument("--role", choices=VALID_ROLES, required=True)
    add_password_args(cu)
    cu.add_argument("--db", help=db_help)

    sr = sub.add_parser("set-role", help="change a user's role")
    sr.add_argument("username")
    sr.add_argument("role", choices=VALID_ROLES)
    sr.add_argument("--db", help=db_help)

    lu = sub.add_parser("list-users", help="list users and their roles")
    lu.add_argument("--db", help=db_help)

    args = parser.parse_args(argv)

    db_path = args.db or get_api_config().db_path or None
    try:
        if args.command == "set-password":
            password = read_password(args.stdin)
            result = set_password(init_database(db_path), args.username, password)
            print(f"Password {result} for user '{args.username}'.")
        elif args.command == "create-user":
            password = read_password(args.stdin)
            create_user(init_database(db_path), args.username, password, args.role)
            print(f"Created user '{args.username}' with role {args.role}.")
        elif args.command == "set-role":
            set_role(init_database(db_path), args.username, args.role)
            print(f"User '{args.username}' is now {args.role}.")
        elif args.command == "list-users":
            for user in AuthManager(init_database(db_path)).list_users():
                print(f"{user['username']}\t{user['role']}")
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
