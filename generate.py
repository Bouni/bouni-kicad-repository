import sys
import json
import hashlib
import re
import time
from datetime import datetime as dt

VERSION=sys.argv[1]
DOWNLOAD_SHA256=sys.argv[2]
DOWNLOAD_SIZE=sys.argv[3]
DOWNLOAD_URL=sys.argv[4]
INSTALL_SIZE=sys.argv[5]
# The KiCad range is optional. With neither end given, as from a caller that
# passes only the five values above, a new entry gets the old "6.0" with no
# maximum and a re-published entry keeps the range it already has. Otherwise
# an empty minimum means "6.0" and an empty maximum means none.
KICAD_VERSION=sys.argv[6] if len(sys.argv) > 6 else ""
KICAD_VERSION_MAX=sys.argv[7] if len(sys.argv) > 7 else ""
RANGE_GIVEN=bool(KICAD_VERSION or KICAD_VERSION_MAX)
KICAD_VERSION=KICAD_VERSION or "6.0"
# The status is optional as well. Without one, a re-published entry keeps the
# status it already has, and a new release, whose version has three parts such
# as 2026.12.11, is "stable". Any other new version must say its status: a
# nightly's 2026.1201 published as stable would sort above every release of
# its year and become the default for new installs. Nightly builds come in as
# "development": KiCad offers an update only when it is at least as stable as
# the installed version, so nobody on a stable or testing version is offered
# them, and someone who installs one is offered every newer nightly.
STATUS=sys.argv[8] if len(sys.argv) > 8 else ""
# Nightly builds come at most one a day. Keep the newest seven, so the version
# list in KiCad's Plugin and Content Manager stays short: every nightly that
# installs on a user's KiCad shows in it by default, above the releases, and the
# button that installs a chosen version sits below the whole list. KiCad keeps
# the entry of an
# installed version that the repository drops, so anyone on a pruned nightly is
# still offered newer ones. An older nightly stays as well while no newer one
# installs on every KiCad version it does: KiCad offers a nightly user the
# newest version their KiCad can install, of any status, so dropping the last
# nightly for some KiCad would offer its users a release and move them to the
# stable track.
DEVELOPMENT_KEEP = 7

# KiCad checks packages.json against its PCM schema, and one bad entry stops the
# whole repository from loading, so refuse anything the schema would reject.
if not re.fullmatch(r"[0-9]{1,4}(\.[0-9]{1,4}(\.[0-9]{1,6})?)?", VERSION):
    sys.exit(f"Invalid version {VERSION!r}, expected major[.minor[.patch]]")
if STATUS and STATUS not in ("stable", "testing", "development", "deprecated"):
    sys.exit(f"Invalid status {STATUS!r}")
for value in (KICAD_VERSION, KICAD_VERSION_MAX):
    if value and not re.fullmatch(r"[0-9]{1,2}(\.[0-9]{1,2}){0,2}", value):
        sys.exit(f"Invalid KiCad version {value!r}, expected major[.minor[.patch]]")

def version_tuple(value, missing):
    parts = [int(part) for part in value.split(".")]
    return tuple(parts + [missing] * (3 - len(parts)))

def kicad_range(version):
    """The entry's KiCad versions as tuples; a maximum of None means no limit."""
    maximum = version.get("kicad_version_max")
    return (version_tuple(version.get("kicad_version", "6.0"), 0),
            version_tuple(maximum, 999) if maximum else None)

def installs_wherever(newer, older):
    """Whether newer installs on every KiCad version older does."""
    (low, high), (old_low, old_high) = kicad_range(newer), kicad_range(older)
    return low <= old_low and (high is None or (old_high is not None and high >= old_high))

# KiCad fills a missing part with 0 in a minimum and 999 in a maximum. A range
# that no KiCad falls inside would hide the release from everyone.
if KICAD_VERSION_MAX and version_tuple(KICAD_VERSION, 0) > version_tuple(KICAD_VERSION_MAX, 999):
    sys.exit(f"Empty KiCad range: {KICAD_VERSION} is above {KICAD_VERSION_MAX}")

# What an update must not delete: the user's settings, and the folder with their
# corrections, part preferences and downloaded parts databases. KiCad deletes
# the plugin's folder before it unpacks a new version, except for files matching
# these regular expressions. It searches for them anywhere in paths like
# plugins/com_github_bouni_kicad-jlcpcb-tools/settings.json, which start with a
# slash in some KiCad versions, so do not anchor them at the start. For an
# update from a repository KiCad reads them only here, not from the
# metadata.json in the zip, so keep them the same as in
# PCM/metadata.template.json of kicad-jlcpcb-tools.
KEEP_ON_UPDATE = [
    r"plugins/[^/]+/settings\.json$",
    r"plugins/[^/]+/jlcpcb/",
]

with open("packages.json", "r+") as f:
    data = json.load(f)
    data["packages"][0]["keep_on_update"] = KEEP_ON_UPDATE
    versions = data["packages"][0]["versions"]
    # An entry is matched by its version alone. Publishing two archives for one
    # version, such as a SWIG build and an IPC build for KiCad 11, will need a
    # richer key, for example the version together with its KiCad range.
    index = None
    for i, version in enumerate(versions):
        if version["version"] == VERSION:
            index = i
            break
    if index is not None and not RANGE_GIVEN:
        KICAD_VERSION = versions[index].get("kicad_version", KICAD_VERSION)
        KICAD_VERSION_MAX = versions[index].get("kicad_version_max", "")
    if not STATUS:
        if index is not None:
            STATUS = versions[index]["status"]
        elif VERSION.count(".") == 2:
            STATUS = "stable"
        else:
            sys.exit(f"Give a status for {VERSION}: only a three-part release version defaults to stable")
    info = {
          "version": VERSION,
          "status": STATUS,
          "kicad_version": KICAD_VERSION,
          "kicad_version_max": KICAD_VERSION_MAX,
          "download_sha256": DOWNLOAD_SHA256,
          "download_size": int(DOWNLOAD_SIZE),
          "download_url": DOWNLOAD_URL, 
          "install_size": int(INSTALL_SIZE)
    }
    if not KICAD_VERSION_MAX:
        del info["kicad_version_max"]
    if index is not None:
        versions[index] = info
    else:
        versions.append(info)
    development = [v for v in versions if v["status"] == "development"]
    development.sort(key=lambda v: version_tuple(v["version"], 0), reverse=True)
    for i in range(DEVELOPMENT_KEEP, len(development)):
        old = development[i]
        if not any(installs_wherever(newer, old) for newer in development[:i]):
            continue
        if old is info:
            sys.exit(f"{VERSION} would be dropped at once: it is older than the newest {DEVELOPMENT_KEEP} development versions, and a newer one installs on every KiCad version it does")
        versions.remove(old)
    f.seek(0)
    json.dump(data, f, indent=4)
    f.truncate()

with open("packages.json", "rb") as f:
    bytes = f.read()
    PACKAGES_SHA256 = hashlib.sha256(bytes).hexdigest();

with open("repository.json", "r+") as f:
    data = json.load(f)
    date = dt.utcnow()
    data["packages"]["sha256"] = PACKAGES_SHA256
    data["packages"]["update_time_utc"] = date.strftime("%Y-%m-%d %H:%M:%S") 
    data["packages"]["update_timestamp"] = int(time.mktime(date.timetuple()))
    f.seek(0)
    json.dump(data, f, indent=4)
    f.truncate()


