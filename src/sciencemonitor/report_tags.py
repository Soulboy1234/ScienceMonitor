"""Review each report tag line against its own linked article, not report preamble."""
import re
from urllib.parse import unquote

from .config import output_root
from .report_quality import note_evidence_title


def report_tag_evidence(project, text, line_index):
    lines=text.splitlines()
    candidates=[i for i,line in enumerate(lines[:line_index]) if re.match(r'\d+\. 英文题目：',line)]
    if not candidates:return '',text,''
    start=candidates[-1]
    block='\n'.join(lines[start:line_index])
    match=re.search(r'\[\[([^|\]]+)(?:\|[^\]]*)?\]\]',block)
    target = match.group(1) + '.md' if match else ''
    if not target:
        markdown = re.search(r'\]\(\.\./(auto/article_summaries/[^)]+\.md)\)', lines[start])
        target = unquote(markdown.group(1)) if markdown else ''
    if target:
        root=output_root(project).resolve()
        path=(root/target).resolve()
        if path.is_relative_to(root) and path.is_file():
            note=path.read_text()
            return note_evidence_title(path,note),note,''
    return lines[start] if lines else '',block,''
