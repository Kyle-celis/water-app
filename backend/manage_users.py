#!/usr/bin/env python3
"""Create, reset, or list app users with salted Werkzeug password hashes.

Run inside the backend container from the project folder:

  docker compose exec backend python manage_users.py list
  docker compose exec backend python manage_users.py add kyle --role owner
  docker compose exec backend python manage_users.py reset kyle

Role values:
  owner   = admin (can delete customers and containers)
  manager = can edit inventory, customers, sales, orders
  other   = read only (for example "staff")

Passwords are read from the terminal. To use a script instead, set the
MANAGE_USER_PASSWORD environment variable for one command.
"""
import argparse
import getpass
import os
import sqlite3
import sys

from werkzeug.security import generate_password_hash


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB = os.environ.get('DB_PATH') or os.path.join(SCRIPT_DIR, 'data', 'water.db')


def connect(db_path):
    if not os.path.exists(db_path):
        print('Database file not found: ' + db_path)
        print('Start the app once to create it, or pass --db <path>.')
        sys.exit(1)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def verify_users_table(conn):
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='users'"
    ).fetchone()
    if not row:
        print('The users table does not exist in this database.')
        sys.exit(1)


def read_password():
    env_pw = os.environ.get('MANAGE_USER_PASSWORD')
    if env_pw is not None:
        if len(env_pw) < 8:
            print('Password must be at least 8 characters.')
            sys.exit(1)
        return env_pw
    pw1 = getpass.getpass('New password: ')
    if len(pw1) < 8:
        print('Password must be at least 8 characters.')
        sys.exit(1)
    pw2 = getpass.getpass('Repeat password: ')
    if pw1 != pw2:
        print('Passwords do not match.')
        sys.exit(1)
    return pw1


def cmd_list(conn, args):
    rows = conn.execute(
        'SELECT id, username, role, password FROM users ORDER BY username'
    ).fetchall()
    if not rows:
        print('No users found.')
        return
    print('{:<4} {:<24} {:<12} {}'.format('ID', 'USERNAME', 'ROLE', 'HASH TYPE'))
    for row in rows:
        stored = row['password'] or ''
        if stored.startswith(('pbkdf2:', 'scrypt:')):
            kind = stored.split(':', 1)[0]
        else:
            kind = 'legacy-sha256 (upgrades on next login)'
        print('{:<4} {:<24} {:<12} {}'.format(
            row['id'], row['username'], row['role'], kind))


def cmd_add(conn, args):
    existing = conn.execute(
        'SELECT id FROM users WHERE username = ?', (args.username,)
    ).fetchone()
    if existing:
        print('User "' + args.username + '" already exists. Use reset instead.')
        sys.exit(1)
    password = read_password()
    conn.execute(
        'INSERT INTO users (username, password, role) VALUES (?, ?, ?)',
        (args.username, generate_password_hash(password), args.role)
    )
    conn.commit()
    print('User "' + args.username + '" created with role ' + args.role + '.')


def cmd_reset(conn, args):
    existing = conn.execute(
        'SELECT id FROM users WHERE username = ?', (args.username,)
    ).fetchone()
    if not existing:
        print('User "' + args.username + '" not found.')
        sys.exit(1)
    password = read_password()
    conn.execute(
        'UPDATE users SET password = ? WHERE id = ?',
        (generate_password_hash(password), existing['id'])
    )
    conn.commit()
    print('Password reset for "' + args.username + '".')


def main():
    parser = argparse.ArgumentParser(description='Manage water app users.')
    parser.add_argument('--db', default=DEFAULT_DB,
                        help='Path to the SQLite database (default: ' + DEFAULT_DB + ')')
    sub = parser.add_subparsers(dest='command')

    sub.add_parser('list', help='List users and their hash type')

    add_p = sub.add_parser('add', help='Create a new user')
    add_p.add_argument('username')
    add_p.add_argument('--role', default='manager',
                       help='owner, manager, or a read-only role (default: manager)')

    reset_p = sub.add_parser('reset', help='Set a new password for a user')
    reset_p.add_argument('username')

    parser.set_defaults(func=None)
    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(1)

    conn = connect(args.db)
    verify_users_table(conn)
    try:
        {'list': cmd_list, 'add': cmd_add, 'reset': cmd_reset}[args.command](conn, args)
    finally:
        conn.close()


if __name__ == '__main__':
    main()
