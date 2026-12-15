"""Ansible has no way to stop well. This ends a playbook between two tasks when a file appears."""
import os

from ansible.plugins.callback import CallbackBase

DOCUMENTATION = """
name: stop_between_tasks
type: notification
short_description: end the playbook between two tasks when a file appears
description: [end the playbook between two tasks when a file appears]
"""


class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = "notification"
    CALLBACK_NAME = "stop_between_tasks"

    def _check(self, *args, **kwargs):
        if os.path.exists(os.environ.get("APP_STOP_FILE", "")):
            raise KeyboardInterrupt   # the same as Ctrl+C, which it handles in an orderly way

    v2_playbook_on_task_start = v2_playbook_on_handler_task_start = v2_playbook_on_play_start = _check
