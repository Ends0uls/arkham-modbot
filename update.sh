#!/usr/bin/env bash
# show what's coming in, ask, then pull and rebuild
set -euo pipefail

# wrapped in main() because git might replace this file while it's running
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

    # merge instead of pull so we get exactly what was just reviewed
    git merge --ff-only "$incoming"
    docker compose up -d --build
    docker compose ps
}

main "$@"
exit
