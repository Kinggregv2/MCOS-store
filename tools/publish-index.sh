#!/usr/bin/env bash
# Builds the app list and publishes it on the "index" branch when it changed.
# Needs GITHUB_TOKEN, GITHUB_REPOSITORY and RUNNER_TEMP (GitHub Actions sets them).
set -e
work="$RUNNER_TEMP/index-$$"
rm -rf "$work" && mkdir -p "$work"
python3 tools/build-index.py "$work/index.json"
if git fetch -q --depth=1 origin index 2>/dev/null &&
   git show FETCH_HEAD:index.json > "$work/old.json" 2>/dev/null &&
   cmp -s "$work/old.json" "$work/index.json"; then
  echo "No change."
  exit 0
fi
mkdir "$work/pub" && cd "$work/pub"
git init -q -b index
cp "$work/index.json" index.json
printf 'The MCOS Store app list, made by .github/workflows/index.yml on main. Don'"'"'t edit by hand.\n' > README.md
git add index.json README.md
git -c user.name="github-actions[bot]" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
  commit -q -m "App list"
git push -q -f "https://x-access-token:${GITHUB_TOKEN}@github.com/${GITHUB_REPOSITORY}.git" index
echo "Published."
