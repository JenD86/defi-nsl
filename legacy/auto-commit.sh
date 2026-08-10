#!/bin/bash
# Daily auto-commit script for three-stage-exploit-runner

cd /home/jen/Desktop/three-stage-exploit-runner--20260320

# Check if there are any changes
if [[ -n $(git status --porcelain) ]]; then
    # Add all changes
    git add .
    
    # Create commit with timestamp and brief summary
    TIMESTAMP=$(date '+%Y-%m-%d %H:%M:%S')
    CHANGES=$(git diff --cached --name-only | wc -l)
    
    git commit -m "Auto-commit: $TIMESTAMP - $CHANGES files changed

$(git diff --cached --name-only | head -10)
$([ $(git diff --cached --name-only | wc -l) -gt 10 ] && echo "... and more")"
    
    echo "[$TIMESTAMP] Auto-committed $CHANGES changed files"
else
    echo "[$TIMESTAMP] No changes to commit"
fi
