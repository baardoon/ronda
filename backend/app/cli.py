"""Command line. Exit codes: 0 all good, 1 some host failed, 2 usage, 3 stopped early."""
import argparse
import asyncio
import contextlib
import getpass
import os
import signal
import sys
import time
from datetime import datetime
from pathlib import Path

from . import view
from .config import load_settings
from .engine import Engine, rollback
from .errors import UserError
from .inventory import load_inventory
from .store import list_runs, open_run

EXIT = {"ok": 0, "failed": 1, "stopped": 3, "halted": 3}


def parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-c", "--config", help="YAML file with settings")
    common.add_argument("-d", "--data-dir", help="where runs are kept (default: ./data)")
    inventory = argparse.ArgumentParser(add_help=False)
    inventory.add_argument("-i", "--inventory", help="Ansible inventory")
    limits = argparse.ArgumentParser(add_help=False)
    limits.add_argument("-p", "--parallel", type=int, help="hosts at a time (default: 3)")
    limits.add_argument("--max-failures", type=int, dest="max_consecutive_failures",
                        help="stop after this many failures in a row; 0 never stops (default: 3)")
    limits.add_argument("--plain", action="store_true", help="plain lines instead of the live table")

    top = argparse.ArgumentParser(description="Update Linux servers through SSH, and check that they still work.")
    commands = top.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", parents=[common, inventory, limits], help="update hosts")
    run.add_argument("-l", "--limit", help="only these hosts or groups, as in Ansible")
    run.add_argument("--snapshot-provider", help="none, simulated or an integration (default: none)")
    retry = commands.add_parser("retry", parents=[common, inventory, limits],
                                help="continue failed hosts from the step that failed")
    retry.add_argument("run")
    retry.add_argument("hosts", nargs="*", help="default: all that failed")
    back = commands.add_parser("rollback", parents=[common, inventory],
                               help="return a host to the snapshot of a run")
    back.add_argument("run")
    back.add_argument("host")
    back.add_argument("--yes", action="store_true", help="do not ask")
    show = commands.add_parser("show", parents=[common], help="show a run, the last one by default")
    show.add_argument("run", nargs="?")
    web = commands.add_parser("serve", help="start the web interface")
    web.add_argument("-d", "--data-dir", default=os.environ.get("DATA_DIR", "data"))
    web.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    web.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")))
    web.add_argument("--key-file", default=os.environ.get("KEY_FILE") or None,
                     help="master key (default: master.key, in the data directory)")
    web.add_argument("--trusted-proxies", default=os.environ.get("TRUSTED_PROXIES", ""),
                     help="addresses of the reverse proxy, separated by commas")
    reset = commands.add_parser("reset-password", help="set a new password for a user of the web interface")
    reset.add_argument("-d", "--data-dir", default=os.environ.get("DATA_DIR", "data"))
    reset.add_argument("user")
    factor = commands.add_parser("reset-second-factor", help="let a user in without the code, if the phone is lost")
    factor.add_argument("-d", "--data-dir", default=os.environ.get("DATA_DIR", "data"))
    factor.add_argument("user")
    commands.add_parser("runs", parents=[common], help="list runs")
    return top


async def follow(engine, plain):
    loop = asyncio.get_running_loop()
    # SIGHUP: the terminal was closed or the SSH session dropped.
    for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        loop.add_signal_handler(number, engine.stop)
    steps = engine._opening[1].get("steps") or engine.run.state.step_names
    screen = view.choose_view(engine.run.state.hosts or engine.hosts, steps, plain)

    def draw(event, state):
        # Having nowhere to write must not stop an upgrade.
        with contextlib.suppress(OSError):
            screen(event, state)

    engine.run.listeners.append(draw)

    async def clock():
        while True:
            await asyncio.sleep(1)
            with contextlib.suppress(OSError):
                screen.refresh(engine.run.state)

    ticking = asyncio.create_task(clock())
    try:
        return await engine.execute()
    finally:
        ticking.cancel()


def execute(engine, plain):
    print(f"Run {engine.run.id}. Ctrl+C: finish the hosts in progress and stop.", flush=True)
    state = asyncio.run(follow(engine, plain))
    print()
    print("\n".join(view.summary(state)))
    print(f"Events and output: {engine.run.dir}")
    return EXIT[state.status]


def settings_of(run, args, **overrides):
    """A retry keeps the settings of the run, unless told otherwise."""
    saved = dict(run.state.settings)
    saved.update({k: v for k, v in overrides.items() if v is not None})
    if args.inventory:
        saved["inventory"] = args.inventory
    saved["data_dir"] = str(run.dir.parents[1])
    return load_settings(None, **saved)


def command_run(args):
    settings = load_settings(
        args.config, inventory=args.inventory, data_dir=args.data_dir, parallel=args.parallel,
        max_consecutive_failures=args.max_consecutive_failures, snapshot_provider=args.snapshot_provider)
    hosts = load_inventory(settings.inventory, args.limit)
    if settings.snapshot_provider == "simulated":
        print("Simulated snapshots: they protect nothing.")
    return execute(Engine.start(settings, hosts), args.plain)


def command_retry(args):
    run = open_run(load_settings(args.config, data_dir=args.data_dir).data_dir, args.run)
    settings = settings_of(run, args, parallel=args.parallel,
                           max_consecutive_failures=args.max_consecutive_failures)
    hosts = load_inventory(settings.inventory)
    return execute(Engine.retry(settings, hosts, run, args.hosts), args.plain)


def command_rollback(args):
    run = open_run(load_settings(args.config, data_dir=args.data_dir).data_dir, args.run)
    settings = settings_of(run, args)
    state = run.state.hosts.get(args.host)
    if not state or not state.snapshot:
        raise UserError(f"There is no snapshot of {args.host} in run {run.id}.")
    host = next((h for h in load_inventory(settings.inventory) if h.name == args.host), None)
    if not host:
        raise UserError(f"{args.host} is no longer in the inventory.")
    taken = datetime.fromisoformat(state.snapshot["created"]).astimezone()
    print(f"{args.host} will go back to {taken:%Y-%m-%d %H:%M:%S}. "
          "Everything written since then is lost, data included.")
    if not args.yes:
        try:
            answer = input("Type the name of the host to go on: ")
        except EOFError:
            answer = ""
        if answer.strip() != args.host:
            print("Nothing was changed.")
            return 1
    rollback(settings, host, run)
    print(f"{args.host} is back at its snapshot.")
    return 0


def command_show(args):
    run = open_run(load_settings(args.config, data_dir=args.data_dir).data_dir, args.run)
    print(f"Run {run.id}\n")
    print("\n".join(view.matrix(run.state, time.time(), sys.stdout.isatty())))
    print()
    print("\n".join(view.summary(run.state)))
    print(f"Events and output: {run.dir}")
    return 0


def command_runs(args):
    data_dir = load_settings(args.config, data_dir=args.data_dir).data_dir
    for run_id in list_runs(data_dir):
        print(f"{run_id}  {view.summary(open_run(data_dir, run_id).state)[-1]}")
    return 0


def command_serve(args):
    from .web import serve  # the terminal commands do not need it
    serve(args.data_dir, args.key_file, args.host, args.port, args.trusted_proxies)
    return 0


def user_of(args):
    from .db import Database
    path = Path(args.data_dir) / "app.db"
    if not path.exists():
        raise UserError(f"There is no database in {args.data_dir}.")
    db = Database(path)
    user = db.one("SELECT * FROM users WHERE name = ?", args.user)
    if not user:
        raise UserError(f"There is no user called {args.user}.")
    return db, user


def command_reset_second_factor(args):
    db, user = user_of(args)
    db.update("users", user["id"], totp=None, recovery="[]")
    db.audit(user["name"], "second_factor_reset")
    print("Removed. The password is enough to sign in until it is set up again.")
    return 0


def command_reset_password(args):
    from . import auth
    db, user = user_of(args)
    password = getpass.getpass("New password: ")
    if len(password) < auth.MIN_PASSWORD:
        raise UserError(f"Use {auth.MIN_PASSWORD} characters or more.")
    db.update("users", user["id"], password=auth.hasher.hash(password))
    auth.Sessions(db).close_all(user["id"])
    db.audit(user["name"], "password_reset")
    print("Changed. Open sessions were closed.")
    return 0


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return globals()["command_" + args.command.replace("-", "_")](args)
    except UserError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
