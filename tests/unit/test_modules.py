"""Ansible takes the first file with the name of a module, whatever its extension, in the order the
disk gives them. That order changes between machines, so each name must be used only once."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

LIBRARY = Path(__file__).resolve().parents[2] / "playbooks/roles/update/library"
LOOK = """
import os, sys
real = os.listdir
os.listdir = lambda path=".": sorted(real(path), reverse=sys.argv[2] == "reverse")
from ansible.plugins.loader import init_plugin_loader, module_loader
init_plugin_loader()
module_loader.add_directory(sys.argv[1])
for name in sys.argv[3:]:
    print(module_loader.find_plugin(name))
"""


@pytest.mark.parametrize("order", ["forward", "reverse"])
def test_linux_never_gets_a_module_of_windows(order):
    names = sorted(p.stem for p in LIBRARY.glob("*.py"))
    done = subprocess.run([sys.executable, "-W", "ignore", "-c", LOOK, str(LIBRARY), order, *names], capture_output=True, text=True,
                          env={**os.environ, "LC_ALL": "C.UTF-8"})
    assert done.stdout.split() == [str(LIBRARY / f"{name}.py") for name in names], done.stderr


def test_each_name_once():
    names = [p.stem for p in LIBRARY.iterdir() if p.is_file()]
    assert len(names) == len(set(names))
