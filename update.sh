#!/usr/bin/env bash
# Review incoming changes, then update and rebuild. Run on the server.
set -euo pipefail

# In a function, so bash has read the whole script before git replaces this file.
main() {
    cd "$(dirname "$(readlink -f "$0")")"

    git fetch
    local current incoming answer
    current=$(git rev-parse HEAD)
    incoming=$(git rev-parse '@{upstream}')

    if [[ -z $(git rev-list "$current..$incoming") ]]; then
        echo "Already up to date. To rebuild anyway: docker compose up -d --build"
        return
    fi

    echo "=== Incoming commits ==="
    git --no-pager log --oneline "$current..$incoming"
    echo
    echo "=== Incoming changes ==="
    git --no-pager diff --stat "$current...$incoming"
    echo
    git --no-pager diff "$current...$incoming"
    echo

    read -r -p "Apply these changes and rebuild? [y/N] " answer
    if [[ $answer != [yY] ]]; then
        echo "Nothing changed."
        return
    fi

    # What `git pull` does after fetching, but pinned to the commit shown above:
    # a push made while you were reading is not included.
    git merge --ff-only "$incoming"
    docker compose up -d --build
    docker compose ps
}

main "$@"
exit
