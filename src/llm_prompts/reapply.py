"""The instruction that goes with a `reapply them with:` line."""

REAPPLY_INSTRUCTION = (
    "For a `reapply them with:` line, run its command. Where a conflict stops it,"
    " resolve it, run `git rebase --continue` (`--skip` for a commit upstream already"
    " holds) or `git stash drop <stash>`, then the rest of the command. Where"
    " `git stash apply --index` reports conflicts in the index, rerun it without"
    " `--index`. Where it reports that a file already exists, move that file aside,"
    " rerun it, then merge the moved file back in. Then rerun `llm-prompts update`."
    " Ask the user only where a resolution needs their judgment."
)
