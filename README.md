# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/fayers-ai/prompts/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                                                     |    Stmts |     Miss |   Cover |   Missing |
|------------------------------------------------------------------------- | -------: | -------: | ------: | --------: |
| src/llm\_prompts/\_\_init\_\_.py                                         |        0 |        0 |    100% |           |
| src/llm\_prompts/benchmark/\_\_init\_\_.py                               |        1 |        0 |    100% |           |
| src/llm\_prompts/benchmark/agents/\_\_init\_\_.py                        |       18 |        2 |     89% |    25, 31 |
| src/llm\_prompts/benchmark/agents/adapter.py                             |       44 |        0 |    100% |           |
| src/llm\_prompts/benchmark/agents/claude.py                              |      198 |        3 |     98% |77, 179-180 |
| src/llm\_prompts/benchmark/agents/files.py                               |       53 |        1 |     98% |        32 |
| src/llm\_prompts/benchmark/agents/pi.py                                  |      275 |        2 |     99% |  328, 387 |
| src/llm\_prompts/benchmark/agents/pi\_stream.py                          |       15 |        0 |    100% |           |
| src/llm\_prompts/benchmark/cell/\_\_init\_\_.py                          |        0 |        0 |    100% |           |
| src/llm\_prompts/benchmark/cell/audit.py                                 |      102 |        2 |     98% |     80-81 |
| src/llm\_prompts/benchmark/cell/env.py                                   |       34 |        0 |    100% |           |
| src/llm\_prompts/benchmark/cell/home\_dirs.py                            |       81 |        6 |     93% |60-63, 95, 105 |
| src/llm\_prompts/benchmark/cell/memory.py                                |      124 |        3 |     98% |   152-154 |
| src/llm\_prompts/benchmark/cell/prepare.py                               |      119 |        4 |     97% |     82-85 |
| src/llm\_prompts/benchmark/cell/shared.py                                |       94 |        5 |     95% |64-65, 128-130 |
| src/llm\_prompts/benchmark/cell/variants.py                              |      276 |       14 |     95% |63-64, 182, 208-209, 239, 392-393, 437, 474-477, 479 |
| src/llm\_prompts/benchmark/cli/\_\_init\_\_.py                           |        0 |        0 |    100% |           |
| src/llm\_prompts/benchmark/cli/arguments.py                              |       27 |        0 |    100% |           |
| src/llm\_prompts/benchmark/command.py                                    |      250 |        1 |     99% |        90 |
| src/llm\_prompts/benchmark/fail\_fast.py                                 |       54 |        0 |    100% |           |
| src/llm\_prompts/benchmark/guard/\_\_init\_\_.py                         |        0 |        0 |    100% |           |
| src/llm\_prompts/benchmark/guard/claude.py                               |       26 |        1 |     96% |        66 |
| src/llm\_prompts/benchmark/guard/user.py                                 |       56 |        1 |     98% |       108 |
| src/llm\_prompts/benchmark/live\_view.py                                 |      114 |        1 |     99% |       176 |
| src/llm\_prompts/benchmark/paths.py                                      |       75 |        3 |     96% |32, 88, 113 |
| src/llm\_prompts/benchmark/report/\_\_init\_\_.py                        |        0 |        0 |    100% |           |
| src/llm\_prompts/benchmark/report/compare.py                             |      406 |        3 |     99% |147, 382, 803 |
| src/llm\_prompts/benchmark/report/fork\_cost.py                          |       71 |        1 |     99% |       123 |
| src/llm\_prompts/benchmark/report/render.py                              |      102 |        0 |    100% |           |
| src/llm\_prompts/benchmark/report/terminal.py                            |       49 |        1 |     98% |       145 |
| src/llm\_prompts/benchmark/reuse.py                                      |       69 |        0 |    100% |           |
| src/llm\_prompts/benchmark/runner/\_\_init\_\_.py                        |        0 |        0 |    100% |           |
| src/llm\_prompts/benchmark/runner/cache\_gate.py                         |       52 |        0 |    100% |           |
| src/llm\_prompts/benchmark/runner/events.py                              |       77 |        1 |     99% |        52 |
| src/llm\_prompts/benchmark/runner/process.py                             |      133 |        3 |     98% |120-121, 137 |
| src/llm\_prompts/benchmark/runner/sandbox.py                             |       62 |        2 |     97% |     48-49 |
| src/llm\_prompts/benchmark/saved.py                                      |       35 |        0 |    100% |           |
| src/llm\_prompts/benchmark/scenarios/\_\_init\_\_.py                     |        0 |        0 |    100% |           |
| src/llm\_prompts/benchmark/scenarios/checks/\_\_init\_\_.py              |      163 |        1 |     99% |       132 |
| src/llm\_prompts/benchmark/scenarios/checks/context.py                   |       44 |        1 |     98% |        92 |
| src/llm\_prompts/benchmark/scenarios/checks/judge.py                     |       93 |        0 |    100% |           |
| src/llm\_prompts/benchmark/scenarios/loader.py                           |      150 |        0 |    100% |           |
| src/llm\_prompts/benchmark/scheduler.py                                  |      348 |        6 |     98% |542, 549, 643, 645, 657, 683 |
| src/llm\_prompts/benchmark/transient.py                                  |       44 |        0 |    100% |           |
| src/llm\_prompts/benchmark/types.py                                      |      250 |        0 |    100% |           |
| src/llm\_prompts/claude\_models.py                                       |       23 |        0 |    100% |           |
| src/llm\_prompts/cli.py                                                  |      204 |       17 |     92% |172-176, 273, 291-293, 313-319, 327, 425-427, 431 |
| src/llm\_prompts/code\_hosts/\_\_init\_\_.py                             |        2 |        0 |    100% |           |
| src/llm\_prompts/code\_hosts/hosts.py                                    |       11 |        0 |    100% |           |
| src/llm\_prompts/code\_review/\_\_init\_\_.py                            |        0 |        0 |    100% |           |
| src/llm\_prompts/code\_review/systems.py                                 |       20 |        0 |    100% |           |
| src/llm\_prompts/codex\_hooks.py                                         |       14 |        0 |    100% |           |
| src/llm\_prompts/commands/\_\_init\_\_.py                                |        0 |        0 |    100% |           |
| src/llm\_prompts/commands/constants.py                                   |       18 |        0 |    100% |           |
| src/llm\_prompts/commands/helpers.py                                     |       34 |        5 |     85% |     49-58 |
| src/llm\_prompts/commands/install\_cmd.py                                |       57 |       11 |     81% |77-83, 95-97, 108-114 |
| src/llm\_prompts/commands/installed.py                                   |       44 |        2 |     95% |     69-70 |
| src/llm\_prompts/commands/local\_copy.py                                 |      141 |        5 |     96% |56, 128, 133, 136, 278 |
| src/llm\_prompts/commands/local\_pull.py                                 |      119 |        7 |     94% |113, 116, 155, 181, 187, 228, 236 |
| src/llm\_prompts/commands/parser.py                                      |      121 |        0 |    100% |           |
| src/llm\_prompts/commands/parser\_watch.py                               |       16 |        0 |    100% |           |
| src/llm\_prompts/commands/setup\_cmd.py                                  |       18 |        2 |     89% |    20, 32 |
| src/llm\_prompts/commands/sources.py                                     |      139 |       19 |     86% |66-67, 93-94, 101-114, 236, 238 |
| src/llm\_prompts/commands/targets.py                                     |       83 |        1 |     99% |       133 |
| src/llm\_prompts/commands/update\_cmd.py                                 |       99 |        0 |    100% |           |
| src/llm\_prompts/commands/update\_flow.py                                |      124 |        8 |     94% |196, 233-235, 248-251 |
| src/llm\_prompts/commands/update\_messages.py                            |      104 |        2 |     98% |   38, 160 |
| src/llm\_prompts/common/\_\_init\_\_.py                                  |        0 |        0 |    100% |           |
| src/llm\_prompts/common/cli/\_\_init\_\_.py                              |        0 |        0 |    100% |           |
| src/llm\_prompts/common/cli/parser.py                                    |       13 |        0 |    100% |           |
| src/llm\_prompts/common/colors.py                                        |        6 |        0 |    100% |           |
| src/llm\_prompts/common/console.py                                       |       18 |        1 |     94% |        48 |
| src/llm\_prompts/common/dist/\_\_init\_\_.py                             |        0 |        0 |    100% |           |
| src/llm\_prompts/common/dist/app\_props.py                               |       15 |        2 |     87% |     18-19 |
| src/llm\_prompts/common/dist/release.py                                  |        8 |        0 |    100% |           |
| src/llm\_prompts/common/exit\_reason.py                                  |       33 |        0 |    100% |           |
| src/llm\_prompts/common/jsonfile.py                                      |       27 |        0 |    100% |           |
| src/llm\_prompts/common/python\_argv.py                                  |        5 |        0 |    100% |           |
| src/llm\_prompts/common/session/\_\_init\_\_.py                          |        0 |        0 |    100% |           |
| src/llm\_prompts/common/session/claude\_stats.py                         |       17 |        0 |    100% |           |
| src/llm\_prompts/common/session/ids.py                                   |       54 |        4 |     93% |55, 62-63, 80 |
| src/llm\_prompts/common/session/speed.py                                 |       29 |        0 |    100% |           |
| src/llm\_prompts/common/session/tag.py                                   |       21 |        1 |     95% |        30 |
| src/llm\_prompts/common/session/watcher.py                               |        6 |        0 |    100% |           |
| src/llm\_prompts/common/telemetry.py                                     |      208 |        2 |     99% |   505-506 |
| src/llm\_prompts/common/update/\_\_init\_\_.py                           |        0 |        0 |    100% |           |
| src/llm\_prompts/common/update/components.py                             |       28 |        0 |    100% |           |
| src/llm\_prompts/config/\_\_init\_\_.py                                  |        0 |        0 |    100% |           |
| src/llm\_prompts/config/checks/\_\_init\_\_.py                           |        0 |        0 |    100% |           |
| src/llm\_prompts/config/checks/problems.py                               |       33 |        1 |     97% |        38 |
| src/llm\_prompts/config/claude/\_\_init\_\_.py                           |        0 |        0 |    100% |           |
| src/llm\_prompts/config/claude/env.py                                    |       32 |        0 |    100% |           |
| src/llm\_prompts/config/cmd/\_\_init\_\_.py                              |        0 |        0 |    100% |           |
| src/llm\_prompts/config/cmd/settings.py                                  |       58 |        1 |     98% |        70 |
| src/llm\_prompts/config/edit.py                                          |       65 |        3 |     95% | 50-51, 82 |
| src/llm\_prompts/config/editor/\_\_init\_\_.py                           |        0 |        0 |    100% |           |
| src/llm\_prompts/config/editor/projects.py                               |       68 |        8 |     88% |88, 92, 95-96, 112, 119, 122, 124 |
| src/llm\_prompts/config/editor/rows.py                                   |      109 |        9 |     92% |62, 74, 88, 122, 152, 157-158, 188, 192 |
| src/llm\_prompts/config/file.py                                          |       12 |        0 |    100% |           |
| src/llm\_prompts/config/migrate/\_\_init\_\_.py                          |        0 |        0 |    100% |           |
| src/llm\_prompts/config/migrate/afk\_ask\_limit.py                       |       59 |        3 |     95% |24, 104-105 |
| src/llm\_prompts/config/migrate\_own\_repos.py                           |       24 |        2 |     92% |     45-46 |
| src/llm\_prompts/config/projects.py                                      |       57 |        1 |     98% |        48 |
| src/llm\_prompts/config/settings.py                                      |      114 |        1 |     99% |       622 |
| src/llm\_prompts/config/settings\_app.py                                 |      539 |       32 |     94% |75, 105, 137-140, 150-151, 467-469, 548, 606, 610, 645, 680, 717, 724-725, 737, 746, 749, 763, 787-791, 795, 798, 821, 831-832 |
| src/llm\_prompts/config/tool\_settings.py                                |      242 |        4 |     98% |89, 160, 213, 319 |
| src/llm\_prompts/config/values/\_\_init\_\_.py                           |        0 |        0 |    100% |           |
| src/llm\_prompts/config/values/lists.py                                  |       50 |        0 |    100% |           |
| src/llm\_prompts/config/values/repos.py                                  |        9 |        0 |    100% |           |
| src/llm\_prompts/eta/\_\_init\_\_.py                                     |        0 |        0 |    100% |           |
| src/llm\_prompts/eta/actuals.py                                          |       18 |        0 |    100% |           |
| src/llm\_prompts/eta/report.py                                           |       32 |        1 |     97% |        20 |
| src/llm\_prompts/eta/table.py                                            |       73 |        2 |     97% |  115, 120 |
| src/llm\_prompts/frontends.py                                            |       18 |        0 |    100% |           |
| src/llm\_prompts/git/\_\_init\_\_.py                                     |        0 |        0 |    100% |           |
| src/llm\_prompts/git/conflict/\_\_init\_\_.py                            |        0 |        0 |    100% |           |
| src/llm\_prompts/git/conflict/base.py                                    |       11 |        0 |    100% |           |
| src/llm\_prompts/git/conflict/pending.py                                 |       16 |        1 |     94% |        36 |
| src/llm\_prompts/git/fetch/\_\_init\_\_.py                               |        0 |        0 |    100% |           |
| src/llm\_prompts/git/fetch/lock.py                                       |       53 |        2 |     96% |    34, 59 |
| src/llm\_prompts/git/fetch\_auth.py                                      |       26 |        0 |    100% |           |
| src/llm\_prompts/git/graceful.py                                         |       36 |        3 |     92% |     52-54 |
| src/llm\_prompts/git/main\_sync.py                                       |      557 |       15 |     97% |264, 322-323, 335, 379-380, 501-502, 587, 729-730, 907, 956-957, 1114 |
| src/llm\_prompts/git/network.py                                          |       72 |        0 |    100% |           |
| src/llm\_prompts/git/replay/\_\_init\_\_.py                              |        0 |        0 |    100% |           |
| src/llm\_prompts/git/replay/rebuild.py                                   |      185 |       12 |     94% |51, 65-66, 84, 101, 114, 118, 205, 304, 337, 376, 430 |
| src/llm\_prompts/git/replay/resolution.py                                |       45 |        1 |     98% |       107 |
| src/llm\_prompts/git/reset\_upstream.py                                  |       22 |        3 |     86% | 35, 43-44 |
| src/llm\_prompts/git/snapshot.py                                         |      166 |        7 |     96% |134, 178, 211, 224, 228, 242, 307 |
| src/llm\_prompts/git/squash\_subject.py                                  |        6 |        0 |    100% |           |
| src/llm\_prompts/git/sync/\_\_init\_\_.py                                |        0 |        0 |    100% |           |
| src/llm\_prompts/git/sync/object\_cache.py                               |       40 |        0 |    100% |           |
| src/llm\_prompts/git/sync/repo\_state.py                                 |       51 |        8 |     84% |34-35, 41-42, 49-50, 61, 95 |
| src/llm\_prompts/git/worktrees.py                                        |      128 |        7 |     95% |130, 159-160, 204, 229, 249-250 |
| src/llm\_prompts/github/\_\_init\_\_.py                                  |        0 |        0 |    100% |           |
| src/llm\_prompts/github/any\_repo.py                                     |      163 |       18 |     89% |115, 146-147, 150, 153, 168-169, 179-180, 189-191, 239-240, 347-348, 360-367 |
| src/llm\_prompts/github/api.py                                           |      164 |        6 |     96% |153-154, 339-340, 347-351 |
| src/llm\_prompts/github/body/\_\_init\_\_.py                             |        0 |        0 |    100% |           |
| src/llm\_prompts/github/body/check.py                                    |       19 |        0 |    100% |           |
| src/llm\_prompts/github/branch\_move.py                                  |       28 |        5 |     82% |17, 28, 35, 50, 54 |
| src/llm\_prompts/github/contribute/\_\_init\_\_.py                       |       22 |        0 |    100% |           |
| src/llm\_prompts/github/contribute/adr.py                                |        7 |        0 |    100% |           |
| src/llm\_prompts/github/contribute/body.py                               |      201 |        7 |     97% |198-199, 201, 222, 254-255, 270 |
| src/llm\_prompts/github/contribute/commands.py                           |      145 |        4 |     97% |65, 212-213, 286 |
| src/llm\_prompts/github/contribute/copies.py                             |       91 |        0 |    100% |           |
| src/llm\_prompts/github/contribute/entries.py                            |       29 |        8 |     72% |     22-44 |
| src/llm\_prompts/github/contribute/label/\_\_init\_\_.py                 |        0 |        0 |    100% |           |
| src/llm\_prompts/github/contribute/label/labelled.py                     |       33 |        5 |     85% |39-41, 55-63 |
| src/llm\_prompts/github/contribute/landed.py                             |      122 |        2 |     98% |   277-278 |
| src/llm\_prompts/github/contribute/listing.py                            |       81 |        1 |     99% |        50 |
| src/llm\_prompts/github/contribute/models.py                             |       70 |        0 |    100% |           |
| src/llm\_prompts/github/contribute/open\_queue.py                        |       36 |        3 |     92% |     61-63 |
| src/llm\_prompts/github/contribute/prs.py                                |      105 |        7 |     93% |118, 128, 138-139, 179, 193-194 |
| src/llm\_prompts/github/contribute/prune/\_\_init\_\_.py                 |        0 |        0 |    100% |           |
| src/llm\_prompts/github/contribute/prune/unrecorded.py                   |       67 |        3 |     96% |116, 120, 123 |
| src/llm\_prompts/github/contribute/ready/\_\_init\_\_.py                 |        0 |        0 |    100% |           |
| src/llm\_prompts/github/contribute/ready/failure.py                      |        9 |        0 |    100% |           |
| src/llm\_prompts/github/contribute/record.py                             |      153 |        7 |     95% |97, 100, 153, 164, 274-275, 338 |
| src/llm\_prompts/github/contribute/repo\_sync.py                         |        3 |        0 |    100% |           |
| src/llm\_prompts/github/contribute/skip.py                               |       45 |        3 |     93% | 18-19, 44 |
| src/llm\_prompts/github/contribute/sync.py                               |       92 |        0 |    100% |           |
| src/llm\_prompts/github/contribute/sync\_base.py                         |      150 |        6 |     96% |198, 214-215, 219-220, 238 |
| src/llm\_prompts/github/contribute/sync\_cleanup.py                      |      159 |        3 |     98% |45-46, 143 |
| src/llm\_prompts/github/contribute/sync\_copy.py                         |      155 |       10 |     94% |105-110, 114, 151-157 |
| src/llm\_prompts/github/contribute/sync\_publish.py                      |      185 |        6 |     97% |114, 155-156, 201-202, 269 |
| src/llm\_prompts/github/contribute/sync\_push.py                         |       65 |        2 |     97% |   43, 126 |
| src/llm\_prompts/github/contribute/tips.py                               |      130 |        7 |     95% |89, 152, 166-175, 208-209, 222 |
| src/llm\_prompts/github/contribute/update.py                             |      198 |        2 |     99% |   277-278 |
| src/llm\_prompts/github/pr.py                                            |      187 |        9 |     95% |93-109, 136, 390-391 |
| src/llm\_prompts/github/pr\_title.py                                     |       29 |        2 |     93% |     57-58 |
| src/llm\_prompts/github/read\_cache.py                                   |       26 |        2 |     92% |     51-52 |
| src/llm\_prompts/github/ready\_wait.py                                   |       79 |        2 |     97% |   145-146 |
| src/llm\_prompts/github/review/\_\_init\_\_.py                           |        0 |        0 |    100% |           |
| src/llm\_prompts/github/review/brief.py                                  |       17 |        0 |    100% |           |
| src/llm\_prompts/github/review/context.py                                |       24 |        2 |     92% |     28-29 |
| src/llm\_prompts/github/review/verdict.py                                |       10 |        0 |    100% |           |
| src/llm\_prompts/github/state/\_\_init\_\_.py                            |        0 |        0 |    100% |           |
| src/llm\_prompts/github/state/foreign.py                                 |       15 |        0 |    100% |           |
| src/llm\_prompts/github/state/pull\_requests.py                          |       28 |        1 |     96% |        43 |
| src/llm\_prompts/github/state/unrecorded.py                              |       11 |        1 |     91% |        23 |
| src/llm\_prompts/github/sync/\_\_init\_\_.py                             |        0 |        0 |    100% |           |
| src/llm\_prompts/github/sync/branch.py                                   |       25 |        5 |     80% |27-28, 45-47 |
| src/llm\_prompts/github/unready.py                                       |       31 |        0 |    100% |           |
| src/llm\_prompts/guards/\_\_init\_\_.py                                  |        0 |        0 |    100% |           |
| src/llm\_prompts/guards/artifact\_text.py                                |       91 |        0 |    100% |           |
| src/llm\_prompts/guards/build/redirect.py                                |       73 |       30 |     59% |44-54, 59, 71-73, 80-83, 116-129, 154-156, 164-174 |
| src/llm\_prompts/guards/build/tools.py                                   |       51 |       10 |     80% |36, 52, 72-74, 79, 83, 89, 124, 128 |
| src/llm\_prompts/guards/comments/\_\_init\_\_.py                         |        0 |        0 |    100% |           |
| src/llm\_prompts/guards/comments/prefix.py                               |      126 |        4 |     97% |77, 90, 149-150 |
| src/llm\_prompts/guards/commit/\_\_init\_\_.py                           |        0 |        0 |    100% |           |
| src/llm\_prompts/guards/commit/base.py                                   |       15 |        0 |    100% |           |
| src/llm\_prompts/guards/commit/decide.py                                 |       65 |        2 |     97% |   95, 114 |
| src/llm\_prompts/guards/commit/gate\_run.py                              |      119 |        1 |     99% |       224 |
| src/llm\_prompts/guards/commit/gates/\_\_init\_\_.py                     |        0 |        0 |    100% |           |
| src/llm\_prompts/guards/commit/gates/run.py                              |      110 |        2 |     98% |   161-162 |
| src/llm\_prompts/guards/commit/gates/uncounted.py                        |       24 |        0 |    100% |           |
| src/llm\_prompts/guards/commit/pushing.py                                |      108 |        1 |     99% |       149 |
| src/llm\_prompts/guards/commit/staging.py                                |      108 |       13 |     88% |94, 101, 125, 175, 195, 203, 207, 234, 238, 243, 248, 250, 255 |
| src/llm\_prompts/guards/commit/worktree.py                               |       38 |        0 |    100% |           |
| src/llm\_prompts/guards/commit\_guard.py                                 |      176 |        5 |     97% |227, 242, 335, 387, 392 |
| src/llm\_prompts/guards/delegation/\_\_init\_\_.py                       |        0 |        0 |    100% |           |
| src/llm\_prompts/guards/delegation/bash\_timeout.py                      |       17 |        0 |    100% |           |
| src/llm\_prompts/guards/delegation/delegate\_peer\_guard.py              |       27 |        2 |     93% |     31-32 |
| src/llm\_prompts/guards/delegation/delegation.py                         |       84 |       14 |     83% |138-144, 157, 161-162, 189, 212, 221, 230 |
| src/llm\_prompts/guards/delegation/fork\_watch.py                        |       57 |        3 |     95% | 47-48, 57 |
| src/llm\_prompts/guards/delegation/handback\_rescue.py                   |       22 |        0 |    100% |           |
| src/llm\_prompts/guards/dupes/\_\_init\_\_.py                            |        0 |        0 |    100% |           |
| src/llm\_prompts/guards/dupes/finder.py                                  |       80 |        2 |     98% |    50, 63 |
| src/llm\_prompts/guards/edits/\_\_init\_\_.py                            |        0 |        0 |    100% |           |
| src/llm\_prompts/guards/edits/file\_structure.py                         |       40 |        5 |     88% |61, 66, 70-72 |
| src/llm\_prompts/guards/edits/managed\_files.py                          |       53 |        7 |     87% |27-32, 47-48 |
| src/llm\_prompts/guards/full\_read.py                                    |      201 |        6 |     97% |140-141, 224-225, 291, 347 |
| src/llm\_prompts/guards/gate.py                                          |       62 |        2 |     97% |     50-51 |
| src/llm\_prompts/guards/git\_directory.py                                |       92 |        3 |     97% |89, 119, 184 |
| src/llm\_prompts/guards/managed\_scope.py                                |       42 |        0 |    100% |           |
| src/llm\_prompts/guards/nudges/\_\_init\_\_.py                           |        0 |        0 |    100% |           |
| src/llm\_prompts/guards/nudges/nudges.py                                 |      116 |       21 |     82% |83-85, 126-134, 159, 199-201, 204-205, 241, 246, 249, 251-256, 262 |
| src/llm\_prompts/guards/nudges/persistence.py                            |       39 |        2 |     95% |    86, 94 |
| src/llm\_prompts/guards/nudges/signals.py                                |       44 |       12 |     73% |124-130, 142-146 |
| src/llm\_prompts/guards/nudges/tracking.py                               |       48 |       31 |     35% |43-55, 73-82, 103-119 |
| src/llm\_prompts/guards/nudges/turns.py                                  |       32 |        0 |    100% |           |
| src/llm\_prompts/guards/options.py                                       |       37 |        3 |     92% |34, 37, 41 |
| src/llm\_prompts/guards/pr/\_\_init\_\_.py                               |        0 |        0 |    100% |           |
| src/llm\_prompts/guards/pr/contribute.py                                 |       92 |        0 |    100% |           |
| src/llm\_prompts/guards/pr/create.py                                     |       10 |        0 |    100% |           |
| src/llm\_prompts/guards/pr/draft.py                                      |       29 |        1 |     97% |        37 |
| src/llm\_prompts/guards/pr/undraft.py                                    |       43 |        1 |     98% |        33 |
| src/llm\_prompts/guards/primary\_checkout.py                             |       77 |        0 |    100% |           |
| src/llm\_prompts/guards/push/\_\_init\_\_.py                             |        0 |        0 |    100% |           |
| src/llm\_prompts/guards/push/contribute.py                               |       21 |        0 |    100% |           |
| src/llm\_prompts/guards/push/leak\_names.py                              |      109 |        7 |     94% |71, 103, 160, 176-177, 196-197 |
| src/llm\_prompts/guards/push/names.py                                    |       38 |        0 |    100% |           |
| src/llm\_prompts/guards/push/publish.py                                  |      109 |        2 |     98% |     46-47 |
| src/llm\_prompts/guards/push/submission.py                               |       43 |        1 |     98% |        49 |
| src/llm\_prompts/guards/quality\_eslint.py                               |       26 |        2 |     92% |     41-42 |
| src/llm\_prompts/guards/quality\_files.py                                |       51 |        1 |     98% |        29 |
| src/llm\_prompts/guards/quality\_gate.py                                 |       36 |        3 |     92% |29, 63, 66 |
| src/llm\_prompts/guards/quality\_limits.py                               |      127 |        3 |     98% |155-156, 255 |
| src/llm\_prompts/guards/quality\_notes.py                                |       21 |        1 |     95% |        24 |
| src/llm\_prompts/guards/quality\_ruff.py                                 |       70 |        1 |     99% |        89 |
| src/llm\_prompts/guards/quality\_scope.py                                |       43 |        2 |     95% |     27-28 |
| src/llm\_prompts/guards/quality\_tautology.py                            |       88 |       10 |     89% |40-41, 46, 51, 68, 74, 100-101, 148-149 |
| src/llm\_prompts/guards/receipts.py                                      |      217 |        9 |     96% |83, 85, 93, 98, 108, 181, 189, 342-343 |
| src/llm\_prompts/guards/review\_limit.py                                 |      107 |        7 |     93% |53-54, 163-164, 211-212, 226 |
| src/llm\_prompts/guards/review\_total.py                                 |       38 |        4 |     89% |60-61, 83, 94 |
| src/llm\_prompts/guards/session/\_\_init\_\_.py                          |        0 |        0 |    100% |           |
| src/llm\_prompts/guards/session/context\_usage.py                        |      144 |       10 |     93% |192-193, 226, 232-236, 259, 326 |
| src/llm\_prompts/guards/session/ecosystem.py                             |       49 |        1 |     98% |        38 |
| src/llm\_prompts/guards/session/handoff\_ack.py                          |      132 |        4 |     97% |64, 69-70, 228 |
| src/llm\_prompts/guards/session/plan\_handoff.py                         |       53 |       14 |     74% |112-122, 147-153, 159, 161 |
| src/llm\_prompts/guards/session/session\_context.py                      |       21 |        0 |    100% |           |
| src/llm\_prompts/guards/session/startup\_blocks.py                       |       65 |        1 |     98% |       111 |
| src/llm\_prompts/guards/shell/\_\_init\_\_.py                            |        0 |        0 |    100% |           |
| src/llm\_prompts/guards/shell/external\_repo.py                          |      105 |        3 |     97% |146, 228-229 |
| src/llm\_prompts/guards/shell/function\_calls.py                         |       29 |        2 |     93% |    51, 80 |
| src/llm\_prompts/guards/shell/gh\_calls.py                               |      105 |        3 |     97% |76, 111, 147 |
| src/llm\_prompts/guards/shell/nodes.py                                   |       36 |        0 |    100% |           |
| src/llm\_prompts/guards/shell/reader\_args.py                            |       14 |        0 |    100% |           |
| src/llm\_prompts/guards/shell/rules/\_\_init\_\_.py                      |        0 |        0 |    100% |           |
| src/llm\_prompts/guards/shell/rules/bare\_print.py                       |        5 |        1 |     80% |        20 |
| src/llm\_prompts/guards/shell/rules/command\_checks.py                   |      108 |       31 |     71% |176-198, 203, 208-210, 219-227, 240 |
| src/llm\_prompts/guards/shell/rules/command\_rules.py                    |       13 |        0 |    100% |           |
| src/llm\_prompts/guards/shell/rules/inline\_json.py                      |      115 |        5 |     96% |61, 134, 179-180, 205 |
| src/llm\_prompts/guards/shell/shell\_guards.py                           |      101 |        7 |     93% |83, 98-99, 137-138, 144-145 |
| src/llm\_prompts/guards/shell\_rules.py                                  |      166 |        6 |     96% |140, 196, 206-207, 237-238 |
| src/llm\_prompts/guards/tools/\_\_init\_\_.py                            |        0 |        0 |    100% |           |
| src/llm\_prompts/guards/tools/research.py                                |       67 |       30 |     55% |101-132, 176, 181, 188 |
| src/llm\_prompts/guards/tools/skill\_guard.py                            |       89 |       12 |     87% |114, 119-120, 204-216, 247 |
| src/llm\_prompts/guards/tools/tool\_guards.py                            |      102 |       44 |     57% |57-58, 86-89, 104-109, 136-157, 174, 186, 191-197, 206-207, 223, 244-260, 282 |
| src/llm\_prompts/guards/tools/tool\_usage.py                             |       75 |        2 |     97% |    49, 63 |
| src/llm\_prompts/guards/worktree/\_\_init\_\_.py                         |        0 |        0 |    100% |           |
| src/llm\_prompts/guards/worktree/agent\_worktree.py                      |       33 |        1 |     97% |        29 |
| src/llm\_prompts/guards/worktree/checkout\_lock.py                       |      130 |        8 |     94% |87-88, 161, 173, 176, 195-196, 201 |
| src/llm\_prompts/guards/worktree/fixup\_guard.py                         |       58 |        3 |     95% | 59, 88-89 |
| src/llm\_prompts/guards/worktree/fork\_guard.py                          |       41 |        2 |     95% |    44, 77 |
| src/llm\_prompts/home.py                                                 |      168 |        9 |     95% |52, 188, 206, 221, 227, 324-325, 353, 373 |
| src/llm\_prompts/hooks/\_\_init\_\_.py                                   |        0 |        0 |    100% |           |
| src/llm\_prompts/hooks/gates/\_\_init\_\_.py                             |        0 |        0 |    100% |           |
| src/llm\_prompts/hooks/gates/skill\_owner.py                             |       23 |        1 |     96% |        51 |
| src/llm\_prompts/hooks/handoff\_block.py                                 |       13 |        1 |     92% |        21 |
| src/llm\_prompts/hooks/headless\_block.py                                |       16 |        0 |    100% |           |
| src/llm\_prompts/hooks/peer\_sessions.py                                 |      125 |       13 |     90% |32, 67, 216-217, 220-223, 227, 240-241, 243-244 |
| src/llm\_prompts/hooks/reinstall.py                                      |      479 |       24 |     95% |91-92, 98-100, 149, 265, 278-279, 544, 549-550, 579-580, 605-607, 808-809, 844, 854-855, 930-931 |
| src/llm\_prompts/hooks/remedies.py                                       |       31 |        0 |    100% |           |
| src/llm\_prompts/hooks/removed\_agents\_notice.py                        |       17 |        0 |    100% |           |
| src/llm\_prompts/hooks/session/\_\_init\_\_.py                           |        0 |        0 |    100% |           |
| src/llm\_prompts/hooks/session/implied\_start.py                         |       33 |        4 |     88% |40-41, 57-58 |
| src/llm\_prompts/hooks/skill\_injection.py                               |       58 |        4 |     93% |27, 46, 52, 80 |
| src/llm\_prompts/hooks/update/\_\_init\_\_.py                            |        0 |        0 |    100% |           |
| src/llm\_prompts/hooks/update/held.py                                    |       12 |        0 |    100% |           |
| src/llm\_prompts/hooks/update/notice.py                                  |      167 |        6 |     96% |53, 175, 179, 220, 248, 281 |
| src/llm\_prompts/hooks/update/pending.py                                 |       36 |        1 |     97% |        60 |
| src/llm\_prompts/install/\_\_init\_\_.py                                 |     2165 |       90 |     96% |317, 711, 843, 857, 861-862, 1154-1155, 1278, 1442-1444, 1496, 1499-1501, 1516, 1544, 1789, 1801-1803, 1845, 1857, 1869, 2154, 2169-2170, 2282-2283, 2357-2359, 2401, 2809, 2866, 3185-3187, 3271, 3274, 3420-3424, 3443-3450, 3498, 3595, 3608, 3623, 3635, 3787-3788, 3790-3791, 3834, 3838, 3963, 4134, 4186-4187, 4396, 4400-4407, 4455, 4460, 4632, 4797, 4862, 4871, 4891-4892, 4988-4990, 5061, 5148, 5150, 5620, 5624, 5640 |
| src/llm\_prompts/install/agent/\_\_init\_\_.py                           |        0 |        0 |    100% |           |
| src/llm\_prompts/install/agent/kiro.py                                   |       34 |       12 |     65% |     25-39 |
| src/llm\_prompts/install/agent/variants.py                               |      128 |        1 |     99% |       177 |
| src/llm\_prompts/install/claude\_statusline.py                           |       51 |        0 |    100% |           |
| src/llm\_prompts/install/dirs.py                                         |       10 |        0 |    100% |           |
| src/llm\_prompts/install/link/\_\_init\_\_.py                            |        0 |        0 |    100% |           |
| src/llm\_prompts/install/link/worktree.py                                |       26 |        4 |     85% |30-31, 50, 74 |
| src/llm\_prompts/install/nested\_defaults.py                             |       10 |        1 |     90% |        18 |
| src/llm\_prompts/install/overlay\_memo.py                                |       11 |        0 |    100% |           |
| src/llm\_prompts/install/permissions.py                                  |       93 |        0 |    100% |           |
| src/llm\_prompts/install/pi/\_\_init\_\_.py                              |        0 |        0 |    100% |           |
| src/llm\_prompts/install/pi/curl\_migration.py                           |       76 |        0 |    100% |           |
| src/llm\_prompts/install/pi/extensions.py                                |       43 |        4 |     91% | 42-49, 62 |
| src/llm\_prompts/install/pi/mcp.py                                       |       40 |        0 |    100% |           |
| src/llm\_prompts/install/pi/permissions.py                               |       66 |        2 |     97% |  100, 132 |
| src/llm\_prompts/install/pi\_shadow.py                                   |       29 |        5 |     83% |48, 50, 56-58 |
| src/llm\_prompts/install/size/\_\_init\_\_.py                            |        0 |        0 |    100% |           |
| src/llm\_prompts/install/size/gate.py                                    |       75 |        0 |    100% |           |
| src/llm\_prompts/install/when/\_\_init\_\_.py                            |        0 |        0 |    100% |           |
| src/llm\_prompts/install/when/conditions.py                              |       13 |        0 |    100% |           |
| src/llm\_prompts/issue\_trackers/\_\_init\_\_.py                         |        0 |        0 |    100% |           |
| src/llm\_prompts/issue\_trackers/trackers.py                             |       20 |        0 |    100% |           |
| src/llm\_prompts/issues/\_\_init\_\_.py                                  |        0 |        0 |    100% |           |
| src/llm\_prompts/issues/cli.py                                           |      107 |        3 |     97% |87, 97, 101 |
| src/llm\_prompts/issues/fields.py                                        |      165 |        9 |     95% |178-181, 315-319, 339, 437 |
| src/llm\_prompts/issues/guard.py                                         |       37 |        2 |     95% |     57-58 |
| src/llm\_prompts/issues/parser.py                                        |       40 |        0 |    100% |           |
| src/llm\_prompts/issues/remote/\_\_init\_\_.py                           |        0 |        0 |    100% |           |
| src/llm\_prompts/issues/remote/batch.py                                  |      189 |       12 |     94% |131, 141-142, 172, 216-217, 252-257 |
| src/llm\_prompts/issues/remote/values.py                                 |       34 |        1 |     97% |        60 |
| src/llm\_prompts/issues/remote/writes.py                                 |       39 |        1 |     97% |        64 |
| src/llm\_prompts/issues/score.py                                         |      127 |        0 |    100% |           |
| src/llm\_prompts/models/\_\_init\_\_.py                                  |        0 |        0 |    100% |           |
| src/llm\_prompts/models/definitions.py                                   |       20 |        0 |    100% |           |
| src/llm\_prompts/names.py                                                |       15 |        0 |    100% |           |
| src/llm\_prompts/pi/\_\_init\_\_.py                                      |        0 |        0 |    100% |           |
| src/llm\_prompts/pi/afk.py                                               |       36 |        7 |     81% |21, 29-30, 41-42, 44-45 |
| src/llm\_prompts/pi/afk\_settings.py                                     |        4 |        0 |    100% |           |
| src/llm\_prompts/pi/cleanup/\_\_init\_\_.py                              |        0 |        0 |    100% |           |
| src/llm\_prompts/pi/cleanup/herdsman.py                                  |       19 |        0 |    100% |           |
| src/llm\_prompts/pi/context\_settings.py                                 |       27 |        1 |     96% |       163 |
| src/llm\_prompts/pi/extension\_factories.py                              |       12 |        0 |    100% |           |
| src/llm\_prompts/pi/fork\_limits.py                                      |      162 |        6 |     96% |145, 197, 241, 443, 457, 481 |
| src/llm\_prompts/pi/limits/\_\_init\_\_.py                               |        0 |        0 |    100% |           |
| src/llm\_prompts/pi/limits/measured.py                                   |       11 |        0 |    100% |           |
| src/llm\_prompts/pi/limits/settings\_defaults.py                         |       20 |        1 |     95% |        54 |
| src/llm\_prompts/pi/models.py                                            |       23 |        5 |     78% |15-16, 43-44, 46 |
| src/llm\_prompts/pi/permission\_seed.py                                  |       28 |        0 |    100% |           |
| src/llm\_prompts/pi/watchers/\_\_init\_\_.py                             |        0 |        0 |    100% |           |
| src/llm\_prompts/pi/watchers/extensions.py                               |        6 |        0 |    100% |           |
| src/llm\_prompts/pi/watchers/migrate.py                                  |       64 |        3 |     95% |81, 110-111 |
| src/llm\_prompts/pi/watchers/overlay.py                                  |       30 |        2 |     93% |    34, 43 |
| src/llm\_prompts/prompts/shared/skills/eagle-vision/ev\_cli.py           |       79 |       49 |     38% |19-49, 62, 76, 90-92, 97, 102-145 |
| src/llm\_prompts/prompts/shared/skills/eagle-vision/ev\_gate.py          |      121 |       94 |     22% |31-32, 37-46, 51-56, 61-70, 75-77, 82-92, 97-99, 104-110, 115-129, 134-175, 180-191, 196-214, 219-221, 226-232 |
| src/llm\_prompts/prompts/shared/skills/eagle-vision/ev\_run.py           |       68 |       38 |     44% |24-34, 60-85, 91-97, 108, 112, 117, 122, 127, 131, 137, 143, 147-148, 154-159, 163-164, 168-170 |
| src/llm\_prompts/prompts/shared/skills/eagle-vision/focus.py             |      692 |       10 |     99% |114, 165, 277, 682, 696, 1222-1225, 1319 |
| src/llm\_prompts/prompts/shared/skills/git-usage/check\_repos.py         |       67 |       12 |     82% |44-45, 47, 66, 76-78, 98-99, 127-128, 162 |
| src/llm\_prompts/prompts/shared/skills/git-usage/inspect\_range.py       |       57 |        3 |     95% |62-63, 109 |
| src/llm\_prompts/prompts/shared/skills/git-usage/rewrite\_range.py       |       90 |        3 |     97% |64, 67, 204 |
| src/llm\_prompts/prompts/shared/skills/pr-review/filter\_findings.py     |      133 |        5 |     96% |54-55, 110, 140, 198 |
| src/llm\_prompts/prompts/shared/skills/retrospective/extract\_signals.py |      386 |       27 |     93% |64, 155, 166, 174, 178, 180, 189, 288-289, 297, 299, 361-370, 379-380, 470, 501, 512, 515, 524, 612, 630-631, 749, 769-770, 845 |
| src/llm\_prompts/prompts/shared/skills/session-start/checklist.py        |       74 |        2 |     97% |   79, 148 |
| src/llm\_prompts/prompts/shared/skills/tidy-code/check\_reduction.py     |       42 |        1 |     98% |       100 |
| src/llm\_prompts/prompts/shared/skills/todos/find\_todos.py              |       44 |        7 |     84% |96-98, 103-105, 109 |
| src/llm\_prompts/render/\_\_init\_\_.py                                  |        0 |        0 |    100% |           |
| src/llm\_prompts/render/lint/\_\_init\_\_.py                             |        2 |        0 |    100% |           |
| src/llm\_prompts/render/lint/check.py                                    |      136 |        4 |     97% |54, 76, 82, 87 |
| src/llm\_prompts/render/manifest.py                                      |      131 |        2 |     98% |   90, 290 |
| src/llm\_prompts/render/mcp.py                                           |       94 |        2 |     98% |   92, 165 |
| src/llm\_prompts/render/overlay.py                                       |      132 |       11 |     92% |88, 126, 149, 157-163, 165, 169, 217, 220 |
| src/llm\_prompts/render/placeholder/\_\_init\_\_.py                      |        0 |        0 |    100% |           |
| src/llm\_prompts/render/placeholder/unreplaced.py                        |        4 |        0 |    100% |           |
| src/llm\_prompts/render/shipped.py                                       |       35 |        2 |     94% |    23, 31 |
| src/llm\_prompts/render/skill\_owner.py                                  |       52 |        0 |    100% |           |
| src/llm\_prompts/render/template.py                                      |      218 |       14 |     94% |165, 582-583, 592-609, 621-625, 629 |
| src/llm\_prompts/rule\_gate/\_\_init\_\_.py                              |        1 |        0 |    100% |           |
| src/llm\_prompts/rule\_gate/cli.py                                       |       46 |       21 |     54% |20-47, 57-58, 63-68 |
| src/llm\_prompts/rule\_gate/core.py                                      |       69 |        3 |     96% |113, 115, 119 |
| src/llm\_prompts/session/\_\_init\_\_.py                                 |        0 |        0 |    100% |           |
| src/llm\_prompts/session/build.py                                        |       57 |        3 |     95% |37, 58, 75 |
| src/llm\_prompts/size/\_\_init\_\_.py                                    |        0 |        0 |    100% |           |
| src/llm\_prompts/size/collection.py                                      |      117 |        3 |     97% |286-287, 463 |
| src/llm\_prompts/size/growth/\_\_init\_\_.py                             |        0 |        0 |    100% |           |
| src/llm\_prompts/size/growth/sources.py                                  |       43 |        3 |     93% | 19, 89-92 |
| src/llm\_prompts/size/growth/wakeups.py                                  |       61 |        6 |     90% |33-34, 45, 47, 89-90 |
| src/llm\_prompts/size/guard.py                                           |      484 |        5 |     99% |474-475, 703-705 |
| src/llm\_prompts/size/limits.py                                          |       71 |        1 |     99% |       163 |
| src/llm\_prompts/size/prompt\_lint.py                                    |       92 |        0 |    100% |           |
| src/llm\_prompts/size/report.py                                          |      208 |        2 |     99% |  209, 211 |
| src/llm\_prompts/size/roles.py                                           |       49 |        3 |     94% | 68-69, 90 |
| src/llm\_prompts/telemetry\_core.py                                      |      328 |       13 |     96% |83-84, 92-93, 232, 313-314, 528-529, 567-569, 632 |
| src/llm\_prompts/tool\_paths.py                                          |       26 |        0 |    100% |           |
| src/llm\_prompts/tools/\_\_init\_\_.py                                   |        0 |        0 |    100% |           |
| src/llm\_prompts/tools/auto\_update.py                                   |      213 |        6 |     97% |47, 192-195, 367 |
| src/llm\_prompts/tools/auto\_update\_result.py                           |       33 |        1 |     97% |        36 |
| src/llm\_prompts/tools/clone/\_\_init\_\_.py                             |        0 |        0 |    100% |           |
| src/llm\_prompts/tools/clone/installed\_edits.py                         |       28 |        3 |     89% | 33, 51-52 |
| src/llm\_prompts/tools/clones.py                                         |      224 |        8 |     96% |123, 125, 156-157, 167, 272-274 |
| src/llm\_prompts/tools/env/\_\_init\_\_.py                               |        0 |        0 |    100% |           |
| src/llm\_prompts/tools/env/extras.py                                     |       28 |        0 |    100% |           |
| src/llm\_prompts/tools/env/last\_good.py                                 |      111 |        6 |     95% |150-151, 189-190, 268-271 |
| src/llm\_prompts/tools/env/plugin\_load.py                               |       16 |        1 |     94% |        30 |
| src/llm\_prompts/tools/env/uv\_dir.py                                    |       21 |        0 |    100% |           |
| src/llm\_prompts/tools/plugin/\_\_init\_\_.py                            |        0 |        0 |    100% |           |
| src/llm\_prompts/tools/plugin/resolved\_target.py                        |       11 |        0 |    100% |           |
| src/llm\_prompts/tools/plugins.py                                        |      192 |       14 |     93% |48, 135-136, 140-141, 165-169, 185, 215, 244, 304, 314, 387, 443 |
| src/llm\_prompts/tools/repos.py                                          |       22 |        0 |    100% |           |
| src/llm\_prompts/tools/services.py                                       |       86 |        4 |     95% |67, 87-88, 162 |
| src/llm\_prompts/tools/setup.py                                          |      463 |       19 |     96% |249, 252, 273-274, 323-324, 581-582, 699-700, 770-771, 1004-1007, 1056-1057, 1061 |
| src/llm\_prompts/tools/setup\_run.py                                     |       62 |        0 |    100% |           |
| src/llm\_prompts/tools/skills/\_\_init\_\_.py                            |        0 |        0 |    100% |           |
| src/llm\_prompts/tools/skills/commands.py                                |       66 |        2 |     97% |     84-85 |
| src/llm\_prompts/tools/update/\_\_init\_\_.py                            |        0 |        0 |    100% |           |
| src/llm\_prompts/tools/update/message.py                                 |       41 |        1 |     98% |        74 |
| src/llm\_prompts/watch/\_\_init\_\_.py                                   |        0 |        0 |    100% |           |
| src/llm\_prompts/watch/core/\_\_init\_\_.py                              |        0 |        0 |    100% |           |
| src/llm\_prompts/watch/core/condition.py                                 |       50 |        3 |     94% | 61, 88-89 |
| src/llm\_prompts/watch/core/registry.py                                  |       14 |        0 |    100% |           |
| src/llm\_prompts/watch/core/runner.py                                    |      145 |        1 |     99% |       105 |
| src/llm\_prompts/watch/core/source.py                                    |       29 |        0 |    100% |           |
| src/llm\_prompts/watch/core/store.py                                     |       73 |        1 |     99% |        49 |
| src/llm\_prompts/watch/sources/\_\_init\_\_.py                           |        0 |        0 |    100% |           |
| src/llm\_prompts/watch/sources/command.py                                |       36 |        1 |     97% |        55 |
| src/llm\_prompts/watch/sources/dequeues.py                               |       10 |        0 |    100% |           |
| src/llm\_prompts/watch/sources/github\_issue.py                          |       91 |        3 |     97% |36, 140, 142 |
| src/llm\_prompts/watch/sources/github\_pr.py                             |      174 |        3 |     98% |107, 227, 229 |
| src/llm\_prompts/watch/sources/github\_triage.py                         |      151 |        8 |     95% |162, 196, 252-253, 322, 355-356, 358 |
| src/llm\_prompts/watch/sources/pr/\_\_init\_\_.py                        |        0 |        0 |    100% |           |
| src/llm\_prompts/watch/sources/pr/blockers.py                            |       14 |        0 |    100% |           |
| src/llm\_prompts/watch/sources/pr/jobs.py                                |       20 |        1 |     95% |        51 |
| src/llm\_prompts/watch/sources/pr/mq/\_\_init\_\_.py                     |        0 |        0 |    100% |           |
| src/llm\_prompts/watch/sources/pr/mq/queue.py                            |       11 |        0 |    100% |           |
| src/llm\_prompts/watch/sources/pr/reactions.py                           |       22 |        0 |    100% |           |
| src/llm\_prompts/watch/sources/pr/reviews.py                             |       29 |        1 |     97% |       134 |
| src/llm\_prompts/watch/sources/pr/runs.py                                |       31 |        0 |    100% |           |
| src/llm\_prompts/watch/sources/pr/suites.py                              |       14 |        0 |    100% |           |
| src/llm\_prompts/watch/sources/rest.py                                   |       98 |        5 |     95% |31-32, 71-72, 94 |
| src/llm\_prompts/watcher\_sources.py                                     |       17 |        0 |    100% |           |
| tests/affect/affected.py                                                 |       79 |       13 |     84% |61, 131, 183-192, 196 |
| tests/affect/test\_affected.py                                           |       70 |        0 |    100% |           |
| tests/benchmark/\_\_init\_\_.py                                          |        0 |        0 |    100% |           |
| tests/benchmark/conftest.py                                              |      196 |        0 |    100% |           |
| tests/benchmark/runner/\_\_init\_\_.py                                   |        0 |        0 |    100% |           |
| tests/benchmark/runner/test\_cache\_gate.py                              |       48 |        0 |    100% |           |
| tests/benchmark/test\_bench\_agents.py                                   |       64 |        0 |    100% |           |
| tests/benchmark/test\_bench\_audit.py                                    |       83 |        0 |    100% |           |
| tests/benchmark/test\_bench\_cell.py                                     |      249 |        4 |     98% |219, 343, 348, 460 |
| tests/benchmark/test\_bench\_check\_sandbox.py                           |       66 |        0 |    100% |           |
| tests/benchmark/test\_bench\_checks.py                                   |      212 |        0 |    100% |           |
| tests/benchmark/test\_bench\_command.py                                  |      514 |        2 |     99% |   57, 855 |
| tests/benchmark/test\_bench\_e2e.py                                      |       56 |       32 |     43% |38-40, 51-57, 61, 69-116 |
| tests/benchmark/test\_bench\_env.py                                      |       62 |        0 |    100% |           |
| tests/benchmark/test\_bench\_fail\_fast.py                               |       42 |        0 |    100% |           |
| tests/benchmark/test\_bench\_fork\_cost.py                               |       34 |        0 |    100% |           |
| tests/benchmark/test\_bench\_fork\_mode.py                               |       39 |        0 |    100% |           |
| tests/benchmark/test\_bench\_guard\_pi.py                                |       41 |        0 |    100% |           |
| tests/benchmark/test\_bench\_guard\_rules.py                             |       17 |        0 |    100% |           |
| tests/benchmark/test\_bench\_live\_view.py                               |       83 |        0 |    100% |           |
| tests/benchmark/test\_bench\_memory\_entry.py                            |       43 |        0 |    100% |           |
| tests/benchmark/test\_bench\_memory\_metrics.py                          |       31 |        0 |    100% |           |
| tests/benchmark/test\_bench\_memory\_server.py                           |       87 |        1 |     99% |        86 |
| tests/benchmark/test\_bench\_paths.py                                    |       39 |        0 |    100% |           |
| tests/benchmark/test\_bench\_process.py                                  |      250 |        0 |    100% |           |
| tests/benchmark/test\_bench\_real\_sandbox.py                            |       61 |       37 |     39% |40, 72, 75-76, 79, 82, 87-94, 102-116, 122-140 |
| tests/benchmark/test\_bench\_repo\_checks.py                             |      112 |        0 |    100% |           |
| tests/benchmark/test\_bench\_report.py                                   |      311 |        0 |    100% |           |
| tests/benchmark/test\_bench\_runner\_events.py                           |      116 |        0 |    100% |           |
| tests/benchmark/test\_bench\_sandbox\_policy.py                          |       79 |        0 |    100% |           |
| tests/benchmark/test\_bench\_scenarios.py                                |      161 |        0 |    100% |           |
| tests/benchmark/test\_bench\_scheduler.py                                |      368 |        0 |    100% |           |
| tests/benchmark/test\_bench\_tool\_dirs.py                               |       37 |        0 |    100% |           |
| tests/benchmark/test\_bench\_types.py                                    |       21 |        0 |    100% |           |
| tests/benchmark/test\_bench\_user.py                                     |      265 |        2 |     99% |   158-159 |
| tests/benchmark/test\_bench\_variant.py                                  |      314 |        1 |     99% |       565 |
| tests/benchmark/traces.py                                                |        3 |        0 |    100% |           |
| tests/cli/test\_cli\_commands.py                                         |      100 |        0 |    100% |           |
| tests/code\_review/test\_systems.py                                      |       24 |        0 |    100% |           |
| tests/comments/test\_prefix.py                                           |       58 |        0 |    100% |           |
| tests/conftest.py                                                        |      615 |       26 |     96% |202, 417-418, 421, 424, 427, 447, 503, 586-597, 602-604, 622-623, 637, 706-710, 853, 1090, 1130, 1140, 1325, 1352 |
| tests/contribute/rest/test\_rest\_reads.py                               |       10 |        0 |    100% |           |
| tests/contribute/rest/test\_threads\_recheck.py                          |       23 |        0 |    100% |           |
| tests/contribute/sync/test\_branch\_move.py                              |       24 |        0 |    100% |           |
| tests/contribute/sync/test\_sync\_failures.py                            |       35 |        0 |    100% |           |
| tests/contribute/sync/test\_sync\_timings.py                             |       18 |        0 |    100% |           |
| tests/contribute/test\_any\_repo.py                                      |      241 |        0 |    100% |           |
| tests/contribute/test\_check\_tip\_receipt.py                            |       47 |        0 |    100% |           |
| tests/contribute/test\_foreign\_pr.py                                    |       47 |        0 |    100% |           |
| tests/contribute/test\_guard.py                                          |       50 |        0 |    100% |           |
| tests/contribute/test\_merge\_queue.py                                   |       33 |        0 |    100% |           |
| tests/contribute/test\_ready\_adr.py                                     |       51 |        0 |    100% |           |
| tests/contribute/test\_ready\_base.py                                    |       21 |        0 |    100% |           |
| tests/contribute/test\_ready\_wait.py                                    |      145 |        0 |    100% |           |
| tests/contribute/test\_unready.py                                        |       40 |        0 |    100% |           |
| tests/contribute/test\_update\_stacked.py                                |       35 |        0 |    100% |           |
| tests/defaults/test\_generic\_defaults.py                                |       38 |        1 |     97% |       106 |
| tests/defaults/test\_no\_branch\_pins.py                                 |       10 |        0 |    100% |           |
| tests/defaults/test\_no\_deprecated\_command.py                          |       37 |        2 |     95% |     56-57 |
| tests/defaults/test\_no\_duplicate\_settings.py                          |       34 |        0 |    100% |           |
| tests/defaults/test\_settings\_defaults.py                               |       53 |        0 |    100% |           |
| tests/docs/test\_prose.py                                                |       10 |        0 |    100% |           |
| tests/engine/test\_dirs.py                                               |       31 |        0 |    100% |           |
| tests/eta/test\_report.py                                                |       24 |        0 |    100% |           |
| tests/eta/test\_subagent\_stop.py                                        |       24 |        0 |    100% |           |
| tests/eta/test\_table.py                                                 |       32 |        0 |    100% |           |
| tests/fake\_gh.py                                                        |       95 |        6 |     94% |75, 97, 119-121, 181 |
| tests/front/test\_cache.py                                               |       10 |        0 |    100% |           |
| tests/growth/test\_sources.py                                            |       24 |        0 |    100% |           |
| tests/growth/test\_wakeups.py                                            |       20 |        0 |    100% |           |
| tests/guards/claude/test\_claude\_blocks.py                              |       75 |        0 |    100% |           |
| tests/guards/claude/test\_gate.py                                        |        7 |        0 |    100% |           |
| tests/guards/delegation/test\_bash\_timeout.py                           |       28 |        0 |    100% |           |
| tests/guards/delegation/test\_delegate\_peer\_guard.py                   |       24 |        0 |    100% |           |
| tests/guards/delegation/test\_delegation.py                              |       90 |        0 |    100% |           |
| tests/guards/delegation/test\_delegation\_plugins\_ship.py               |       11 |        0 |    100% |           |
| tests/guards/delegation/test\_delegation\_tracker.py                     |       23 |        0 |    100% |           |
| tests/guards/delegation/test\_fork\_watch.py                             |       36 |        0 |    100% |           |
| tests/guards/delegation/test\_handback\_rescue.py                        |       59 |        2 |     97% |    33, 41 |
| tests/guards/dupes/test\_quality\_duplicates.py                          |       66 |        0 |    100% |           |
| tests/guards/e2e/test\_gates.py                                          |       94 |        0 |    100% |           |
| tests/guards/e2e/test\_skill\_gates.py                                   |       46 |        0 |    100% |           |
| tests/guards/edits/test\_file\_structure.py                              |       45 |        0 |    100% |           |
| tests/guards/edits/test\_managed\_files.py                               |       63 |        0 |    100% |           |
| tests/guards/edits/test\_pi\_edit\_gates.py                              |       41 |        0 |    100% |           |
| tests/guards/folders/test\_folder\_limit.py                              |       47 |        1 |     98% |        76 |
| tests/guards/names/test\_publish.py                                      |       88 |        1 |     99% |        24 |
| tests/guards/nudges/nudge\_support.py                                    |        3 |        0 |    100% |           |
| tests/guards/nudges/test\_nudge\_plugins\_ship.py                        |        9 |        0 |    100% |           |
| tests/guards/nudges/test\_persistence\_note.py                           |       12 |        0 |    100% |           |
| tests/guards/nudges/test\_plugins\_quiet\_delegates.py                   |       68 |        0 |    100% |           |
| tests/guards/nudges/test\_plugins\_unasked\_question.py                  |       56 |        0 |    100% |           |
| tests/guards/nudges/test\_turns.py                                       |       59 |        1 |     98% |        23 |
| tests/guards/primary/test\_message.py                                    |       24 |        0 |    100% |           |
| tests/guards/primary/test\_reset.py                                      |       51 |        0 |    100% |           |
| tests/guards/session/test\_context\_usage.py                             |      116 |        0 |    100% |           |
| tests/guards/session/test\_ecosystem.py                                  |      113 |        0 |    100% |           |
| tests/guards/session/test\_handoff\_ack.py                               |      304 |        0 |    100% |           |
| tests/guards/session/test\_nested\_calls.py                              |       56 |        0 |    100% |           |
| tests/guards/session/test\_plan\_handoff.py                              |       46 |        0 |    100% |           |
| tests/guards/session/test\_session\_context.py                           |       48 |        0 |    100% |           |
| tests/guards/session/test\_startup\_blocks.py                            |      135 |        0 |    100% |           |
| tests/guards/shell/test\_command\_rules.py                               |       94 |        0 |    100% |           |
| tests/guards/shell/test\_command\_rules\_ship.py                         |        6 |        0 |    100% |           |
| tests/guards/shell/test\_shell\_guards.py                                |      250 |        6 |     98% |124-129, 133, 141 |
| tests/guards/shell/test\_shell\_guards\_ship.py                          |        6 |        0 |    100% |           |
| tests/guards/test\_draft\_pr.py                                          |       29 |        0 |    100% |           |
| tests/guards/test\_fails\_closed.py                                      |       59 |        0 |    100% |           |
| tests/guards/test\_leak\_names.py                                        |      155 |        0 |    100% |           |
| tests/guards/test\_pi\_blocks.py                                         |       61 |        0 |    100% |           |
| tests/guards/test\_primary\_push.py                                      |       71 |        0 |    100% |           |
| tests/guards/test\_push\_order.py                                        |       64 |        0 |    100% |           |
| tests/guards/test\_receipts.py                                           |       32 |        0 |    100% |           |
| tests/guards/test\_skip.py                                               |       33 |        0 |    100% |           |
| tests/guards/tools/test\_moved\_plugins\_ship.py                         |       10 |        0 |    100% |           |
| tests/guards/tools/test\_research.py                                     |       41 |        0 |    100% |           |
| tests/guards/tools/test\_skill\_guard.py                                 |      184 |        0 |    100% |           |
| tests/guards/tools/test\_tool\_usage.py                                  |       78 |        0 |    100% |           |
| tests/guards/undraft/test\_push.py                                       |       33 |        0 |    100% |           |
| tests/guards/worktree/test\_agent\_worktree.py                           |       55 |        0 |    100% |           |
| tests/guards/worktree/test\_checkout\_lock.py                            |      120 |        0 |    100% |           |
| tests/guards/worktree/test\_fixup\_guard.py                              |       80 |        0 |    100% |           |
| tests/guards/worktree/test\_fork\_guard.py                               |       30 |        0 |    100% |           |
| tests/guards/worktree/test\_worktree\_plugins\_ship.py                   |       11 |        0 |    100% |           |
| tests/handoff/test\_install\_hc.py                                       |       48 |        0 |    100% |           |
| tests/hosts/test\_code\_hosts.py                                         |       17 |        0 |    100% |           |
| tests/install/claude/test\_bad\_input.py                                 |       27 |        0 |    100% |           |
| tests/install/overlay/test\_overlay\_find.py                             |        9 |        0 |    100% |           |
| tests/install/roles/test\_bundle\_files.py                               |       18 |        0 |    100% |           |
| tests/install/test\_agent\_specific\_rules.py                            |       18 |        0 |    100% |           |
| tests/install/test\_ask\_user\_rule.py                                   |        9 |        0 |    100% |           |
| tests/install/test\_claude\_env.py                                       |       74 |        0 |    100% |           |
| tests/install/test\_internal\_sources.py                                 |       56 |        0 |    100% |           |
| tests/install/test\_maintenance\_rule.py                                 |       13 |        0 |    100% |           |
| tests/install/test\_permission\_seed.py                                  |       13 |        0 |    100% |           |
| tests/install/test\_rule\_gates.py                                       |        9 |        0 |    100% |           |
| tests/install/when/test\_load\_when\_any.py                              |       26 |        0 |    100% |           |
| tests/issue\_trackers/test\_trackers.py                                  |       25 |        0 |    100% |           |
| tests/issues/remote/test\_writes.py                                      |       28 |        0 |    100% |           |
| tests/issues/test\_batch.py                                              |      179 |        0 |    100% |           |
| tests/issues/test\_fields.py                                             |      138 |        0 |    100% |           |
| tests/issues/test\_issue\_cli.py                                         |      124 |        1 |     99% |       209 |
| tests/issues/test\_raw\_issue\_guard.py                                  |       21 |        0 |    100% |           |
| tests/issues/test\_rules\_copies.py                                      |       12 |        0 |    100% |           |
| tests/issues/test\_score.py                                              |       85 |        0 |    100% |           |
| tests/issues/test\_sighting.py                                           |       24 |        0 |    100% |           |
| tests/lint/test\_code\_rules\_marked.py                                  |       15 |        0 |    100% |           |
| tests/lint/test\_template\_lint.py                                       |       36 |        0 |    100% |           |
| tests/lint/test\_tests\_assert.py                                        |       22 |        0 |    100% |           |
| tests/models/test\_definitions.py                                        |       24 |        0 |    100% |           |
| tests/pi/test\_measured\_limits.py                                       |       20 |        0 |    100% |           |
| tests/plugins/test\_command\_skill\_refresh\_hook.py                     |        9 |        0 |    100% |           |
| tests/plugins/test\_command\_skills.py                                   |       78 |        0 |    100% |           |
| tests/plugins/test\_peer\_sessions.py                                    |       74 |        0 |    100% |           |
| tests/rule\_gate/test\_rule\_gate.py                                     |       67 |        0 |    100% |           |
| tests/session/\_\_init\_\_.py                                            |        0 |        0 |    100% |           |
| tests/session/test\_build.py                                             |       51 |        0 |    100% |           |
| tests/settings/test\_afk\_ask\_limit\_migration.py                       |       44 |        0 |    100% |           |
| tests/settings/test\_comment\_prefix.py                                  |       30 |        0 |    100% |           |
| tests/settings/test\_lists.py                                            |       25 |        0 |    100% |           |
| tests/settings/test\_nested\_tables.py                                   |       32 |        0 |    100% |           |
| tests/settings/test\_sections.py                                         |       45 |        0 |    100% |           |
| tests/size/test\_size\_frontends.py                                      |       98 |        0 |    100% |           |
| tests/slot/run\_slot.py                                                  |       51 |        1 |     98% |        86 |
| tests/slot/test\_run\_slot.py                                            |       92 |        0 |    100% |           |
| tests/support/\_\_init\_\_.py                                            |        0 |        0 |    100% |           |
| tests/support/claude/\_\_init\_\_.py                                     |        0 |        0 |    100% |           |
| tests/support/claude/binary.py                                           |        5 |        0 |    100% |           |
| tests/support/contribute\_patch.py                                       |       18 |        0 |    100% |           |
| tests/support/git\_repo.py                                               |       29 |        0 |    100% |           |
| tests/support/hooks/\_\_init\_\_.py                                      |        0 |        0 |    100% |           |
| tests/support/hooks/agent\_call.py                                       |       94 |        4 |     96% |121, 124-125, 214 |
| tests/support/hooks/data\_dir.py                                         |       13 |        0 |    100% |           |
| tests/support/hooks/plugin\_fixtures.py                                  |      107 |        2 |     98% |   46, 107 |
| tests/support/hooks/test\_agent\_call.py                                 |        9 |        0 |    100% |           |
| tests/support/just\_stub.py                                              |       20 |        1 |     95% |        34 |
| tests/support/run/\_\_init\_\_.py                                        |        0 |        0 |    100% |           |
| tests/support/run/ci/\_\_init\_\_.py                                     |        0 |        0 |    100% |           |
| tests/support/run/ci/name\_check.py                                      |       52 |       14 |     73% |52-71, 96-104, 128 |
| tests/support/run/ci/test\_name\_check.py                                |       30 |        0 |    100% |           |
| tests/support/run/quiet.py                                               |        9 |        0 |    100% |           |
| tests/support/run/shard.py                                               |       15 |        1 |     93% |        18 |
| tests/support/run/test\_quiet\_run.py                                    |       18 |        0 |    100% |           |
| tests/support/run/test\_shard.py                                         |       25 |        0 |    100% |           |
| tests/support/skill\_commands.py                                         |        5 |        0 |    100% |           |
| tests/support/temp\_root.py                                              |       43 |        7 |     84% |24-25, 36-37, 50-52 |
| tests/support/test\_fake\_just.py                                        |       14 |        0 |    100% |           |
| tests/telemetry/test\_protocol\_isolation.py                             |        9 |        0 |    100% |           |
| tests/telemetry/test\_release.py                                         |       16 |        0 |    100% |           |
| tests/test\_afk.py                                                       |       23 |        0 |    100% |           |
| tests/test\_agent\_levels.py                                             |       12 |        0 |    100% |           |
| tests/test\_artifact\_text.py                                            |       54 |        0 |    100% |           |
| tests/test\_auto\_update.py                                              |      382 |        0 |    100% |           |
| tests/test\_build\_wave.py                                               |      239 |        1 |     99% |       106 |
| tests/test\_check\_reduction\_script.py                                  |       43 |        0 |    100% |           |
| tests/test\_check\_repos\_script.py                                      |       59 |        0 |    100% |           |
| tests/test\_claude\_models.py                                            |       25 |        0 |    100% |           |
| tests/test\_claude\_mods.py                                              |      117 |        0 |    100% |           |
| tests/test\_cli.py                                                       |     1336 |        1 |     99% |      1554 |
| tests/test\_cli\_uninstall.py                                            |       15 |        0 |    100% |           |
| tests/test\_clones.py                                                    |      543 |        0 |    100% |           |
| tests/test\_commit\_guard.py                                             |      930 |        7 |     99% |707-708, 722, 1568-1569, 1580-1581 |
| tests/test\_commit\_guard\_case\_blind.py                                |       18 |        0 |    100% |           |
| tests/test\_commit\_guard\_prefixes.py                                   |       60 |        0 |    100% |           |
| tests/test\_config\_edit.py                                              |      100 |        0 |    100% |           |
| tests/test\_conftest.py                                                  |      136 |        4 |     97% |187-189, 202 |
| tests/test\_contribute.py                                                |      583 |        0 |    100% |           |
| tests/test\_contribute\_open\_queue.py                                   |       68 |        0 |    100% |           |
| tests/test\_contribute\_worktrees.py                                     |     3356 |        4 |     99% |96-98, 3541 |
| tests/test\_e2e\_git.py                                                  |      519 |        0 |    100% |           |
| tests/test\_ev\_gate.py                                                  |      390 |        0 |    100% |           |
| tests/test\_extension\_factories.py                                      |       29 |        0 |    100% |           |
| tests/test\_filter\_findings\_script.py                                  |      166 |        0 |    100% |           |
| tests/test\_focus.py                                                     |     1059 |        1 |     99% |        32 |
| tests/test\_fork\_limits.py                                              |      141 |        0 |    100% |           |
| tests/test\_frontends.py                                                 |       27 |        0 |    100% |           |
| tests/test\_full\_read.py                                                |      196 |        0 |    100% |           |
| tests/test\_git\_graceful.py                                             |       57 |        0 |    100% |           |
| tests/test\_git\_snapshot.py                                             |      168 |        0 |    100% |           |
| tests/test\_github\_api.py                                               |      180 |        0 |    100% |           |
| tests/test\_github\_read\_cache.py                                       |       19 |        0 |    100% |           |
| tests/test\_handoff\_block.py                                            |       14 |        0 |    100% |           |
| tests/test\_headless\_block.py                                           |       10 |        0 |    100% |           |
| tests/test\_home.py                                                      |      113 |        0 |    100% |           |
| tests/test\_hook\_imports.py                                             |       10 |        0 |    100% |           |
| tests/test\_hooks.py                                                     |     1256 |        0 |    100% |           |
| tests/test\_inspect\_range\_script.py                                    |       71 |        0 |    100% |           |
| tests/test\_install.py                                                   |     2000 |        0 |    100% |           |
| tests/test\_install\_agents.py                                           |      684 |        0 |    100% |           |
| tests/test\_install\_antigravity.py                                      |       59 |        4 |     93% |     21-24 |
| tests/test\_install\_claude.py                                           |      195 |        0 |    100% |           |
| tests/test\_install\_claude\_permissions.py                              |      277 |        1 |     99% |       326 |
| tests/test\_install\_codex.py                                            |      287 |        0 |    100% |           |
| tests/test\_install\_opencode.py                                         |       61 |        0 |    100% |           |
| tests/test\_install\_pi.py                                               |     1982 |        1 |     99% |      2949 |
| tests/test\_install\_script.py                                           |      164 |        0 |    100% |           |
| tests/test\_jsonfile.py                                                  |       25 |        0 |    100% |           |
| tests/test\_justfile\_recipes.py                                         |       99 |        6 |     94% |28, 56, 97, 136, 166, 212 |
| tests/test\_main\_sync.py                                                |      382 |        0 |    100% |           |
| tests/test\_managed\_scope.py                                            |       41 |        0 |    100% |           |
| tests/test\_manifest.py                                                  |      101 |        0 |    100% |           |
| tests/test\_mcp.py                                                       |       53 |        2 |     96% |     71-72 |
| tests/test\_network.py                                                   |       36 |        0 |    100% |           |
| tests/test\_overlay\_merge.py                                            |       19 |        0 |    100% |           |
| tests/test\_own\_repos\_migration.py                                     |       22 |        0 |    100% |           |
| tests/test\_packaging.py                                                 |       16 |        0 |    100% |           |
| tests/test\_pi\_agent\_dir.py                                            |       23 |        0 |    100% |           |
| tests/test\_pi\_context\_rules.py                                        |       19 |        0 |    100% |           |
| tests/test\_pi\_extension\_factories.py                                  |        8 |        0 |    100% |           |
| tests/test\_pi\_model\_catalogue.py                                      |       17 |        0 |    100% |           |
| tests/test\_pi\_permission\_seed.py                                      |       22 |        0 |    100% |           |
| tests/test\_plugins.py                                                   |      384 |        0 |    100% |           |
| tests/test\_pr.py                                                        |      289 |        0 |    100% |           |
| tests/test\_prompt\_checks\_entry\_points.py                             |       13 |        0 |    100% |           |
| tests/test\_prompt\_sizes.py                                             |      874 |        0 |    100% |           |
| tests/test\_pylint\_config.py                                            |        6 |        0 |    100% |           |
| tests/test\_quality\_eslint.py                                           |       28 |        0 |    100% |           |
| tests/test\_quality\_gate.py                                             |       44 |        0 |    100% |           |
| tests/test\_quality\_limits.py                                           |      186 |        0 |    100% |           |
| tests/test\_quality\_notes.py                                            |       24 |        0 |    100% |           |
| tests/test\_quality\_ruff.py                                             |       38 |        0 |    100% |           |
| tests/test\_quality\_scope.py                                            |       88 |        0 |    100% |           |
| tests/test\_quality\_tautology.py                                        |       30 |        0 |    100% |           |
| tests/test\_removed\_agents\_notice.py                                   |       42 |        0 |    100% |           |
| tests/test\_render\_template.py                                          |      228 |        0 |    100% |           |
| tests/test\_retrospective\_extract.py                                    |      251 |        0 |    100% |           |
| tests/test\_review\_limit.py                                             |      153 |        0 |    100% |           |
| tests/test\_rewrite\_range\_script.py                                    |       89 |        0 |    100% |           |
| tests/test\_services.py                                                  |       35 |        0 |    100% |           |
| tests/test\_session\_start\_checklist.py                                 |       60 |        0 |    100% |           |
| tests/test\_settings.py                                                  |      213 |        0 |    100% |           |
| tests/test\_settings\_app.py                                             |      420 |        0 |    100% |           |
| tests/test\_settings\_layout.py                                          |       36 |        0 |    100% |           |
| tests/test\_setup.py                                                     |      675 |        0 |    100% |           |
| tests/test\_shared\_tool\_paths.py                                       |       66 |        0 |    100% |           |
| tests/test\_shell\_rules.py                                              |      310 |        1 |     99% |       531 |
| tests/test\_size\_guard.py                                               |      171 |        0 |    100% |           |
| tests/test\_size\_report.py                                              |      257 |        0 |    100% |           |
| tests/test\_skill\_frontmatter.py                                        |       20 |        0 |    100% |           |
| tests/test\_skill\_injection.py                                          |       63 |        0 |    100% |           |
| tests/test\_squash\_subject.py                                           |        7 |        0 |    100% |           |
| tests/test\_telemetry.py                                                 |      716 |        0 |    100% |           |
| tests/test\_telemetry\_core.py                                           |      262 |        1 |     99% |       131 |
| tests/test\_todos\_script.py                                             |       82 |        0 |    100% |           |
| tests/test\_tool\_paths.py                                               |       41 |        0 |    100% |           |
| tests/test\_tool\_settings.py                                            |      149 |        0 |    100% |           |
| tests/test\_uninstall.py                                                 |      242 |        0 |    100% |           |
| tests/test\_worker\_share.py                                             |      140 |        0 |    100% |           |
| tests/test\_worktrees.py                                                 |      102 |        0 |    100% |           |
| tests/tools/test\_repos.py                                               |        4 |        0 |    100% |           |
| tests/update/fetch/test\_fetch\_lock.py                                  |       52 |        0 |    100% |           |
| tests/update/test\_auto\_update\_record.py                               |       28 |        0 |    100% |           |
| tests/update/test\_fetch\_auth.py                                        |       50 |        0 |    100% |           |
| tests/update/test\_herdsman\_cleanup.py                                  |       19 |        0 |    100% |           |
| tests/update/test\_last\_good.py                                         |      218 |        0 |    100% |           |
| tests/update/test\_lock\_wait.py                                         |       74 |        0 |    100% |           |
| tests/update/test\_old\_layout.py                                        |      173 |        2 |     99% |  159, 163 |
| tests/update/test\_plugin\_load.py                                       |       13 |        0 |    100% |           |
| tests/update/test\_update\_notice.py                                     |      187 |        1 |     99% |       293 |
| tests/watch/sources/pr/test\_github\_pr\_queue.py                        |       35 |        0 |    100% |           |
| tests/watch/sources/pr/test\_threads.py                                  |       38 |        0 |    100% |           |
| tests/watch/sources/test\_github\_issue.py                               |       86 |        0 |    100% |           |
| tests/watch/sources/test\_github\_pr.py                                  |      497 |        0 |    100% |           |
| tests/watch/sources/test\_github\_pr\_checks\_label.py                   |       46 |        0 |    100% |           |
| tests/watch/sources/test\_github\_pr\_dequeued.py                        |       36 |        0 |    100% |           |
| tests/watch/sources/test\_github\_pr\_required.py                        |       48 |        0 |    100% |           |
| tests/watch/sources/test\_github\_pr\_stuck.py                           |       41 |        0 |    100% |           |
| tests/watch/sources/test\_github\_triage.py                              |      155 |        1 |     99% |       103 |
| tests/watch/test\_runner.py                                              |      212 |        3 |     99% |   430-432 |
| tests/watch/test\_watch\_cli.py                                          |       80 |        0 |    100% |           |
| tests/worker\_share.py                                                   |       98 |        1 |     99% |       147 |
| **TOTAL**                                                                | **70198** | **1736** | **98%** |           |


## Setup coverage badge

Below are examples of the badges you can use in your main branch `README` file.

### Direct image

[![Coverage badge](https://raw.githubusercontent.com/fayers-ai/prompts/python-coverage-comment-action-data/badge.svg)](https://htmlpreview.github.io/?https://github.com/fayers-ai/prompts/blob/python-coverage-comment-action-data/htmlcov/index.html)

This is the one to use if your repository is private or if you don't want to customize anything.

### [Shields.io](https://shields.io) Json Endpoint

[![Coverage badge](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/fayers-ai/prompts/python-coverage-comment-action-data/endpoint.json)](https://htmlpreview.github.io/?https://github.com/fayers-ai/prompts/blob/python-coverage-comment-action-data/htmlcov/index.html)

Using this one will allow you to [customize](https://shields.io/endpoint) the look of your badge.
It won't work with private repositories. It won't be refreshed more than once per five minutes.

### [Shields.io](https://shields.io) Dynamic Badge

[![Coverage badge](https://img.shields.io/badge/dynamic/json?color=brightgreen&label=coverage&query=%24.message&url=https%3A%2F%2Fraw.githubusercontent.com%2Ffayers-ai%2Fprompts%2Fpython-coverage-comment-action-data%2Fendpoint.json)](https://htmlpreview.github.io/?https://github.com/fayers-ai/prompts/blob/python-coverage-comment-action-data/htmlcov/index.html)

This one will always be the same color. It won't work for private repos. I'm not even sure why we included it.

## What is that?

This branch is part of the
[python-coverage-comment-action](https://github.com/marketplace/actions/python-coverage-comment)
GitHub Action. All the files in this branch are automatically generated and may be
overwritten at any moment.