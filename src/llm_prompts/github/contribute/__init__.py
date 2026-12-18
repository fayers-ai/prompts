"""Keep each worktree branch in sync with local main and its own PR.

A recorded worktree is any number of commits on its own branch. ``sync``
squashes them into one commit in local ``main``, pulls remote changes into the
worktree, rebases the branch onto the base, checks it with the repo's ``just``,
pushes it and opens its PR once the entry is marked ready, and removes the
worktree after its PR merges.
"""

from __future__ import annotations

from ..state.pull_requests import PrState as PrState
from .body import (
    BodyReport as BodyReport,
    PrBodyCheckError as PrBodyCheckError,
    _base_reader as _base_reader,
    _fill_section as _fill_section,
    _missing_on_base as _missing_on_base,
    _sections as _sections,
    _wanted_title as _wanted_title,
    _what_lines as _what_lines,
    _with_depends as _with_depends,
    check_body as check_body,
    check_pr_body as check_pr_body,
    contribute_branch as contribute_branch,
    empty_sections_message as empty_sections_message,
    open_pr as open_pr,
    pr_body as pr_body,
    pr_template as pr_template,
    pr_title as pr_title,
    push_remote as push_remote,
    refreshed_pr as refreshed_pr,
    rewrite_what as rewrite_what,
)
from .commands import (
    _API_PR_QUALIFIERS as _API_PR_QUALIFIERS,
    _ELLIPSIS as _ELLIPSIS,
    _LLM_PROMPTS_REFS as _LLM_PROMPTS_REFS,
    _ask as _ask,
    _branch_exists as _branch_exists,
    _commit_identity as _commit_identity,
    _commit_shas as _commit_shas,
    _contains as _contains,
    _default_branch as _default_branch,
    _floors as _floors,
    _gh_installed as _gh_installed,
    _gh_json as _gh_json,
    _gh_repo_name as _gh_repo_name,
    _git as _git,
    _git_cached as _git_cached,
    _git_contains as _git_contains,
    _git_network as _git_network,
    _heads as _heads,
    _logged_identity as _logged_identity,
    _pr_list as _pr_list,
    _pr_view as _pr_view,
    _prime_reflogs as _prime_reflogs,
    _reflog as _reflog,
    _reflogs as _reflogs,
    _refs as _refs,
    _refs_moved as _refs_moved,
    _rejoin_headline as _rejoin_headline,
    _run_with_retries as _run_with_retries,
    _snapshot as _snapshot,
    _track as _track,
    _tracked as _tracked,
    first_stderr_line as first_stderr_line,
)
from .copies import (
    _copies_of as _copies_of,
    _earlier_patches as _earlier_patches,
    _held_copies as _held_copies,
    _main_changes as _main_changes,
)
from .entries import (
    _cached_refs as _cached_refs,
    _remove_worktree as _remove_worktree,
    _with_ref as _with_ref,
)
from .label.labelled import (
    mark_ready_labelled as mark_ready_labelled,
    pr_review_tier as pr_review_tier,
)
from .landed import (
    _held_once as _held_once,
    _known_landed_tips as _known_landed_tips,
    _landed as _landed,
    _landed_tips_path as _landed_tips_path,
    _pr_commits as _pr_commits,
    _pr_commits_or_none as _pr_commits_or_none,
    _save_landed_tips as _save_landed_tips,
    _squashes as _squashes,
    base_ref as base_ref,
    fetch_base as fetch_base,
    open_prs as open_prs,
    stale_main_warning as stale_main_warning,
    unrecorded_warning as unrecorded_warning,
)
from .listing import (
    YappyLimits as YappyLimits,
    _count_numstat as _count_numstat,
    _diff_lines as _diff_lines,
    _list_line as _list_line,
    _overlap_block as _overlap_block,
    list_targets as list_targets,
    yappy_limits as yappy_limits,
)
from .models import (
    _BLANK_LINES as _BLANK_LINES,
    _CHECK_TAIL_LINES as _CHECK_TAIL_LINES,
    _DEPENDENCIES_HEADING as _DEPENDENCIES_HEADING,
    _DEPENDS_PREFIX as _DEPENDS_PREFIX,
    _DEV_ENV_VARS as _DEV_ENV_VARS,
    _HEADING as _HEADING,
    _HTML_COMMENT as _HTML_COMMENT,
    _JUSTFILES as _JUSTFILES,
    _LEFTOVER_COMMENT as _LEFTOVER_COMMENT,
    _PR_CHECKER_PATH as _PR_CHECKER_PATH,
    _PR_LIMITS_PATH as _PR_LIMITS_PATH,
    _PR_SPEC as _PR_SPEC,
    _PR_TEMPLATE_PATH as _PR_TEMPLATE_PATH,
    _PR_URL_NUMBER as _PR_URL_NUMBER,
    _SECTION_HEADING as _SECTION_HEADING,
    _SLUG_MAX_LEN as _SLUG_MAX_LEN,
    _WHAT_HEADING as _WHAT_HEADING,
    BACKUP_DAYS as BACKUP_DAYS,
    HELD_COMMITS as HELD_COMMITS,
    LANDED_RULES as LANDED_RULES,
    LANDED_RULES_VERSION as LANDED_RULES_VERSION,
    PR_BODY_FILES as PR_BODY_FILES,
    UNRECORDED_DAYS as UNRECORDED_DAYS,
    UNRECORDED_NAMES as UNRECORDED_NAMES,
    WHAT_MARK as WHAT_MARK,
    Commit as Commit,
    Node as Node,
    OpenPr as OpenPr,
    Pr as Pr,
    Target as Target,
)
from .prs import (
    _PR_STATE_FIELDS as _PR_STATE_FIELDS,
    _check_commands as _check_commands,
    _commit_of as _commit_of,
    _open_pr as _open_pr,
    _open_pr_number as _open_pr_number,
    _pr_number_of as _pr_number_of,
    _review_block as _review_block,
    _review_limit_block as _review_limit_block,
    check_tip as check_tip,
    pr_states as pr_states,
)
from .prune.unrecorded import (
    prune_unrecorded_targets as prune_unrecorded_targets,
)
from .record import (
    Checkout as Checkout,
    SyncOptions as SyncOptions,
    _dependencies_first as _dependencies_first,
    _dependency_graph as _dependency_graph,
    _entry_edit as _entry_edit,
    _find as _find,
    _has_cycle as _has_cycle,
    _is_draft as _is_draft,
    _link_branches as _link_branches,
    _record_branch as _record_branch,
    _repo_key as _repo_key,
    _same_link as _same_link,
    _spec_target as _spec_target,
    _unlink_branches as _unlink_branches,
    _without_link as _without_link,
    checkouts as checkouts,
    edit_record as edit_record,
)
from .repo_sync import (
    _RepoSync as _RepoSync,
)
from .skip import (
    _held_branch as _held_branch,
    _on_main_only as _on_main_only,
    _skip_reason as _skip_reason,
)
from .sync import (
    _sync_locked as _sync_locked,
    copy_recorded as copy_recorded,
    rescan_record as rescan_record,
    sync_targets as sync_targets,
)
from .sync_base import (
    _SyncBase as _SyncBase,
)
from .sync_cleanup import (
    _SyncCleanup as _SyncCleanup,
)
from .sync_copy import (
    _SyncCopy as _SyncCopy,
)
from .sync_publish import (
    _SyncPublish as _SyncPublish,
)
from .tips import (
    AmbiguousCopy as AmbiguousCopy,
    Tip as Tip,
    _copied_squash as _copied_squash,
    _current_ref as _current_ref,
    _diff_of as _diff_of,
    _diffs as _diffs,
    _earlier_diffs as _earlier_diffs,
    _held_by_earlier_versions as _held_by_earlier_versions,
    _is_commit as _is_commit,
    _is_copy as _is_copy,
    _later_copies as _later_copies,
    _main_rows as _main_rows,
    _patch_id as _patch_id,
    _paths as _paths,
    _prime_diffs as _prime_diffs,
    _rewritten_copies as _rewritten_copies,
    _squash_at as _squash_at,
    _squash_landed as _squash_landed,
    _squash_of as _squash_of,
    _squash_patch_id as _squash_patch_id,
    _tip as _tip,
    _tips as _tips,
    _versions as _versions,
)
from .update import (
    REVIEW_LABEL_PREFIX as REVIEW_LABEL_PREFIX,
    _print_warning as _print_warning,
    behind_prs as behind_prs,
    edit_pr as edit_pr,
    run_ready as run_ready,
    run_update as run_update,
    update_pr_branch as update_pr_branch,
    update_targets as update_targets,
)
