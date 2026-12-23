from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .output_guard import publish, snapshot
from .article_summary_markdown import extract_summary_doi, normalize_doi
from .article_index_paths import (
    format_wikilink,
    iter_auto_note_paths,
    iter_library_note_paths,
    iter_manual_planet_note_paths,
    iter_output_markdown_files,
    obsidian_asset_target,
    obsidian_note_target,
    prefix_lookup_key,
    resolve_note_target_path,
    split_anchor,
    sub_index_target,
)
from .article_index_rules import (
    INDEX_TREE,
    KEYWORD_PAGE_RULES,
    LEGACY_PAGE_RENAMES,
    OTHER_PLANET_TAG_RE,
    PLANETARY_PAGE_NAMES,
    PLANET_TAG_MAP,
    TOPIC_FALLBACK_PAGES,
    build_display_alias,
    dedupe,
    detect_other_planet,
    extract_year_from_link,
    infer_planetary_pages,
    is_earth_specific_page,
    link_stem,
    normalize_asset_lookup_key,
    normalize_haystack,
    prettify_display_label,
    prune_parent_pages,
)
from .config import (
    article_index_root,
    article_sub_index_root,
    can_delete_output_path,
    data_root,
    deep_reads_root,
    output_root,
    project_root,
)


WIKILINK_RE = re.compile(r"(!)?\[\[(.+?)(?:\|([^\]]+))?\]\]")
NUMBERED_LINK_RE = re.compile(r"^(\d+)\.\s+(\[\[[^\]]+\]\])\s*$")
ORPHAN_NUMBER_RE = re.compile(r"^\d+\.\s*$")
ASSET_EXTENSIONS = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".webp",
    ".bmp",
    ".tif",
    ".tiff",
    ".avi",
    ".mp4",
    ".mov",
    ".m4v",
    ".csv",
    ".tsv",
    ".json",
    ".txt",
}
CURATED_DIRECTORY_PAGES_BY_DOI = {
    "10.1002/2014ea000035": ["2.2 - 热层数据"],
    "10.1002/2015ja022294": ["4.3 - 磁层-电离层-热层耦合", "2.19 - 全球同步响应"],
    "10.1002/2016ja023119": ["2.6 - 磁暴", "2.17 - 南北半球差异", "2.10.2 - 经度差异"],
    "10.1002/2017ja024006": ["2.6 - 磁暴", "2.19 - 全球同步响应"],
    "10.1002/2017sw001785": ["2.3 - 热层建模"],
    "10.1016/j.cie.2025.111704": [],
    "10.1029/2002gl016321": ["1.1 - 行星际磁场影响", "2.12 - 电动力学"],
    "10.1029/2005ja011222": ["2.12 - 电动力学", "2.3 - 热层建模"],
    "10.1029/2017sw001705": ["1.3 - 应用"],
    "10.1029/2019ja026967": ["2.23 - 热层风", "2.17 - 南北半球差异"],
    "10.1029/2021ja030199": ["2.12 - 电动力学", "4.3 - 磁层-电离层-热层耦合"],
    "10.1029/2021sw002918": ["2.3 - 热层建模", "1.3 - 应用"],
    "10.1029/2022sw003381": ["2.6 - 磁暴", "1.3 - 应用"],
    "10.1029/2022sw003410": ["2.19 - 全球同步响应", "4.3 - 磁层-电离层-热层耦合"],
    "10.1029/2023ja032188": ["1.1 - 行星际磁场影响", "2.12 - 电动力学", "2.10.2 - 经度差异"],
    "10.1029/2023ja032238": ["4.3 - 磁层-电离层-热层耦合"],
    "10.1029/2023sw003514": ["1.2 - 空间环境指数", "1.3 - 应用"],
    "10.1029/2023sw003694": ["2.7 - TAD与TID", "2.10.2 - 经度差异", "3.1 - 行星波"],
    "10.1029/2023sw003785": ["2.5 - 太阳辐射影响", "1.3 - 应用"],
    "10.1029/2024ea003684": ["2.3 - 热层建模", "1.3 - 应用"],
    "10.1029/2024gl108556": ["2.17 - 南北半球差异", "4.3 - 磁层-电离层-热层耦合"],
    "10.1029/2024gl108590": ["2.6 - 磁暴"],
    "10.1029/2024gl109470": ["2.14 - 长期趋势", "2 - 热层电离层耦合系统"],
    "10.1029/2024gl110559": ["2 - 热层电离层耦合系统", "1.3 - 应用"],
    "10.1029/2024ja032417": ["1.1 - 行星际磁场影响", "2.16 - 极光", "2.17 - 南北半球差异"],
    "10.1029/2024ja032497": ["4.3 - 磁层-电离层-热层耦合"],
    "10.1029/2024ja032622": ["2.1 - 综述", "2.6 - 磁暴", "9 - 高能粒子与辐射带"],
    "10.1029/2024ja033555": ["2.16 - 极光", "1.1 - 行星际磁场影响"],
    "10.1029/2024sw003964": ["7 - 太阳与日球层", "1.1 - 行星际磁场影响", "1.3 - 应用"],
    "10.1029/2026ja035331": ["2.5 - 太阳辐射影响", "2.6 - 磁暴"],
    "10.1029/2026ja035523": ["2.6 - 磁暴"],
    "10.1029/2026ja035817": ["2.16 - 极光", "2.12 - 电动力学", "2.6 - 磁暴"],
    "10.1029/2026ja035999": ["2.23 - 热层风", "3 - 临近空间"],
    "10.1029/2026sw005084": ["9 - 高能粒子与辐射带", "1.3 - 应用"],
    "10.1029/ja075i028p05618": ["2 - 热层电离层耦合系统"],
    "10.17226/27938": ["7 - 太阳与日球层"],
    "10.3389/fspas.2022.1023163": ["1.3 - 应用"],
    "10.3389/fspas.2024.1373249": ["1.1 - 行星际磁场影响", "4.1 - 磁尾"],
    "10.3389/fspas.2024.1390427": ["4.4 - 磁层顶", "1.1 - 行星际磁场影响", "1.3 - 应用"],
}

DEEP_READ_FALLBACK_PAGE_RULES: tuple[tuple[str, list[str]], ...] = (
    ("2.1 - 综述", ["综述", "review", "decadal survey", "社论", "editorial"]), ("2.2 - 热层数据", ["thermospheric density data", "中性密度观测", "accelerometer data", "加速度计数据"]), ("2.3 - 热层建模", ["中性密度模型", "热层模型", "thermosphere model", "thermospheric model", "neutral density model", "data assimilation", "数据同化", "模型集合", "model ensemble", "empirical model", "经验模型"]),
    ("2.4 - 空间天气事件的影响", ["空间天气", "space weather"]), ("2.11 - 赤道电场", ["电喷流", "electrojet"]), ("2.12 - 电动力学", ["电离层发电机", "ionospheric dynamo", "电磁能量", "electromagnetic energy"]),
    ("2.14 - 长期趋势", ["长期趋势", "long-term trend", "climatology", "气候学"]), ("2.19 - 全球同步响应", ["全球热层响应", "global thermospheric response", "全球响应", "global response"]), ("2.23 - 热层风", ["环流", "circulation"]),
    ("2.26 - 热层中小尺度结构", ["密度结构", "density structure"]), ("1.2 - 空间环境指数", ["地磁活动", "geomagnetic activity", "地磁扰动", "geomagnetic disturbance"]), ("1.3 - 应用", ["碰撞", "collision", "风险", "risk", "软件包", "software package", "tool", "工具"]),
    ("3 - 临近空间", ["中层大气", "middle atmosphere", "中间层", "mesosphere", "低热层", "lower thermosphere"]), ("4 - 磁层", ["magnetosphere", "磁层"]), ("2 - 热层电离层耦合系统", ["thermosphere", "thermospheric", "热层", "ionosphere", "ionospheric", "电离层", "中性大气", "neutral atmosphere"]),
)


@dataclass(frozen=True)
class LibrarySyncResult:
    repaired_files: int = 0
    repaired_links: int = 0
    indexed_notes: int = 0
    created_sub_indexes: int = 0


def sync_out_library(root: Path | None = None, *, include_personal: bool = False) -> LibrarySyncResult:
    project = root or project_root()
    created_sub_indexes = migrate_legacy_sub_index_files(project)
    created_sub_indexes += ensure_index_tree_files(project)
    render_index_file(project)
    ensure_parent_page_links(project)

    note_map = build_note_map(project)
    asset_map = build_asset_map(project)

    repaired_files = 0
    repaired_links = 0
    library = output_root(project)
    for path in iter_output_markdown_files(project):
        if not include_personal and path.relative_to(library).parts[0] not in ("auto", "research_reports", "article_index"):
            continue
        if path.is_symlink() or not path.resolve().is_relative_to(library.resolve()):
            continue
        prior = snapshot(path)
        original = prior.decode()
        updated, replacements = repair_markdown_links(
            markdown=original,
            note_map=note_map,
            asset_map=asset_map,
            root=project,
            skip_asset_links=False,
        )
        if updated != original:
            publish(project, {path:(prior, updated.encode())})
            repaired_files += 1
        repaired_links += replacements

    for note_path in (iter_library_note_paths(project) if include_personal else iter_auto_note_paths(project)):
        if normalize_other_planet_tag(note_path):
            repaired_files += 1

    if include_personal:
        remove_planet_links_from_earth_sections(project)
        remove_misplaced_note_links_from_planet_pages(project)
    indexed_notes, created = rebuild_auto_links(project)
    created_sub_indexes += created
    if include_personal:
        for note_path in sorted(iter_manual_planet_note_paths(project)):
            for page_name in infer_sub_index_pages(note_path, project):
                page_path, created = ensure_sub_index_page(page_name, project)
                created_sub_indexes += int(created)
                upsert_note_link(page_path, note_path, project)

    repaired_files += refresh_deep_read_index_sections(project)

    return LibrarySyncResult(
        repaired_files=repaired_files,
        repaired_links=repaired_links,
        indexed_notes=indexed_notes,
        created_sub_indexes=created_sub_indexes,
    )


def migrate_legacy_sub_index_files(root: Path) -> int:
    created = 0
    sub_index_dir = article_sub_index_root(root)
    sub_index_dir.mkdir(parents=True, exist_ok=True)
    for source_name, target_name in LEGACY_PAGE_RENAMES.items():
        source = sub_index_dir / f"{source_name}.md"
        target = sub_index_dir / f"{target_name}.md"
        prior = snapshot(source)
        if prior is None:
            continue
        existing = snapshot(target)
        if existing is None or not existing.strip():
            publish(root, {target:(existing, prior)})
            created += int(existing is None)
        if can_delete_output_path(source, root) and snapshot(target) == prior and snapshot(source) == prior:
            source.unlink()
    return created


def ensure_index_tree_files(root: Path) -> int:
    created = 0
    for page_name in all_tree_page_names():
        page_path = article_sub_index_root(root) / f"{page_name}.md"
        if page_path.exists():
            continue
        publish(root, {page_path:(None,b"")})
        created += 1
    return created


def ensure_parent_page_links(root: Path) -> None:
    child_map = build_child_page_map()
    for page_name, child_pages in child_map.items():
        page_path = article_sub_index_root(root) / f"{page_name}.md"
        previous = snapshot(page_path)
        original = previous.decode().replace("\x00", "")
        child_lines = [f"- [[{sub_index_target(child)}|{child}]]" for child in child_pages]

        body_lines = []
        for line in original.splitlines():
            stripped = line.strip()
            if stripped in child_lines:
                continue
            body_lines.append(line)
        while body_lines and not body_lines[0].strip():
            body_lines.pop(0)
        updated_lines = list(child_lines)
        if body_lines:
            updated_lines.append("")
            updated_lines.extend(body_lines)
        updated = "\n".join(updated_lines).rstrip() + "\n"
        if updated != original:
            publish(root, {page_path:(previous,updated.encode())})


def render_index_file(root: Path) -> None:
    index_path = article_index_root(root) / "index.md"
    lines = render_index_tree(INDEX_TREE)
    index_path.parent.mkdir(parents=True, exist_ok=True)
    old = snapshot(index_path)
    extra = [line for line in (old or b"").decode().splitlines() if line.strip() and not re.fullmatch(r"\s*- \[\[article_index/sub_index/[^]]+\]\]", line)]
    publish(root, {index_path:(old, ("\n".join(lines + extra).rstrip()+"\n").encode())})


def render_index_tree(tree: list[tuple[str, list]], depth: int = 0) -> list[str]:
    lines: list[str] = []
    indent = "\t" * depth
    for page_name, children in tree:
        lines.append(f"{indent}- [[{sub_index_target(page_name)}|{page_name}]]")
        for child in children:
            if isinstance(child, tuple):
                lines.extend(render_index_tree([child], depth + 1))
            else:
                lines.append(f"{indent}\t- [[{sub_index_target(child)}|{child}]]")
    return lines


def build_child_page_map() -> dict[str, list[str]]:
    child_map: dict[str, list[str]] = {}
    for page_name, children in INDEX_TREE:
        child_map[page_name] = [child[0] if isinstance(child, tuple) else child for child in children]
        for child in children:
            if isinstance(child, tuple):
                child_map[child[0]] = list(child[1])
    return child_map


def all_tree_page_names() -> list[str]:
    names: list[str] = []
    for page_name, children in INDEX_TREE:
        names.append(page_name)
        for child in children:
            if isinstance(child, tuple):
                names.append(child[0])
                names.extend(child[1])
            else:
                names.append(child)
    return names


def build_note_map(root: Path) -> dict[str, Path]:
    note_map: dict[str, Path] = {}
    duplicates: set[str] = set()
    library_root = output_root(root)
    if not library_root.exists():
        return note_map

    def register(key: str, path: Path) -> None:
        if not key or key in duplicates:
            return
        existing = note_map.get(key)
        if existing and existing != path:
            note_map.pop(key, None)
            duplicates.add(key)
            return
        note_map[key] = path

    for path in library_root.rglob("*.md"):
        if ".venv" in path.parts:
            continue
        stem = path.stem
        register(stem, path)
        register(prefix_lookup_key(stem), path)
    return note_map


def build_asset_map(root: Path) -> dict[str, Path]:
    assets: dict[str, Path] = {}
    duplicates: set[str] = set()

    def register(key: str, path: Path) -> None:
        if not key or key in duplicates:
            return
        existing = assets.get(key)
        if existing and existing != path:
            assets.pop(key, None)
            duplicates.add(key)
            return
        assets[key] = path

    for path in output_root(root).rglob("*"):
        if not path.is_file() or path.suffix.lower() == ".md":
            continue
        register(path.name, path)
        register(normalize_asset_lookup_key(path.name), path)
    return assets


def repair_markdown_links(
    markdown: str,
    note_map: dict[str, Path],
    asset_map: dict[str, Path],
    root: Path,
    skip_asset_links: bool,
) -> tuple[str, int]:
    cleaned = markdown.replace("\x00", "")
    replacements = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal replacements
        bang = match.group(1) or ""
        raw_target = match.group(2).strip()
        alias = match.group(3)
        target, anchor = split_anchor(raw_target)
        suffix = Path(target).suffix.lower()
        basename = Path(target).name
        stem = link_stem(target)

        if suffix not in ASSET_EXTENSIONS or suffix == ".md":
            canonical_path = note_map.get(stem) or note_map.get(prefix_lookup_key(stem))
            if not canonical_path:
                return match.group(0)
            canonical = obsidian_note_target(canonical_path, root) + anchor
            display_alias = build_display_alias(canonical, alias)
            if canonical == raw_target and display_alias == alias:
                return match.group(0)
            replacements += 1
            return format_wikilink(canonical, display_alias, bang=bang)

        if skip_asset_links or suffix not in ASSET_EXTENSIONS:
            return match.group(0)

        canonical_asset = asset_map.get(basename) or asset_map.get(normalize_asset_lookup_key(basename))
        if not canonical_asset:
            return match.group(0)
        canonical = obsidian_asset_target(canonical_asset, root) + anchor
        if canonical == raw_target and alias:
            return match.group(0)
        replacements += 1
        return format_wikilink(canonical, alias, bang=bang)

    manual = re.search(r"(?ms)^- 「(?:文中引用|好句子)」.*?(?=^- 「关联报告」|^----|\Z)", cleaned)
    if manual:
        return (WIKILINK_RE.sub(replace, cleaned[:manual.start()]) + manual.group()
                + WIKILINK_RE.sub(replace, cleaned[manual.end():])), replacements
    return WIKILINK_RE.sub(replace, cleaned), replacements


def normalize_other_planet_tag(note_path: Path) -> bool:
    if "manual" not in note_path.parts:
        return False
    text = note_path.read_text(encoding="utf-8", errors="ignore")
    planet = detect_other_planet(note_path.stem, text)
    desired_tag = f"#{PLANET_TAG_MAP[planet]}" if planet else None
    updated = OTHER_PLANET_TAG_RE.sub("", text)

    lines = updated.splitlines()
    for index, line in enumerate(lines):
        if "#" not in line:
            continue
        if not (line.startswith("- ") or line.startswith("- 标签：")):
            continue
        cleaned_line = re.sub(r"\s{2,}", " ", line).rstrip()
        if desired_tag and desired_tag not in cleaned_line.split():
            cleaned_line = cleaned_line.rstrip() + f" {desired_tag}"
        lines[index] = cleaned_line
        break

    updated = "\n".join(lines)
    updated = re.sub(r" +\n", "\n", updated).rstrip() + "\n"
    if updated == text:
        return False
    note_path.write_text(updated, encoding="utf-8")
    return True


def infer_sub_index_pages(note_path: Path, root: Path) -> list[str]:
    text = note_path.read_text(encoding="utf-8", errors="ignore")
    explicit = extract_directory_hints(text)
    if explicit:
        return explicit[:3]

    doi = extract_doi(text)
    if doi in CURATED_DIRECTORY_PAGES_BY_DOI:
        curated_pages = CURATED_DIRECTORY_PAGES_BY_DOI[doi]
        return curated_pages[:3]

    planet = detect_other_planet(note_path.stem, text)
    if planet:
        return infer_planetary_pages(note_path.stem, text, planet)

    doi_topics = load_doi_topics(root)
    topic_labels = doi_topics.get(doi, [])

    primary_haystack = ""
    if _is_deep_read_note(note_path, text):
        primary_text, supporting_text = extract_deep_read_index_evidence(note_path, text)
        primary_haystack = normalize_haystack(primary_text)
        haystack = normalize_haystack(f"{primary_text}\n{supporting_text}")
    else:
        haystack = normalize_haystack(f"{note_path.stem}\n{text}")

    pages: list[str] = []
    for page_name, keywords in KEYWORD_PAGE_RULES:
        evidence_haystack = primary_haystack if page_name in {"7 - 太阳与日球层", "2.18 - Day-to-Day"} and primary_haystack else haystack
        if any(_keyword_matches_haystack(evidence_haystack, keyword) for keyword in keywords):
            pages.append(page_name)
    if primary_haystack:
        for page_name, keywords in DEEP_READ_FALLBACK_PAGE_RULES:
            if any(_keyword_matches_haystack(haystack, keyword) for keyword in keywords):
                pages.append(page_name)
    if not pages:
        for label in topic_labels:
            mapped = TOPIC_FALLBACK_PAGES.get(label)
            if mapped:
                pages.append(mapped)

    pages = prune_parent_pages(dedupe(pages))
    return pages[:3]


def _is_deep_read_note(note_path: Path, text: str) -> bool:
    return note_path.parent.name == "deep_reads" or text.lstrip().startswith("# 论文深度阅读报告")


def extract_deep_read_index_evidence(note_path: Path, text: str) -> tuple[str, str]:
    stem = re.sub(r"\s+深度解读$", "", note_path.stem).strip()
    title_match = re.search(r"^- \*\*题目\*\*：\s*(.+)$", text, re.MULTILINE)
    title = title_match.group(1).strip() if title_match else ""
    overview_match = re.search(r"^### 一句话总述\s*\n(.+?)(?=^##\s|^###\s|\Z)", text, re.MULTILINE | re.DOTALL)
    overview = " ".join(overview_match.group(1).split()) if overview_match else ""
    return f"{stem}\n{title}".strip(), overview


def refresh_deep_read_index_sections(root: Path) -> int:
    changed = 0
    marker = "- Obsidian 索引挂接："
    for note_path in sorted(deep_reads_root(root).glob("*.md")):
        original = note_path.read_text(encoding="utf-8", errors="ignore")
        lines = original.splitlines()
        try:
            marker_index = lines.index(marker)
            divider_index = lines.index("----", marker_index + 1)
        except ValueError:
            continue
        page_names = infer_sub_index_pages(note_path, root)
        if page_names:
            body = [
                f"{index}. [[{sub_index_target(page_name)}|{page_name}]]"
                for index, page_name in enumerate(page_names, start=1)
            ]
        else:
            body = ["已写入 output_root，但当前尚未发现 article_index 索引链接。"]
        extra = [line for line in lines[marker_index+1:divider_index] if line.strip()
                 and not re.fullmatch(r"\d+\. \[\[article_index/sub_index/[^]]+\]\]", line)
                 and line not in ("已写入 output_root，但当前尚未发现 article_index 索引链接。", "当前笔记写入生产输出目录后，会在同步 article_index 后回填索引链接。")]
        updated_lines = lines[: marker_index + 1] + body + extra + [""] + lines[divider_index:]
        updated = "\n".join(updated_lines).rstrip() + "\n"
        if updated != original:
            publish(root, {note_path:(original.encode(),updated.encode())})
            changed += 1
    return changed


def _keyword_matches_haystack(haystack: str, keyword: str) -> bool:
    needle = str(keyword or "").strip().lower()
    if not needle:
        return False
    if needle == "kp":
        if re.search(r"\bnot\s+(?:a\s+|the\s+)?(?:geomagnetic\s+)?kp\s+index\b", haystack):
            return False
        if re.search(r"\b(?:kp\s+equation|generalized\s+potential\s+kp|kadomtsev[-\s]+petviashvili)\b|kp\s*方程", haystack) and not re.search(
            r"\b(?:kp\s*(?:index|指数|[<>=≥≤])|geomagnetic\s+kp|planetary\s+k(?:p)?\s+index)\b",
            haystack,
        ):
            return False
    if needle in {"业务化", "operational"} and re.search(r"(?:不宜|不能|不可|未|没有).{0,24}(?:业务化|operational)", haystack):
        return False
    if re.fullmatch(r"[a-z0-9][a-z0-9-]{0,4}", needle):
        return re.search(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", haystack) is not None
    return needle in haystack


def load_doi_topics(root: Path) -> dict[str, list[str]]:
    db_path = data_root(root) / "science_monitor.db"
    if not db_path.exists():
        return {}
    wal = db_path.with_name(db_path.name + "-wal")
    key = (db_path, db_path.stat().st_mtime_ns, wal.stat().st_mtime_ns if wal.exists() else None)
    cached_key, result = getattr(load_doi_topics, "_cache", (None, None))
    if cached_key == key:
        return result
    from contextlib import closing
    mapping = {}
    with closing(sqlite3.connect(db_path.resolve().as_uri()+"?mode=ro",uri=True)) as connection:
        fields = {col[1] for col in connection.execute("pragma table_info(papers)")}
        if not {"doi", "topic_labels"} <= fields:
            return {}
        order = "fetched_at, published_date, rowid" if {"fetched_at", "published_date"} <= fields else "rowid"
        for doi, labels in connection.execute(f"select doi, topic_labels from papers where doi != '' order by {order}"):
            mapping[normalize_doi(doi)] = str(labels or "").splitlines()
    load_doi_topics._cache = (key, mapping)
    return mapping


def extract_directory_hints(text: str) -> list[str]:
    pages: list[str] = []
    for line in text.splitlines():
        if "目录归档建议" not in line:
            continue
        for match in WIKILINK_RE.finditer(line):
            target = match.group(2).strip()
            target, _ = split_anchor(target)
            pages.append(link_stem(target))
    return dedupe(pages)


def extract_doi(text: str) -> str:
    return extract_summary_doi(text)


def ensure_sub_index_page(page_name: str, root: Path) -> tuple[Path, bool]:
    page_path = article_sub_index_root(root) / f"{page_name}.md"
    if page_path.exists():
        return page_path, False
    page_path.parent.mkdir(parents=True, exist_ok=True)
    publish(root, {page_path:(None,b"")})
    return page_path, True


def rebuild_auto_links(project: Path):
    """Plan the whole set of new backlinks before replacing any page."""
    pages = {p: [] for p in article_sub_index_root(project).glob("*.md")}
    indexed = created = 0
    for note in iter_auto_note_paths(project):
        names = infer_sub_index_pages(note, project)
        indexed += int(bool(names))
        for name in names:
            path = article_sub_index_root(project) / f"{name}.md"
            if path not in pages:
                pages[path] = []
                created += 1
            pages[path].append(f"[[{obsidian_note_target(note, project)}|{prettify_display_label(note.stem)}]]")
    changes = {}
    for path, links in pages.items():
        old = snapshot(path)
        body = (old or b"").decode()
        lines = body.splitlines()
        keep = [line for line in lines if not (NUMBERED_LINK_RE.match(line.strip())
                and re.search(r"\[\[auto/(?:article_summaries|deep_reads)/", line))]
        if len(keep) != len(lines):
            body = renumber_link_blocks(keep)
        for link in dict.fromkeys(links):
            if link not in body:
                body = insert_numbered_link(body, link)
        if old != body.encode():
            changes[path] = (old, body.encode())
    publish(project, changes)
    return indexed, created


def remove_planet_links_from_earth_sections(root: Path) -> None:
    for page_path in sorted(article_sub_index_root(root).glob("*.md")):
        page_name = page_path.stem
        if not is_earth_specific_page(page_name):
            continue
        remove_matching_note_links(
            page_path,
            lambda _target_path, note_path, note_text: bool(note_path and detect_other_planet(note_path.stem, note_text)),
            library_root=output_root(root),
            numbered_only=True,
        )


def remove_misplaced_note_links_from_planet_pages(root: Path) -> None:
    for page_name in sorted(PLANETARY_PAGE_NAMES):
        page_path = article_sub_index_root(root) / f"{page_name}.md"
        if not page_path.exists():
            continue
        remove_matching_note_links(
            page_path,
            lambda _target_path, note_path, _note_text: bool(note_path and page_name not in infer_sub_index_pages(note_path, root)),
            library_root=output_root(root),
            numbered_only=True,
        )


def remove_matching_note_links(page_path: Path, predicate, library_root: Path, numbered_only: bool = False) -> None:
    original = page_path.read_text(encoding="utf-8", errors="ignore").replace("\x00", "")
    lines = original.splitlines()
    kept_lines: list[str] = []
    changed = False
    for line in lines:
        if numbered_only and not NUMBERED_LINK_RE.match(line.strip()):
            kept_lines.append(line)
            continue
        match = WIKILINK_RE.search(line)
        if not match:
            kept_lines.append(line)
            continue
        target = match.group(2).strip()
        target, _ = split_anchor(target)
        note_path = resolve_note_target_path(target, library_root=library_root)
        note_text = ""
        if note_path and note_path.exists():
            note_text = note_path.read_text(encoding="utf-8", errors="ignore")
        if predicate(target, note_path, note_text):
            changed = True
            continue
        kept_lines.append(line)
    if not changed:
        return
    page_path.write_text(renumber_link_blocks(kept_lines), encoding="utf-8")


def upsert_note_link(page_path: Path, note_path: Path, root: Path) -> bool:
    target = obsidian_note_target(note_path, root)
    label = prettify_display_label(note_path.stem)
    link = f"[[{target}|{label}]]"
    original = page_path.read_text(encoding="utf-8", errors="ignore").replace("\x00", "") if page_path.exists() else ""
    if link in original or f"[[{label}]]" in original or f"|{label}]]" in original:
        return False
    updated = insert_numbered_link(original, link)
    if updated != original:
        page_path.write_text(updated, encoding="utf-8")
        return True
    return False


def insert_numbered_link(markdown: str, link: str) -> str:
    stripped = markdown.rstrip()
    if not stripped:
        return f"1. {link}\n"

    lines = stripped.splitlines()
    numbered_indices = [index for index, line in enumerate(lines) if NUMBERED_LINK_RE.match(line.strip())]
    if not numbered_indices:
        separator = "\n\n" if stripped else ""
        return stripped + separator + f"1. {link}\n"

    if is_simple_numbered_page(lines):
        entries = [NUMBERED_LINK_RE.match(line.strip()).group(2) for line in lines if NUMBERED_LINK_RE.match(line.strip())]
        entries.append(link)
        entries = sorted(entries, key=lambda item: (extract_year_from_link(item), item))
        return "\n".join(f"{index}. {item}" for index, item in enumerate(entries, start=1)) + "\n"

    next_number = max(int(NUMBERED_LINK_RE.match(lines[index].strip()).group(1)) for index in numbered_indices) + 1
    insert_at = numbered_indices[-1] + 1
    lines.insert(insert_at, f"{next_number}. {link}")
    return "\n".join(lines) + "\n"


def is_simple_numbered_page(lines: list[str]) -> bool:
    meaningful = [line.strip() for line in lines if line.strip()]
    return bool(meaningful) and all(NUMBERED_LINK_RE.match(line) for line in meaningful)


def renumber_link_blocks(lines: list[str]) -> str:
    rewritten: list[str] = []
    block: list[str] = []
    for line in lines:
        match = NUMBERED_LINK_RE.match(line.strip())
        if match:
            block.append(match.group(2))
            continue
        if ORPHAN_NUMBER_RE.match(line.strip()):
            continue
        if block:
            rewritten.extend(f"{index}. {item}" for index, item in enumerate(block, start=1))
            block = []
        rewritten.append(line)
    if block:
        rewritten.extend(f"{index}. {item}" for index, item in enumerate(block, start=1))
    return "\n".join(rewritten).rstrip() + "\n"
