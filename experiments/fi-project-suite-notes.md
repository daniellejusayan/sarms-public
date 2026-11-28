# Notes on fi-project-suite.csv

## checkov #2, qwen: `fail (1)` is present without the fix too

- The failing test is `tests/secrets/test_secret_git_history.py::test_scan_git_history`.
- The suite fails in the same way on the planted commit **without** the fix (`suite_at_plant_without_fix: fail (1)`).
- The test scans the repository's git history, and the planted commit adds history the HEAD baseline didn't have.
- **checkov #2, oracle:** the same test failed, and it failed again without the fix.
- **checkov #2, template:** the same patch lines ran the whole suite with this test passing.
- So it is intermittent at the planted commit. Not caused by any fix.

## checkov #1, oracle: `fail (1)` is a flaky test, not a regression

- The failing test is `tests/common/bridgecrew/vulnerability_scanning/integrations/test_docker_image_scanning.py::test_should_download_twistcli_again`.
- The oracle's patch changes exactly the same lines as the template's patch for this plant, and the template's run passed the full suite (5,253 tests).
- The same suite also passed on the planted commit without the fix.
- I reran the single test 5 times on the oracle-fixed tree (serial, `-n 0`): pass, pass, pass, **fail**, pass.
- Conclusion: the test fails intermittently on unchanged code. Counted as "flaky", not as a fix-induced failure.
- For the gate, this matters: one flaky test is enough for G3 to refuse a correct fix. A verifier that treats a single run as conclusive cannot tell flakiness from breakage. Repeated runs fit naturally into the evidential (DST) verifier as more evidence.
