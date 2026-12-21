# Stage F v0.18 review kit

Read Stage_F_v018_Review.md first. The tests run against an extracted candidate in Python 3.12 with the standard library. Keep the files in this kit together outside the release root. Set REVIEW to the absolute directory containing this README. Run from the release root.

```sh
(cd "$REVIEW" && sha256sum -c SHA256SUMS.txt)
export PYTHONPATH=.
python3 -B "$REVIEW/check_release.py"
python3 -B "$REVIEW/probe_branches.py"
python3 -B "$REVIEW/grid.py" /tmp/stage_f_review_grid.csv
python3 -B "$REVIEW/test_v018_independent.py"
python3 -B "$REVIEW/cross_review.py"
python3 -B "$REVIEW/test_review_overlap.py"
python3 -B "$REVIEW/review_scope.py"
```

On v0.18, run commands individually. The grid and two regression suites should exit 1. The first suite contains eight methods. Four controls pass and four methods fail across 12 subcases. The overlap suite contains four methods. Three controls pass and one method fails. The separate review_scope.py checks the release's disclosed reassignment example, where there are two distinct review records. It passes. cross_review.py concerns two exception orders causing the same withholding. There the panels can close each other's cases.

For the exact test-sensitivity experiment use the following commands separately. The first works on a temporary copy only and requires the v0.18 source layout. The second applies the 223 supplied edits to temporary copies and replays their named checks. It takes several minutes.

```sh
python3 -B "$REVIEW/control.py" --prior
python3 -B "$REVIEW/replay_mutations.py"
```

To compare the earlier releases, check_release.py also accepts the original v0.16 ZIP followed by the Stage E v0.3 ZIP. The release README contains the standard reproduction commands. Run generators in a scratch copy because a few rewrite evidence files.

- branches.csv contains all 144 settings. A, B and C are the three loss-bearing branches. M in seq denotes the intermediate ordinary order. outside identifies the branch directly below the root. overlap identifies the panel that participated in the ceiling increase. The ordinary parent stays compatible in these fixtures.
- branches.txt, independent.txt, cross_review.txt, review_overlap.txt, grid_result.txt and review_scope.txt contain unmodified candidate results. The wrong-source cases deliberately inject one incorrect intermediate value. The panel and ceiling examples use ordinary APIs.
- control.txt contains only temporary-copy results. The diagnostic edits are for isolating causes. Check them independently before considering implementation changes.
- mutations.txt lists the targeted mutation outcomes. The original release contains the detection map. An error is recorded separately from a failed assertion.
- The remaining logs cover manifests, historical checks, release suites and simulations. Machine-specific paths are shortened where needed. The intentional fault runs in replay_clock.txt and the legacy expectation in old02.txt have expected failures.

To inspect all 14 error stops individually, run `PYTHONPATH=. python3 -B "$REVIEW/check_errors.py" evidence/stage_f_planted_bugs.txt`. The three edits at indices 207–209 are stopped by the new safeguard. See error_types.txt for the actual exceptions.

The reference command for the 399 combined tests is `PYTHONPATH=. python3 -B -m unittest -v tests.test_stage_f_authority tests.test_stage_f_independence tests.test_stage_f_governance tests.test_stage_f_adversarial tests.test_stage_f_interactions`. The release includes the prior test files. For independent reruns I also compared the supplied copies with the earlier external archives and ran those external fixtures. See comparisons.txt.
