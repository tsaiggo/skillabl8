"""Check automatic discovery independently of Codex's enabled skill inventory."""

import stat

import yaml
from yaml.nodes import MappingNode, Node, ScalarNode

from .skills import Skill

_MAX_POLICY_BYTES = 256 * 1024
_INVALID = "Cannot verify implicit invocation. Check agents/openai.yaml and its policy."


def _mapping(node: Node | None) -> dict[str, Node]:
    # Inspect YAML nodes before construction to reject duplicate keys and merges.
    if not isinstance(node, MappingNode) or node.tag != "tag:yaml.org,2002:map":
        raise ValueError
    fields: dict[str, Node] = {}
    for key, value in node.value:
        if (
            not isinstance(key, ScalarNode)
            or key.tag != "tag:yaml.org,2002:str"
            or key.value in fields
        ):
            raise ValueError
        fields[key.value] = value
    return fields


def implicit_issue(skill: Skill) -> str | None:
    """Return a public diagnostic without including untrusted YAML or parser messages."""
    path = skill.path / "agents/openai.yaml"
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    except OSError:
        return _INVALID
    if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_POLICY_BYTES:
        return _INVALID
    try:
        document = yaml.compose(path.read_text(encoding="utf-8-sig"), Loader=yaml.SafeLoader)
        policy = _mapping(document).get("policy")
        if policy is None:
            return None
        flag = _mapping(policy).get("allow_implicit_invocation")
    except (OSError, ValueError, RecursionError, yaml.YAMLError):
        return _INVALID
    if flag is None:
        return None
    if not isinstance(flag, ScalarNode) or flag.tag != "tag:yaml.org,2002:bool":
        return _INVALID
    if flag.value.lower() == "false":
        return "Explicit-only skill. agents/openai.yaml sets allow_implicit_invocation to false."
    return None if flag.value.lower() == "true" else _INVALID
