#!/usr/bin/env bash
# Turn blob-less partial clones under data/raw into full clones (or make a full clone if none exists),
# so `git log --numstat` and per-commit checkouts never fetch lazily. Run from the repository root.
#   bash experiments/full_clones.sh owner/name [owner/name ...]
set -u
for spec in "$@"; do
  name="${spec##*/}"; d="data/raw/$name"; url="https://github.com/$spec.git"
  if [ -d "$d/.git" ]; then
    git -C "$d" config --unset remote.origin.partialclonefilter
    git -C "$d" config --unset remote.origin.promisor
    git -C "$d" config --unset extensions.partialclone
    git -C "$d" fetch -q --refetch origin && echo "refetched $name" || echo "FAILED refetch $name"
  else
    git clone -q "$url" "$d" && echo "cloned $name" || echo "FAILED clone $name"
  fi
done
