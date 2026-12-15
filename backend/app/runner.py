"""Runs one playbook against one host."""
import os
import re
import shlex
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import ansible_runner

from .inventory import ansible_env

FILLER = re.compile(r" \*{3,}$", re.M)  # Ansible fills its titles up to 80 columns


def safe_ssh(connections):
    """Unknown host keys are rejected, and nothing waits for an answer."""
    return {
        "ANSIBLE_HOST_KEY_CHECKING": "True",
        "ANSIBLE_SSH_ARGS": "-C -o ControlMaster=auto -o ControlPersist=60s",
        "ANSIBLE_SSH_EXTRA_ARGS": "-o StrictHostKeyChecking=yes",
        "ANSIBLE_SSH_CONTROL_PATH_DIR": connections,
        "SSH_ASKPASS": "/bin/false",
        "SSH_ASKPASS_REQUIRE": "force",
    }


@dataclass
class StepResult:
    status: str                       # ok | changed | failed
    message: str = ""
    data: dict = field(default_factory=dict)
    unreachable: bool = False


class AnsibleStep:
    """Callable used by the engine; tests replace it. Blocking: runs in a thread."""

    def __init__(self, settings, redact):
        self.settings = settings
        self.redact = redact
        # SSH connections are reused between steps, but never from another run:
        # they would skip the verification of the host key.
        self.connections = tempfile.TemporaryDirectory(prefix="ssh-", ignore_cleanup_errors=True)

        self.generation = {}

    def close(self):
        self.connections.cleanup()

    def forget_connection(self, host):
        """The machine is going to be replaced: what was open with it leads nowhere."""
        self.generation[host] = self.generation.get(host, 0) + 1

    def __call__(self, host, step, output_path, on_task, variables=None):
        result = StepResult("failed")

        def handle(event):
            kind, data = event["event"], event.get("event_data", {})
            res = data.get("res") or {}
            text = FILLER.sub("", event.get("stdout", ""))
            if kind in ("runner_on_ok", "runner_on_failed") and isinstance(res.get("stdout"), str):
                text = f"{text}\n{res['stdout']}"  # Ansible does not show it by default
            if text.strip():
                output.write(self.redact(text.strip("\r\n")) + "\n")
                output.flush()
            if kind in ("runner_on_ok", "runner_on_failed", "runner_on_unreachable"):
                failed = kind != "runner_on_ok" and not data.get("ignore_errors")
                result.unreachable = kind == "runner_on_unreachable"
                if failed:
                    result.message = _reason(res, kind)
                on_task(data.get("task", ""), "failed" if failed else "changed" if res.get("changed") else "ok")
            elif kind == "playbook_on_stats":
                result.data = data.get("artifact_data") or {}
                if data.get("changed"):
                    result.status = "changed"
                elif data.get("ok"):
                    result.status = "ok"
            return False  # keep nothing in memory or in the directory of ansible-runner

        # ansible-runner writes its environment there, so it is never kept.
        with (tempfile.TemporaryDirectory(prefix="step-") as private,
              open(os.open(output_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "w") as output):
            run = ansible_runner.run(
                private_data_dir=private,
                project_dir=self.settings.playbooks_dir,
                playbook=f"{step}.yml",
                limit=host,
                extravars=variables or {},
                cmdline=f"-i {shlex.quote(self.settings.inventory)}",
                envvars={
                    **ansible_env(),
                    **safe_ssh(f"{self.connections.name}/{self.generation.get(host, 0)}"),
                    "ANSIBLE_RETRY_FILES_ENABLED": "False",
                },
                timeout=self.settings.step_timeout,
                event_handler=handle,
                quiet=True,
            )
            if run.status == "timeout":
                return StepResult("failed", f"Not finished after {self.settings.step_timeout} s.")
            if run.rc != 0:
                result.status = "failed"
                if not result.message:
                    result.message = f"Ansible failed (code {run.rc}). See the output."
            elif result.status == "failed":
                result.message = "Ansible did not run anything on this host."
        return result


def _reason(res, kind):
    failed = res.get("failed_modules")
    if isinstance(failed, dict) and failed:   # gathering facts only says that something failed
        inner = next(iter(failed.values()))
        if isinstance(inner, dict):
            res = {**inner, "stderr": inner.get("stderr") or inner.get("module_stderr")}
    message = str(res.get("msg") or "").strip()
    stderr = str(res.get("stderr") or "").strip().splitlines()
    if kind == "runner_on_unreachable":
        return f"Cannot connect. {message}"
    if (not message or "non-zero return code" in message) and stderr:
        return stderr[-1]
    return message or "Failed. See the output."
