# VOYAGE360 enhancement milestones

Use the existing branch `feature/new-enhancement` (correct spelling), not a new branch. The accepted starting point reported by the owner is aa73437 (documentation commit). Preserve main and all existing docs. The original source package added seven files. Subsequent enhancements integrated the dashboard navigation, secure asset routes and architecture diagrams. Existing Compose and database configurations remain unchanged. Do not copy Word copies into public Git unless separately approved.

## 0 — Safety and branch

From the local repository:
```powershell
git status -sb
git branch --show-current
git fetch origin
git log --oneline --left-right HEAD...origin/feature/new-enhancement
```
Expected clean branch; no left/right commits means aligned. If differences or collisions appear, stop and inspect. Extract the package to a separate folder, then copy only the files for each milestone to matching relative paths (preserve directories). Never use force-push, hard reset, git add . or merge into main.

## 1 — Lifecycle automation

Copy the two PS1 files into the repository root. Review them and parse without execution:
```powershell
foreach ($f in 'Start-VOYAGE360-EndToEnd.ps1','Stop-VOYAGE360-EndToEnd.ps1') {
  $tokens=$null; $errors=$null
  [void][System.Management.Automation.Language.Parser]::ParseFile((Resolve-Path $f).Path,[ref]$tokens,[ref]$errors)
  if ($errors.Count) { $errors; throw "Parse failed: $f" }
}
```
Run startup only when the lab is idle. Do not stop the working demo unnecessarily before rehearsal. After recording existing evidence, verify stop and restart on the intended Docker context if time permits. The scripts never remove volumes. Windows/Docker smoke test is owner-run.
```powershell
git add -- Start-VOYAGE360-EndToEnd.ps1 Stop-VOYAGE360-EndToEnd.ps1
git diff --cached --stat
git diff --cached
git commit -m "feat(ops): add guarded VOYAGE360 lifecycle scripts"
git push origin feature/new-enhancement
```

## 2 — Architecture options companion

Copy web/architecture-options.html and tests/test_architecture_options.js to matching paths. Run:
```powershell
node tests/test_architecture_options.js
Start-Process (Resolve-Path web/architecture-options.html).Path
```
Test B healthy, apply error, post-ACK drift, missing record, unexpected record, shared business-rule failure and lag. Test A and D dry pages. C link opens existing dashboard; it does not modify the runtime. Node functional checks passed in development. Verify UI in your own Edge/Chrome. If Web Crypto is blocked, see operator guide for localhost serving.
```powershell
git add -- web/architecture-options.html tests/test_architecture_options.js
git diff --cached --stat
git diff --cached
git commit -m "feat(demo): add isolated architecture options companion"
git push origin feature/new-enhancement
```

## 3 — Documentation and acceptance

Copy the three Markdown files to docs/. Existing 01–12 documents and ADRs remain unchanged. Review public content; do not publish commercial assumptions, screenshots with private information, credentials, .env, logs, or runtime databases.
```powershell
git add -- docs/VOYAGE360-Technical-Handbook.md docs/VOYAGE360-Simulation-Operator-Guide.md docs/VOYAGE360-Release-Milestones.md
git diff --cached --stat
git diff --cached
git commit -m "docs: consolidate technical handbook and simulation runbook"
git push origin feature/new-enhancement
git status -sb
git log -3 --oneline
```

Record actual commit hashes and local acceptance results. If the branch has diverged before pushing, do not force-push; inspect and reconcile with the repository owner. Open a PR only after final validation and separate owner approval to merge. The existing Option C implementation is untouched.

## Completed enhancement checkpoints

| Commit | Milestone | Acceptance status |
|---|---|---|
| 60d9afb | Lifecycle automation | Startup runtime PASS; shutdown syntax PASS, runtime pending |
| 8e40bbb | Architecture alternatives | Eight automated checks PASS |
| 745cb7d | Unified dashboard | Secure asset routes returned HTTP 200 |
| 4d0a9b1 | Four architecture diagrams | Owner confirmed all seven diagrams visually validated |

All four commits are synchronized to origin/feature/new-enhancement.

The existing dashboard security policy is retained. Option B remains a synthetic browser simulation; Option C retains the live Docker prototype. No production SLA or realized ROI has been established.
