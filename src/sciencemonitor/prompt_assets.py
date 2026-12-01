"""Read static prompt prose while Python supplies the versioned dynamic contract."""
from pathlib import Path
import re


def render_prompt_asset(name, values):
    path=Path(__file__).resolve().parents[2]/'config/templates'/name
    lines=[]
    for line in path.read_text().splitlines():
        match=re.fullmatch(r'\{\{(slot_\d+)(\*)?\}\}',line)
        if not match:
            lines.append(line)
        elif match.group(2):
            lines.extend(str(item) for item in values[match.group(1)])
        else:
            lines.append(str(values[match.group(1)]))
    return '\n'.join(lines)


def prompt_requirement_lines(name):
    return (Path(__file__).resolve().parents[2]/'config/templates'/name).read_text().splitlines()


def render_inline_asset(name, values):
    text=(Path(__file__).resolve().parents[2]/'config/templates'/name).read_text()
    return re.sub(r'\{\{(slot_\d+)\}\}',lambda match:str(values[match.group(1)]),text)
