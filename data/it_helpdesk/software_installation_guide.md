# Software Installation Guide

## Standard Software Catalog
Employees can self-install approved software from the Company Software Center (Windows) or
Self Service (Mac) without IT approval: VS Code, Slack, Zoom, Chrome, Git, Docker Desktop,
Postman, Notion.

## Installing VS Code
1. Open Software Center / Self Service.
2. Search "Visual Studio Code" and click Install.
3. Recommended extensions (Python, ESLint, GitLens) are auto-suggested on first launch via the
   company `.vscode/extensions.json` profile.

## Installing Docker Desktop
1. Install from Software Center.
2. Enable WSL2 backend when prompted (Windows) — required for our container-based dev workflow.
3. Sign in with your company Docker Hub org account (request access via IT ticket if you don't have one).

## Requesting Non-Catalog Software
If the software you need isn't in the catalog, submit a Software Request ticket with a business
justification. Licensed software (e.g. JetBrains, Figma) requires manager approval due to per-seat
licensing costs; open-source tools are generally approved automatically.

## Troubleshooting Failed Installs
- "Access Denied" errors: your machine may need a policy refresh — restart and retry, or contact
  helpdesk to push the install remotely.
- Installer hangs: check available disk space (need at least 10GB free) and that you're on VPN or
  office network for internal package repositories.
