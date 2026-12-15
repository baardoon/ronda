"""Settings of a run. Everything about a host lives in the Ansible inventory."""
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

import yaml

from .errors import UserError

PLAYBOOKS = Path(__file__).resolve().parents[2] / "playbooks"


@dataclass
class Settings:
    inventory: str = ""
    data_dir: str = "data"
    playbooks_dir: str = str(PLAYBOOKS)
    parallel: int = 3                   # hosts at a time; critical hosts always go one by one
    max_consecutive_failures: int = 3   # 0: never stop because of failures
    step_timeout: int = 3600            # seconds
    snapshot_provider: str = "none"
    snapshot_options: dict = field(default_factory=dict)   # what the provider needs to connect
    snapshot_required: bool = True      # do not update a host whose snapshot failed

    def to_dict(self):
        return asdict(self)


def load_settings(path=None, **overrides):
    """Defaults, then the YAML file, then the command line. Paths become absolute."""
    values, base = {}, Path.cwd()
    types = {f.name: f.type for f in fields(Settings)}
    if path:
        base = Path(path).resolve().parent
        try:
            values = yaml.safe_load(Path(path).read_text()) or {}
        except (OSError, yaml.YAMLError) as error:
            raise UserError(f"Cannot read {path}: {error}") from None
        if not isinstance(values, dict):
            raise UserError(f"{path} must contain settings, one per line.")
        for name, value in values.items():
            if name not in types:
                raise UserError(f"Unknown setting in {path}: {name}. Valid: {', '.join(types)}")
            if type(value) is not types[name]:
                raise UserError(f"{name} must be of type {types[name].__name__}, not {value!r}.")
        for name in ("inventory", "data_dir", "playbooks_dir"):
            if values.get(name):
                values[name] = str(base / Path(values[name]).expanduser())
        options = values.get("snapshot_options", {})
        if options.get("secret_file"):
            options["secret_file"] = str(base / Path(options["secret_file"]).expanduser())
    values.update({k: v for k, v in overrides.items() if v is not None})
    settings = Settings(**values)
    for name in ("inventory", "data_dir", "playbooks_dir"):
        if getattr(settings, name):
            setattr(settings, name, str(Path(getattr(settings, name)).expanduser().resolve()))
    if settings.parallel < 1:
        raise UserError("parallel must be at least 1.")
    if settings.max_consecutive_failures < 0 or settings.step_timeout < 1:
        raise UserError("Limits cannot be negative.")
    return settings
