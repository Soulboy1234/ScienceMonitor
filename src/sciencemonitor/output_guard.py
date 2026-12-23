"""Optimistic writes to user notes with per-project serialization and versioned recovery."""
import hashlib
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from .config import data_root

STAMP = re.compile(r"(?m)^记录时间戳[:：][^\n]*")
META = re.compile(r'(?m)^<!-- sciencemonitor-(?:analysis|summary):.*? -->\n?')
MANUAL = re.compile(r'(?ms)^- 「文中引用」\n.*?(?=^----\n记录时间戳[:：])')


def snapshot(path):
    if path.is_symlink():
        raise RuntimeError(f"拒绝覆盖符号链接 {path.name}")
    return path.read_bytes() if path.exists() else None


def merge_note(old, new):
    if not old:
        return new
    stamp = STAMP.search(old)
    section = re.compile(r"(?ms)^- Obsidian 索引挂接：\n.*?(?=^----\n记录时间戳[:：])")
    if section.search(old) and section.search(new):
        # Directory links are recomputed by the independent index task, not by the LLM.
        new = section.sub(lambda _: section.search(old).group(), new, count=1)
    if stamp and STAMP.search(new):
        # Preserve all non-generated text following the original timestamp.
        tail = META.sub('', old[stamp.end():]).rstrip()
        new = STAMP.sub(lambda _: stamp.group() + tail, new, count=1)
    if MANUAL.search(old):
        if not MANUAL.search(new):
            raise RuntimeError('无法定位人工区块，保留原笔记。')
        new = MANUAL.sub(lambda _: MANUAL.search(old).group(), new, count=1)
    elif any(h in old for h in ('- 「文中引用」', '- 「好句子」')):
        raise RuntimeError('旧笔记缺少区块边界，请人工复核。')
    return new


def attachment_path(path, content):
    existing = snapshot(path)
    if existing is None or existing == content:
        return path
    alternate = path.with_name(f'{path.stem[:60]}-{hashlib.sha256(content).hexdigest()[:16]}{path.suffix}')
    if snapshot(alternate) not in (None, content):
        raise RuntimeError('附件哈希名称冲突，保留原附件。')
    return alternate


def _replace(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
            handle.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def publish(root, changes):
    """Map destination to (expected bytes or None for absent, validated new bytes)."""
    import fcntl
    folder = data_root(root) / 'output_backups'
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    with (folder / 'write.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            for path, (old, new) in changes.items():
                if snapshot(path) != old:
                    raise RuntimeError(f'文件已变更，请复核 {path.name}')
                if new == old:
                    continue
                if old is not None:
                    backup = folder / hashlib.sha256(str(path.resolve()).encode()).hexdigest()
                    dest = backup / (hashlib.sha256(old).hexdigest()+'.bak')
                    if not dest.exists():
                        _replace(dest, old)
                        _replace(backup / 'target.txt', str(path.resolve()).encode())
                if snapshot(path) != old:
                    raise RuntimeError(f'文件已变更，请复核 {path.name}')
                _replace(path, new)
                written.append(path)
        except BaseException:
            for path in reversed(written):
                old, new = changes[path]
                if snapshot(path) == new:
                    if old is None:
                        path.unlink()
                    else:
                        _replace(path, old)
            raise


def save_note(root, path, old, markdown):
    prior = old.decode() if old else ''
    result = merge_note(prior.replace('\r\n', '\n'), markdown)
    if '\r\n' in prior:
        result = result.replace('\r\n', '\n').replace('\n', '\r\n')
    publish(root, {path: (old, result.encode())})
    return result
