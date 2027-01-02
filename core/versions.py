"""Unified version normalization, comparison, update detection, and DLsite date checks.

Single source of truth shared by `core/library.py`, `core/upgrade.py`, and catalog
update checks. Supports:
  - letter patch ordering (`0.6` < `0.6a` < `0.6b` < `0.7`)
  - chapter / part pairs (`Ch. 5 P3` < `Ch. 6 P1`)
  - prerelease stage ordering (`alpha`/`wip` < `beta`/`preview` < `rc`/`pre` < `final`/empty)
  - embedded version matching (`1.0` vs `Ch. 8 v1.0 Super Gamer`)
  - seasonal / special non-numeric filtering (`v1.2` vs `Christmas Special`)
"""
from __future__ import annotations

import re

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DLSITE_IGNORE_PREFIX = "dlsite-date:"

_VER_PREFIX_RE = re.compile(r"^(?:v|ver\.?|version|build|ep\.?|episode)\s*", re.IGNORECASE)
_CH_NUM_RE = re.compile(r"\b(?:chapter|ch\.?)[\s._-]*(\d+)\b", re.IGNORECASE)
_CH_VER_PREFIX_RE = re.compile(r"^(?:chapter|ch\.?)[\s._-]*(?=\d+\.\d+)", re.IGNORECASE)
_EMBEDDED_VER_RE = re.compile(r"(?:^|[\s._\-])v\s*(\d+(?:\.\d+)*)(?=$|[\s._\-])", re.IGNORECASE)
_EMBEDDED_CH_PART_RE = re.compile(
    r"\b(?:ch(?:apter)?|ep(?:isode)?)[\s._\-]*(\d+)(?:[\s._\-]*(?:p|pt|part)[\s._\-]*(\d+))?\b",
    re.IGNORECASE,
)
_LETTER_SUFFIX_RE = re.compile(r"^(\d+(?:\.\d+)*)([a-z])?(?:\b|$)", re.IGNORECASE)
_STAGE_RANK = {
    "alpha": 1,
    "a": 1,
    "wip": 1,
    "preview": 2,
    "beta": 2,
    "b": 2,
    "rc": 3,
    "pre": 3,
    "release": 4,
    "final": 4,
    "gold": 4,
    "full": 4,
    "public": 4,
    "completed": 4,
    "complete": 4,
    "": 4,
}
_NON_UPDATE_STAGE_RE = re.compile(
    r"^(?:alpha|beta|public|patreon|final|full|completed?|release|super\s+gamer|"
    r"uncensored|extended|remake|edition|demo)(?:\s+(?:alpha|beta|public|patreon|"
    r"final|full|completed?|release|super\s+gamer|uncensored|extended|remake|edition|demo))*$",
    re.IGNORECASE,
)
_SEASONAL_SPECIAL_RE = re.compile(
    r"\b(?:christmas|xmas|halloween|valentine'?s?|easter|april\s*fool'?s?|special|"
    r"bonus|teaser|trailer|demo|ost|soundtrack|side\s+story|extra|prologue)\b",
    re.IGNORECASE,
)


def normalize_version(version) -> str:
    raw = str(version or "").strip()
    if not raw:
        return ""
    cleaned = _CH_VER_PREFIX_RE.sub("", raw).strip()
    cleaned = _VER_PREFIX_RE.sub("", cleaned).strip()
    cleaned = _CH_NUM_RE.sub(r"ch.\1", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.lower()


def parse_version_tuple(version):
    norm = normalize_version(version)
    m = re.match(r"^(\d+(?:\.\d+)*)", norm)
    if not m:
        return None
    parts = [int(p) for p in m.group(1).split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    tail = norm[m.end():].strip(" -_.")
    return tuple(parts), tail


def parse_rich_version(ver: str) -> tuple[tuple[int, ...], int, int, str] | None:
    """Parse version text into `(numeric_tuple, letter_patch, stage_rank, tail)`."""
    raw = str(ver or "").strip()
    if not raw:
        return None
    norm = normalize_version(raw)
    if not norm:
        return None

    m = _LETTER_SUFFIX_RE.match(norm)
    nums: tuple[int, ...]
    letter = 0
    rest = ""
    if m:
        parts = [int(p) for p in m.group(1).split(".")]
        while len(parts) > 1 and parts[-1] == 0:
            parts.pop()
        nums = tuple(parts)
        letter = (ord(m.group(2).lower()) - ord("a") + 1) if m.group(2) else 0
        rest = norm[m.end():].strip(" -_.,()")
    else:
        mc = _EMBEDDED_CH_PART_RE.search(raw)
        if not mc:
            return None
        parts = [int(mc.group(1))]
        if mc.group(2):
            parts.append(int(mc.group(2)))
        nums = tuple(parts)
        rest = raw[mc.end():].strip(" -_.,()").lower()

    stage_tok = ""
    if rest:
        first_tok = re.split(r"[\s._\-]+", rest, maxsplit=1)[0].lower()
        if first_tok in _STAGE_RANK:
            stage_tok = first_tok
            rest = rest[len(first_tok):].strip(" -_.,()")
    stage = _STAGE_RANK.get(stage_tok, 4)

    return nums, letter, stage, rest


def compare_versions(ver_a: str, ver_b: str) -> int | None:
    """Compare two version strings: 1 if `ver_b > ver_a`, -1 if `<`, 0 if `==`, None if incomparable."""
    pa = parse_rich_version(ver_a)
    pb = parse_rich_version(ver_b)
    if pa is None or pb is None:
        return None

    na, la, sa, ta = pa
    nb, lb, sb, tb = pb

    maxlen = max(len(na), len(nb))
    na_pad = na + (0,) * (maxlen - len(na))
    nb_pad = nb + (0,) * (maxlen - len(nb))
    if nb_pad > na_pad:
        return 1
    if nb_pad < na_pad:
        return -1

    if lb > la:
        return 1
    if lb < la:
        return -1

    if sb > sa:
        return 1
    if sb < sa:
        return -1

    ma = re.match(r"^(\d+(?:\.\d+)*)", ta)
    mb = re.match(r"^(\d+(?:\.\d+)*)", tb)
    if ma and mb:
        ta_nums = tuple(int(x) for x in ma.group(1).split("."))
        tb_nums = tuple(int(x) for x in mb.group(1).split("."))
        ml = max(len(ta_nums), len(tb_nums))
        ta_p = ta_nums + (0,) * (ml - len(ta_nums))
        tb_p = tb_nums + (0,) * (ml - len(tb_nums))
        if tb_p > ta_p:
            return 1
        if tb_p < ta_p:
            return -1

    return 0


def versions_differ(installed, latest, ignored="") -> bool:
    """True when *latest* is non-empty, not ignored, and newer/different from *installed*."""
    lat_raw = str(latest or "").strip()
    lat = normalize_version(lat_raw)
    if not lat:
        return False
    ign_raw = str(ignored or "").strip()
    if ign_raw and (ign_raw.lower() == lat_raw.lower() or normalize_version(ign_raw) == lat):
        return False
    ins_raw = str(installed or "").strip()
    ins = normalize_version(ins_raw)
    if not ins:
        return False
    if ins == lat:
        return False

    pt_i = parse_version_tuple(ins)
    pt_l = parse_version_tuple(lat)

    # Pure numeric installed (e.g. "1.0") vs chapter+embedded version (e.g. "Ch. 8 v1.0 Super Gamer")
    if pt_i and not pt_l:
        me = _EMBEDDED_VER_RE.search(lat_raw)
        if me:
            pt_l = parse_version_tuple(me.group(1))
            if pt_l and pt_l[0] == pt_i[0] and not pt_i[1]:
                return False

    # Use rich ordering when both parse cleanly (fixes e.g. 0.6b -> 0.6a downgrades),
    # while keeping game-release semantics:
    #   - "V0.5" vs "v0.5 Alpha" (no tail on installed, cosmetic stage on latest) -> False
    #   - "21.0.0" vs "v21.0.0 wip.8648" (trailing numeric build on latest) -> True
    #   - "1.0 beta" vs "1.0 rc" -> True; "1.0 rc" vs "1.0" -> True
    ri = parse_rich_version(ins_raw)
    rl = parse_rich_version(lat_raw)
    if ri is not None and rl is not None:
        ni, li, si, ti = ri
        nl, ll, sl, tl = rl
        maxlen = max(len(ni), len(nl))
        ni_pad = ni + (0,) * (maxlen - len(ni))
        nl_pad = nl + (0,) * (maxlen - len(nl))
        if nl_pad > ni_pad:
            return True
        if nl_pad < ni_pad:
            return False
        if ll > li:
            return True
        if ll < li:
            return False
        # Trailing numeric build number (e.g. "wip.8648") on latest with equal core is an update.
        if not ti and tl and re.match(r"^\d", tl):
            return True
        if sl > si:
            return True
        if sl < si:
            # Installed has no stage/tail and latest only adds a non-numeric stage (e.g. "0.5" vs "0.5 Alpha").
            if not ti and not tl and _NON_UPDATE_STAGE_RE.fullmatch(parse_version_tuple(lat)[1] or ""):
                return False
            return False
        # Equal numeric, letter, and stage: compare trailing numeric sub-version or text.
        cmp_res = compare_versions(ins_raw, lat_raw)
        if cmp_res is not None and cmp_res != 0:
            return cmp_res > 0
        if ti == tl:
            return False
        if not ti and tl and _NON_UPDATE_STAGE_RE.fullmatch(tl):
            return False
        return True

    if pt_i and pt_l:
        if pt_l[0] > pt_i[0]:
            return True
        if pt_l[0] < pt_i[0]:
            return False
        if pt_l[1] == pt_i[1]:
            return False
        if not pt_i[1] and pt_l[1] and _NON_UPDATE_STAGE_RE.fullmatch(pt_l[1]):
            return False
        return True

    if re.search(r"\d", ins) and not re.search(r"\d", lat) and _SEASONAL_SPECIAL_RE.search(lat):
        return False

    return True


def dlsite_pending_update_date(cat) -> str:
    """Return latest unignored DLsite ISO update date (`YYYY-MM-DD`) newer than baseline, else ''."""
    if not isinstance(cat, dict):
        return ""
    ign_raw = str(cat.get("ignored_version") or "").strip().lower()
    base_cat_date = str(cat.get("updated_date") or "").strip()[:10]
    if not ISO_DATE_RE.fullmatch(base_cat_date):
        base_cat_date = ""
    best = ""
    for src in (cat.get("sources") or []):
        if not isinstance(src, dict) or str(src.get("provider") or "").lower() != "dlsite":
            continue
        extra = src.get("extra") if isinstance(src.get("extra"), dict) else {}
        cand = str(extra.get("latest_update_date") or "").strip()[:10]
        if not ISO_DATE_RE.fullmatch(cand):
            continue
        if ign_raw == f"{DLSITE_IGNORE_PREFIX}{cand.lower()}":
            continue
        if str(extra.get("ignored_update_date") or "").strip()[:10] == cand:
            continue
        seen = str(extra.get("last_seen_update_date") or "").strip()[:10]
        if not ISO_DATE_RE.fullmatch(seen):
            seen = base_cat_date
        elif base_cat_date and base_cat_date > seen:
            seen = base_cat_date
        if seen and cand > seen and cand > best:
            best = cand
    return best
