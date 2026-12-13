# Static security checks

**TL;DR** The offline scan found no high-severity issues. Review the four static findings below before using the benchmark containers.

<!-- wtfm:revision -->
> Documents **v0.1.0** (`a2efe4e`) · Doc revision **1** · Updated 2026-12-13
> Latest change: Record the static scan and review the container findings.
<!-- /wtfm:revision -->

## Summary

- High: **0**
- Medium: **1**
- Low: **3**

## Checks performed

- Text files scanned for secret-like strings: 149
- Security policy (`SECURITY.md`): missing
- GitHub Actions workflows reviewed: 0
- Lockfiles: pyproject.toml: none

## Findings

| Severity | Check | Location | Note |
|---|---|---|---|
| med | `docker-root` | `third_party/wb_runner/configs/harnesses/opencode/docker/Dockerfile` | The file has no non-root USER instruction. Runtime identity was not checked. |
| low | `docker-unpinned` | `third_party/wb_runner/configs/harnesses/opencode/docker/Dockerfile:79` | The scanner flagged FROM scratch. This empty stage has no external image tag to pin. |
| low | `no-lockfile` | `-` | No root lockfile pins optional dependencies. |
| low | `no-security-policy` | `-` | no SECURITY.md (how to report a vulnerability is undocumented) |

## Dependency audit

The offline scan did not query external advisory databases or start Docker. It checked the source tree before publication.

## Reporting a vulnerability

Use a private reporting channel on the repository host if available. Keep vulnerability details out of public issues.
