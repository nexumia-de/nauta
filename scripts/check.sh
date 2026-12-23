#!/usr/bin/env bash
# The test and lint steps of this app's CI, in one command: run it before
# every push. The test job of .github/workflows/tests.yml calls it, so
# both run the same.
#
# Usage: scripts/check.sh [PYTEST-ARGUMENT...]
#
# Installs missing apt packages and fetches phosh-toolkit at the commit
# the Flatpak manifest pins into .phosh-toolkit/ (ignored by Git), so the
# tests run against the code the app ships, not the toolkit's main.
# Copied from phosh-toolkit's examples/check.sh; what differs per app is
# "packages" and the lines from "Checks" on.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

packages=(
  python3-pytest python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
  gir1.2-soup-3.0 gir1.2-secret-1 glib-networking
  gir1.2-gstreamer-1.0 gstreamer1.0-plugins-base gstreamer1.0-plugins-good
  openssl xvfb xauth xdotool dbus appstream desktop-file-utils
)

toolkit=.phosh-toolkit
manifest=$(echo de.nexumia.*.yml)
pin() { sed -n "/- name: phosh-toolkit/,/commit:/s/^ *$1: *//p" "$manifest"; }
url=$(pin url)
commit=$(pin commit)
if [[ ! $commit =~ ^[0-9a-f]{40}$ ]]; then
  echo "check: no phosh-toolkit commit in $manifest" >&2
  exit 1
fi
# A Git hook in a linked worktree inherits GIT_DIR, which wins over "git -C".
# shellcheck disable=SC2046  # a list of names
unset $(git rev-parse --local-env-vars)
# One run at a time prepares the checkout, under a lock on its folder.
mkdir -p "$toolkit"
exec 9<"$toolkit"
flock 9
# A repository of its own first: without a complete one, "git -C" would
# act on the app's.
git rev-parse --resolve-git-dir "$toolkit/.git" >/dev/null 2>&1 ||
  git init -q "$toolkit"
git -C "$toolkit" cat-file -e "$commit^{commit}" 2>/dev/null ||
  git -C "$toolkit" fetch -q --depth 1 "$url" "$commit"
# Only when needed: another run may be testing with these files.
if [[ $(git -C "$toolkit" rev-parse -q --verify HEAD) != "$commit" ||
      -n $(git -C "$toolkit" status --porcelain) ]]; then
  git -C "$toolkit" checkout -q --force --detach "$commit"
fi
exec 9<&-

"$toolkit/scripts/apt-install.sh" "${packages[@]}"
# PyGObject and pytest come from apt and belong to the distribution's
# Python; the cloud hosts point python3 at another one.
python=/usr/bin/$(sed -n 's/^default-version = //p' /usr/share/python3/debian_defaults)

# Checks
"$toolkit/scripts/precheck.sh"
PYTHONPATH=$toolkit/lib PHOSH_TOOLKIT_TEST_KEYRING=memory \
  "$toolkit/scripts/test-session.sh" "$python" -m pytest -v "$@"
echo "check: passed."
