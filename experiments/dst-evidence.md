# DST groundwork: what each kind of gate evidence is worth

577 recorded draft attempts (planted: qwen2.5-coder 7B, template, oracle; real: qwen2.5-coder 7B).

## Where attempts stop

| set | drafter | attempts | no edit | edit failed | unresolved/syntax | G1 fails | static checks pass |
| --- | --- | --- | --- | --- | --- | --- | --- |
| planted | qwen | 274 | 36 | 119 | 55 | 22 | 42 |
| planted | template | 106 | 0 | 72 | 3 | 0 | 31 |
| planted | oracle | 140 | 0 | 57 | 12 | 0 | 71 |
| real | qwen | 57 | 22 | 16 | 13 | 5 | 1 |

## Static evidence vs the test (attempts that passed the static checks and whose planted test could run)

| drafter | kind | static pass, test ran | test passed | P(test pass given static pass) | 95% lower bound |
| --- | --- | --- | --- | --- | --- |
| qwen | unused | 17 | 17 | 1.00 | 0.82 |
| qwen | helper | 4 | 0 | 0.00 | 0.00 |
| qwen | constant | 1 | 0 | 0.00 | 0.00 |
| qwen | all | 22 | 17 | 0.77 | 0.57 |
| template | unused | 21 | 21 | 1.00 | 0.85 |
| template | all | 21 | 21 | 1.00 | 0.85 |
| oracle | unused | 21 | 21 | 1.00 | 0.85 |
| oracle | helper | 10 | 10 | 1.00 | 0.72 |
| oracle | all | 31 | 31 | 1.00 | 0.89 |
| all | unused | 59 | 59 | 1.00 | 0.94 |
| all | helper | 14 | 10 | 0.71 | 0.45 |
| all | constant | 1 | 0 | 0.00 | 0.00 |
| all | all | 74 | 69 | 0.93 | 0.85 |

Real violations: 1 attempt(s) passed the static checks and reached the project's own suite; 0 passed it.

## What a DST verifier would conclude

Frame {fix correct, fix wrong}. Masses are the 95% Wilson lower bounds measured above (conservative), the rest is ignorance (Theta); combination is Dempster's rule from sarms.rules.belief; accept when Bel(correct) >= 0.80 and conflict < 0.60, as for rules.

Pooled over all kinds the static lower bound is 0.85, but pooling hides the point: static evidence is near-certain for a deletion and weak for a structural move, so the mass must depend on the kind of fix.

| fix kind | m(correct) from static (measured) | evidence | Bel(correct) | Pl(correct) | conflict | decision |
| --- | --- | --- | --- | --- | --- | --- |
| delete an unused import | 0.939 | static checks only | 0.939 | 1.0 | 0.000 | accept |
| delete an unused import | 0.939 | static + test passes | 0.9939 | 1.0 | 0.000 | accept |
| delete an unused import | 0.939 | static + test fails | 0.4349 | 0.4632 | 0.892 | reject |
| move shared code | 0.454 | static checks only | 0.454 | 1.0 | 0.000 | escalate |
| move shared code | 0.454 | static + test passes | 0.9454 | 1.0 | 0.000 | accept |
| move shared code | 0.454 | static + test fails | 0.0399 | 0.0879 | 0.431 | reject |

The test mass (0.90 pass, 0.95 fail) is a placeholder to be calibrated the same way once accepted fixes have been reviewed by maintainers (Future Work); the static mass is measured.
