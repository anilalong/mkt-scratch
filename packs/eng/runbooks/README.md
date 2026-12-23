# Engineering runbooks

The owner's runbooks for the engineering department on `airalong/unplugpdf`. Each one says when to use it, the steps, and how to know it passed. Results go into `eng/COMPAT.md`.

| Runbook | Use it when |
| --- | --- |
| [day0.md](day0.md) | You start the department: your steps O1 to O12 and Claude's steps C1 to C10 |
| [drills.md](drills.md) | Drills C9 (A) to (I) before the first `eng-make` run, and (J) in E2 |
| [environments.md](environments.md) | You make or change the two cloud environments; the probe session C8 |
| [cloud-setup.sh](cloud-setup.sh) | The setup script of both cloud environments (paste the whole file) |
| [routines.md](routines.md) | You make the four routines, their fire tokens and their switches |
| [deploy.md](deploy.md) | Every deploy: from a CI build, with `scripts/deploy-from-ci.sh` (a copy of [deploy-from-ci.sh](deploy-from-ci.sh)) |
| [rollback.md](rollback.md) | A merged or deployed change is bad; the rollback drill |
| [kill.md](kill.md) | An agent does something it must not do: the kill row |

Rules for every runbook: never paste a token or key into a session, an issue, a pull request or a file. Only you deploy, merge, change settings and write `control-state`. Claude helps in local sessions and never acts as the machine account.
