# Experiment summary (generated)

- nRepos: 38
- nOk: 29
- nCommits: 76,859
- nWritten: 3,317
- nCertified: 90
- nCertRepos: 8
- nVerified: 29
- nViol: 128
- nViolRepos: 13
- nEnf: 19
- nApplied: 0
- nSilentRepos: 16
- nFiRepos: 18
- nPlants: 106
- nDetected: 106
- nControls: 36
- nSilentControls: 34
- nTemplatePass: 31
- nOracleRun: 72
- nOraclePass: 49
- nCtrlFlagged: 2
- failedList: qiskit-serverless, SecObserve, xorq, evalscope, bk-user, import-linter, grimp, rich, jinja
- fiSkipped: attrs, click, depmap-portal, flask, httpx, inspect\_evals, requests, starlette, typer
- nQwenPass: 27
- nTestValid: 49
- nTestBreaks: 13
- nTestNone: 44
- nGateRun: 107
- nGateAccept: 50
- nGateAcceptTested: 50
- nGateRunTested: 69
- nGateStopGzero: 24
- nGateStopGthree: 15
- nGateStopGtwo: 18
- nGateStopOther: 0
- nGateAcceptTemplate: 18
- nGateRunTemplate: 31
- nGateAcceptQwen: 14
- nGateRunQwen: 27
- nGateAcceptOracle: 18
- nGateRunOracle: 49
- nRealFix: 19
- nRealAccepted: 0
- nRealTestsOn: 16
- nRealRepos: 9
- nRealUsableSuites: 8

| repo | status | commits | written | certified | verified | violations | enforceable | applied | seconds | note |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| usethis-python/usethis-python | ok | 866 | 1393 | 0 | True | 0 | 0 | 0 | 9 |  |
| kedro-org/kedro | ok | 1972 | 64 | 1 | True | 9 | 1 | 0 | 11 |  |
| wemake-services/wemake-python-styleguide | ok | 3178 | 175 | 1 | True | 2 | 1 | 0 | 134 |  |
| sqlfluff/sqlfluff | ok | 4911 | 42 | 27 | True | 5 | 2 | 0 | 280 |  |
| ag2ai/faststream | ok | 1693 | 134 | 0 | True | 20 | 1 | 0 | 1636 |  |
| ramses-rf/ramses_rf | ok | 4744 | 112 | 0 | True | 15 | 3 | 0 | 133 |  |
| Qiskit/qiskit-serverless | run_failed | 1937 |  |  |  |  |  |  | 14 | no importable top-level package found |
| GridTools/gt4py | ok | 1869 | 0 | 25 | True | 0 | 0 | 0 | 1638 |  |
| GitGuardian/ggshield | ok | 1449 | 522 | 0 | True | 24 | 5 | 0 | 155 |  |
| nilearn/nilearn | ok | 4928 | 309 | 1 | True | 16 | 3 | 0 | 279 |  |
| NVIDIA/cloudai | ok | 1042 | 13 | 0 | True | 0 | 0 | 0 | 112 |  |
| nolar/kopf | ok | 578 | 89 | 0 | True | 2 | 0 | 0 | 63 |  |
| MaibornWolff/SecObserve | run_failed | 4840 |  |  |  |  |  |  | 9 | no importable top-level package found |
| xorq-labs/xorq | run_failed | 1866 |  |  |  |  |  |  | 6 | no importable top-level package found |
| UKGovernmentBEIS/inspect_evals | ok | 1684 | 0 | 0 | True | 0 | 0 | 0 | 730 |  |
| modelscope/evalscope | run_failed | 1284 |  |  |  |  |  |  | 7 | ~\AppData\Roaming\uv\python\cpython-3.13.16-windows-x86_64-none\python.exe (PID 40980) |
| project-codeflare/codeflare-sdk | ok | 952 | 28 | 0 | True | 2 | 0 | 0 | 64 |  |
| TencentBlueKing/bk-user | run_failed | 660 |  |  |  |  |  |  | 8 | no importable top-level package found |
| napari/napari | ok | 4850 | 8 | 0 | True | 2 | 0 | 0 | 357 |  |
| google/langextract | ok | 208 | 6 | 0 | True | 0 | 0 | 0 | 173 |  |
| mlrun/mlrun | ok | 7981 | 44 | 22 | True | 24 | 1 | 0 | 704 |  |
| bridgecrewio/checkov | ok | 13970 | 59 | 8 | True | 5 | 2 | 0 | 1842 |  |
| seddonym/import-linter | run_failed | 444 |  |  |  |  |  |  | 45 | no commit could be read |
| seddonym/grimp | run_failed | 341 |  |  |  |  |  |  | 37 | no commit could be read |
| Open-MSS/MSS | ok | 1413 | 143 | 0 | True | 2 | 0 | 0 | 1083 |  |
| blalterman/SolarWindPy | ok | 1115 | 43 | 0 | True | 0 | 0 | 0 | 699 |  |
| gaiaresources/abis-mapping | ok | 473 | 133 | 0 | True | 0 | 0 | 0 | 433 |  |
| broadinstitute/depmap-portal | ok | 854 | 0 | 0 | True | 0 | 0 | 0 | 601 |  |
| pallets/flask | ok | 2283 | 0 | 0 | True | 0 | 0 | 0 | 1581 |  |
| psf/requests | ok | 2670 | 0 | 0 | True | 0 | 0 | 0 | 1846 |  |
| encode/httpx | ok | 1419 | 0 | 0 | True | 0 | 0 | 0 | 1152 |  |
| Textualize/rich | run_failed | 1738 |  |  |  |  |  |  | 193 | no commit could be read |
| python-attrs/attrs | ok | 1796 | 0 | 0 | True | 0 | 0 | 0 | 1437 |  |
| pallets/click | ok | 1392 | 0 | 0 | True | 0 | 0 | 0 | 68 |  |
| pallets/jinja | run_failed | 1690 |  |  |  |  |  |  | 14 | error: invalid path 'ext/Jinja.tmbundle/Preferences/Symbol List: Blocks.tmPreferences' |
| pallets/werkzeug | ok | 3156 | 0 | 5 | True | 0 | 0 | 0 | 265 |  |
| encode/starlette | ok | 1657 | 0 | 0 | True | 0 | 0 | 0 | 122 |  |
| fastapi/typer | ok | 1756 | 0 | 0 | True | 0 | 0 | 0 | 142 |  |
